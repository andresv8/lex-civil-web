"""Capa de base de datos SQLite WAL + FTS5 para LEX CIVIL AR."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator

from .config import DB_PATH, ensure_data_dirs


def utc_now() -> str:
    return datetime.now(timezone.utc).isoformat()


def get_connection(db_path: Path = DB_PATH) -> sqlite3.Connection:
    ensure_data_dirs()
    conn = sqlite3.connect(str(db_path), timeout=60.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA synchronous=NORMAL;")
    conn.execute("PRAGMA temp_store=MEMORY;")
    conn.execute("PRAGMA cache_size=-8000;" if __import__("os").environ.get("LEX_LOW_RAM") == "1" else "PRAGMA cache_size=-64000;")  # ~64 MB page cache
    conn.execute("PRAGMA foreign_keys=ON;")
    return conn


@contextmanager
def db_session(db_path: Path = DB_PATH) -> Iterator[sqlite3.Connection]:
    conn = get_connection(db_path)
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    file_path TEXT UNIQUE NOT NULL,
    file_name TEXT NOT NULL,
    folder_label TEXT NOT NULL DEFAULT '',
    source_origin TEXT NOT NULL DEFAULT 'local',
    is_private_study INTEGER NOT NULL DEFAULT 0,
    archive_parent TEXT DEFAULT NULL,
    extension TEXT NOT NULL DEFAULT '',
    size_bytes INTEGER NOT NULL DEFAULT 0,
    sha256 TEXT DEFAULT NULL,
    mtime REAL DEFAULT 0,
    title TEXT NOT NULL DEFAULT '',
    category TEXT NOT NULL DEFAULT 'doctrina',
    jurisdictions TEXT NOT NULL DEFAULT '[]',
    institutes TEXT NOT NULL DEFAULT '[]',
    authors TEXT NOT NULL DEFAULT '[]',
    articles_cited TEXT NOT NULL DEFAULT '[]',
    cases_cited TEXT NOT NULL DEFAULT '[]',
    total_pages INTEGER NOT NULL DEFAULT 0,
    pages_text INTEGER NOT NULL DEFAULT 0,
    pages_ocr INTEGER NOT NULL DEFAULT 0,
    pages_needs_ocr INTEGER NOT NULL DEFAULT 0,
    total_words INTEGER NOT NULL DEFAULT 0,
    total_chars INTEGER NOT NULL DEFAULT 0,
    avg_ocr_confidence REAL DEFAULT NULL,
    status TEXT NOT NULL DEFAULT 'pending',
    error_message TEXT DEFAULT NULL,
    ingested_at TEXT DEFAULT NULL,
    created_at TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_documents_sha256 ON documents(sha256);
CREATE INDEX IF NOT EXISTS idx_documents_status ON documents(status);
CREATE INDEX IF NOT EXISTS idx_documents_category ON documents(category);
CREATE INDEX IF NOT EXISTS idx_documents_folder ON documents(folder_label);
CREATE INDEX IF NOT EXISTS idx_documents_origin ON documents(source_origin);
CREATE INDEX IF NOT EXISTS idx_documents_private ON documents(is_private_study);

CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    text TEXT NOT NULL DEFAULT '',
    char_count INTEGER NOT NULL DEFAULT 0,
    word_count INTEGER NOT NULL DEFAULT 0,
    extraction_method TEXT NOT NULL DEFAULT 'text',
    ocr_confidence REAL DEFAULT NULL,
    UNIQUE(document_id, page_number)
);

CREATE INDEX IF NOT EXISTS idx_pages_doc ON pages(document_id, page_number);

CREATE VIRTUAL TABLE IF NOT EXISTS pages_fts USING fts5(
    document_id UNINDEXED,
    page_number UNINDEXED,
    title,
    authors,
    category,
    jurisdictions,
    institutes,
    content,
    tokenize='unicode61 remove_diacritics 2'
);

CREATE TABLE IF NOT EXISTS entity_index (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    entity_type TEXT NOT NULL,
    entity_value TEXT NOT NULL,
    occurrences INTEGER NOT NULL DEFAULT 1
);

CREATE INDEX IF NOT EXISTS idx_entity_lookup ON entity_index(entity_type, entity_value);
CREATE INDEX IF NOT EXISTS idx_entity_doc ON entity_index(document_id);

CREATE TABLE IF NOT EXISTS ingestion_runs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    started_at TEXT NOT NULL,
    finished_at TEXT DEFAULT NULL,
    status TEXT NOT NULL DEFAULT 'running',
    files_total INTEGER NOT NULL DEFAULT 0,
    files_done INTEGER NOT NULL DEFAULT 0,
    files_error INTEGER NOT NULL DEFAULT 0,
    files_duplicate INTEGER NOT NULL DEFAULT 0,
    pages_total INTEGER NOT NULL DEFAULT 0,
    pages_ocr INTEGER NOT NULL DEFAULT 0,
    current_file TEXT DEFAULT '',
    notes TEXT DEFAULT ''
);

CREATE TABLE IF NOT EXISTS semantic_chunks (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    document_id INTEGER NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
    page_number INTEGER NOT NULL,
    chunk_index INTEGER NOT NULL,
    vector_row INTEGER NOT NULL,
    text_preview TEXT NOT NULL
);

CREATE INDEX IF NOT EXISTS idx_sem_chunks_row ON semantic_chunks(vector_row);
CREATE INDEX IF NOT EXISTS idx_sem_chunks_doc ON semantic_chunks(document_id);

CREATE TABLE IF NOT EXISTS cases (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    caratula TEXT NOT NULL,
    expediente_num TEXT NOT NULL DEFAULT '',
    jurisdiction TEXT NOT NULL DEFAULT 'PBA',
    process_type TEXT NOT NULL DEFAULT 'danos_perjuicios',
    role TEXT NOT NULL DEFAULT 'actora',
    juzgado TEXT NOT NULL DEFAULT '',
    objeto_demanda TEXT NOT NULL DEFAULT '',
    monto_reclamado REAL NOT NULL DEFAULT 0,
    aseguradora TEXT NOT NULL DEFAULT '',
    poliza_siniestro TEXT NOT NULL DEFAULT '',
    mediador TEXT NOT NULL DEFAULT '',
    fecha_hecho TEXT DEFAULT '',
    fecha_mediacion TEXT DEFAULT '',
    fecha_ultimo_impulso TEXT DEFAULT '',
    tipo_proceso_caducidad TEXT NOT NULL DEFAULT 'ordinario',
    current_stage_id TEXT NOT NULL DEFAULT '',
    hechos_resumen TEXT NOT NULL DEFAULT '',
    estrategia_notas TEXT NOT NULL DEFAULT '',
    plazos_json TEXT NOT NULL DEFAULT '[]',
    actos_procesales_json TEXT NOT NULL DEFAULT '[]',
    citas_guardadas_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS drafts (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    case_id INTEGER DEFAULT NULL REFERENCES cases(id) ON DELETE SET NULL,
    title TEXT NOT NULL,
    jurisdiction TEXT NOT NULL DEFAULT 'PBA',
    process_type TEXT NOT NULL DEFAULT 'danos_perjuicios',
    stage_id TEXT NOT NULL DEFAULT '',
    template_doc_id INTEGER DEFAULT NULL,
    body_text TEXT NOT NULL DEFAULT '',
    citations_json TEXT NOT NULL DEFAULT '[]',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_messages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    role TEXT NOT NULL,
    content TEXT NOT NULL,
    metadata_json TEXT NOT NULL DEFAULT '{}',
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS chat_settings (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL
);
"""


