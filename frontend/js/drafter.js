// Taller de Escritos Civiles, Cartas Documento (2 Pestañas: Sueltos 650+ y Compendios) + Exportador .docx
import { apiDelete, apiGet, apiPost, apiPut, esc, showToast, state } from "./api.js";
import { openDocumentViewer } from "./search.js";

let activeDraftId = null;
let currentTemplateKind = "individual";

export async function loadTemplatesList(q = "", kind = currentTemplateKind) {
  currentTemplateKind = kind;
  const listEl = document.getElementById("templates-list");
  const metaEl = document.getElementById("templates-meta");
  document.querySelectorAll("[data-tplkind]").forEach((b) => {
    b.classList.toggle("active", b.dataset.tplkind === kind);
  });

  try {
    const res = await apiGet(`/api/templates?q=${encodeURIComponent(q)}&kind=${encodeURIComponent(kind)}&limit=200`);
    const items = res.results || [];
    if (metaEl) {
      metaEl.textContent =
        kind === "individual"
          ? `${items.length} escritos individuales (.rtf/.docx con acentos CP850 corregidos) — clic para cargar completo.`
          : q
          ? `${items.length} modelos encontrados dentro de libros compendio (índices empujados al fondo).`
          : `${items.length} libros compendio (Abatti, Belluscio, De Santo, Rodríguez Saiach, etc.). Escribí arriba un tema para saltar directo al escrito.`;
    }

    if (!items.length) {
      listEl.innerHTML = `<p class="muted" style="font-size:0.8rem;">No encontré modelos con "${esc(q)}" en esta pestaña. Probá cambiar de pestaña o ejecutá Pasada 1 en Auditoría.</p>`;
      return;
    }

    listEl.innerHTML = items
      .map((t) => {
        const pageBadge =
          t.kind === "compendio_hit"
            ? `<span class="pill pill-gold">Pág. ${t.matched_page}/${t.total_pages}</span>`
            : `<span class="pill pill-blue">${t.total_pages || 1} pág. · ${esc((t.extension || "").toUpperCase())}</span>`;

        const extraBtns =
          t.kind === "compendio_hit"
            ? `<div style="display:flex;gap:6px;margin-top:6px;">
                 <button type="button" class="btn btn-sm btn-primary tpl-load-page" data-doc="${t.document_id}" data-page="${t.matched_page}" data-title="${esc(t.title)}">📥 Cargar desde pág. ${t.matched_page}</button>
                 <button type="button" class="btn btn-sm tpl-view-pdf" data-doc="${t.document_id}" data-page="${t.matched_page}">👁 Ver PDF</button>
               </div>`
            : t.kind === "compendio_book"
            ? `<div style="display:flex;gap:6px;margin-top:6px;">
                 <button type="button" class="btn btn-sm tpl-view-pdf" data-doc="${t.document_id}" data-page="1">👁 Abrir Libro PDF</button>
               </div>`
            : "";

        return `
      <div class="template-item ${t.kind === "individual" ? "tpl-individual-click" : ""}" data-doc="${t.document_id}" data-page="${t.matched_page || 1}" data-title="${esc(t.title)}">
        <div style="display:flex;justify-content:space-between;gap:6px;align-items:flex-start;">
          <strong>${esc(t.title)}</strong>
          ${pageBadge}
        </div>
        ${t.snippet ? `<div class="muted" style="font-size:0.74rem;margin-top:4px;line-height:1.35;">${esc(t.snippet.slice(0, 150))}</div>` : ""}
        ${extraBtns}
      </div>
    `;
      })
      .join("");

    listEl.querySelectorAll(".tpl-individual-click").forEach((el) => {
      el.addEventListener("click", async () => {
        const docId = Number(el.dataset.doc);
        const pageData = await apiGet(`/api/documents/${docId}/page/1`);
        const total = Math.min(pageData.document.total_pages || 1, 15);
        let fullText = pageData.page.text || "";
        for (let p = 2; p <= total; p++) {
          const nextP = await apiGet(`/api/documents/${docId}/page/${p}`);
          if (nextP.page?.text) fullText += "\n\n" + nextP.page.text;
        }
        document.getElementById("draft-title").value = el.dataset.title || pageData.document.title;
        document.getElementById("draft-body").value = fullText;
        activeDraftId = null;
        showToast("📄 Escrito completo cargado en el editor");
      });
    });

    listEl.querySelectorAll(".tpl-load-page").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        const docId = Number(btn.dataset.doc);
        const startPage = Math.max(1, Number(btn.dataset.page) || 1);
        const first = await apiGet(`/api/documents/${docId}/page/${startPage}`);
        const maxPage = Math.min(first.document.total_pages || startPage, startPage + 3);
        let fullText = `[Extraído de: ${btn.dataset.title} — Pág. ${startPage} a ${maxPage}]\n\n` + (first.page.text || "");
        for (let p = startPage + 1; p <= maxPage; p++) {
          const nextP = await apiGet(`/api/documents/${docId}/page/${p}`);
          if (nextP.page?.text) fullText += "\n\n" + nextP.page.text;
        }
        document.getElementById("draft-title").value = `${btn.dataset.title} (Pág. ${startPage})`;
        document.getElementById("draft-body").value = fullText;
        activeDraftId = null;
        showToast(`📥 Modelo cargado desde la pág. ${startPage}`);
      });
    });

    listEl.querySelectorAll(".tpl-view-pdf").forEach((btn) => {
      btn.addEventListener("click", (e) => {
        e.stopPropagation();
        openDocumentViewer(Number(btn.dataset.doc), Number(btn.dataset.page) || 1);
      });
    });
  } catch (err) {
    listEl.innerHTML = `<p class="muted">${esc(err.message)}</p>`;
  }
}

