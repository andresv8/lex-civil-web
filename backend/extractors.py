"""Extractores exhaustivos letra por letra y página por página (PDF + RapidOCR ONNX, DOCX, DOC, RTF, PPTX, EPUB, ODT, TXT, HTML, ZIP/RAR/7z)."""
from __future__ import annotations

import hashlib
import io
import re
import shutil
import subprocess
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path
from typing import Any

_OCR_ENGINE = None


def get_ocr_engine():
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        from rapidocr_onnxruntime import RapidOCR

        _OCR_ENGINE = RapidOCR()
    return _OCR_ENGINE


def compute_sha256(file_path: Path, chunk_size: int = 1024 * 1024) -> str:
    h = hashlib.sha256()
    with file_path.open("rb") as f:
        while True:
            chunk = f.read(chunk_size)
            if not chunk:
                break
            h.update(chunk)
    return h.hexdigest()


def _clean_text(text: str) -> str:
    if not text:
        return ""
    text = text.replace("\x00", "")
    text = text.replace("\r\n", "\n").replace("\r", "\n")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{4,}", "\n\n\n", text)
    return text.strip()


def _meaningful_char_count(text: str) -> int:
    return sum(1 for c in text if c.isalnum())


def _is_garbled_text(text: str) -> bool:
    if not text:
        return True
    total = len(text)
    if total == 0:
        return True
    bad = text.count("\ufffd") + sum(1 for c in text if ord(c) < 32 and c not in "\n\t")
    if bad / total > 0.12:
        return True
    normal = sum(1 for c in text if c.isalnum() or c.isspace() or c in ".,;:()[]{}-/°ºª\"'¿?¡!%$#@&+=")
    return (normal / total) < 0.65


def _chunk_long_text_into_pages(text: str, chars_per_page: int = 3200) -> list[dict[str, Any]]:
    text = _clean_text(text)
    if not text:
        return [{"page_number": 1, "text": "", "extraction_method": "empty", "ocr_confidence": None}]

    if len(text) <= chars_per_page:
        return [{"page_number": 1, "text": text, "extraction_method": "text", "ocr_confidence": None}]

    pages: list[dict[str, Any]] = []
    paragraphs = text.split("\n\n")
    buf: list[str] = []
    buf_len = 0
    page_num = 1

    for para in paragraphs:
        if buf and buf_len + len(para) > chars_per_page:
            pages.append(
                {
                    "page_number": page_num,
                    "text": "\n\n".join(buf).strip(),
                    "extraction_method": "text",
                    "ocr_confidence": None,
                }
            )
            page_num += 1
            buf = [para]
            buf_len = len(para)
        else:
            buf.append(para)
            buf_len += len(para) + 2

    if buf:
        pages.append(
            {
                "page_number": page_num,
                "text": "\n\n".join(buf).strip(),
                "extraction_method": "text",
                "ocr_confidence": None,
            }
        )
    return pages


def _ocr_image_bytes(img_bytes: bytes) -> tuple[str, float | None]:
    import numpy as np
    from PIL import Image

    engine = get_ocr_engine()
    img = Image.open(io.BytesIO(img_bytes)).convert("RGB")
    arr = np.array(img)
    result, _ = engine(arr)
    if not result:
        return "", None
    lines: list[str] = []
    confs: list[float] = []
    for item in result:
        if len(item) >= 3:
            txt = str(item[1]).strip()
            try:
                score = float(item[2])
            except Exception:
                score = 0.0
            if txt:
                lines.append(txt)
                confs.append(score * 100.0 if score <= 1.0 else score)
    avg_conf = round(sum(confs) / len(confs), 2) if confs else None
    return _clean_text("\n".join(lines)), avg_conf