def init_db(db_path: Path = DB_PATH) -> None:
    with db_session(db_path) as conn:
        conn.executescript(SCHEMA_SQL)
        doc_cols = {r["name"] for r in conn.execute("PRAGMA table_info(documents)").fetchall()}
        if "pages_needs_ocr" not in doc_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN pages_needs_ocr INTEGER NOT NULL DEFAULT 0")
        if "is_private_study" not in doc_cols:
            conn.execute("ALTER TABLE documents ADD COLUMN is_private_study INTEGER NOT NULL DEFAULT 0")


def deserialize_doc_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    for field in ("jurisdictions", "institutes", "authors", "articles_cited", "cases_cited"):
        if field in d and isinstance(d[field], str):
            try:
                d[field] = json.loads(d[field])
            except Exception:
                d[field] = []
    if "is_private_study" in d:
        d["is_private_study"] = bool(d["is_private_study"])
    return d


def deserialize_case_row(row: sqlite3.Row | dict[str, Any]) -> dict[str, Any]:
    d = dict(row)
    for field in ("plazos_json", "actos_procesales_json", "citas_guardadas_json"):
        key_clean = field.replace("_json", "")
        raw = d.get(field, "[]")
        try:
            d[key_clean] = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            d[key_clean] = []
    d["monto_reclamado"] = float(d.get("monto_reclamado") or 0)
    return d


