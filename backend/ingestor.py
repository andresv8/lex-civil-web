"""Motor de ingesta exhaustiva en 2 pasadas 100% resumible (Pasada 1 Nativo + Pasada 2 RapidOCR c/8 págs)."""
from __future__ import annotations

import argparse
import concurrent.futures
import json
import os
import time
from pathlib import Path
from typing import Any

from .config import EXTRACTED_ARCHIVES_DIR, ONLINE_SOURCES_DIR, load_config, resolve_doc_path
from .database import (
    db_session,
    init_db,
    insert_document_pages_and_entities,
    update_pages_ocr_batch,
    utc_now,
)
from .extractors import compute_sha256, extract_archive_readonly, extract_file_pages, ocr_pdf_pages_subset
from .legal_ner_civil import (
    clean_title_from_filename,
    extract_legal_entities,
    is_civil_archive_relevant,
    is_civil_or_legal_relevant,
)


def discover_files(cfg: dict[str, Any], folder_filter: str | None = None) -> list[dict[str, Any]]:
    """Escanea en modo SOLO LECTURA todas las carpetas civiles configuradas + comprimidos (filtrando 00_Revisar antes de descomprimir)."""
    ing_cfg = cfg.get("ingestion", {})
    supported_exts = {e.lower() for e in ing_cfg.get("supported_extensions", [])}
    archive_exts = {e.lower() for e in ing_cfg.get("archive_extensions", [])}
    extract_archives = bool(ing_cfg.get("extract_archives", True))

    discovered: list[dict[str, Any]] = []
    seen_paths: set[str] = set()

    folders = [f for f in cfg.get("source_folders", []) if f.get("enabled", True)]
    folders.append(
        {
            "path": str(ONLINE_SOURCES_DIR),
            "label": "Fuentes Oficiales Online Guardadas",
            "default_category": "jurisprudencia",
            "priority": 1,
            "is_private_study": False,
            "enabled": True,
            "origin": "online",
        }
    )

    folders.sort(key=lambda x: x.get("priority", 5))

    for fcfg in folders:
        root_str = fcfg.get("path", "")
        label = fcfg.get("label", "")
        if folder_filter and folder_filter.lower() not in root_str.lower() and folder_filter.lower() not in label.lower():
            continue
        root = resolve_doc_path(root_str)
        if not root.exists():
            continue

        label = label or root.name
        default_cat = fcfg.get("default_category", "doctrina")
        origin = fcfg.get("origin", "local")
        is_private = 1 if fcfg.get("is_private_study", False) else 0
        strict_revisar = bool(fcfg.get("filter_strict_civil", False)) or ("00_Revisar" in label)

        for dirpath, _dirnames, filenames in os.walk(root):
            for fname in filenames:
                if fname.startswith("~$") or fname.startswith("."):
                    continue
                fpath = Path(dirpath) / fname
                ext = fpath.suffix.lower()

                if ext in supported_exts:
                    norm = str(fpath.resolve())
                    if norm not in seen_paths:
                        seen_paths.add(norm)
                        try:
                            st = fpath.stat()
                            if st.st_size == 0:
                                continue
                            discovered.append(
                                {
                                    "file_path": norm,
                                    "file_name": fname,
                                    "folder_label": label,
                                    "default_category": default_cat,
                                    "source_origin": origin,
                                    "is_private_study": is_private,
                                    "strict_revisar": strict_revisar,
                                    "archive_parent": None,
                                    "extension": ext,
                                    "size_bytes": st.st_size,
                                    "mtime": st.st_mtime,
                                }
                            )
                        except OSError:
                            continue

                elif extract_archives and ext in archive_exts:
                    if strict_revisar and not is_civil_archive_relevant(fpath.name):
                        continue
                    print(f"[ARCHIVO COMPRIMIDO] Inspeccionando: {fpath.name}", flush=True)
                    extracted_dir = extract_archive_readonly(fpath, EXTRACTED_ARCHIVES_DIR)
                    if not extracted_dir:
                        continue
                    for edir, _edirs, efiles in os.walk(extracted_dir):
                        for efname in efiles:
                            if efname.startswith("~$") or efname.startswith("."):
                                continue
                            efpath = Path(edir) / efname
                            eext = efpath.suffix.lower()
                            if eext in supported_exts:
                                enorm = str(efpath.resolve())
                                if enorm not in seen_paths:
                                    seen_paths.add(enorm)
                                    try:
                                        est = efpath.stat()
                                        if est.st_size == 0:
                                            continue
                                        discovered.append(
                                            {
                                                "file_path": enorm,
                                                "file_name": efname,
                                                "folder_label": f"{label} [Archivo: {fpath.name}]",
                                                "default_category": default_cat,
                                                "source_origin": "archive",
                                                "is_private_study": is_private,
                                                "strict_revisar": strict_revisar,
                                                "archive_parent": str(fpath.resolve()),
                                                "extension": eext,
                                                "size_bytes": est.st_size,
                                                "mtime": est.st_mtime,
                                            }
                                        )
                                    except OSError:
                                        continue

    return discovered