def extract_pdf(
    file_path: Path,
    ocr_enabled: bool = True,
    ocr_dpi: int = 140,
    ocr_min_chars: int = 45,
) -> list[dict[str, Any]]:
    import pymupdf as fitz

    if hasattr(fitz, "TOOLS") and hasattr(fitz.TOOLS, "mupdf_display_errors"):
        fitz.TOOLS.mupdf_display_errors(False)

    pages_out: list[dict[str, Any]] = []
    doc = fitz.open(str(file_path))
    try:
        if doc.is_encrypted:
            try:
                if not doc.authenticate(""):
                    raise RuntimeError("PDF protegido con contraseña")
            except Exception as exc:
                raise RuntimeError(f"PDF protegido con contraseña: {exc}") from exc

        zoom = ocr_dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)

        for idx in range(len(doc)):
            page = doc.load_page(idx)
            raw_text = _clean_text(page.get_text("text", sort=True) or "")
            meaningful = _meaningful_char_count(raw_text)
            garbled = _is_garbled_text(raw_text) if raw_text else True

            if meaningful >= ocr_min_chars and not garbled:
                pages_out.append(
                    {
                        "page_number": idx + 1,
                        "text": raw_text,
                        "extraction_method": "text",
                        "ocr_confidence": None,
                    }
                )
            elif ocr_enabled:
                pix = page.get_pixmap(matrix=matrix, alpha=False)
                ocr_text, conf = _ocr_image_bytes(pix.tobytes("png"))
                if ocr_text and meaningful >= 15 and not garbled and len(raw_text) > 20:
                    chosen = ocr_text if len(ocr_text) >= len(raw_text) else raw_text
                    pages_out.append(
                        {
                            "page_number": idx + 1,
                            "text": chosen,
                            "extraction_method": "hybrid",
                            "ocr_confidence": conf,
                        }
                    )
                elif ocr_text:
                    pages_out.append(
                        {
                            "page_number": idx + 1,
                            "text": ocr_text,
                            "extraction_method": "ocr",
                            "ocr_confidence": conf,
                        }
                    )
                else:
                    pages_out.append(
                        {
                            "page_number": idx + 1,
                            "text": raw_text,
                            "extraction_method": "empty" if not raw_text else "text",
                            "ocr_confidence": conf,
                        }
                    )
            else:
                pages_out.append(
                    {
                        "page_number": idx + 1,
                        "text": raw_text,
                        "extraction_method": "needs_ocr",
                        "ocr_confidence": None,
                    }
                )
    finally:
        doc.close()

    return pages_out


def ocr_pdf_pages_subset(
    file_path: Path,
    page_numbers: list[int],
    ocr_dpi: int = 140,
) -> list[dict[str, Any]]:
    """Ejecuta RapidOCR únicamente sobre un subconjunto de páginas (1-indexed) de un PDF."""
    import pymupdf as fitz

    if hasattr(fitz, "TOOLS") and hasattr(fitz.TOOLS, "mupdf_display_errors"):
        fitz.TOOLS.mupdf_display_errors(False)

    results: list[dict[str, Any]] = []
    doc = fitz.open(str(file_path))
    try:
        if doc.is_encrypted:
            try:
                doc.authenticate("")
            except Exception as exc:
                raise RuntimeError(f"PDF protegido con contraseña: {exc}") from exc

        zoom = ocr_dpi / 72.0
        matrix = fitz.Matrix(zoom, zoom)
        total = len(doc)

        for pnum in page_numbers:
            idx = pnum - 1
            if idx < 0 or idx >= total:
                continue
            page = doc.load_page(idx)
            raw_text = _clean_text(page.get_text("text", sort=True) or "")
            meaningful = _meaningful_char_count(raw_text)
            garbled = _is_garbled_text(raw_text) if raw_text else True

            pix = page.get_pixmap(matrix=matrix, alpha=False)
            ocr_text, conf = _ocr_image_bytes(pix.tobytes("png"))
            if ocr_text and meaningful >= 15 and not garbled and len(raw_text) > 20:
                chosen = ocr_text if len(ocr_text) >= len(raw_text) else raw_text
                results.append(
                    {
                        "page_number": pnum,
                        "text": chosen,
                        "extraction_method": "hybrid",
                        "ocr_confidence": conf,
                    }
                )
            elif ocr_text:
                results.append(
                    {
                        "page_number": pnum,
                        "text": ocr_text,
                        "extraction_method": "ocr",
                        "ocr_confidence": conf,
                    }
                )
            else:
                results.append(
                    {
                        "page_number": pnum,
                        "text": raw_text,
                        "extraction_method": "empty" if not raw_text else "text",
                        "ocr_confidence": conf,
                    }
                )
    finally:
        doc.close()

    return results