export async function loadDraftsList() {
  const listEl = document.getElementById("drafts-list");
  try {
    const data = await apiGet("/api/drafts");
    const items = data.drafts || [];
    if (!items.length) {
      listEl.innerHTML = `<p class="muted" style="font-size:0.79rem;">No hay borradores guardados todavía.</p>`;
      return;
    }
    listEl.innerHTML = items
      .map(
        (d) => `
      <div class="template-item" style="display:flex;justify-content:space-between;align-items:center;gap:6px;">
        <div class="draft-open" data-id="${d.id}" style="flex:1;">
          <strong>${esc(d.title)}</strong>
          <div class="muted" style="font-size:0.72rem;">${esc(d.jurisdiction)} · ${esc((d.updated_at || "").slice(0, 10))}</div>
        </div>
        <button class="btn btn-sm btn-danger draft-del" data-id="${d.id}">✕</button>
      </div>
    `
      )
      .join("");

    listEl.querySelectorAll(".draft-open").forEach((el) => {
      el.addEventListener("click", () => {
        const found = items.find((x) => x.id === Number(el.dataset.id));
        if (!found) return;
        activeDraftId = found.id;
        document.getElementById("draft-title").value = found.title;
        document.getElementById("draft-jur").value = found.jurisdiction || "PBA";
        document.getElementById("draft-case-select").value = found.case_id ? String(found.case_id) : "";
        document.getElementById("draft-body").value = found.body_text || "";
        showToast("📝 Borrador abierto");
      });
    });

    listEl.querySelectorAll(".draft-del").forEach((btn) => {
      btn.addEventListener("click", async (e) => {
        e.stopPropagation();
        await apiDelete(`/api/drafts/${btn.dataset.id}`);
        await loadDraftsList();
        showToast("Borrador eliminado");
      });
    });
  } catch {}
}

function appendToDraft(snippet) {
  const ta = document.getElementById("draft-body");
  ta.value = (ta.value ? ta.value + "\n\n" : "") + snippet;
  ta.scrollTop = ta.scrollHeight;
}

