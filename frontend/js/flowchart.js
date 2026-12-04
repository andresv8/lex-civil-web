// Motor Gráfico Interactivo de los 8 Mapas Procesales Civiles (Zoom/Pan + Dossier Actora vs. Demandada/Aseguradora)
import { addCitationToTray, apiGet, esc, state } from "./api.js";
import { openDocumentViewer } from "./search.js";

let zoom = 0.82;
let panX = 24;
let panY = 36;
let isDragging = false;
let dragStartX = 0;
let dragStartY = 0;
let selectedNodeId = null;

function applyTransform() {
  const stage = document.getElementById("map-stage");
  if (stage) stage.style.transform = `translate(${panX}px, ${panY}px) scale(${zoom})`;
}

export function fitMapToViewport() {
  const vp = document.getElementById("map-viewport");
  if (!vp || !state.currentMapData) return;
  const nodes = state.currentMapData.nodes || [];
  if (!nodes.length) return;
  const maxX = Math.max(...nodes.map((n) => n.x)) + 290;
  const maxY = Math.max(...nodes.map((n) => n.y)) + 190;
  const scaleX = (vp.clientWidth - 40) / maxX;
  const scaleY = (vp.clientHeight - 40) / maxY;
  zoom = Math.max(0.42, Math.min(1.0, Math.min(scaleX, scaleY)));
  panX = 20;
  panY = Math.max(20, (vp.clientHeight - maxY * zoom) / 2);
  applyTransform();
}

export async function loadProcessMap(mapId, autoSelectNodeId = null) {
  state.currentMapId = mapId;
  document.querySelectorAll("#map-proc-tabs .jur-tab").forEach((b) => {
    b.classList.toggle("active", b.dataset.map === mapId);
  });

  const data = await apiGet(`/api/map/${encodeURIComponent(mapId)}`);
  state.currentMapData = data;

  const metaBar = document.getElementById("map-meta-bar");
  metaBar.innerHTML = `
    <span class="pill pill-gold">${esc(data.code)}</span>
    <span class="pill pill-green">${esc(data.system)}</span>
    <span><strong>Órganos:</strong> ${esc(data.courts)}</span>
    <span class="muted" style="flex-basis:100%;font-size:0.81rem;">${esc(data.summary)}</span>
  `;

  renderFlowGraph(data);
  fitMapToViewport();

  if (autoSelectNodeId) {
    selectNode(mapId, autoSelectNodeId);
  } else if (data.nodes && data.nodes.length) {
    selectNode(mapId, data.nodes[0].id);
  }
}

