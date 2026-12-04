"""Índice semántico vectorial local (FastEmbed ONNX minishlab/potion-multilingual-128M) + Búsqueda Híbrida RRF (FTS5 + Vectorial)."""
from __future__ import annotations

import json
import os
import re
import time
from typing import Any

try:
    import numpy as np
except ImportError:
    np = None  # type: ignore

from .config import VECTORS_DIR, ensure_data_dirs, load_config
from .database import db_session, deserialize_doc_row

VECTORS_FILE = VECTORS_DIR / "embeddings_f16.npy"
META_FILE = VECTORS_DIR / "index_meta.json"

_EMBEDDER = None
_LOADED_MATRIX: Any = None
_LOADED_MTIME: float = 0.0


def _get_embedder(model_name: str):
    global _EMBEDDER
    if _EMBEDDER is None:
        from fastembed import TextEmbedding

        _EMBEDDER = TextEmbedding(model_name=model_name)
    return _EMBEDDER


def _split_chunks(text: str, chunk_chars: int = 1400, overlap: int = 220) -> list[str]:
    text = (text or "").strip()
    if len(text) < 40:
        return []
    if len(text) <= chunk_chars:
        return [text]
    chunks: list[str] = []
    start = 0
    step = max(chunk_chars - overlap, 200)
    while start < len(text):
        end = min(start + chunk_chars, len(text))
        piece = text[start:end].strip()
        if len(piece) >= 40:
            chunks.append(piece)
        if end >= len(text):
            break
        start += step
    return chunks


def _atomic_save_vectors(matrix: np.ndarray, model_name: str) -> None:
    tmp_path = VECTORS_DIR / "embeddings_f16_tmp.npy"
    with tmp_path.open("wb") as fh:
        np.save(fh, matrix)
    try:
        os.replace(str(tmp_path), str(VECTORS_FILE))
    except OSError:
        print("  [SEMÁNTICO] Aviso: archivo de vectores en uso por el servidor; se reintentará al finalizar.", flush=True)
        return
    META_FILE.write_text(
        json.dumps(
            {
                "model_name": model_name,
                "total_chunks": int(matrix.shape[0]),
                "dims": int(matrix.shape[1]),
                "updated_at": time.time(),
            },
            indent=2,
        ),
        encoding="utf-8",
    )


def _load_matrix_cached() -> Any:
    if np is None or os.environ.get('LEX_LOW_RAM') == '1':
        return None
    global _LOADED_MATRIX, _LOADED_MTIME
    if not VECTORS_FILE.exists():
        return None
    mtime = VECTORS_FILE.stat().st_mtime
    if _LOADED_MATRIX is None or mtime != _LOADED_MTIME:
        # Sin mmap en Windows para permitir reemplazo atómico mientras corre el servidor web
        _LOADED_MATRIX = np.load(str(VECTORS_FILE))
        _LOADED_MTIME = mtime
    return _LOADED_MATRIX


