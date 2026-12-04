"""Servidor Cloud Liviano para Render Free Tier (512 MB RAM) + Hugging Face Private Dataset.
Arranca uvicorn inmediatamente en $PORT (pasa healthcheck al instante) mientras descarga la base
compacta desde el dataset privado en segundo plano y sincroniza las causas/borradores del usuario.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import sys
import threading
import time
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse
import uvicorn

ROOT = Path(__file__).resolve().parent
os.chdir(ROOT)
sys.path.insert(0, str(ROOT))

APP_TITLE = "Lex Civil"
DB_TARGET = ROOT / "data/lex_civil.db"
CLOUD_FILES = [('data/lex_civil_cloud.db', 'data/lex_civil.db')]

_BOOT_STATE = {"ready": False, "status": "Iniciando entorno seguro...", "error": None}
_INNER_APP = None
_LOCK = threading.Lock()


def _restore_user_state(state_path: Path) -> None:
    if not state_path.exists() or not DB_TARGET.exists():
        return
    try:
        payload = json.loads(state_path.read_text(encoding="utf-8"))
        conn = sqlite3.connect(str(DB_TARGET))
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        for tname in ("cases", "drafts", "lawyer_profile"):
            rows = payload.get(tname) or []
            if not rows or tname not in tables:
                continue
            if conn.execute(f"SELECT COUNT(*) FROM {tname}").fetchone()[0] > 0:
                continue
            cols = [c[1] for c in conn.execute(f"PRAGMA table_info({tname})").fetchall()]
            for row in rows:
                valid = [c for c in cols if c in row]
                if not valid:
                    continue
                conn.execute(
                    f"INSERT OR IGNORE INTO {tname} ({','.join(valid)}) VALUES ({','.join('?' for _ in valid)})",
                    [row[c] for c in valid],
                )
        conn.commit()
        conn.close()
    except Exception as exc:
        print(f"[BOOT WARN] restore user_state: {exc}", flush=True)


def _snapshot_user_state() -> str | None:
    if not DB_TARGET.exists():
        return None
    try:
        conn = sqlite3.connect(str(DB_TARGET))
        conn.row_factory = sqlite3.Row
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()}
        out = {}
        for tname in ("cases", "drafts", "lawyer_profile"):
            if tname in tables:
                out[tname] = [dict(r) for r in conn.execute(f"SELECT * FROM {tname}").fetchall()]
        conn.close()
        return json.dumps(out, ensure_ascii=False, sort_keys=True)
    except Exception:
        return None


def _background_state_sync() -> None:
    repo_id = os.environ.get("HF_DATA_REPO", "").strip()
    token = os.environ.get("HF_TOKEN", "").strip()
    if not repo_id or not token:
        return
    from huggingface_hub import HfApi

    api = HfApi(token=token)
    last_hash = ""
    while True:
        time.sleep(90)
        if not _BOOT_STATE["ready"]:
            continue
        snap = _snapshot_user_state()
        if not snap:
            continue
        h = hashlib.sha256(snap.encode("utf-8")).hexdigest()
        if h == last_hash:
            continue
        try:
            tmp = ROOT / "data" / "user_state.json"
            tmp.write_text(snap, encoding="utf-8")
            api.upload_file(
                path_or_fileobj=str(tmp),
                path_in_repo="user_state.json",
                repo_id=repo_id,
                repo_type="dataset",
                commit_message="Auto-sync user state",
            )
            last_hash = h
        except Exception as exc:
            print(f"[SYNC WARN] {exc}", flush=True)


def _bootstrap_worker() -> None:
    global _INNER_APP
    try:
        repo_id = os.environ.get("HF_DATA_REPO", "").strip()
        token = os.environ.get("HF_TOKEN", "").strip()
        (ROOT / "data").mkdir(parents=True, exist_ok=True)
        if repo_id and token:
            from huggingface_hub import hf_hub_download

            for remote_name, local_rel in CLOUD_FILES:
                dest = ROOT / local_rel
                if dest.exists() and dest.stat().st_size > 1000:
                    continue
                _BOOT_STATE["status"] = f"Descargando {remote_name} desde bóveda privada..."
                print(f"[BOOT] Descargando {remote_name} -> {local_rel}...", flush=True)
                t0 = time.time()
                dl_path = hf_hub_download(
                    repo_id=repo_id,
                    filename=remote_name,
                    repo_type="dataset",
                    token=token,
                    local_dir=str(ROOT / "data" / "_hf_dl"),
                )
                dest.parent.mkdir(parents=True, exist_ok=True)
                Path(dl_path).replace(dest)
                print(f"[BOOT] OK {local_rel} ({dest.stat().st_size // 1024 // 1024} MB) en {time.time() - t0:.1f}s", flush=True)

            try:
                st_path = hf_hub_download(
                    repo_id=repo_id,
                    filename="user_state.json",
                    repo_type="dataset",
                    token=token,
                    local_dir=str(ROOT / "data"),
                )
                _restore_user_state(Path(st_path))
            except Exception:
                pass

        _BOOT_STATE["status"] = "Cargando aplicación jurídica..."
        from backend.app import app as real_app

        with _LOCK:
            _INNER_APP = real_app
            _BOOT_STATE["ready"] = True
            _BOOT_STATE["status"] = "Listo"
        print(f"[BOOT] {APP_TITLE} LISTO Y ACTIVO!", flush=True)
        threading.Thread(target=_background_state_sync, daemon=True).start()
    except Exception as exc:
        _BOOT_STATE["error"] = str(exc)
        print(f"[BOOT ERROR] {exc}", flush=True)


SPLASH_HTML = """<!DOCTYPE html><html lang="es"><head><meta charset="utf-8"><meta http-equiv="refresh" content="4">
<meta name="viewport" content="width=device-width,initial-scale=1"><title>Iniciando Lex Civil</title>
<style>body{margin:0;min-height:100vh;display:grid;place-items:center;background:#FAF9F6;color:#1D1C19;font-family:Georgia,serif;padding:24px;}
.box{max-width:460px;background:#fff;border:1px solid #E6E1D6;border-radius:16px;padding:28px 32px;text-align:center;box-shadow:0 8px 28px rgba(0,0,0,.06);}
h1{font-size:1.35rem;margin:0 0 8px;color:#1B365D;}p{font-family:system-ui,sans-serif;font-size:.9rem;color:#666;margin:6px 0;}
.st{font-family:system-ui,sans-serif;font-size:.82rem;color:#9A6B2F;margin-top:12px;}</style></head>
<body><div class="box"><h1>Lex Civil</h1><p>Despertando el servidor y montando tu biblioteca jurídica privada…</p>
<p class="st">__STATUS__</p><p style="font-size:.76rem;color:#888;margin-top:14px;">Esta pantalla se actualiza automáticamente cada 4 segundos.</p></div></body></html>"""


async def root_asgi(scope, receive, send):
    if scope["type"] == "http":
        path = scope.get("path", "")
        if path == "/healthz":
            body = json.dumps({"ok": True, "ready": _BOOT_STATE["ready"], "status": _BOOT_STATE["status"], "error": _BOOT_STATE["error"]}).encode()
            await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"application/json")]})
            await send({"type": "http.response.body", "body": body})
            return
        if not _BOOT_STATE["ready"] or _INNER_APP is None:
            if path.startswith("/api/"):
                body = json.dumps({"ready": False, "status": _BOOT_STATE["status"], "error": _BOOT_STATE["error"]}).encode()
                await send({"type": "http.response.start", "status": 503, "headers": [(b"content-type", b"application/json")]})
                await send({"type": "http.response.body", "body": body})
            else:
                st = _BOOT_STATE["error"] or _BOOT_STATE["status"]
                html = SPLASH_HTML.replace("Lex Civil", APP_TITLE).replace("__STATUS__", st).encode("utf-8")
                await send({"type": "http.response.start", "status": 200, "headers": [(b"content-type", b"text/html; charset=utf-8")]})
                await send({"type": "http.response.body", "body": html})
            return
    await _INNER_APP(scope, receive, send)


if __name__ == "__main__":
    threading.Thread(target=_bootstrap_worker, daemon=True).start()
    port = int(os.environ.get("PORT", "10000"))
    uvicorn.run(root_asgi, host="0.0.0.0", port=port, log_level="info")