def _quick_revisar_pdf_check(fpath: Path) -> bool:
    """Para 00_Revisar: inspecciona título + hasta 8 páginas antes de extraer un PDF completo."""
    if fpath.suffix.lower() != ".pdf":
        return True
    try:
        import pymupdf as fitz

        if hasattr(fitz, "TOOLS") and hasattr(fitz.TOOLS, "mupdf_display_errors"):
            fitz.TOOLS.mupdf_display_errors(False)
        doc = fitz.open(str(fpath))
        try:
            n = min(len(doc), 8)
            sample_parts = []
            for idx in range(n):
                sample_parts.append(doc.load_page(idx).get_text("text") or "")
            sample = "\n".join(sample_parts)
        finally:
            doc.close()
        return is_civil_or_legal_relevant(str(fpath), sample)
    except Exception:
        return False


def _process_single_file_worker(task: dict[str, Any]) -> dict[str, Any]:
    """Worker multiproceso para extraer texto nativo (y entidades) de un documento."""
    fpath = Path(task["file_path"])
    try:
        is_revisar = bool(task.get("strict_revisar") or (task.get("filter_revisar") and "00_Revisar" in task.get("folder_label", "")))
        if is_revisar and fpath.suffix.lower() == ".pdf":
            if not _quick_revisar_pdf_check(fpath):
                return {
                    "doc_id": task["doc_id"],
                    "ok": True,
                    "skipped_non_legal": True,
                    "pages": [],
                    "entities": {},
                    "title": clean_title_from_filename(task["file_name"]),
                }

        pages = extract_file_pages(
            fpath,
            ocr_enabled=task["ocr_enabled"],
            ocr_dpi=task["ocr_dpi"],
            ocr_min_chars=task["ocr_min_chars"],
        )
        full_text = "\n\n".join(p.get("text", "") for p in pages if p.get("text"))

        # Filtro estricto automático en 00_Revisar (evita libros de historia/religión/política)
        if is_revisar:
            if not is_civil_or_legal_relevant(task["file_path"], full_text):
                return {
                    "doc_id": task["doc_id"],
                    "ok": True,
                    "skipped_non_legal": True,
                    "pages": [],
                    "entities": {},
                    "title": clean_title_from_filename(task["file_name"]),
                }

        entities = extract_legal_entities(
            full_text=full_text,
            file_path=task["file_path"],
            folder_default_category=task["default_category"],
        )
        title = clean_title_from_filename(task["file_name"])
        return {
            "doc_id": task["doc_id"],
            "ok": True,
            "skipped_non_legal": False,
            "pages": pages,
            "entities": entities,
            "title": title,
        }
    except Exception as exc:
        return {
            "doc_id": task["doc_id"],
            "ok": False,
            "error": f"{type(exc).__name__}: {exc}",
        }