def build_semantic_index(rebuild: bool = False) -> dict[str, Any]:
    """Construye o actualiza el índice vectorial local (float16) con checkpoints cada 150 docs."""
    ensure_data_dirs()
    cfg = load_config()
    sem_cfg = cfg.get("semantic", {})
    model_name = sem_cfg.get("model_name", "minishlab/potion-multilingual-128M")
    chunk_chars = int(sem_cfg.get("chunk_chars", 1400))
    overlap = int(sem_cfg.get("chunk_overlap", 220))
    batch_size = int(sem_cfg.get("batch_size", 128))

    print(f"[SEMÁNTICO] Cargando modelo ONNX local: {model_name}...", flush=True)
    embedder = _get_embedder(model_name)

    with db_session() as conn:
        if rebuild:
            conn.execute("DELETE FROM semantic_chunks")
            existing_matrix = None
            indexed_doc_ids: set[int] = set()
        else:
            indexed_doc_ids = {
                row[0] for row in conn.execute("SELECT DISTINCT document_id FROM semantic_chunks").fetchall()
            }
            if VECTORS_FILE.exists() and indexed_doc_ids:
                existing_matrix = np.load(str(VECTORS_FILE))
            else:
                conn.execute("DELETE FROM semantic_chunks")
                existing_matrix = None
                indexed_doc_ids = set()

        docs = conn.execute(
            "SELECT id, title, category FROM documents WHERE status = 'done' ORDER BY id ASC"
        ).fetchall()

    pending_docs = [dict(d) for d in docs if d["id"] not in indexed_doc_ids]
    if not pending_docs:
        total_rows = int(existing_matrix.shape[0]) if existing_matrix is not None else 0
        print(f"[SEMÁNTICO] Índice ya actualizado ({total_rows} fragmentos vectorizados).", flush=True)
        return {"status": "up_to_date", "total_chunks": total_rows, "new_docs": 0}

    print(f"[SEMÁNTICO] Vectorizando {len(pending_docs)} documentos nuevos (batch={batch_size})...", flush=True)
    t0 = time.time()

    new_vectors_list: list[np.ndarray] = []
    next_row = int(existing_matrix.shape[0]) if existing_matrix is not None else 0
    total_new_chunks = 0

    for idx, doc in enumerate(pending_docs, start=1):
        with db_session() as conn:
            pages = conn.execute(
                "SELECT page_number, text FROM pages WHERE document_id = ? ORDER BY page_number ASC",
                (doc["id"],),
            ).fetchall()

        doc_texts: list[str] = []
        doc_meta_rows: list[tuple[int, int, int, str]] = []
        prefix = "passage: " if "e5" in model_name.lower() else ""
        for p in pages:
            pnum = p["page_number"]
            for c_idx, ch in enumerate(_split_chunks(p["text"], chunk_chars, overlap)):
                doc_texts.append(f"{prefix}{doc['title']} | {ch}")
                doc_meta_rows.append((doc["id"], pnum, c_idx, ch[:320]))

        if not doc_texts:
            continue

        vecs = list(embedder.embed(doc_texts, batch_size=batch_size))
        arr = np.asarray(vecs, dtype=np.float32)
        norms = np.linalg.norm(arr, axis=1, keepdims=True)
        norms[norms == 0] = 1.0
        arr = (arr / norms).astype(np.float16)

        db_rows = [(did, pnum, c_idx, next_row + i, preview) for i, (did, pnum, c_idx, preview) in enumerate(doc_meta_rows)]

        with db_session() as conn:
            conn.executemany(
                """
                INSERT INTO semantic_chunks (document_id, page_number, chunk_index, vector_row, text_preview)
                VALUES (?, ?, ?, ?, ?)
                """,
                db_rows,
            )

        new_vectors_list.append(arr)
        next_row += arr.shape[0]
        total_new_chunks += arr.shape[0]

        if idx % 25 == 0 or idx == len(pending_docs):
            print(
                f"  [SEMÁNTICO] {idx}/{len(pending_docs)} docs | {total_new_chunks} fragmentos nuevos ({time.time() - t0:.1f}s)",
                flush=True,
            )

        if idx % 150 == 0 and new_vectors_list:
            new_block = np.vstack(new_vectors_list)
            existing_matrix = (
                np.vstack([existing_matrix, new_block])
                if (existing_matrix is not None and existing_matrix.size > 0)
                else new_block
            )
            new_vectors_list = []
            _atomic_save_vectors(existing_matrix, model_name)
            print(f"  [SEMÁNTICO CHECKPOINT] Guardados {existing_matrix.shape[0]} vectores en disco.", flush=True)

    if new_vectors_list:
        new_block = np.vstack(new_vectors_list)
        if existing_matrix is not None and existing_matrix.size > 0:
            full_matrix = np.vstack([existing_matrix, new_block])
        else:
            full_matrix = new_block
        _atomic_save_vectors(full_matrix, model_name)
        global _LOADED_MATRIX, _LOADED_MTIME
        _LOADED_MATRIX = full_matrix
        _LOADED_MTIME = VECTORS_FILE.stat().st_mtime if VECTORS_FILE.exists() else 0.0
        return {"status": "built", "total_chunks": int(full_matrix.shape[0]), "new_docs": len(pending_docs)}

    return {"status": "up_to_date", "total_chunks": next_row, "new_docs": 0}


def _build_fts_query(raw_query: str) -> str:
    q = (raw_query or "").strip()
    if not q:
        return ""
    if '"' in q:
        return q
    tokens = re.findall(r"[a-zA-ZáéíóúÁÉÍÓÚñÑüÜ0-9]+", q)
    if not tokens:
        return ""
    if len(tokens) <= 5:
        return " ".join(f'"{t}"*' if len(t) >= 4 else f'"{t}"' for t in tokens)
    return " OR ".join(f'"{t}"' for t in tokens[:14])