function renderFlowGraph(data) {
  const nodesLayer = document.getElementById("map-nodes-layer");
  const svg = document.getElementById("map-edges-svg");
  nodesLayer.innerHTML = "";

  const nodeMap = {};
  const nodeW = 245;
  const nodeH = 124;

  const casesByStage = {};
  for (const c of state.cases || []) {
    if (c.process_type === data.id && c.current_stage_id) {
      casesByStage[c.current_stage_id] = (casesByStage[c.current_stage_id] || 0) + 1;
    }
  }

  for (const n of data.nodes) {
    nodeMap[n.id] = n;
    const card = document.createElement("div");
    card.className = "flow-node" + (n.id === selectedNodeId ? " selected" : "");
    card.dataset.phase = n.phase;
    card.dataset.nodeId = n.id;
    card.style.left = `${n.x}px`;
    card.style.top = `${n.y}px`;

    const cCount = casesByStage[n.id] || 0;
    card.innerHTML = `
      <div class="flow-node-title">${esc(n.title)}</div>
      <div class="flow-node-art">${esc((n.articles || [])[0] || "")}</div>
      <div class="flow-node-dl">${esc(n.deadlines || "")}</div>
      ${cCount > 0 ? `<div class="flow-node-cases-badge">📁 ${cCount} causa${cCount > 1 ? "s" : ""} activa${cCount > 1 ? "s" : ""} aquí</div>` : ""}
    `;
    card.addEventListener("click", (e) => {
      e.stopPropagation();
      selectNode(data.id, n.id);
    });
    nodesLayer.appendChild(card);
  }

  const maxX = Math.max(...data.nodes.map((n) => n.x)) + 340;
  const maxY = Math.max(...data.nodes.map((n) => n.y)) + 230;
  svg.setAttribute("viewBox", `0 0 ${maxX} ${maxY}`);
  svg.style.width = `${maxX}px`;
  svg.style.height = `${maxY}px`;
  nodesLayer.style.width = `${maxX}px`;
  nodesLayer.style.height = `${maxY}px`;
  document.getElementById("map-stage").style.width = `${maxX}px`;
  document.getElementById("map-stage").style.height = `${maxY}px`;

  let svgHtml = `
    <defs>
      <marker id="arrowHead" markerWidth="9" markerHeight="7" refX="8" refY="3.5" orient="auto">
        <polygon points="0 0, 9 3.5, 0 7" fill="#64748b" />
      </marker>
    </defs>
  `;

  for (const edge of data.edges || []) {
    const a = nodeMap[edge.from];
    const b = nodeMap[edge.to];
    if (!a || !b) continue;

    let x1, y1, x2, y2;
    if (b.x > a.x + 80) {
      x1 = a.x + nodeW;
      y1 = a.y + nodeH / 2;
      x2 = b.x - 4;
      y2 = b.y + nodeH / 2;
    } else if (Math.abs(b.x - a.x) <= 80) {
      x1 = a.x + nodeW / 2;
      y1 = b.y > a.y ? a.y + nodeH : a.y;
      x2 = b.x + nodeW / 2;
      y2 = b.y > a.y ? b.y - 4 : b.y + nodeH + 4;
    } else {
      x1 = a.x + nodeW / 2;
      y1 = a.y;
      x2 = b.x + nodeW / 2;
      y2 = b.y + nodeH + 4;
    }

    const dx = Math.abs(x2 - x1) * 0.45;
    const d = `M ${x1} ${y1} C ${x1 + dx} ${y1}, ${x2 - dx} ${y2}, ${x2} ${y2}`;
    const mx = (x1 + x2) / 2;
    const my = (y1 + y2) / 2 - 7;

    svgHtml += `<path d="${d}" fill="none" stroke="#64748b" stroke-width="2.2" marker-end="url(#arrowHead)" opacity="0.88" />`;
    if (edge.label) {
      svgHtml += `
        <g transform="translate(${mx}, ${my})">
          <rect x="-72" y="-11" width="144" height="18" rx="5" fill="#071019" stroke="#2d4966" stroke-width="1" opacity="0.94"></rect>
          <text x="0" y="2" text-anchor="middle" fill="#cbd5e1" font-size="10" font-family="Segoe UI, sans-serif">${esc(edge.label.slice(0, 28))}</text>
        </g>
      `;
    }
  }
  svg.innerHTML = svgHtml;
}

export async function selectNode(mapId, nodeId) {
  selectedNodeId = nodeId;
  document.querySelectorAll(".flow-node").forEach((el) => {
    el.classList.toggle("selected", el.dataset.nodeId === nodeId);
  });

  const drawer = document.getElementById("node-dossier");
  drawer.innerHTML = `<div class="empty-state"><p>Cargando dossier civil y cruzando con tu biblioteca...</p></div>`;

  try {
    const dossier = await apiGet(`/api/map/${encodeURIComponent(mapId)}/node/${encodeURIComponent(nodeId)}`);
    const n = dossier.node;
    const lib = dossier.library || {};

    drawer.innerHTML = `
      <div>
        <div style="display:flex;gap:6px;flex-wrap:wrap;margin-bottom:6px;">
          <span class="pill pill-gold">${esc(mapId.replaceAll("_", " ").toUpperCase())}</span>
          <span class="pill pill-blue">${esc(n.phase.toUpperCase())}</span>
        </div>
        <h3 style="font-size:1.08rem;margin-bottom:6px;">${esc(n.title)}</h3>
        <p style="font-size:0.85rem;" class="muted">${esc(n.description)}</p>

        <div class="deadline-alert">
          <strong>⏱ Plazos Fatales y Tiempos (CABA vs. PBA):</strong><br/>${esc(n.deadlines)}
        </div>

        <div style="display:flex;gap:5px;flex-wrap:wrap;margin-top:6px;">
          ${(n.articles || []).map((a) => `<span class="pill">${esc(a)}</span>`).join("")}
        </div>
      </div>

      <div class="dossier-section">
        <h4>⚔ Estrategia Actora / Reclamante / Heredero</h4>
        <ul class="tactic-list">
          ${(n.actora_tactics || []).map((t) => `<li>${esc(t)}</li>`).join("")}
        </ul>
      </div>

      <div class="dossier-section">
        <h4>🛡 Estrategia Demandada / Aseguradora</h4>
        <ul class="tactic-list">
          ${(n.demandada_tactics || []).map((t) => `<li>${esc(t)}</li>`).join("")}
        </ul>
      </div>

      <div class="dossier-section">
        <h4>⚖ Fallos Señeros Aplicables</h4>
        ${(dossier.leading_cases || []).length === 0 ? '<p class="muted">Sin precedentes vinculados.</p>' : ""}
        ${(dossier.leading_cases || [])
          .map(
            (lc) => `
          <div class="lib-mini-card">
            <strong>${esc(lc.name)} — <span style="color:var(--gold)">${esc(lc.citation)}</span></strong>
            <div class="muted">${esc(lc.holding)}</div>
            <div class="lib-mini-actions">
              <button class="btn btn-sm btn-gold btn-cite-lc" data-lc='${esc(JSON.stringify({ title: `${lc.court} - ${lc.name}`, citation: lc.citation, excerpt: lc.holding }))}'>📌 + Citar Fallo</button>
            </div>
          </div>
        `
          )
          .join("")}
      </div>

      <div class="dossier-section">
        <h4>📚 Doctrina de TU Biblioteca (${(lib.doctrina || []).length})</h4>
        ${renderLibraryMiniList(lib.doctrina, "Ejecutá la Pasada 1 en Auditoría para cruzar con tus libros civiles.")}
      </div>

      <div class="dossier-section">
        <h4>✍ Modelos de Escritos de TU PC (${(lib.modelos || []).length})</h4>
        ${renderLibraryMiniList(lib.modelos, "Sin modelos indexados aún para esta etapa.")}
      </div>
    `;

    bindDossierButtons(drawer);
  } catch (err) {
    drawer.innerHTML = `<div class="alert-box alert-danger">Error cargando etapa: ${esc(err.message)}</div>`;
  }
}

