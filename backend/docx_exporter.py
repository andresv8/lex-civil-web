"""Exportador forense de escritos civiles y cartas documento en formato Word (.docx) estándar tribunales argentinos."""
from __future__ import annotations

import re
from datetime import datetime
from pathlib import Path
from typing import Any

from .config import EXPORTS_DIR, ensure_data_dirs


def _safe_filename(name: str) -> str:
    cleaned = re.sub(r'[\\/:*?"<>|]+', "_", name).strip()
    cleaned = re.sub(r"\s+", "_", cleaned)
    return cleaned[:90] or "escrito_civil"


def export_brief_to_docx(
    title: str,
    body_text: str,
    case_info: dict[str, Any] | None = None,
    citations: list[dict[str, Any]] | None = None,
) -> Path:
    import docx
    from docx.enum.text import WD_ALIGN_PARAGRAPH
    from docx.shared import Cm, Pt

    ensure_data_dirs()
    doc = docx.Document()

    # Márgenes forenses argentinos (izquierdo 4 cm para costura/foliatura, derecho 2 cm, sup 3.5 cm, inf 2.5 cm)
    for section in doc.sections:
        section.top_margin = Cm(3.5)
        section.bottom_margin = Cm(2.5)
        section.left_margin = Cm(4.0)
        section.right_margin = Cm(2.0)

    normal_style = doc.styles["Normal"]
    normal_style.font.name = "Times New Roman"
    normal_style.font.size = Pt(12)
    normal_style.paragraph_format.line_spacing = 1.5
    normal_style.paragraph_format.space_after = Pt(6)

    p_title = doc.add_paragraph()
    p_title.alignment = WD_ALIGN_PARAGRAPH.LEFT
    run_t = p_title.add_run(title.upper())
    run_t.bold = True
    run_t.font.name = "Times New Roman"
    run_t.font.size = Pt(12)

    if case_info:
        meta_lines = []
        if case_info.get("juzgado"):
            meta_lines.append(f"Juzgado / Tribunal: {case_info['juzgado']}")
        if case_info.get("caratula"):
            meta_lines.append(f"Autos: \"{case_info['caratula']}\"")
        if case_info.get("expediente_num"):
            meta_lines.append(f"Expediente N°: {case_info['expediente_num']}")
        if case_info.get("aseguradora"):
            meta_lines.append(f"Aseguradora / Citada en Garantía: {case_info['aseguradora']} ({case_info.get('poliza_siniestro', '')})")
        if meta_lines:
            p_meta = doc.add_paragraph()
            p_meta.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p_meta.paragraph_format.line_spacing = 1.15
            r_meta = p_meta.add_run("\n".join(meta_lines))
            r_meta.italic = True
            r_meta.font.size = Pt(11)

    paragraphs = (body_text or "").replace("\r\n", "\n").split("\n")
    for line in paragraphs:
        stripped = line.strip()
        if not stripped:
            continue
        p = doc.add_paragraph()
        is_heading = bool(
            re.match(
                r"^(?:[IVXLC]+\.|[0-9]+\.|PETITORIO|OBJETO|HECHOS|DERECHO|DOCTRINA|JURISPRUDENCIA|PRUEBA|LIQUIDACI[OÓ]N|RUBROS|CITACI[OÓ]N\s+EN\s+GARANT[IÍ]A|COMPETENCIA|MEDIACI[OÓ]N|BENEFICIO|MEDIDA\s+CAUTELAR|RESERVA|CARTA\s+DOCUMENTO|REMITENTE|DESTINATARIO)",
                stripped,
            )
        )
        if is_heading and len(stripped) < 120:
            p.alignment = WD_ALIGN_PARAGRAPH.LEFT
            p.paragraph_format.space_before = Pt(10)
            r = p.add_run(stripped)
            r.bold = True
        else:
            p.alignment = WD_ALIGN_PARAGRAPH.JUSTIFY
            p.paragraph_format.first_line_indent = Cm(1.25)
            r = p.add_run(stripped)
        r.font.name = "Times New Roman"
        r.font.size = Pt(12)

    if citations:
        doc.add_page_break()
        h = doc.add_paragraph()
        rh = h.add_run("ANEXO INTERNO DE VERIFICACIÓN DE FUENTES (ELIMINAR ANTES DE PRESENTAR)")
        rh.bold = True
        rh.font.size = Pt(11)
        for idx, c in enumerate(citations, start=1):
            pc = doc.add_paragraph()
            pc.alignment = WD_ALIGN_PARAGRAPH.LEFT
            pc.paragraph_format.line_spacing = 1.15
            label = c.get("title") or c.get("citation") or "Fuente"
            page = c.get("page_number")
            src = c.get("file_path") or c.get("url") or ""
            excerpt = (c.get("excerpt") or "").strip()
            line_txt = f"[{idx}] {label}" + (f" (pág. {page})" if page else "") + (f"\n    Origen: {src}" if src else "")
            if excerpt:
                line_txt += f"\n    Extracto: \"{excerpt[:380]}\""
            rc = pc.add_run(line_txt)
            rc.font.size = Pt(10)

    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    out_path = EXPORTS_DIR / f"{_safe_filename(title)}_{stamp}.docx"
    doc.save(str(out_path))
    return out_path