def hybrid_search(
    query: str,
    mode: str = "hybrid",
    jurisdiction: str | None = None,
    category: str | None = None,
    institute: str | None = None,
    author: str | None = None,
    folder: str | None = None,
    origin: str | None = None,
    exclude_private: bool = False,
    limit: int = 30,
) -> dict[str, Any]:
    """Ejecuta búsqueda léxica exacta (FTS5), semántica (FastEmbed ONNX) o híbrida (RRF)."""
    t0 = time.time()
    query = (query or "").strip()
    cfg = load_config()
    model_name = cfg.get("semantic", {}).get("model_name", "minishlab/potion-multilingual-128M")

    where_clauses = ["d.status = 'done'"]
    filter_params: list[Any] = []

    if exclude_private:
        where_clauses.append("d.is_private_study = 0")
    if jurisdiction and jurisdiction != "ALL":
        where_clauses.append(
            "d.id IN (SELECT document_id FROM entity_index WHERE entity_type = 'jurisdiction' AND entity_value = ?)"
        )
        filter_params.append(jurisdiction)
    if category and category != "ALL":
        where_clauses.append("d.category = ?")
        filter_params.append(category)
    if institute and institute != "ALL":
        where_clauses.append(
            "d.id IN (SELECT document_id FROM entity_index WHERE entity_type = 'institute' AND entity_value = ?)"
        )
        filter_params.append(institute)
    if author and author != "ALL":
        where_clauses.append(
            "d.id IN (SELECT document_id FROM entity_index WHERE entity_type = 'author' AND entity_value = ?)"
        )
        filter_params.append(author)
    if folder and folder != "ALL":
        where_clauses.append("d.folder_label = ?")
        filter_params.append(folder)
    if origin and origin != "ALL":
        where_clauses.append("d.source_origin = ?")
        filter_params.append(origin)

    where_sql = " AND ".join(where_clauses)

    with db_session() as conn:
        if not query:
            rows = conn.execute(
                f"""
                SELECT d.*, 1 AS matched_page,
                       COALESCE((SELECT substr(text, 1, 320) FROM pages WHERE document_id = d.id AND page_number = 1), '') AS snippet
                FROM documents d
                WHERE {where_sql}
                ORDER BY d.total_pages DESC, d.title ASC
                LIMIT ?
                """,
                (*filter_params, limit),
            ).fetchall()
            results = []
            for r in rows:
                doc = deserialize_doc_row(r)
                results.append(
                    {
                        "document_id": doc["id"],
                        "page_number": doc["matched_page"],
                        "title": doc["title"],
                        "file_name": doc["file_name"],
                        "file_path": doc["file_path"],
                        "folder_label": doc["folder_label"],
                        "source_origin": doc["source_origin"],
                        "is_private_study": doc["is_private_study"],
                        "extension": doc["extension"],
                        "category": doc["category"],
                        "jurisdictions": doc["jurisdictions"],
                        "institutes": doc["institutes"],
                        "authors": doc["authors"],
                        "total_pages": doc["total_pages"],
                        "snippet": doc["snippet"],
                        "score": 1.0,
                        "match_type": "filter",
                    }
                )
            return {
                "query": query,
                "mode_used": "browse",
                "semantic_available": VECTORS_FILE.exists(),
                "elapsed_ms": round((time.time() - t0) * 1000, 1),
                "total": len(results),
                "results": results,
            }

        fts_hits: dict[tuple[int, int], dict[str, Any]] = {}
        fts_order: list[tuple[int, int]] = []
        if mode in ("lexical", "hybrid"):
            fts_q = _build_fts_query(query)
            if fts_q:
                try:
                    rows = conn.execute(
                        f"""
                        SELECT
                            f.document_id,
                            f.page_number,
                            snippet(pages_fts, 7, '<mark>', '</mark>', ' … ', 38) AS snippet,
                            bm25(pages_fts, 0.0, 0.0, 4.0, 3.0, 1.0, 1.5, 2.0, 1.0) AS rank_score,
                            d.title, d.file_name, d.file_path, d.folder_label, d.source_origin,
                            d.is_private_study, d.extension, d.category, d.jurisdictions, d.institutes,
                            d.authors, d.total_pages, d.avg_ocr_confidence
                        FROM pages_fts f
                        JOIN documents d ON d.id = f.document_id
                        WHERE pages_fts MATCH ? AND {where_sql}
                        ORDER BY rank_score ASC
                        LIMIT ?
                        """,
                        (fts_q, *filter_params, max(limit * 3, 60)),
                    ).fetchall()
                    for r in rows:
                        key = (int(r["document_id"]), int(r["page_number"]))
                        if key not in fts_hits:
                            doc = deserialize_doc_row(r)
                            fts_hits[key] = {
                                "document_id": doc["document_id"],
                                "page_number": doc["page_number"],
                                "title": doc["title"],
                                "file_name": doc["file_name"],
                                "file_path": doc["file_path"],
                                "folder_label": doc["folder_label"],
                                "source_origin": doc["source_origin"],
                                "is_private_study": doc["is_private_study"],
                                "extension": doc["extension"],
                                "category": doc["category"],
                                "jurisdictions": doc["jurisdictions"],
                                "institutes": doc["institutes"],
                                "authors": doc["authors"],
                                "total_pages": doc["total_pages"],
                                "avg_ocr_confidence": doc["avg_ocr_confidence"],
                                "snippet": doc["snippet"],
                            }
                            fts_order.append(key)
                except Exception:
                    pass

        sem_hits: dict[tuple[int, int], dict[str, Any]] = {}
        sem_order: list[tuple[int, int]] = []
        matrix = _load_matrix_cached()
        semantic_used = False

        if mode in ("semantic", "hybrid") and matrix is not None and matrix.shape[0] > 0:
            try:
                embedder = _get_embedder(model_name)
                q_prefix = "query: " if "e5" in model_name.lower() else ""
                q_vec = next(embedder.embed([f"{q_prefix}{query}"]))
                q_arr = np.asarray(q_vec, dtype=np.float32)
                q_norm = np.linalg.norm(q_arr)
                if q_norm > 0:
                    q_arr = q_arr / q_norm

                scores = np.dot(matrix.astype(np.float32), q_arr)
                top_k = min(max(limit * 5, 120), scores.shape[0])
                top_idx = np.argpartition(-scores, top_k - 1)[:top_k]
                top_idx = top_idx[np.argsort(-scores[top_idx])]

                placeholders = ",".join("?" for _ in top_idx)
                allowed_ids_sql = f"SELECT d.id FROM documents d WHERE {where_sql}"
                chunk_rows = conn.execute(
                    f"""
                    SELECT
                        sc.vector_row, sc.document_id, sc.page_number, sc.text_preview,
                        d.title, d.file_name, d.file_path, d.folder_label, d.source_origin,
                        d.is_private_study, d.extension, d.category, d.jurisdictions, d.institutes,
                        d.authors, d.total_pages, d.avg_ocr_confidence
                    FROM semantic_chunks sc
                    JOIN documents d ON d.id = sc.document_id
                    WHERE sc.vector_row IN ({placeholders})
                      AND d.id IN ({allowed_ids_sql})
                    """,
                    (*[int(i) for i in top_idx], *filter_params),
                ).fetchall()

                row_map = {int(r["vector_row"]): r for r in chunk_rows}
                for vrow in top_idx:
                    r = row_map.get(int(vrow))
                    if not r:
                        continue
                    key = (int(r["document_id"]), int(r["page_number"]))
                    if key not in sem_hits:
                        doc = deserialize_doc_row(r)
                        sem_hits[key] = {
                            "document_id": doc["document_id"],
                            "page_number": doc["page_number"],
                            "title": doc["title"],
                            "file_name": doc["file_name"],
                            "file_path": doc["file_path"],
                            "folder_label": doc["folder_label"],
                            "source_origin": doc["source_origin"],
                            "is_private_study": doc["is_private_study"],
                            "extension": doc["extension"],
                            "category": doc["category"],
                            "jurisdictions": doc["jurisdictions"],
                            "institutes": doc["institutes"],
                            "authors": doc["authors"],
                            "total_pages": doc["total_pages"],
                            "avg_ocr_confidence": doc["avg_ocr_confidence"],
                            "snippet": doc["text_preview"] + "…",
                            "sim_score": float(scores[int(vrow)]),
                        }
                        sem_order.append(key)
                semantic_used = True
            except Exception:
                semantic_used = False

    rrf_k = 60.0
    combined_scores: dict[tuple[int, int], float] = {}
    match_types: dict[tuple[int, int], str] = {}

    for rank, key in enumerate(fts_order, start=1):
        combined_scores[key] = combined_scores.get(key, 0.0) + (1.15 / (rrf_k + rank))
        match_types[key] = "exacto"

    for rank, key in enumerate(sem_order, start=1):
        combined_scores[key] = combined_scores.get(key, 0.0) + (1.0 / (rrf_k + rank))
        match_types[key] = "hibrido" if key in fts_hits else "semantico"

    sorted_keys = sorted(combined_scores.keys(), key=lambda k: -combined_scores[k])[:limit]

    final_results: list[dict[str, Any]] = []
    for key in sorted_keys:
        base = fts_hits.get(key) or sem_hits[key]
        item = dict(base)
        item["score"] = round(combined_scores[key] * 100.0, 2)
        item["match_type"] = match_types[key]
        final_results.append(item)

    return {
        "query": query,
        "mode_used": (
            "hybrid"
            if (semantic_used and mode == "hybrid")
            else ("semantic" if semantic_used and mode == "semantic" else "lexical")
        ),
        "semantic_available": VECTORS_FILE.exists(),
        "elapsed_ms": round((time.time() - t0) * 1000, 1),
        "total": len(final_results),
        "results": final_results,
    }