function renderLibraryMiniList(items, emptyText) {
  if (!items || !items.length) return `<p class="muted" style="font-size:0.8rem;">${esc(emptyText)}</p>`;
  return items
    .map(
      (it) => `
    <div class="lib-mini-card">
      <strong>${esc(it.title)} <span class="pill pill-blue">Pág. ${it.page_number}</span></strong>
      <div class="muted" style="font-size:0.75rem;">${esc(it.folder_label)}</div>
      <div style="margin-top:4px;font-size:0.79rem;">${it.snippet || ""}</div>
      <div class="lib-mini-actions">
        <button class="btn btn-sm btn-primary btn-open-doc" data-doc="${it.document_id}" data-page="${it.page_number}">👁 Abrir Pág. ${it.page_number}</button>
        <button class="btn btn-sm btn-gold btn-cite-doc" data-title="${esc(it.title)}" data-page="${it.page_number}" data-path="${esc(it.file_path)}" data-excerpt="${esc((it.snippet || "").replace(/<[^>]+>/g, ""))}">📌 + Citar</button>
      </div>
    </div>
  `
    )
    .join("");
}

function bindDossierButtons(container) {
  container.querySelectorAll(".btn-open-doc").forEach((btn) => {
    btn.addEventListener("click", () => openDocumentViewer(Number(btn.dataset.doc), Number(btn.dataset.page)));
  });
  container.querySelectorAll(".btn-cite-doc").forEach((btn) => {
    btn.addEventListener("click", () => {
      addCitationToTray({
        title: btn.dataset.title,
        page_number: Number(btn.dataset.page),
        file_path: btn.dataset.path,
        excerpt: btn.dataset.excerpt,
      });
    });
  });
  container.querySelectorAll(".btn-cite-lc").forEach((btn) => {
    btn.addEventListener("click", () => {
      try {
        addCitationToTray(JSON.parse(btn.dataset.lc));
      } catch {}
    });
  });
}

export function initFlowchartModule() {
  document.querySelectorAll("#map-proc-tabs .jur-tab").forEach((tab) => {
    tab.addEventListener("click", () => loadProcessMap(tab.dataset.map));
  });

  document.getElementById("map-zoom-in").addEventListener("click", () => {
    zoom = Math.min(1.4, zoom + 0.12);
    applyTransform();
  });
  document.getElementById("map-zoom-out").addEventListener("click", () => {
    zoom = Math.max(0.38, zoom - 0.12);
    applyTransform();
  });
  document.getElementById("map-fit").addEventListener("click", fitMapToViewport);

  const vp = document.getElementById("map-viewport");
  vp.addEventListener("mousedown", (e) => {
    if (e.target.closest(".flow-node")) return;
    isDragging = true;
    dragStartX = e.clientX - panX;
    dragStartY = e.clientY - panY;
  });
  window.addEventListener("mousemove", (e) => {
    if (!isDragging) return;
    panX = e.clientX - dragStartX;
    panY = e.clientY - dragStartY;
    applyTransform();
  });
  window.addEventListener("mouseup", () => {
    isDragging = false;
  });
  vp.addEventListener(
    "wheel",
    (e) => {
      e.preventDefault();
      zoom = Math.max(0.38, Math.min(1.45, zoom + (e.deltaY > 0 ? -0.08 : 0.08)));
      applyTransform();
    },
    { passive: false }
  );
}
