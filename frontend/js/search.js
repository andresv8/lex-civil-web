// Buscador Híbrido Profundo + Visor Interactivo de PDFs (Pantalla Completa + Búsqueda Interna Ctrl+F + Modos Dividido/PDF/Texto)
import { addCitationToTray, apiGet, esc, showToast, state } from "./api.js";

export async function loadSearchFacets() {
  try {
    const f = await apiGet("/api/facets");
    fillSelect("filter-jur", "Jurisdicción: Todas", f.jurisdictions);
    fillSelect("filter-cat", "Tipo de Fuente: Todas", f.categories);
    fillSelect("filter-inst", "Materia / Proceso: Todos", f.institutes);
    fillSelect("filter-author", "Autor: Todos", f.authors);
    fillSelect("filter-folder", "Carpeta: Todas", f.folders);
  } catch {}
}

function fillSelect(id, allLabel, items) {
  const el = document.getElementById(id);
  if (!el) return;
  const prev = el.value;
  el.innerHTML = `<option value="ALL">${esc(allLabel)}</option>`;
  for (const it of items || []) {
    const opt = document.createElement("option");
    opt.value = it.value;
    opt.textContent = `${it.value} (${it.count})`;
    el.appendChild(opt);
  }
  if (prev && [...el.options].some((o) => o.value === prev)) el.value = prev;
}

export async function runLibrarySearch(overrideQuery = null) {
  const input = document.getElementById("search-input");
  if (overrideQuery !== null) input.value = overrideQuery;

  const q = input.value.trim();
  const mode = document.getElementById("search-mode").value;
  const jur = document.getElementById("filter-jur").value;
  const cat = document.getElementById("filter-cat").value;
  const inst = document.getElementById("filter-inst").value;
  const author = document.getElementById("filter-author").value;
  const folder = document.getElementById("filter-folder").value;
  const origin = document.getElementById("filter-origin").value;
  const excludePrivate = document.getElementById("filter-exclude-private")?.checked ? "true" : "false";

  const params = new URLSearchParams({
    q,
    mode,
    jurisdiction: jur,
    category: cat,
    institute: inst,
    author,
    folder,
    origin,
    exclude_private: excludePrivate,
    limit: "40",
  });

  const metaEl = document.getElementById("search-meta-line");
  const grid = document.getElementById("search-results");
  metaEl.textContent = "Buscando en el 100% de tu biblioteca civil...";

  try {
    const res = await apiGet(`/api/search?${params.toString()}`);
    metaEl.innerHTML = `
      <strong>${res.total}</strong> resultados encontrados en <strong>${res.elapsed_ms} ms</strong>
      · Motor: <span class="pill pill-green">${esc(res.mode_used.toUpperCase())}</span>
      ${!res.semantic_available ? ' · <span class="pill pill-gold">Tip: construí el Índice Semántico IA en Auditoría para búsqueda conceptual</span>' : ""}
    `;

    if (!res.results.length) {
      grid.innerHTML = `
        <div class="empty-state card">
          <div class="empty-icon">🔍</div>
          <h3>Sin resultados para esa consulta</h3>
          <p>Probá quitar filtros, usar palabras más amplias o verificá en <strong>Auditoría de Lectura</strong> si ya corriste la ingesta.</p>
        </div>
      `;
      return;
    }

    grid.innerHTML = res.results
      .map((r) => {
        const originBadge =
          r.source_origin === "online"
            ? '<span class="pill pill-purple">🌐 Fuente Online</span>'
            : r.source_origin === "archive"
            ? '<span class="pill pill-gold">📦 Extraído .RAR/.ZIP</span>'
            : '<span class="pill pill-green">💻 Biblioteca Local</span>';
        const privBadge = r.is_private_study ? '<span class="pill pill-red">🔒 Estudio Privado</span>' : "";

        return `
        <article class="result-card">
          <div class="result-head">
            <div>
              <div class="result-title" data-doc="${r.document_id}" data-page="${r.page_number}">
                ${esc(r.title)}
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:5px;">
                <span class="pill pill-blue">Página ${r.page_number} de ${r.total_pages || "?"}</span>
                <span class="pill pill-gold">${esc(r.category)}</span>
                ${originBadge}
                ${privBadge}
                ${(r.jurisdictions || []).slice(0, 3).map((j) => `<span class="pill">${esc(j)}</span>`).join("")}
                ${(r.authors || []).slice(0, 2).map((a) => `<span class="pill pill-purple">👤 ${esc(a)}</span>`).join("")}
              </div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-sm btn-primary btn-open-res" data-doc="${r.document_id}" data-page="${r.page_number}">👁 Ver Página + PDF</button>
              <button class="btn btn-sm btn-gold btn-cite-res"
                data-title="${esc(r.title)}"
                data-page="${r.page_number}"
                data-path="${esc(r.file_path)}"
                data-excerpt="${esc((r.snippet || "").replace(/<[^>]+>/g, ""))}">📌 + Citar</button>
            </div>
          </div>

          <div class="result-snippet">${r.snippet || "(Sin vista previa de texto)"}</div>

          <div class="result-footer">
            <span>📁 ${esc(r.folder_label)} · <code>${esc(r.file_name)}</code></span>
            <span>Coincidencia: <strong>${esc(r.match_type)}</strong> · Score ${r.score}</span>
          </div>
        </article>
      `;
      })
      .join("");

    grid.querySelectorAll(".result-title, .btn-open-res").forEach((el) => {
      el.addEventListener("click", () => openDocumentViewer(Number(el.dataset.doc), Number(el.dataset.page)));
    });
    grid.querySelectorAll(".btn-cite-res").forEach((btn) => {
      btn.addEventListener("click", () => {
        addCitationToTray({
          title: btn.dataset.title,
          page_number: Number(btn.dataset.page),
          file_path: btn.dataset.path,
          excerpt: btn.dataset.excerpt,
        });
      });
    });
  } catch (err) {
    metaEl.textContent = `Error: ${err.message}`;
  }
}