def run_ingestion(
    ocr_enabled: bool = False,
    workers: int | None = None,
    retry_errors: bool = False,
    filter_revisar: bool = True,
    folder_filter: str | None = None,
    only_audit: bool = False,
) -> dict[str, Any]:
    init_db()
    cfg = load_config()
    ing_cfg = cfg.get("ingestion", {})

    ocr_dpi = int(ing_cfg.get("ocr_dpi", 140))
    ocr_min_chars = int(ing_cfg.get("ocr_min_chars_per_page", 45))

    if workers is None:
        workers = int(ing_cfg.get("ocr_workers", 2) if ocr_enabled else ing_cfg.get("text_workers", 5))
    workers = max(1, min(workers, os.cpu_count() or 4))

    print("=" * 72, flush=True)
    print("LEX CIVIL AR — PASADA 1: INGESTA EXHAUSTIVA DE TEXTO NATIVO (100%)", flush=True)
    print(f"OCR inline: {'SI' if ocr_enabled else 'NO (marca needs_ocr para Pasada 2)'} | Workers: {workers}", flush=True)
    print("=" * 72, flush=True)

    t0 = time.time()
    discovered = discover_files(cfg, folder_filter=folder_filter)
    total_gb = sum(d["size_bytes"] for d in discovered) / (1024**3)
    print(f"[DESCUBRIMIENTO] {len(discovered)} archivos encontrados ({total_gb:.2f} GB) en {time.time() - t0:.1f}s", flush=True)

    if only_audit:
        by_folder: dict[str, list[int]] = {}
        for d in discovered:
            lbl = d["folder_label"]
            by_folder.setdefault(lbl, [0, 0])
            by_folder[lbl][0] += 1
            by_folder[lbl][1] += d["size_bytes"]
        for lbl, (cnt, sz) in sorted(by_folder.items(), key=lambda x: -x[1][1]):
            print(f"  - {lbl}: {cnt} archivos ({sz / (1024**3):.3f} GB)", flush=True)
        return {"discovered": len(discovered), "total_gb": round(total_gb, 3)}

    pending_tasks: list[dict[str, Any]] = []
    files_duplicate = 0
    files_already_done = 0

    with db_session() as conn:
        existing_by_path = {
            row["file_path"]: dict(row)
            for row in conn.execute("SELECT id, file_path, sha256, mtime, status FROM documents").fetchall()
        }
        existing_done_sha = {
            row["sha256"]: row["file_path"]
            for row in conn.execute(
                "SELECT sha256, file_path FROM documents WHERE status = 'done' AND sha256 IS NOT NULL"
            ).fetchall()
        }

        for item in discovered:
            fp = item["file_path"]
            ex = existing_by_path.get(fp)
            if ex:
                if ex["status"] == "done" and abs((ex["mtime"] or 0) - item["mtime"]) < 2.0:
                    files_already_done += 1
                    continue
                if ex["status"] == "duplicate":
                    files_duplicate += 1
                    continue
                if ex["status"] == "skipped_non_legal":
                    continue
                if ex["status"] == "error" and not retry_errors:
                    continue

            try:
                sha = compute_sha256(Path(fp))
            except Exception as exc:
                if ex:
                    conn.execute(
                        "UPDATE documents SET status = 'error', error_message = ? WHERE id = ?",
                        (f"Error lectura archivo: {exc}", ex["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO documents (file_path, file_name, folder_label, source_origin, is_private_study, archive_parent, extension, size_bytes, mtime, title, category, status, error_message, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'error', ?, ?)
                        """,
                        (
                            fp,
                            item["file_name"],
                            item["folder_label"],
                            item["source_origin"],
                            item["is_private_study"],
                            item["archive_parent"],
                            item["extension"],
                            item["size_bytes"],
                            item["mtime"],
                            clean_title_from_filename(item["file_name"]),
                            item["default_category"],
                            f"Error lectura archivo: {exc}",
                            utc_now(),
                        ),
                    )
                continue

            if sha in existing_done_sha and existing_done_sha[sha] != fp:
                files_duplicate += 1
                dup_msg = f"Duplicado exacto (SHA-256) de: {existing_done_sha[sha]}"
                if ex:
                    conn.execute(
                        "UPDATE documents SET sha256 = ?, status = 'duplicate', error_message = ? WHERE id = ?",
                        (sha, dup_msg, ex["id"]),
                    )
                else:
                    conn.execute(
                        """
                        INSERT INTO documents (file_path, file_name, folder_label, source_origin, is_private_study, archive_parent, extension, size_bytes, sha256, mtime, title, category, status, error_message, created_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'duplicate', ?, ?)
                        """,
                        (
                            fp,
                            item["file_name"],
                            item["folder_label"],
                            item["source_origin"],
                            item["is_private_study"],
                            item["archive_parent"],
                            item["extension"],
                            item["size_bytes"],
                            sha,
                            item["mtime"],
                            clean_title_from_filename(item["file_name"]),
                            item["default_category"],
                            dup_msg,
                            utc_now(),
                        ),
                    )
                continue

            if ex:
                doc_id = ex["id"]
                conn.execute(
                    "UPDATE documents SET sha256 = ?, mtime = ?, size_bytes = ?, is_private_study = ?, status = 'pending', error_message = NULL WHERE id = ?",
                    (sha, item["mtime"], item["size_bytes"], item["is_private_study"], doc_id),
                )
            else:
                cur = conn.execute(
                    """
                    INSERT INTO documents (file_path, file_name, folder_label, source_origin, is_private_study, archive_parent, extension, size_bytes, sha256, mtime, title, category, status, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'pending', ?)
                    """,
                    (
                        fp,
                        item["file_name"],
                        item["folder_label"],
                        item["source_origin"],
                        item["is_private_study"],
                        item["archive_parent"],
                        item["extension"],
                        item["size_bytes"],
                        sha,
                        item["mtime"],
                        clean_title_from_filename(item["file_name"]),
                        item["default_category"],
                        utc_now(),
                    ),
                )
                doc_id = cur.lastrowid

            existing_done_sha[sha] = fp
            pending_tasks.append(
                {
                    "doc_id": doc_id,
                    "file_path": fp,
                    "file_name": item["file_name"],
                    "folder_label": item["folder_label"],
                    "default_category": item["default_category"],
                    "ocr_enabled": ocr_enabled,
                    "ocr_dpi": ocr_dpi,
                    "ocr_min_chars": ocr_min_chars,
                    "filter_revisar": filter_revisar,
                    "strict_revisar": item["strict_revisar"],
                }
            )

        cur_run = conn.execute(
            """
            INSERT INTO ingestion_runs (started_at, status, files_total, files_done, files_error, files_duplicate, current_file, notes)
            VALUES (?, 'running', ?, ?, 0, ?, '', ?)
            """,
            (
                utc_now(),
                len(pending_tasks) + files_already_done,
                files_already_done,
                files_duplicate,
                f"Pasada 1 (OCR={ocr_enabled}, Workers={workers})",
            ),
        )
        run_id = cur_run.lastrowid

    print(
        f"[COLA] Ya indexados: {files_already_done} | Duplicados SHA-256 omitidos: {files_duplicate} | Pendientes: {len(pending_tasks)}",
        flush=True,
    )

    if not pending_tasks:
        with db_session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET status = 'completed', finished_at = ? WHERE id = ?",
                (utc_now(), run_id),
            )
        print("[COMPLETADO] No hay archivos nuevos pendientes en Pasada 1.", flush=True)
        return {"run_id": run_id, "processed": 0, "already_done": files_already_done, "duplicates": files_duplicate}

    done_count = files_already_done
    error_count = 0
    pages_total = 0
    pages_ocr_total = 0
    start_proc = time.time()

    chunk_size = max(workers * 3, 12)
    try:
        offset = 0
        while offset < len(pending_tasks):
            executor = concurrent.futures.ProcessPoolExecutor(max_workers=workers)
            timed_out = False
            try:
                while offset < len(pending_tasks):
                    batch = pending_tasks[offset : offset + chunk_size]
                    offset += chunk_size
                    futures = {executor.submit(_process_single_file_worker, t): t for t in batch}
                    completed_futs: set[concurrent.futures.Future] = set()

                    try:
                        for fut in concurrent.futures.as_completed(futures, timeout=120):
                            completed_futs.add(fut)
                            task = futures[fut]
                            try:
                                result = fut.result()
                            except Exception as exc:
                                result = {"doc_id": task["doc_id"], "ok": False, "error": f"Worker crash: {exc}"}

                            with db_session() as conn:
                                if result.get("ok"):
                                    if result.get("skipped_non_legal"):
                                        conn.execute(
                                            "UPDATE documents SET status = 'skipped_non_legal', error_message = 'No jurídico/civil en 00_Revisar', ingested_at = ? WHERE id = ?",
                                            (utc_now(), result["doc_id"]),
                                        )
                                    else:
                                        pages = result["pages"]
                                        entities = result["entities"]
                                        insert_document_pages_and_entities(
                                            conn=conn,
                                            doc_id=result["doc_id"],
                                            title=result["title"],
                                            category=entities.get("category", task["default_category"]),
                                            pages=pages,
                                            entities=entities,
                                        )
                                        p_ocr = sum(1 for p in pages if p.get("extraction_method") in ("ocr", "hybrid"))
                                        pages_total += len(pages)
                                        pages_ocr_total += p_ocr
                                    done_count += 1
                                else:
                                    error_count += 1
                                    conn.execute(
                                        "UPDATE documents SET status = 'error', error_message = ?, ingested_at = ? WHERE id = ?",
                                        (result.get("error", "Error desconocido")[:1000], utc_now(), result["doc_id"]),
                                    )

                                conn.execute(
                                    """
                                    UPDATE ingestion_runs
                                    SET files_done = ?, files_error = ?, pages_total = ?, pages_ocr = ?, current_file = ?
                                    WHERE id = ?
                                    """,
                                    (done_count, error_count, pages_total, pages_ocr_total, task["file_name"], run_id),
                                )

                            if done_count % 15 == 0 or done_count == len(pending_tasks) + files_already_done:
                                elapsed = max(time.time() - start_proc, 0.1)
                                rate = pages_total / (elapsed / 60.0)
                                print(
                                    f"[{done_count}/{len(pending_tasks) + files_already_done}] {task['file_name'][:52]} | Págs: {pages_total} | {rate:.0f} págs/min | Err: {error_count}",
                                    flush=True,
                                )
                    except concurrent.futures.TimeoutError:
                        timed_out = True
                        with db_session() as conn:
                            for fut, task in futures.items():
                                if fut not in completed_futs:
                                    error_count += 1
                                    print(f"  [TIMEOUT >120s] Omitiendo PDF trabado: {task['file_name']}", flush=True)
                                    conn.execute(
                                        "UPDATE documents SET status = 'error', error_message = 'Timeout extracción (>120s — PDF malformado)', ingested_at = ? WHERE id = ?",
                                        (utc_now(), task["doc_id"]),
                                    )
                        break
            finally:
                if timed_out:
                    for proc in (getattr(executor, "_processes", None) or {}).values():
                        try:
                            proc.terminate()
                        except Exception:
                            pass
                    executor.shutdown(wait=False, cancel_futures=True)
                else:
                    executor.shutdown(wait=True)

        with db_session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET status = 'completed', finished_at = ?, current_file = '' WHERE id = ?",
                (utc_now(), run_id),
            )
    except KeyboardInterrupt:
        with db_session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET status = 'paused', finished_at = ? WHERE id = ?",
                (utc_now(), run_id),
            )
        print("\n[PAUSADO] Progreso guardado en SQLite WAL. Podés retomar cuando quieras.", flush=True)
        raise

    print("=" * 72, flush=True)
    print(f"PASADA 1 FINALIZADA en {(time.time() - start_proc) / 60.0:.1f} min | Docs: {done_count} | Págs: {pages_total} | Err: {error_count}", flush=True)
    print("=" * 72, flush=True)
    return {
        "run_id": run_id,
        "files_done": done_count,
        "files_error": error_count,
        "files_duplicate": files_duplicate,
        "pages_total": pages_total,
        "pages_ocr": pages_ocr_total,
    }


def _ocr_batch_worker(task: dict[str, Any]) -> dict[str, Any]:
    try:
        res = ocr_pdf_pages_subset(
            file_path=Path(task["file_path"]),
            page_numbers=task["page_numbers"],
            ocr_dpi=task["ocr_dpi"],
        )
        return {"doc_id": task["doc_id"], "ok": True, "pages": res}
    except Exception as exc:
        return {"doc_id": task["doc_id"], "ok": False, "error": f"{type(exc).__name__}: {exc}"}


def run_ocr_pass(
    workers: int | None = None,
    ocr_dpi: int = 140,
    pages_per_batch: int = 8,
) -> dict[str, Any]:
    """Pasada 2 Exhaustiva: RapidOCR ONNX a 140 DPI sobre TODAS las páginas needs_ocr, guardando cada 8 páginas."""
    init_db()
    cfg = load_config()
    ing_cfg = cfg.get("ingestion", {})
    if workers is None:
        workers = int(ing_cfg.get("ocr_workers", 2))
    workers = max(1, min(workers, 6))
    ocr_dpi = int(ocr_dpi or ing_cfg.get("ocr_dpi", 140))
    pages_per_batch = int(pages_per_batch or ing_cfg.get("ocr_pages_per_batch", 8))

    with db_session() as conn:
        docs_pending = [
            dict(r)
            for r in conn.execute(
                """
                SELECT d.id, d.file_path, d.file_name, d.folder_label, d.category, d.pages_needs_ocr
                FROM documents d
                WHERE d.status = 'done' AND d.pages_needs_ocr > 0
                ORDER BY
                    CASE
                        WHEN d.folder_label LIKE 'Civil%' OR d.folder_label LIKE 'Daños%'
                          OR d.folder_label LIKE 'Seguros%' OR d.folder_label LIKE 'Sucesiones%'
                          OR d.folder_label LIKE 'Derecho de Familia%' OR d.folder_label LIKE '%Consumidor%'
                          OR d.folder_label LIKE 'Modelos%' THEN 1
                        WHEN d.folder_label LIKE 'Estudio%' THEN 3
                        WHEN d.folder_label LIKE '00_Revisar%' THEN 4
                        ELSE 2
                    END ASC,
                    d.pages_needs_ocr ASC
                """
            ).fetchall()
        ]
        total_ocr_pages_needed = sum(int(d["pages_needs_ocr"] or 0) for d in docs_pending)

    print("=" * 72, flush=True)
    print("LEX CIVIL AR — PASADA 2: OCR EXHAUSTIVO PÁGINA POR PÁGINA (RESUMIBLE)", flush=True)
    print(f"Docs con páginas escaneadas: {len(docs_pending)} | Páginas a OCR: {total_ocr_pages_needed} | Workers: {workers} | DPI: {ocr_dpi} | Lote: {pages_per_batch}", flush=True)
    print("=" * 72, flush=True)

    if not docs_pending or total_ocr_pages_needed == 0:
        print("[OCR] 0 páginas pendientes. 100% de la biblioteca ya está leída letra por letra.", flush=True)
        return {"docs_ocr": 0, "pages_ocr_done": 0}

    with db_session() as conn:
        cur_run = conn.execute(
            """
            INSERT INTO ingestion_runs (started_at, status, files_total, files_done, files_error, files_duplicate, pages_total, pages_ocr, current_file, notes)
            VALUES (?, 'running', ?, 0, 0, 0, ?, 0, '', ?)
            """,
            (utc_now(), len(docs_pending), total_ocr_pages_needed, f"Pasada 2 OCR (DPI={ocr_dpi}, Workers={workers})"),
        )
        run_id = cur_run.lastrowid

    pages_done_global = 0
    docs_done_global = 0
    errors_global = 0
    t0 = time.time()

    try:
        with concurrent.futures.ProcessPoolExecutor(max_workers=workers) as executor:
            for d in docs_pending:
                doc_id = d["id"]
                fpath = resolve_doc_path(d["file_path"])
                if not fpath.exists():
                    continue

                with db_session() as conn:
                    pnums = [
                        r["page_number"]
                        for r in conn.execute(
                            "SELECT page_number FROM pages WHERE document_id = ? AND extraction_method = 'needs_ocr' ORDER BY page_number ASC",
                            (doc_id,),
                        ).fetchall()
                    ]

                if not pnums:
                    continue

                batches = [pnums[i : i + pages_per_batch] for i in range(0, len(pnums), pages_per_batch)]
                wave_size = max(workers * 2, 4)

                for w_off in range(0, len(batches), wave_size):
                    wave = batches[w_off : w_off + wave_size]
                    futures = {
                        executor.submit(
                            _ocr_batch_worker,
                            {
                                "doc_id": doc_id,
                                "file_path": str(fpath),
                                "page_numbers": b,
                                "ocr_dpi": ocr_dpi,
                            },
                        ): b
                        for b in wave
                    }
                    for fut in concurrent.futures.as_completed(futures):
                        b_pages = futures[fut]
                        try:
                            res = fut.result()
                        except Exception as exc:
                            res = {"ok": False, "error": str(exc)}

                        with db_session() as conn:
                            if res.get("ok"):
                                update_pages_ocr_batch(conn, doc_id, res["pages"])
                                pages_done_global += len(res["pages"])
                            else:
                                errors_global += 1
                                fallback = [
                                    {"page_number": pn, "text": "", "extraction_method": "empty", "ocr_confidence": None}
                                    for pn in b_pages
                                ]
                                update_pages_ocr_batch(conn, doc_id, fallback)

                            conn.execute(
                                "UPDATE ingestion_runs SET files_done = ?, files_error = ?, pages_ocr = ?, current_file = ? WHERE id = ?",
                                (docs_done_global, errors_global, pages_done_global, f"[OCR] {d['file_name']}", run_id),
                            )

                    elapsed_min = max((time.time() - t0) / 60.0, 0.01)
                    rate = pages_done_global / elapsed_min
                    print(
                        f"[OCR {pages_done_global}/{total_ocr_pages_needed}] {d['file_name'][:48]} | {rate:.1f} págs/min | Docs: {docs_done_global}/{len(docs_pending)}",
                        flush=True,
                    )

                with db_session() as conn:
                    full_text = "\n\n".join(
                        r["text"]
                        for r in conn.execute(
                            "SELECT text FROM pages WHERE document_id = ? ORDER BY page_number ASC",
                            (doc_id,),
                        ).fetchall()
                        if r["text"]
                    )
                    if full_text:
                        entities = extract_legal_entities(full_text, d["file_path"], d["category"])
                        conn.execute("DELETE FROM entity_index WHERE document_id = ?", (doc_id,))
                        erows = []
                        for val in entities.get("jurisdictions", []):
                            erows.append((doc_id, "jurisdiction", val, 1))
                        for val in entities.get("institutes", []):
                            erows.append((doc_id, "institute", val, 1))
                        for val in entities.get("authors", []):
                            erows.append((doc_id, "author", val, 1))
                        for val, cnt in entities.get("article_counts", {}).items():
                            erows.append((doc_id, "article", val, cnt))
                        for val, cnt in entities.get("case_counts", {}).items():
                            erows.append((doc_id, "case_cite", val, cnt))
                        if erows:
                            conn.executemany(
                                "INSERT INTO entity_index (document_id, entity_type, entity_value, occurrences) VALUES (?, ?, ?, ?)",
                                erows,
                            )
                        conn.execute(
                            """
                            UPDATE documents
                            SET category = ?, jurisdictions = ?, institutes = ?, authors = ?, articles_cited = ?, cases_cited = ?
                            WHERE id = ?
                            """,
                            (
                                entities.get("category", d["category"]),
                                json.dumps(entities.get("jurisdictions", []), ensure_ascii=False),
                                json.dumps(entities.get("institutes", []), ensure_ascii=False),
                                json.dumps(entities.get("authors", []), ensure_ascii=False),
                                json.dumps(entities.get("articles_cited", [])[:60], ensure_ascii=False),
                                json.dumps(entities.get("cases_cited", [])[:60], ensure_ascii=False),
                                doc_id,
                            ),
                        )

                docs_done_global += 1

        with db_session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET status = 'completed', finished_at = ?, files_done = ?, pages_ocr = ?, current_file = '' WHERE id = ?",
                (utc_now(), docs_done_global, pages_done_global, run_id),
            )
    except KeyboardInterrupt:
        with db_session() as conn:
            conn.execute(
                "UPDATE ingestion_runs SET status = 'paused', finished_at = ? WHERE id = ?",
                (utc_now(), run_id),
            )
        print("\n[OCR PAUSADO] Progreso guardado cada 8 páginas.", flush=True)
        raise

    print("=" * 72, flush=True)
    print(f"PASADA 2 (OCR) COMPLETADA: {docs_done_global} docs, {pages_done_global} págs OCR en {(time.time() - t0)/60.0:.1f} min.", flush=True)
    print("=" * 72, flush=True)
    return {"docs_ocr": docs_done_global, "pages_ocr_done": pages_done_global}


def main() -> None:
    parser = argparse.ArgumentParser(description="Motor de ingesta exhaustiva LEX CIVIL AR")
    parser.add_argument("--no-ocr", action="store_true", help="Solo Pasada 1 (texto nativo 100%, marca needs_ocr)")
    parser.add_argument("--only-ocr", action="store_true", help="Solo Pasada 2 (OCR página por página c/8 págs)")
    parser.add_argument("--turbo", action="store_true", help="Modo turbo nocturno OCR (4 workers en vez de 2)")
    parser.add_argument("--workers", type=int, default=None, help="Número de workers paralelos")
    parser.add_argument("--dpi", type=int, default=140, help="DPI para RapidOCR (default 140)")
    parser.add_argument("--retry-errors", action="store_true", help="Reintentar archivos con error previo")
    parser.add_argument("--folder", type=str, default=None, help="Ingestar solo carpetas que coincidan con este texto")
    parser.add_argument("--only-audit", action="store_true", help="Solo auditar archivos sin extraer")
    parser.add_argument("--build-vectors", action="store_true", help="Construir índice semántico ONNX al terminar")
    args = parser.parse_args()

    if args.only_ocr:
        ocr_w = args.workers or (4 if args.turbo else 2)
        run_ocr_pass(workers=ocr_w, ocr_dpi=args.dpi)
        if args.build_vectors:
            from .semantic_index import build_semantic_index

            build_semantic_index(rebuild=True)
    elif args.no_ocr:
        run_ingestion(
            ocr_enabled=False,
            workers=args.workers or 5,
            retry_errors=args.retry_errors,
            folder_filter=args.folder,
            only_audit=args.only_audit,
        )
        if args.build_vectors and not args.only_audit:
            from .semantic_index import build_semantic_index

            build_semantic_index(rebuild=False)
    else:
        run_ingestion(
            ocr_enabled=False,
            workers=args.workers or 5,
            retry_errors=args.retry_errors,
            folder_filter=args.folder,
            only_audit=args.only_audit,
        )
        if not args.only_audit:
            if args.build_vectors:
                from .semantic_index import build_semantic_index

                build_semantic_index(rebuild=False)
            ocr_w = 4 if args.turbo else min(args.workers or 2, 2)
            run_ocr_pass(workers=ocr_w, ocr_dpi=args.dpi)
            if args.build_vectors:
                from .semantic_index import build_semantic_index

                build_semantic_index(rebuild=True)


if __name__ == "__main__":
    main()
