// Fuentes Oficiales Online Civiles (SAIJ, InfoLEG, CSJN, JUBA SCBA, MEV SCBA, PJN, SSN) + Importador Local
import { addCitationToTray, apiGet, apiPost, esc, showToast } from "./api.js";

export async function loadOnlinePortals() {
  try {
    const data = await apiGet("/api/online/portals");
    const box = document.getElementById("official-portals-list");
    box.innerHTML = (data.portals || [])
      .map(
        (p) => `
      <a class="portal-link" href="${esc(p.base_url)}" target="_blank" rel="noopener">
        <strong>🌐 ${esc(p.name)}</strong>
        <small>${esc(p.scope)}</small>
      </a>
    `
      )
      .join("");
  } catch {}
}

async function runOnlineSearch() {
  const q = document.getElementById("online-query").value.trim();
  const docType = document.getElementById("online-type").value;
  const out = document.getElementById("online-results");
  if (!q) {
    out.innerHTML = `<p class="muted">Ingresá un tema, artículo o fallo para consultar fuentes oficiales.</p>`;
    return;
  }

  out.innerHTML = `<p class="muted">Consultando SAIJ y generando enlaces oficiales directos...</p>`;
  try {
    const data = await apiGet(`/api/online/search?q=${encodeURIComponent(q)}&doc_type=${encodeURIComponent(docType)}`);
    let html = "";

    if (data.live_error) html += `<div class="alert-box alert-warn" style="margin-bottom:12px;">${esc(data.live_error)}</div>`;

    if (data.results && data.results.length) {
      html += `<div class="card-title">Resultados en Vivo — SAIJ (${data.results.length}) · Consultado: ${esc(data.fetched_at || "")}</div>`;
      html += data.results
        .map(
          (r) => `
        <div class="lib-mini-card">
          <div style="display:flex;justify-content:space-between;gap:8px;">
            <strong>${esc(r.title)}</strong>
            <span class="pill pill-purple">${esc(r.source)}</span>
          </div>
          <div class="muted" style="font-size:0.76rem;">${esc(r.court || "")} · ${esc(r.date || "")}</div>
          <p style="margin:6px 0;font-size:0.82rem;">${esc(r.summary || "")}</p>
          <div class="lib-mini-actions">
            <a class="btn btn-sm btn-primary" href="${esc(r.url)}" target="_blank" rel="noopener">🔗 Abrir Original</a>
            <button class="btn btn-sm btn-gold btn-fill-import" data-url="${esc(r.url)}" data-title="${esc(r.title)}">⬇ Importar a Mi Base</button>
            <button class="btn btn-sm btn-cite-online" data-title="${esc(r.title)}" data-url="${esc(r.url)}" data-excerpt="${esc(r.summary || "")}">📌 + Citar</button>
          </div>
        </div>
      `
        )
        .join("");
    }

    if (data.official_links && data.official_links.length) {
      html += `<div class="card-title" style="margin-top:16px;">Abrir búsqueda directa en Portales Oficiales Argentinos</div><div class="portals-list">` +
        data.official_links
          .map(
            (l) => `
          <a class="portal-link" href="${esc(l.url)}" target="_blank" rel="noopener">
            <strong>🔎 ${esc(l.name)}</strong>
            <small>${esc(l.scope)}</small>
          </a>
        `
          )
          .join("") +
        `</div>`;
    }

    out.innerHTML = html;

    out.querySelectorAll(".btn-fill-import").forEach((btn) => {
      btn.addEventListener("click", () => {
        document.getElementById("import-url").value = btn.dataset.url;
        document.getElementById("import-title").value = btn.dataset.title;
        showToast("URL cargada en el importador. Tocá 'Descargar e Indexar'.");
      });
    });

    out.querySelectorAll(".btn-cite-online").forEach((btn) => {
      btn.addEventListener("click", () => {
        addCitationToTray({
          title: `${btn.dataset.title} [Fuente Online SAIJ]`,
          url: btn.dataset.url,
          excerpt: btn.dataset.excerpt,
        });
      });
    });
  } catch (err) {
    out.innerHTML = `<div class="alert-box alert-danger">${esc(err.message)}</div>`;
  }
}

export function initOnlineModule() {
  document.getElementById("btn-online-search").addEventListener("click", runOnlineSearch);
  document.getElementById("online-query").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runOnlineSearch();
  });

  document.getElementById("btn-import-url").addEventListener("click", async () => {
    const url = document.getElementById("import-url").value.trim();
    const title = document.getElementById("import-title").value.trim();
    const category = document.getElementById("import-cat").value;
    const status = document.getElementById("import-status");
    if (!url) {
      status.innerHTML = `<div class="alert-box alert-danger">Pegá una URL pública válida.</div>`;
      return;
    }
    status.innerHTML = `<div class="alert-box alert-warn">Descargando e indexando fuente oficial...</div>`;
    try {
      const res = await apiPost("/api/online/import", { url, title, category });
      status.innerHTML = `<div class="alert-box alert-ok">✅ Importado e indexado: <strong>${esc(res.title)}</strong> (${res.pages} pág.) — Origen: <strong>Online</strong>.</div>`;
      showToast("✅ Fuente oficial agregada a tu base local");
    } catch (err) {
      status.innerHTML = `<div class="alert-box alert-danger">${esc(err.message)}</div>`;
    }
  });
}
