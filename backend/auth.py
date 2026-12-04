"""Autenticación opcional por cookie firmada (HMAC-SHA256) para acceso Online de LEX CIVIL AR."""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from pydantic import BaseModel

from .config import PROJECT_ROOT

COOKIE_NAME = "lex_civil_session"
SESSION_TTL_SECONDS = 7 * 24 * 3600  # 7 días

_RUNTIME_SECRET = secrets.token_hex(32)


def get_auth_config() -> dict[str, Any]:
    """Lee credenciales online desde variables de entorno (LEX_AUTH_USER/LEX_AUTH_PASS) o online_auth.json."""
    user = os.environ.get("LEX_AUTH_USER", "").strip()
    pwd = os.environ.get("LEX_AUTH_PASS", "").strip()
    secret = os.environ.get("LEX_AUTH_SECRET", "").strip()

    if not pwd:
        auth_file = PROJECT_ROOT / "online_auth.json"
        if auth_file.exists():
            try:
                data = json.loads(auth_file.read_text(encoding="utf-8"))
                if data.get("enabled", True) and data.get("password"):
                    user = str(data.get("username") or "abogado").strip()
                    pwd = str(data.get("password")).strip()
                    secret = str(data.get("secret") or secret).strip()
            except Exception:
                pass

    enabled = bool(pwd)
    if not user:
        user = "abogado"
    if not secret:
        secret = hashlib.sha256(f"lexcivil::{user}::{pwd}".encode("utf-8")).hexdigest() if enabled else _RUNTIME_SECRET
    return {"enabled": enabled, "username": user, "password": pwd, "secret": secret}


def _sign_token(username: str, exp: int, secret: str) -> str:
    payload = f"{username}|{exp}"
    sig = hmac.new(secret.encode("utf-8"), payload.encode("utf-8"), hashlib.sha256).hexdigest()
    return f"{payload}|{sig}"


def verify_session_cookie(token: str | None, cfg: dict[str, Any]) -> str | None:
    if not token:
        return None
    parts = token.split("|")
    if len(parts) != 3:
        return None
    username, exp_str, sig = parts
    try:
        exp = int(exp_str)
    except ValueError:
        return None
    if exp < int(time.time()):
        return None
    expected_full = _sign_token(username, exp, cfg["secret"])
    expected_sig = expected_full.split("|")[2]
    if hmac.compare_digest(sig, expected_sig):
        return username
    return None


LOGIN_HTML = """<!DOCTYPE html>
<html lang="es" data-theme="dark">
<head>
  <meta charset="UTF-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1.0" />
  <title>Iniciar Sesión — LEX CIVIL AR</title>
  <style>
    :root {
      --bg: #07111a; --card: #0d1b2a; --input: #0a1520; --border: #1d3247;
      --gold: #eab308; --emerald: #10b981; --text: #f1f5f9; --muted: #94a3b8;
    }
    * { box-sizing: border-box; margin: 0; padding: 0; }
    body {
      font-family: system-ui, -apple-system, "Segoe UI", Roboto, sans-serif;
      background: radial-gradient(circle at top, #123542 0%, var(--bg) 58%);
      color: var(--text);
      min-height: 100vh;
      display: flex;
      align-items: center;
      justify-content: center;
      padding: 20px;
    }
    .login-card {
      width: 100%;
      max-width: 430px;
      background: var(--card);
      border: 1px solid var(--border);
      border-radius: 16px;
      padding: 32px 28px;
      box-shadow: 0 25px 60px rgba(0, 0, 0, 0.55);
    }
    .logo { font-size: 2.4rem; text-align: center; margin-bottom: 8px; }
    h1 { text-align: center; font-size: 1.38rem; color: var(--emerald); letter-spacing: 0.5px; }
    .sub { text-align: center; color: var(--muted); font-size: 0.85rem; margin: 6px 0 22px; }
    label { display: block; font-size: 0.82rem; color: var(--muted); margin-bottom: 14px; }
    input {
      width: 100%; margin-top: 6px; padding: 11px 13px; border-radius: 9px;
      border: 1px solid #2b445e; background: var(--input); color: var(--text); font-size: 0.96rem;
    }
    input:focus { outline: none; border-color: var(--emerald); }
    button {
      width: 100%; margin-top: 8px; padding: 12px; border: none; border-radius: 9px;
      background: linear-gradient(135deg, #059669, #047857); color: #fff;
      font-size: 0.96rem; font-weight: 700; cursor: pointer;
    }
    button:hover { filter: brightness(1.1); }
    .err {
      margin-top: 12px; padding: 9px 12px; border-radius: 8px;
      background: rgba(239, 68, 68, 0.16); border: 1px solid rgba(239, 68, 68, 0.4);
      color: #fca5a5; font-size: 0.84rem; display: none;
    }
    .foot { text-align: center; color: var(--muted); font-size: 0.75rem; margin-top: 18px; }
  </style>
</head>
<body>
  <div class="login-card">
    <div class="logo">🏛️</div>
    <h1>LEX CIVIL AR</h1>
    <div class="sub">Acceso Privado · Civil, Daños, Seguros, Sucesiones &amp; Familia</div>
    <form id="login-form">
      <label>Usuario
        <input type="text" id="username" autocomplete="username" required autofocus placeholder="Ingresá tu usuario" />
      </label>
      <label>Contraseña
        <input type="password" id="password" autocomplete="current-password" required placeholder="••••••••" />
      </label>
      <button type="submit" id="btn-submit">Ingresar</button>
      <div class="err" id="err-box"></div>
    </form>
    <div class="foot">Sesión protegida HMAC-SHA256 · CABA/Nación (CPCCN) · PBA (CPCCBA)</div>
  </div>
  <script>
    document.getElementById("login-form").addEventListener("submit", async (e) => {
      e.preventDefault();
      const errBox = document.getElementById("err-box");
      const btn = document.getElementById("btn-submit");
      errBox.style.display = "none";
      btn.disabled = true;
      btn.textContent = "Verificando...";
      try {
        const res = await fetch("/api/auth/login", {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify({
            username: document.getElementById("username").value.trim(),
            password: document.getElementById("password").value
          })
        });
        if (!res.ok) {
          const data = await res.json().catch(() => ({}));
          throw new Error(data.detail || "Usuario o contraseña incorrectos");
        }
        window.location.href = "/";
      } catch (err) {
        errBox.textContent = err.message;
        errBox.style.display = "block";
        btn.disabled = false;
        btn.textContent = "Ingresar";
      }
    });
  </script>
</body>
</html>
"""