let viewerMode = "split";
let viewerZoom = 100;
let viewerFontSize = 0.97;
let viewerSearchTerm = "";
let viewerMatches = [];
let viewerMatchIndex = -1;

function escapeRegex(s) {
  return s.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
}

function applyViewerMode(mode) {
  viewerMode = mode;
  const split = document.getElementById("viewer-split");
  const textPane = document.getElementById("viewer-text-pane");
  const pdfPane = document.getElementById("viewer-pdf-pane");
  const canPdf = Boolean(state.viewerCurrentData?.can_embed_pdf);

  document.querySelectorAll(".viewer-mode-group button").forEach((b) => {
    b.classList.toggle("active", b.dataset.vmode === mode);
  });

  if (mode === "pdf" && canPdf) {
    textPane.style.display = "none";
    pdfPane.style.display = "flex";
    split.style.gridTemplateColumns = "1fr";
  } else if (mode === "text" || !canPdf) {
    textPane.style.display = "flex";
    pdfPane.style.display = "none";
    split.style.gridTemplateColumns = "1fr";
  } else {
    textPane.style.display = "flex";
    pdfPane.style.display = "flex";
    split.style.gridTemplateColumns = "1fr 1fr";
  }
}

function renderHighlightedText(rawText, term) {
  const txtEl = document.getElementById("viewer-text-content");
  txtEl.style.fontSize = `${viewerFontSize}rem`;
  if (!rawText) {
    txtEl.textContent = "(Página sin texto extraíble o pendiente de Pasada 2 OCR)";
    return;
  }
  if (!term) {
    txtEl.textContent = rawText;
    return;
  }
  const safe = esc(rawText);
  const re = new RegExp(`(${escapeRegex(esc(term))})`, "gi");
  txtEl.innerHTML = safe.replace(re, `<mark class="viewer-hl">$1</mark>`);
  const firstMark = txtEl.querySelector("mark.viewer-hl");
  if (firstMark) firstMark.scrollIntoView({ behavior: "smooth", block: "center" });
}

function updatePdfIframeUrl() {
  const data = state.viewerCurrentData;
  if (!data?.can_embed_pdf) return;
  const pdfFrame = document.getElementById("viewer-pdf-frame");
  const doc = data.document;
  pdfFrame.src = `/api/documents/${doc.id}/file?v=${state.viewerPage}_${viewerZoom}#page=${state.viewerPage}&zoom=${viewerZoom}`;
}