def clear_document_content(conn: sqlite3.Connection, doc_id: int) -> None:
    conn.execute("DELETE FROM pages WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM pages_fts WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM entity_index WHERE document_id = ?", (doc_id,))
    conn.execute("DELETE FROM semantic_chunks WHERE document_id = ?", (doc_id,))


def insert_document_pages_and_entities(
    conn: sqlite3.Connection,
    doc_id: int,
    title: str,
    category: str,
    pages: list[dict[str, Any]],
    entities: dict[str, Any],
) -> None:
    clear_document_content(conn, doc_id)

    jurisdictions = entities.get("jurisdictions", [])
    institutes = entities.get("institutes", [])
    authors = entities.get("authors", [])
    articles = entities.get("articles_cited", [])
    cases_cited = entities.get("cases_cited", [])

    j_str = " ".join(jurisdictions)
    i_str = " ".join(institutes)
    a_str = " ".join(authors)

    page_rows = []
    fts_rows = []
    pages_text = 0
    pages_ocr = 0
    pages_needs_ocr = 0
    total_words = 0
    total_chars = 0
    ocr_confs: list[float] = []

    for p in pages:
        txt = p.get("text", "") or ""
        pnum = int(p["page_number"])
        method = p.get("extraction_method", "text")
        conf = p.get("ocr_confidence")
        ccount = len(txt)
        wcount = len(txt.split())

        if method in ("ocr", "hybrid"):
            pages_ocr += 1
            if conf is not None:
                ocr_confs.append(float(conf))
        elif method == "needs_ocr":
            pages_needs_ocr += 1
        elif ccount > 0:
            pages_text += 1

        total_words += wcount
        total_chars += ccount

        page_rows.append((doc_id, pnum, txt, ccount, wcount, method, conf))
        if txt.strip():
            fts_rows.append((doc_id, pnum, title, a_str, category, j_str, i_str, txt))

    conn.executemany(
        """
        INSERT INTO pages (document_id, page_number, text, char_count, word_count, extraction_method, ocr_confidence)
        VALUES (?, ?, ?, ?, ?, ?, ?)
        """,
        page_rows,
    )
    if fts_rows:
        conn.executemany(
            """
            INSERT INTO pages_fts (document_id, page_number, title, authors, category, jurisdictions, institutes, content)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            fts_rows,
        )

    entity_rows = []
    for val in jurisdictions:
        entity_rows.append((doc_id, "jurisdiction", val, 1))
    for val in institutes:
        entity_rows.append((doc_id, "institute", val, 1))
    for val in authors:
        entity_rows.append((doc_id, "author", val, 1))
    for val, cnt in entities.get("article_counts", {}).items():
        entity_rows.append((doc_id, "article", val, cnt))
    for val, cnt in entities.get("case_counts", {}).items():
        entity_rows.append((doc_id, "case_cite", val, cnt))

    if entity_rows:
        conn.executemany(
            "INSERT INTO entity_index (document_id, entity_type, entity_value, occurrences) VALUES (?, ?, ?, ?)",
            entity_rows,
        )

    avg_conf = round(sum(ocr_confs) / len(ocr_confs), 2) if ocr_confs else None
    conn.execute(
        """
        UPDATE documents
        SET title = ?,
            category = ?,
            jurisdictions = ?,
            institutes = ?,
            authors = ?,
            articles_cited = ?,
            cases_cited = ?,
            total_pages = ?,
            pages_text = ?,
            pages_ocr = ?,
            pages_needs_ocr = ?,
            total_words = ?,
            total_chars = ?,
            avg_ocr_confidence = ?,
            status = 'done',
            error_message = NULL,
            ingested_at = ?
        WHERE id = ?
        """,
        (
            title,
            category,
            json.dumps(jurisdictions, ensure_ascii=False),
            json.dumps(institutes, ensure_ascii=False),
            json.dumps(authors, ensure_ascii=False),
            json.dumps(articles[:60], ensure_ascii=False),
            json.dumps(cases_cited[:60], ensure_ascii=False),
            len(pages),
            pages_text,
            pages_ocr,
            pages_needs_ocr,
            total_words,
            total_chars,
            avg_conf,
            utc_now(),
            doc_id,
        ),
    )


def update_pages_ocr_batch(
    conn: sqlite3.Connection,
    doc_id: int,
    page_results: list[dict[str, Any]],
) -> None:
    """Guarda incrementalmente resultados de OCR página por página y actualiza FTS5 y contadores."""
    doc_row = conn.execute(
        "SELECT title, category, jurisdictions, institutes, authors FROM documents WHERE id = ?",
        (doc_id,),
    ).fetchone()
    if not doc_row:
        return
    d = deserialize_doc_row(doc_row)
    title = d["title"]
    category = d["category"]
    a_str = " ".join(d.get("authors") or [])
    j_str = " ".join(d.get("jurisdictions") or [])
    i_str = " ".join(d.get("institutes") or [])

    for p in page_results:
        pnum = int(p["page_number"])
        txt = p.get("text", "") or ""
        method = p.get("extraction_method", "ocr")
        conf = p.get("ocr_confidence")
        ccount = len(txt)
        wcount = len(txt.split())

        conn.execute(
            """
            UPDATE pages
            SET text = ?, char_count = ?, word_count = ?, extraction_method = ?, ocr_confidence = ?
            WHERE document_id = ? AND page_number = ?
            """,
            (txt, ccount, wcount, method, conf, doc_id, pnum),
        )
        conn.execute(
            "DELETE FROM pages_fts WHERE document_id = ? AND page_number = ?",
            (doc_id, pnum),
        )
        if txt.strip():
            conn.execute(
                """
                INSERT INTO pages_fts (document_id, page_number, title, authors, category, jurisdictions, institutes, content)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (doc_id, pnum, title, a_str, category, j_str, i_str, txt),
            )

    agg = conn.execute(
        """
        SELECT
            SUM(CASE WHEN extraction_method = 'text' AND char_count > 0 THEN 1 ELSE 0 END) AS p_text,
            SUM(CASE WHEN extraction_method IN ('ocr', 'hybrid') THEN 1 ELSE 0 END) AS p_ocr,
            SUM(CASE WHEN extraction_method = 'needs_ocr' THEN 1 ELSE 0 END) AS p_needs,
            COALESCE(SUM(word_count), 0) AS words,
            COALESCE(SUM(char_count), 0) AS chars,
            ROUND(AVG(CASE WHEN ocr_confidence IS NOT NULL THEN ocr_confidence END), 2) AS avg_conf
        FROM pages
        WHERE document_id = ?
        """,
        (doc_id,),
    ).fetchone()

    conn.execute(
        """
        UPDATE documents
        SET pages_text = ?, pages_ocr = ?, pages_needs_ocr = ?,
            total_words = ?, total_chars = ?, avg_ocr_confidence = ?, ingested_at = ?
        WHERE id = ?
        """,
        (
            agg["p_text"] or 0,
            agg["p_ocr"] or 0,
            agg["p_needs"] or 0,
            agg["words"] or 0,
            agg["chars"] or 0,
            agg["avg_conf"],
            utc_now(),
            doc_id,
        ),
    )
