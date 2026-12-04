// Banco de 36+ Fallos Señeros Civiles y Matriz Comparada CABA (CPCCN) vs. PBA (CPCCBA)
import { addCitationToTray, apiGet, esc } from "./api.js";
import { runLibrarySearch } from "./search.js";

let ALL_PRECEDENTS = [];

export async function loadPrecedentsView() {
  const data = await apiGet("/api/precedents");
  ALL_PRECEDENTS = data.cases || [];
  renderComparativeMatrix(data.comparative_matrix || []);
  renderPrecedentsGrid(ALL_PRECEDENTS);
}

function renderComparativeMatrix(rows) {
  const tbody = document.querySelector("#comparative-table tbody");
  tbody.innerHTML = rows
    .map(
      (r) => `
    <tr>
      <td><strong>${esc(r.issue)}</strong></td>
      <td>${esc(r.caba_nacion)}</td>
      <td>${esc(r.pba)}</td>
    </tr>
  `
    )
    .join("");
}

function renderPrecedentsGrid(items) {
  const grid = document.getElementById("precedents-grid");
  grid.innerHTML = items
    .map(
      (p) => `
    <article class="prec-card">
      <div style="display:flex;justify-content:space-between;gap:8px;align-items:flex-start;">
        <div>
          <span class="pill pill-gold">${esc(p.court)}</span>
          <span class="pill pill-blue">${esc(p.topic)}</span>
        </div>
        <span class="pill">${esc(p.citation)}</span>
      </div>
      <h3>${esc(p.name)}</h3>
      <p class="prec-holding">${esc(p.holding)}</p>
      <div class="prec-tactics">
        <div><strong>⚔ Actora / Reclamante:</strong> ${esc(p.actora_use)}</div>
        <div><strong>🛡 Demandada / Aseguradora:</strong> ${esc(p.demandada_use)}</div>
      </div>
      <div style="display:flex;gap:8px;margin-top:auto;padding-top:6px;">
        <button class="btn btn-sm btn-primary btn-prec-search" data-q="${esc(p.search_query)}">🔍 Cruzar con mi Biblioteca</button>
        <button class="btn btn-sm btn-gold btn-prec-cite" data-lc='${esc(JSON.stringify({ title: `${p.court} - ${p.name}`, citation: p.citation, excerpt: p.holding }))}'>📌 + Citar Fallo</button>
      </div>
    </article>
  `
    )
    .join("");

  grid.querySelectorAll(".btn-prec-search").forEach((btn) => {
    btn.addEventListener("click", () => {
      window.switchAppView("search");
      runLibrarySearch(btn.dataset.q);
    });
  });

  grid.querySelectorAll(".btn-prec-cite").forEach((btn) => {
    btn.addEventListener("click", () => {
      addCitationToTray(JSON.parse(btn.dataset.lc));
    });
  });
}

export function initPrecedentsModule() {
  document.getElementById("precedent-filter").addEventListener("input", (e) => {
    const q = e.target.value.trim().toLowerCase();
    if (!q) {
      renderPrecedentsGrid(ALL_PRECEDENTS);
      return;
    }
    const filtered = ALL_PRECEDENTS.filter((p) =>
      `${p.name} ${p.topic} ${p.citation} ${p.holding} ${p.actora_use} ${p.demandada_use}`.toLowerCase().includes(q)
    );
    renderPrecedentsGrid(filtered);
  });
}