export function initDrafterModule() {
  document.querySelectorAll("[data-tplkind]").forEach((btn) => {
    btn.addEventListener("click", () => {
      const q = document.getElementById("template-search-input").value.trim();
      loadTemplatesList(q, btn.dataset.tplkind);
    });
  });

  document.getElementById("btn-search-templates").addEventListener("click", () => {
    loadTemplatesList(document.getElementById("template-search-input").value.trim(), currentTemplateKind);
  });
  document.getElementById("template-search-input").addEventListener("keydown", (e) => {
    if (e.key === "Enter") loadTemplatesList(e.target.value.trim(), currentTemplateKind);
  });

  document.getElementById("btn-insert-header").addEventListener("click", () => {
    const cid = Number(document.getElementById("draft-case-select").value || 0);
    const c = (state.cases || []).find((x) => x.id === cid);
    const jur = document.getElementById("draft-jur").value;
    const organo = c?.juzgado || (jur === "PBA" ? "Sr. Juez en lo Civil y Comercial:" : "Sr. Juez Nacional en lo Civil:");
    const caratula = c?.caratula || "[CARÁTULA DE AUTOS]";
    const expNum = c?.expediente_num || "[N° EXPEDIENTE]";
    const hdr = `${organo}\n\n[NOMBRE DEL LETRADO], abogado (T° ___ F° ___), en carácter de apoderado/patrocinante de la parte ${c?.role || "actora"} en los autos caratulados "${caratula}" (${expNum}), manteniendo domicilio procesal y electrónico constituido, a V.S. respetuosamente me presento y digo:\n\nI. OBJETO.\nQue vengo en legal tiempo y forma a...`;
    const ta = document.getElementById("draft-body");
    ta.value = hdr + (ta.value ? "\n\n" + ta.value : "");
    showToast("🏛 Encabezado civil insertado");
  });

  document.getElementById("btn-insert-garantia").addEventListener("click", () => {
    appendToDraft(
      "CITACIÓN EN GARANTÍA (ART. 118 LEY 17.418) Y ACTUALIZACIÓN LÍMITE DE COBERTURA.\nSolicito se cite en garantía a [ASEGURADORA], con domicilio en [DOMICILIO], en los términos del art. 118 de la Ley de Seguros 17.418, dejándose expresamente planteada la actualización del límite de cobertura al monto mínimo vigente dispuesto por la Superintendencia de Seguros de la Nación al momento del efectivo pago (SCBA 'Martínez c/ Boito', C.119.088) y solicitando se intime a la citada a acompañar póliza y denuncia de siniestro a fin de controlar el plazo fatal de 30 días del art. 56 Ley 17.418."
    );
    showToast("🛡 Cláusula Citación en Garantía insertada");
  });

  document.getElementById("btn-insert-intereses").addEventListener("click", () => {
    const jur = document.getElementById("draft-jur").value;
    if (jur === "PBA") {
      appendToDraft(
        "ACTUALIZACIÓN DEL CAPITAL E INTERESES — PLANTEO DE INCONSTITUCIONALIDAD ART. 7 LEY 23.928 (DOCTRINA SCBA 'BARRIOS').\nConforme la doctrina legal vigente de la Suprema Corte de Justicia de la Provincia de Buenos Aires en 'Barrios, Héctor Francisco c/ Lascano, Sandra Beatriz y otra s/ Daños y Perjuicios' (C.124.096, sentencia del 17/04/2024), planteo formalmente la inconstitucionalidad sobreviniente del art. 7 de la Ley 23.928 y solicito la actualización íntegra del capital de condena mediante índice oficial (IPC INDEC / CER) desde la fecha del hecho hasta el efectivo pago, con más un interés puro del 6% anual."
      );
    } else {
      appendToDraft(
        "INTERESES JUDICIALES — TASA ACTIVA BNA (PLENARIO 'SAMUDIO').\nSolicito se condene al pago de intereses moratorios desde la fecha del hecho ilícito (art. 1748 CCCN) hasta su efectivo e íntegro pago conforme la Tasa Activa cartera general (préstamos) nominal anual vencida a treinta días del Banco de la Nación Argentina (CNCiv en pleno, 'Samudio de Martínez c/ Transportes Doscientos Setenta S.A.')."
      );
    }
    showToast("💹 Cláusula de intereses/actualización insertada");
  });

  document.getElementById("btn-insert-citations").addEventListener("click", () => {
    if (!state.citationsTray.length) {
      showToast("Tu Banco de Citas está vacío. Marcá '+ Citar' desde el buscador o los mapas.");
      return;
    }
    let block = "FUNDAMENTO DOCTRINAL Y JURISPRUDENCIAL.\n";
    state.citationsTray.forEach((c, idx) => {
      const ref = c.citation ? `${c.title} (${c.citation})` : `${c.title}${c.page_number ? `, pág. ${c.page_number}` : ""}`;
      block += `\n${idx + 1}) Conforme señala ${ref}:\n"${(c.excerpt || "").trim()}"\n`;
    });
    appendToDraft(block);
    showToast(`📌 ${state.citationsTray.length} citas verificadas insertadas`);
  });

  document.getElementById("btn-insert-ref").addEventListener("click", () => {
    appendToDraft(
      "RESERVA DEL CASO FEDERAL.\nPara el hipotético e improbable supuesto de una sentencia adversa, dejo formalmente introducida y mantenida la cuestión federal (art. 14 Ley 48; arts. 17, 18, 19, 42 y 75 inc. 22 CN), haciendo reserva de ocurrir ante el Superior Tribunal local y la Corte Suprema de Justicia de la Nación por vía del Recurso Extraordinario Federal y doctrina de arbitrariedad de sentencia."
    );
    showToast("⚖ Reserva del Caso Federal insertada");
  });

  document.getElementById("btn-insert-petitorio").addEventListener("click", () => {
    appendToDraft(
      "PETITORIO.\nPor todo lo expuesto, a V.S. respetuosamente solicito:\n1) Me tenga por presentado, por parte y por constituido el domicilio procesal y electrónico.\n2) Se agregue la documental acompañada y se tenga presente la prueba ofrecida.\n3) Se haga lugar en todas sus partes a lo peticionado, con expresa imposición de costas a la contraria.\n\nProveer de conformidad,\nSERÁ JUSTICIA."
    );
    showToast("📋 Petitorio insertado");
  });

  document.getElementById("btn-save-draft").addEventListener("click", async () => {
    const title = document.getElementById("draft-title").value.trim() || "Escrito Civil Sin Título";
    const payload = {
      case_id: Number(document.getElementById("draft-case-select").value) || null,
      title,
      jurisdiction: document.getElementById("draft-jur").value,
      body_text: document.getElementById("draft-body").value,
      citations: state.citationsTray,
    };
    if (activeDraftId) {
      await apiPut(`/api/drafts/${activeDraftId}`, payload);
    } else {
      const res = await apiPost("/api/drafts", payload);
      activeDraftId = res.id;
    }
    await loadDraftsList();
    showToast("💾 Borrador guardado");
  });

  document.getElementById("btn-export-docx").addEventListener("click", async () => {
    const title = document.getElementById("draft-title").value.trim() || "Escrito_Civil";
    const body_text = document.getElementById("draft-body").value;
    if (!body_text.trim()) {
      showToast("El escrito está vacío");
      return;
    }
    const res = await fetch("/api/drafts/export-docx", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        title,
        body_text,
        case_id: Number(document.getElementById("draft-case-select").value) || null,
        citations: state.citationsTray,
      }),
    });
    if (!res.ok) {
      showToast("Error exportando a Word (.docx)");
      return;
    }
    const blob = await res.blob();
    const url = URL.createObjectURL(blob);
    const a = document.createElement("a");
    a.href = url;
    a.download = `${title.replace(/[^a-zA-Z0-9_\- ]/g, "_").slice(0, 60)}.docx`;
    a.click();
    URL.revokeObjectURL(url);
    showToast("📄 Archivo Word (.docx) forense descargado");
  });
}