def extract_docx(file_path: Path) -> list[dict[str, Any]]:
    import docx

    d = docx.Document(str(file_path))
    parts: list[str] = []

    for section in d.sections:
        for hdr_p in section.header.paragraphs:
            if hdr_p.text.strip():
                parts.append(hdr_p.text.strip())

    for p in d.paragraphs:
        if p.text.strip():
            parts.append(p.text.strip())

    for table in d.tables:
        for row in table.rows:
            cells = [c.text.strip().replace("\n", " ") for c in row.cells if c.text.strip()]
            if cells:
                parts.append(" | ".join(cells))

    full_text = "\n\n".join(parts)
    return _chunk_long_text_into_pages(full_text)


def extract_rtf(file_path: Path) -> list[dict[str, Any]]:
    from striprtf.striprtf import rtf_to_text

    raw_bytes = file_path.read_bytes()
    decoded = None
    for enc in ("cp1252", "utf-8", "latin-1"):
        try:
            decoded = raw_bytes.decode(enc)
            break
        except Exception:
            continue
    if decoded is None:
        decoded = raw_bytes.decode("latin-1", errors="ignore")

    text = rtf_to_text(decoded, errors="ignore")
    return _chunk_long_text_into_pages(text)


def extract_doc_legacy(file_path: Path) -> list[dict[str, Any]]:
    """Extrae texto de archivos .doc viejos usando LibreOffice si existe, o fallback binario OLE2."""
    soffice = shutil.which("soffice") or shutil.which("libreoffice")
    if not soffice:
        for candidate in (
            r"C:\Program Files\LibreOffice\program\soffice.exe",
            r"C:\Program Files (x86)\LibreOffice\program\soffice.exe",
        ):
            if Path(candidate).exists():
                soffice = candidate
                break

    if soffice:
        import tempfile

        with tempfile.TemporaryDirectory() as tmpdir:
            subprocess.run(
                [soffice, "--headless", "--convert-to", "txt:Text", "--outdir", tmpdir, str(file_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                timeout=60,
                check=False,
            )
            txt_candidates = list(Path(tmpdir).glob("*.txt"))
            if txt_candidates:
                text = txt_candidates[0].read_text(encoding="utf-8", errors="ignore")
                if _meaningful_char_count(text) > 30:
                    return _chunk_long_text_into_pages(text)

    data = file_path.read_bytes()
    utf16_chunks = re.findall(rb"(?:[\x20-\x7e\xa0-\xff]\x00){12,}", data)
    extracted_u16 = []
    for ch in utf16_chunks:
        try:
            s = ch.decode("utf-16le", errors="ignore").strip()
            if s and not s.startswith(("Root Entry", "WordDocument", "Microsoft")):
                extracted_u16.append(s)
        except Exception:
            pass

    if sum(len(x) for x in extracted_u16) > 80:
        return _chunk_long_text_into_pages("\n\n".join(extracted_u16))

    ansi_chunks = re.findall(rb"[\x20-\x7e\xc0-\xff]{16,}", data)
    extracted_ansi = [c.decode("cp1252", errors="ignore").strip() for c in ansi_chunks]
    return _chunk_long_text_into_pages("\n\n".join(extracted_ansi))


def extract_pptx(file_path: Path) -> list[dict[str, Any]]:
    from pptx import Presentation

    prs = Presentation(str(file_path))
    pages: list[dict[str, Any]] = []
    for idx, slide in enumerate(prs.slides, start=1):
        lines: list[str] = []
        for shape in slide.shapes:
            if shape.has_text_frame:
                for p in shape.text_frame.paragraphs:
                    if p.text.strip():
                        lines.append(p.text.strip())
            if shape.has_table:
                for row in shape.table.rows:
                    cells = [c.text.strip() for c in row.cells if c.text.strip()]
                    if cells:
                        lines.append(" | ".join(cells))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame:
            notes = slide.notes_slide.notes_text_frame.text.strip()
            if notes:
                lines.append(f"[Notas]: {notes}")
        txt = _clean_text("\n".join(lines))
        pages.append(
            {
                "page_number": idx,
                "text": txt,
                "extraction_method": "text" if txt else "empty",
                "ocr_confidence": None,
            }
        )
    return pages or [{"page_number": 1, "text": "", "extraction_method": "empty", "ocr_confidence": None}]


def extract_epub(file_path: Path) -> list[dict[str, Any]]:
    from bs4 import BeautifulSoup
    from ebooklib import ITEM_DOCUMENT, epub

    book = epub.read_epub(str(file_path))
    pages: list[dict[str, Any]] = []
    page_num = 1
    for item in book.get_items_of_type(ITEM_DOCUMENT):
        soup = BeautifulSoup(item.get_content(), "lxml")
        txt = _clean_text(soup.get_text(separator="\n"))
        if txt:
            for sub in _chunk_long_text_into_pages(txt, chars_per_page=3500):
                sub["page_number"] = page_num
                pages.append(sub)
                page_num += 1
    return pages or [{"page_number": 1, "text": "", "extraction_method": "empty", "ocr_confidence": None}]


def extract_odt(file_path: Path) -> list[dict[str, Any]]:
    with zipfile.ZipFile(str(file_path), "r") as zf:
        xml_bytes = zf.read("content.xml")
    root = ET.fromstring(xml_bytes)
    texts = [elem.text.strip() for elem in root.iter() if elem.text and elem.text.strip()]
    return _chunk_long_text_into_pages("\n\n".join(texts))


def extract_plain_or_html(file_path: Path) -> list[dict[str, Any]]:
    raw = file_path.read_bytes()
    text = None
    for enc in ("utf-8-sig", "utf-8", "cp1252", "latin-1"):
        try:
            text = raw.decode(enc)
            break
        except Exception:
            continue
    if text is None:
        text = raw.decode("latin-1", errors="ignore")

    if file_path.suffix.lower() in (".html", ".htm"):
        from bs4 import BeautifulSoup

        soup = BeautifulSoup(text, "lxml")
        for tag in soup(["script", "style", "noscript"]):
            tag.decompose()
        text = soup.get_text(separator="\n")

    return _chunk_long_text_into_pages(text)


def extract_file_pages(
    file_path: Path,
    ocr_enabled: bool = True,
    ocr_dpi: int = 140,
    ocr_min_chars: int = 45,
) -> list[dict[str, Any]]:
    ext = file_path.suffix.lower()
    if ext == ".pdf":
        return extract_pdf(file_path, ocr_enabled=ocr_enabled, ocr_dpi=ocr_dpi, ocr_min_chars=ocr_min_chars)
    if ext == ".docx":
        return extract_docx(file_path)
    if ext == ".rtf":
        return extract_rtf(file_path)
    if ext == ".doc":
        return extract_doc_legacy(file_path)
    if ext == ".pptx":
        return extract_pptx(file_path)
    if ext == ".epub":
        return extract_epub(file_path)
    if ext == ".odt":
        return extract_odt(file_path)
    if ext in (".txt", ".md", ".html", ".htm"):
        return extract_plain_or_html(file_path)
    raise ValueError(f"Extensión no soportada: {ext}")


def find_7z_executable() -> str | None:
    found = shutil.which("7z") or shutil.which("7za")
    if found:
        return found
    for cand in (
        r"C:\Program Files\7-Zip\7z.exe",
        r"C:\Program Files (x86)\7-Zip\7z.exe",
    ):
        if Path(cand).exists():
            return cand
    return None


def extract_archive_readonly(archive_path: Path, dest_root: Path) -> Path | None:
    """Descomprime un archivo .zip/.rar/.7z en una carpeta local sin tocar el original."""
    safe_key = hashlib.sha1(str(archive_path).encode("utf-8", errors="ignore")).hexdigest()[:12]
    target_dir = dest_root / f"{safe_key}_{archive_path.stem[:45]}"
    marker = target_dir / ".extracted_ok"
    if marker.exists():
        return target_dir

    target_dir.mkdir(parents=True, exist_ok=True)
    ext = archive_path.suffix.lower()

    try:
        if ext == ".zip":
            with zipfile.ZipFile(str(archive_path), "r") as zf:
                zf.extractall(str(target_dir))
            marker.write_text("ok", encoding="utf-8")
            return target_dir

        seven_z = find_7z_executable()
        if seven_z:
            res = subprocess.run(
                [seven_z, "x", "-y", f"-o{target_dir}", str(archive_path)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=600,
                check=False,
            )
            if res.returncode in (0, 1):
                marker.write_text("ok", encoding="utf-8")
                return target_dir

        win_tar = shutil.which("tar") or r"C:\Windows\System32\tar.exe"
        if win_tar and Path(win_tar).exists():
            res = subprocess.run(
                [win_tar, "-xf", str(archive_path), "-C", str(target_dir)],
                stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE,
                timeout=600,
                check=False,
            )
            if res.returncode == 0:
                marker.write_text("ok", encoding="utf-8")
                return target_dir
        return None
    except Exception:
        return None