function clearInDocSearch() {
  viewerSearchTerm = "";
  viewerMatches = [];
  viewerMatchIndex = -1;
  const inp = document.getElementById("viewer-in-doc-search");
  if (inp) inp.value = "";
  document.getElementById("viewer-in-doc-clear")?.classList.add("hidden");
  document.getElementById("viewer-search-nav")?.classList.add("hidden");
  document.getElementById("viewer-matches-drawer")?.classList.add("hidden");
  if (state.viewerCurrentData) renderHighlightedText(state.viewerCurrentData.page?.text || "", "");
}

async function runInDocSearch() {
  const q = document.getElementById("viewer-in-doc-search")?.value.trim() || "";
  if (!q || !state.viewerDocId) {
    clearInDocSearch();
    return;
  }
  viewerSearchTerm = q;
  document.getElementById("viewer-in-doc-clear")?.classList.remove("hidden");
  const nav = document.getElementById("viewer-search-nav");
  const countEl = document.getElementById("viewer-search-count");
  nav?.classList.remove("hidden");
  countEl.textContent = "Buscando en todo el libro...";

  try {
    const res = await apiGet(`/api/documents/${state.viewerDocId}/search?q=${encodeURIComponent(q)}`);
    viewerMatches = res.matches || [];
    if (!viewerMatches.length) {
      countEl.textContent = "0 coincidencias en el libro";
      document.getElementById("viewer-matches-list").innerHTML = `<p class="muted" style="padding:12px;">No se encontró "${esc(q)}" en ninguna página indexada.</p>`;
      renderHighlightedText(state.viewerCurrentData?.page?.text || "", q);
      return;
    }

    countEl.textContent = `${res.total_matches} coincidencias en ${res.pages_matched} págs.`;
    renderMatchesDrawer();
    document.getElementById("viewer-matches-drawer")?.classList.remove("hidden");
    const idx = viewerMatches.findIndex((m) => m.page_number >= state.viewerPage);
    viewerMatchIndex = idx >= 0 ? idx : 0;
    await jumpToMatch(viewerMatchIndex);
  } catch (err) {
    countEl.textContent = `Error: ${err.message}`;
  }
}

function renderMatchesDrawer() {
  const listEl = document.getElementById("viewer-matches-list");
  listEl.innerHTML = viewerMatches
    .map(
      (m, idx) => `
    <div class="viewer-match-item ${idx === viewerMatchIndex ? "active" : ""}" data-midx="${idx}">
      <div style="display:flex;justify-content:space-between;align-items:center;">
        <strong>Página ${m.page_number}</strong>
        <span class="pill pill-gold">${m.occurrences}x</span>
      </div>
      <div class="muted" style="font-size:0.76rem;margin-top:3px;">${esc(m.snippet)}</div>
    </div>
  `
    )
    .join("");
  listEl.querySelectorAll(".viewer-match-item").forEach((el) => {
    el.addEventListener("click", () => jumpToMatch(Number(el.dataset.midx)));
  });
}

async function jumpToMatch(idx) {
  if (!viewerMatches.length) return;
  viewerMatchIndex = (idx + viewerMatches.length) % viewerMatches.length;
  state.viewerPage = viewerMatches[viewerMatchIndex].page_number;
  renderMatchesDrawer();
  await renderViewerPage();
}

function toggleViewerFullscreen() {
  const panel = document.getElementById("viewer-modal-panel");
  const btn = document.getElementById("viewer-fullscreen");
  if (!document.fullscreenElement) {
    panel.classList.add("modal-fullscreen");
    panel.requestFullscreen?.().catch(() => {});
    if (btn) btn.textContent = "⤡ Salir Pantalla Completa";
  } else {
    document.exitFullscreen?.().catch(() => {});
    panel.classList.remove("modal-fullscreen");
    if (btn) btn.textContent = "⛶ Pantalla Completa";
  }
}

export async function openDocumentViewer(docId, pageNum = 1) {
  const isNewDoc = state.viewerDocId !== docId;
  state.viewerDocId = docId;
  state.viewerPage = Math.max(1, Number(pageNum) || 1);
  if (isNewDoc) clearInDocSearch();
  document.getElementById("viewer-modal").classList.remove("hidden");
  await renderViewerPage();
}