class LoginReq(BaseModel):
    username: str
    password: str


def register_auth(app: FastAPI) -> None:
    """Registra middleware y endpoints de autenticación (solo exige login cuando LEX_AUTH_PASS u online_auth.json está activo)."""

    @app.middleware("http")
    async def auth_middleware(request: Request, call_next):
        cfg = get_auth_config()
        if not cfg["enabled"]:
            return await call_next(request)

        path = request.url.path
        if path in ("/login", "/api/auth/login", "/api/auth/logout", "/api/auth/status", "/favicon.ico"):
            return await call_next(request)

        token = request.cookies.get(COOKIE_NAME)
        if verify_session_cookie(token, cfg):
            return await call_next(request)

        if path.startswith("/api/"):
            return JSONResponse({"detail": "Sesión requerida. Iniciá sesión en /login."}, status_code=401)
        return RedirectResponse(url="/login", status_code=302)

    @app.get("/login", response_model=None)
    def login_page(request: Request):
        cfg = get_auth_config()
        if not cfg["enabled"] or verify_session_cookie(request.cookies.get(COOKIE_NAME), cfg):
            return RedirectResponse(url="/", status_code=302)
        return HTMLResponse(LOGIN_HTML)

    @app.get("/api/auth/status")
    def auth_status(request: Request) -> dict[str, Any]:
        cfg = get_auth_config()
        user = verify_session_cookie(request.cookies.get(COOKIE_NAME), cfg) if cfg["enabled"] else None
        return {
            "auth_enabled": cfg["enabled"],
            "authenticated": (not cfg["enabled"]) or bool(user),
            "username": user,
        }

    @app.post("/api/auth/login")
    def auth_login(req: LoginReq, request: Request) -> JSONResponse:
        cfg = get_auth_config()
        if not cfg["enabled"]:
            return JSONResponse({"ok": True, "username": "local"})

        u_ok = hmac.compare_digest(req.username.strip().lower(), cfg["username"].lower())
        p_ok = hmac.compare_digest(req.password, cfg["password"])
        if not (u_ok and p_ok):
            return JSONResponse({"detail": "Usuario o contraseña incorrectos."}, status_code=401)

        exp = int(time.time()) + SESSION_TTL_SECONDS
        token = _sign_token(cfg["username"], exp, cfg["secret"])
        is_https = (request.headers.get("x-forwarded-proto") == "https") or (request.url.scheme == "https")

        resp = JSONResponse({"ok": True, "username": cfg["username"]})
        resp.set_cookie(
            key=COOKIE_NAME,
            value=token,
            max_age=SESSION_TTL_SECONDS,
            httponly=True,
            samesite="lax",
            secure=is_https,
            path="/",
        )
        return resp

    @app.post("/api/auth/logout")
    def auth_logout() -> JSONResponse:
        resp = JSONResponse({"ok": True})
        resp.delete_cookie(key=COOKIE_NAME, path="/")
        return resp
