// Cliente API y estado compartido de LEX CIVIL AR

export const state = {
  currentView: "chat",
  currentMapId: "danos_perjuicios",
  currentMapData: null,
  cases: [],
  activeCaseId: null,
  citationsTray: JSON.parse(localStorage.getItem("lex_civil_tray") || "[]"),
  viewerDocId: null,
  viewerPage: 1,
  viewerTotalPages: 1,
  viewerCurrentData: null,
};

export async function apiGet(url) {
  const res = await fetch(url);
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("Sesión expirada. Redirigiendo al login...");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Error HTTP ${res.status}`);
  }
  return res.json();
}

export async function apiPost(url, body = {}) {
  const res = await fetch(url, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("Sesión expirada. Redirigiendo al login...");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Error HTTP ${res.status}`);
  }
  return res.json();
}

export async function apiPut(url, body = {}) {
  const res = await fetch(url, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("Sesión expirada. Redirigiendo al login...");
  }
  if (!res.ok) {
    const err = await res.json().catch(() => ({ detail: res.statusText }));
    throw new Error(err.detail || `Error HTTP ${res.status}`);
  }
  return res.json();
}

export async function apiDelete(url) {
  const res = await fetch(url, { method: "DELETE" });
  if (res.status === 401) {
    window.location.href = "/login";
    throw new Error("Sesión expirada. Redirigiendo al login...");
  }
  if (!res.ok) throw new Error(`Error HTTP ${res.status}`);
  return res.json();
}

export function esc(str) {
  return String(str ?? "")
    .replaceAll("&", "&amp;")
    .replaceAll("<", "&lt;")
    .replaceAll(">", "&gt;")
    .replaceAll('"', "&quot;")
    .replaceAll("'", "&#39;");
}

export function fmtNum(n) {
  return new Intl.NumberFormat("es-AR").format(Number(n || 0));
}

export function fmtMoney(n) {
  return "$ " + new Intl.NumberFormat("es-AR", { minimumFractionDigits: 2, maximumFractionDigits: 2 }).format(Number(n || 0));
}

export function showToast(msg, duration = 2600) {
  const el = document.getElementById("toast");
  if (!el) return;
  el.textContent = msg;
  el.classList.remove("hidden");
  clearTimeout(el._timer);
  el._timer = setTimeout(() => el.classList.add("hidden"), duration);
}

export function addCitationToTray(citation) {
  const key = `${citation.title}|${citation.page_number || ""}|${citation.citation || ""}`;
  if (!state.citationsTray.some((c) => `${c.title}|${c.page_number || ""}|${c.citation || ""}` === key)) {
    state.citationsTray.push(citation);
    localStorage.setItem("lex_civil_tray", JSON.stringify(state.citationsTray));
    updateTrayBadge();
    showToast("📌 Cita verificada agregada al Banco de Citas");
  } else {
    showToast("Esa cita ya está en tu Banco de Citas");
  }
}

export function removeCitationFromTray(idx) {
  state.citationsTray.splice(idx, 1);
  localStorage.setItem("lex_civil_tray", JSON.stringify(state.citationsTray));
  updateTrayBadge();
}

export function clearTray() {
  state.citationsTray = [];
  localStorage.setItem("lex_civil_tray", "[]");
  updateTrayBadge();
}

export function updateTrayBadge() {
  const el = document.getElementById("tray-count");
  if (el) el.textContent = String(state.citationsTray.length);
}