async function renderViewerPage() {
  const txtEl = document.getElementById("viewer-text-content");
  txtEl.textContent = "Cargando página exacta...";

  try {
    const data = await apiGet(`/api/documents/${state.viewerDocId}/page/${state.viewerPage}`);
    state.viewerCurrentData = data;
    const doc = data.document;
    const page = data.page;

    state.viewerTotalPages = Math.max(1, doc.total_pages || 1);
    state.viewerPage = page.page_number || state.viewerPage;

    document.getElementById("viewer-title").textContent = doc.title;
    document.getElementById("viewer-meta").textContent = `${doc.folder_label} · ${doc.file_path}`;
    document.getElementById("viewer-page-input").value = state.viewerPage;
    document.getElementById("viewer-total-pages").textContent = state.viewerTotalPages;
    document.getElementById("viewer-zoom-label").textContent = `${viewerZoom}%`;

    const methodBadge = document.getElementById("viewer-method-badge");
    if (page.extraction_method === "ocr" || page.extraction_method === "hybrid") {
      methodBadge.textContent = `OCR (${page.ocr_confidence ?? "?"}% conf.)`;
      methodBadge.className = "pill pill-gold";
    } else if (page.extraction_method === "needs_ocr") {
      methodBadge.textContent = "Escaneada (OCR en cola)";
      methodBadge.className = "pill pill-purple";
    } else {
      methodBadge.textContent = "Texto Nativo";
      methodBadge.className = "pill pill-green";
    }

    renderHighlightedText(page.text || "", viewerSearchTerm);

    const openTabBtn = document.getElementById("viewer-open-tab");
    if (openTabBtn) openTabBtn.style.display = data.can_embed_pdf ? "" : "none";

    applyViewerMode(viewerMode);
    if (data.can_embed_pdf) {
      updatePdfIframeUrl();
    } else {
      document.getElementById("viewer-pdf-frame").src = "about:blank";
    }
  } catch (err) {
    txtEl.textContent = `Error al cargar documento: ${err.message}`;
  }
}

export function initSearchAndViewer() {
  document.getElementById("btn-run-search").addEventListener("click", () => runLibrarySearch());
  document.getElementById("search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") runLibrarySearch();
  });

  ["search-mode", "filter-jur", "filter-cat", "filter-inst", "filter-author", "filter-folder", "filter-origin", "filter-exclude-private"].forEach((id) => {
    document.getElementById(id)?.addEventListener("change", () => runLibrarySearch());
  });

  document.querySelectorAll(".viewer-mode-group button").forEach((btn) => {
    if (btn.dataset.vmode) btn.addEventListener("click", () => applyViewerMode(btn.dataset.vmode));
  });

  document.getElementById("viewer-fullscreen")?.addEventListener("click", toggleViewerFullscreen);
  document.addEventListener("fullscreenchange", () => {
    const panel = document.getElementById("viewer-modal-panel");
    const btn = document.getElementById("viewer-fullscreen");
    if (!document.fullscreenElement) {
      panel?.classList.remove("modal-fullscreen");
      if (btn) btn.textContent = "⛶ Pantalla Completa";
    }
  });

  document.getElementById("viewer-open-tab")?.addEventListener("click", () => {
    if (!state.viewerDocId) return;
    window.open(`/api/documents/${state.viewerDocId}/file#page=${state.viewerPage}&zoom=${viewerZoom}`, "_blank");
  });

  document.getElementById("viewer-zoom-in")?.addEventListener("click", () => {
    viewerZoom = Math.min(250, viewerZoom + 20);
    document.getElementById("viewer-zoom-label").textContent = `${viewerZoom}%`;
    updatePdfIframeUrl();
  });
  document.getElementById("viewer-zoom-out")?.addEventListener("click", () => {
    viewerZoom = Math.max(60, viewerZoom - 20);
    document.getElementById("viewer-zoom-label").textContent = `${viewerZoom}%`;
    updatePdfIframeUrl();
  });

  document.getElementById("viewer-font-up")?.addEventListener("click", () => {
    viewerFontSize = Math.min(1.5, Number((viewerFontSize + 0.1).toFixed(2)));
    document.getElementById("viewer-text-content").style.fontSize = `${viewerFontSize}rem`;
  });
  document.getElementById("viewer-font-down")?.addEventListener("click", () => {
    viewerFontSize = Math.max(0.75, Number((viewerFontSize - 0.1).toFixed(2)));
    document.getElementById("viewer-text-content").style.fontSize = `${viewerFontSize}rem`;
  });

  document.getElementById("viewer-in-doc-btn")?.addEventListener("click", runInDocSearch);
  document.getElementById("viewer-in-doc-search")?.addEventListener("keydown", (e) => {
    if (e.key === "Enter") {
      e.preventDefault();
      runInDocSearch();
    }
  });
  document.getElementById("viewer-in-doc-clear")?.addEventListener("click", clearInDocSearch);
  document.getElementById("viewer-match-prev")?.addEventListener("click", () => jumpToMatch(viewerMatchIndex - 1));
  document.getElementById("viewer-match-next")?.addEventListener("click", () => jumpToMatch(viewerMatchIndex + 1));
  document.getElementById("viewer-toggle-matches")?.addEventListener("click", () => {
    document.getElementById("viewer-matches-drawer")?.classList.toggle("hidden");
  });
  document.getElementById("viewer-close-matches")?.addEventListener("click", () => {
    document.getElementById("viewer-matches-drawer")?.classList.add("hidden");
  });

  document.getElementById("viewer-ask-chat")?.addEventListener("click", () => {
    if (!state.viewerCurrentData) return;
    const { document: doc, page } = state.viewerCurrentData;
    const selected = window.getSelection()?.toString()?.trim();
    const snippet = (selected || (page.text || "").slice(0, 420)).trim();
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    document.getElementById("viewer-modal").classList.add("hidden");
    document.getElementById("viewer-pdf-frame").src = "about:blank";
    window.sendToChat?.(`Analizá y decime cómo aplicar en un escrito civil este pasaje de "${doc.title}" (pág. ${page.page_number}): "${snippet}"`);
  });

  const closeViewer = () => {
    if (document.fullscreenElement) document.exitFullscreen?.().catch(() => {});
    document.getElementById("viewer-modal-panel")?.classList.remove("modal-fullscreen");
    document.getElementById("viewer-modal").classList.add("hidden");
    document.getElementById("viewer-pdf-frame").src = "about:blank";
  };

  document.getElementById("viewer-close").addEventListener("click", closeViewer);
  document.getElementById("viewer-prev-page").addEventListener("click", () => {
    if (state.viewerPage > 1) {
      state.viewerPage -= 1;
      renderViewerPage();
    }
  });
  document.getElementById("viewer-next-page").addEventListener("click", () => {
    if (state.viewerPage < state.viewerTotalPages) {
      state.viewerPage += 1;
      renderViewerPage();
    }
  });
  document.getElementById("viewer-page-input").addEventListener("change", (e) => {
    state.viewerPage = Math.max(1, Math.min(state.viewerTotalPages, Number(e.target.value) || 1));
    renderViewerPage();
  });

  document.addEventListener("keydown", (e) => {
    const modal = document.getElementById("viewer-modal");
    if (!modal || modal.classList.contains("hidden")) return;
    const tag = (document.activeElement?.tagName || "").toLowerCase();
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "f") {
      e.preventDefault();
      document.getElementById("viewer-in-doc-search")?.focus();
      return;
    }
    if (e.key === "Escape" && !document.fullscreenElement) {
      closeViewer();
      return;
    }
    if (tag === "input" || tag === "textarea") return;
    if (e.key === "ArrowLeft" && state.viewerPage > 1) {
      state.viewerPage -= 1;
      renderViewerPage();
    } else if (e.key === "ArrowRight" && state.viewerPage < state.viewerTotalPages) {
      state.viewerPage += 1;
      renderViewerPage();
    }
  });

  document.getElementById("viewer-add-citation").addEventListener("click", () => {
    if (!state.viewerCurrentData) return;
    const { document: doc, page } = state.viewerCurrentData;
    const selected = window.getSelection()?.toString()?.trim();
    addCitationToTray({
      title: doc.title,
      authors: doc.authors,
      page_number: page.page_number,
      file_path: doc.file_path,
      excerpt: selected || (page.text || "").slice(0, 360),
    });
  });

  document.getElementById("viewer-copy-citation").addEventListener("click", async () => {
    if (!state.viewerCurrentData) return;
    const { document: doc, page } = state.viewerCurrentData;
    const authors = (doc.authors || []).length ? `${doc.authors.join(", ")}, ` : "";
    const selected = window.getSelection()?.toString()?.trim();
    const cite = `${authors}"${doc.title}", pág. ${page.page_number}${selected ? `: "${selected}"` : ""}.`;
    await navigator.clipboard.writeText(cite).catch(() => {});
    showToast("📋 Cita forense copiada al portapapeles");
  });
}
