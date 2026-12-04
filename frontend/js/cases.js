// Módulo Encausador de Causas Reales Civiles (con monto, aseguradora, mediador y semáforos prescripción/caducidad)
import { addCitationToTray, apiDelete, apiGet, apiPost, apiPut, esc, fmtMoney, showToast, state } from "./api.js";
import { syncChatCaseSelector } from "./chat.js";
import { loadProcessMap } from "./flowchart.js";
import { openDocumentViewer } from "./search.js";

async function populateStagesSelect(procType, selectedId = "") {
  const sel = document.getElementById("cf-stage");
  if (!sel) return;
  try {
    const m = await apiGet(`/api/map/${encodeURIComponent(procType)}`);
    sel.innerHTML = (m.nodes || []).map((n) => `<option value="${esc(n.id)}">${esc(n.title)}</option>`).join("");
    if (selectedId && [...sel.options].some((o) => o.value === selectedId)) sel.value = selectedId;
  } catch {
    sel.innerHTML = "";
  }
}

export async function loadCasesList(selectCaseId = null) {
  const data = await apiGet("/api/cases");
  state.cases = data.cases || [];
  document.getElementById("badge-cases").textContent = String(state.cases.length);
  syncChatCaseSelector();

  // Sync drafter case dropdown
  const draftSel = document.getElementById("draft-case-select");
  if (draftSel) {
    const prev = draftSel.value;
    draftSel.innerHTML = `<option value="">(Sin causa vinculada)</option>`;
    for (const c of state.cases) {
      draftSel.innerHTML += `<option value="${c.id}">${esc(c.caratula)} (${esc(c.jurisdiction)})</option>`;
    }
    if (prev) draftSel.value = prev;
  }

  const listEl = document.getElementById("cases-list");
  if (!listEl) return;

  if (!state.cases.length) {
    listEl.innerHTML = `<p class="muted" style="font-size:0.83rem;">No hay causas civiles cargadas todavía. Tocá <strong>＋ Nueva Causa / Reclamo</strong> o creala directo desde el Chat Civil.</p>`;
    return;
  }

  listEl.innerHTML = state.cases
    .map(
      (c) => `
    <div class="case-card-item ${state.activeCaseId === c.id ? "active" : ""}" data-id="${c.id}">
      <h4>${esc(c.caratula)}</h4>
      <div class="muted" style="font-size:0.77rem;">${esc(c.expediente_num || "Sin N° exp.")} · ${esc(c.juzgado || c.aseguradora || "Sin juzgado")}</div>
      <div class="case-meta-pills">
        <span class="pill pill-gold">${esc(c.jurisdiction)}</span>
        <span class="pill pill-blue">${esc(c.process_type.replaceAll("_", " "))}</span>
        ${c.monto_reclamado > 0 ? `<span class="pill pill-green">${esc(fmtMoney(c.monto_reclamado))}</span>` : ""}
      </div>
    </div>
  `
    )
    .join("");

  listEl.querySelectorAll(".case-card-item").forEach((el) => {
    el.addEventListener("click", () => openCaseRoadmap(Number(el.dataset.id)));
  });

  if (selectCaseId) {
    await openCaseRoadmap(selectCaseId);
  } else if (state.activeCaseId && state.cases.some((c) => c.id === state.activeCaseId)) {
    await openCaseRoadmap(state.activeCaseId);
  }
}

export async function openCaseRoadmap(caseId) {
  state.activeCaseId = caseId;
  document.querySelectorAll(".case-card-item").forEach((el) => {
    el.classList.toggle("active", Number(el.dataset.id) === caseId);
  });

  const panel = document.getElementById("case-roadmap-panel");
  panel.innerHTML = `<div class="card"><p class="muted">Generando hoja de ruta civil y semáforos...</p></div>`;

  try {
    const rm = await apiGet(`/api/cases/${caseId}/roadmap`);
    const c = rm.case;
    const node = rm.current_node;
    const sem = rm.prescription_and_caducidad;
    const lib = rm.library_recommendations || {};

    const pCls = sem.semaforo === "rojo" ? "alert-danger" : sem.semaforo === "amarillo" ? "alert-warn" : "alert-ok";
    const cad = sem.caducidad_instancia;
    const cadCls = cad ? (cad.semaforo === "rojo" ? "alert-danger" : cad.semaforo === "amarillo" ? "alert-warn" : "alert-ok") : "alert-ok";

    panel.innerHTML = `
      <div class="roadmap-grid">
        <div class="card">
          <div style="display:flex;justify-content:space-between;align-items:flex-start;gap:10px;flex-wrap:wrap;">
            <div>
              <h2 style="font-size:1.18rem;">${esc(c.caratula)}</h2>
              <div class="muted" style="font-size:0.83rem;margin-top:3px;">
                ${esc(c.expediente_num || "S/N")} · ${esc(c.juzgado || "Juzgado a definir")} · <strong>${esc(c.jurisdiction)}</strong> · Rol: <strong>${esc(c.role)}</strong>
              </div>
              <div style="display:flex;gap:6px;flex-wrap:wrap;margin-top:8px;">
                ${c.monto_reclamado > 0 ? `<span class="pill pill-green">💰 ${esc(fmtMoney(c.monto_reclamado))}</span>` : ""}
                ${c.aseguradora ? `<span class="pill pill-gold">🛡 ${esc(c.aseguradora)} ${c.poliza_siniestro ? `(${esc(c.poliza_siniestro)})` : ""}</span>` : ""}
                ${c.mediador ? `<span class="pill pill-blue">🤝 Mediador: ${esc(c.mediador)}</span>` : ""}
              </div>
            </div>
            <div style="display:flex;gap:6px;">
              <button class="btn btn-sm btn-primary" id="btn-rm-map">🗺 Ver en Mapa</button>
              <button class="btn btn-sm" id="btn-rm-edit">✏ Editar</button>
              <button class="btn btn-sm btn-danger" id="btn-rm-del">🗑</button>
            </div>
          </div>

          <div class="form-grid-2" style="margin-top:12px;">
            <div class="alert-box ${pCls}">
              <strong>⏳ Semáforo Prescripción: ${esc(sem.estado)}</strong><br/>
              Vto.: <strong>${esc(sem.vencimiento_con_suspensiones)}</strong> (${sem.dias_restantes} días) · ${esc(sem.norma)}
            </div>
            <div class="alert-box ${cadCls}">
              ${
                cad
                  ? `<strong>⏱ Semáforo Caducidad (${esc(cad.jurisdiction)}): ${esc(cad.estado)}</strong><br/>
                     Último impulso: ${esc(cad.fecha_ultimo_impulso)} · Vto. (${cad.meses_plazo}m): <strong>${esc(cad.vencimiento_estimado)}</strong> (${cad.dias_restantes}d)<br/>
                     <span class="muted">${esc(cad.norma)}</span>`
                  : `<strong>⏱ Caducidad de Instancia:</strong> Editá la causa y cargá la <em>Fecha de último impulso útil</em> para activar el semáforo.`
              }
            </div>
          </div>
        </div>

        <div class="card">
          <div class="card-title">📍 Etapa Actual: ${esc(node.title)}</div>
          <div class="deadline-alert"><strong>Plazos:</strong> ${esc(node.deadlines)}</div>
          <div class="next-steps-row" style="margin-top:10px;">
            ${(rm.next_steps || [])
              .map(
                (ns) => `
              <div class="next-step-card">
                <span class="pill pill-gold">${esc(ns.branch_label)}</span>
                <strong style="display:block;margin:6px 0 4px;">${esc(ns.title)}</strong>
                <div class="muted" style="font-size:0.76rem;">${esc(ns.deadlines)}</div>
                <button class="btn btn-sm btn-primary btn-advance-stage" data-stage="${esc(ns.stage_id)}" style="margin-top:8px;">Avanzar aquí ➤</button>
              </div>
            `
              )
              .join("")}
          </div>
        </div>

        <div class="card">
          <div class="card-title">📚 Doctrina y Modelos de TU Biblioteca para esta Causa</div>
          ${[...(lib.doctrina || []).slice(0, 4), ...(lib.modelos || []).slice(0, 3)]
            .map(
              (it) => `
            <div class="lib-mini-card">
              <strong>${esc(it.title)} <span class="pill pill-blue">Pág. ${it.page_number}</span></strong>
              <div style="font-size:0.79rem;margin-top:4px;">${it.snippet || ""}</div>
              <div class="lib-mini-actions">
                <button class="btn btn-sm btn-primary rm-open-doc" data-doc="${it.document_id}" data-page="${it.page_number}">👁 Abrir PDF</button>
                <button class="btn btn-sm btn-gold rm-cite-doc" data-title="${esc(it.title)}" data-page="${it.page_number}" data-path="${esc(it.file_path)}" data-excerpt="${esc((it.snippet || "").replace(/<[^>]+>/g, ""))}">📌 + Citar</button>
              </div>
            </div>
          `
            )
            .join("") || '<p class="muted">Sin coincidencias indexadas aún.</p>'}
        </div>
      </div>
    `;

    document.getElementById("btn-rm-map")?.addEventListener("click", () => {
      state.currentMapId = c.process_type;
      window.switchAppView("map");
      loadProcessMap(c.process_type, c.current_stage_id);
    });

    document.getElementById("btn-rm-edit")?.addEventListener("click", () => openCaseModal(c));
    document.getElementById("btn-rm-del")?.addEventListener("click", async () => {
      if (!confirm(`¿Eliminar la causa "${c.caratula}"?`)) return;
      await apiDelete(`/api/cases/${c.id}`);
      state.activeCaseId = null;
      await loadCasesList();
      panel.innerHTML = `<div class="empty-state card"><p>Causa eliminada.</p></div>`;
      showToast("🗑 Causa eliminada");
    });

    panel.querySelectorAll(".btn-advance-stage").forEach((btn) => {
      btn.addEventListener("click", async () => {
        const updated = { ...c, current_stage_id: btn.dataset.stage, fecha_ultimo_impulso: new Date().toISOString().slice(0, 10) };
        await apiPut(`/api/cases/${c.id}`, updated);
        await loadCasesList(c.id);
        showToast("✅ Etapa procesal actualizada");
      });
    });

    panel.querySelectorAll(".rm-open-doc").forEach((btn) => {
      btn.addEventListener("click", () => openDocumentViewer(Number(btn.dataset.doc), Number(btn.dataset.page)));
    });
    panel.querySelectorAll(".rm-cite-doc").forEach((btn) => {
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
    panel.innerHTML = `<div class="alert-box alert-danger">${esc(err.message)}</div>`;
  }
}

async function openCaseModal(existing = null) {
  document.getElementById("case-modal-title").textContent = existing ? "Editar Causa Civil" : "Nueva Causa / Reclamo Civil";
  document.getElementById("cf-id").value = existing?.id || "";
  document.getElementById("cf-caratula").value = existing?.caratula || "";
  document.getElementById("cf-num").value = existing?.expediente_num || "";
  document.getElementById("cf-jur").value = existing?.jurisdiction || "PBA";
  const proc = existing?.process_type || "danos_perjuicios";
  document.getElementById("cf-proc").value = proc;
  document.getElementById("cf-role").value = existing?.role || "actora";
  document.getElementById("cf-court").value = existing?.juzgado || "";
  document.getElementById("cf-objeto").value = existing?.objeto_demanda || "";
  document.getElementById("cf-monto").value = existing?.monto_reclamado || 0;
  document.getElementById("cf-aseg").value = existing?.aseguradora || "";
  document.getElementById("cf-poliza").value = existing?.poliza_siniestro || "";
  document.getElementById("cf-mediador").value = existing?.mediador || "";
  document.getElementById("cf-fecha-hecho").value = existing?.fecha_hecho || "";
  document.getElementById("cf-fecha-med").value = existing?.fecha_mediacion || "";
  document.getElementById("cf-fecha-imp").value = existing?.fecha_ultimo_impulso || "";
  document.getElementById("cf-cad-tipo").value = existing?.tipo_proceso_caducidad || "ordinario";
  document.getElementById("cf-hechos").value = existing?.hechos_resumen || "";
  document.getElementById("cf-notas").value = existing?.estrategia_notas || "";

  await populateStagesSelect(proc, existing?.current_stage_id || "");
  document.getElementById("case-modal").classList.remove("hidden");
}

export function initCasesModule() {
  document.getElementById("btn-new-case")?.addEventListener("click", () => openCaseModal(null));
  document.getElementById("case-modal-close")?.addEventListener("click", () => document.getElementById("case-modal").classList.add("hidden"));
  document.getElementById("case-modal-cancel")?.addEventListener("click", () => document.getElementById("case-modal").classList.add("hidden"));
  document.getElementById("cf-proc")?.addEventListener("change", (e) => populateStagesSelect(e.target.value));

  document.getElementById("case-form")?.addEventListener("submit", async (e) => {
    e.preventDefault();
    const cid = document.getElementById("cf-id").value;
    const payload = {
      caratula: document.getElementById("cf-caratula").value.trim(),
      expediente_num: document.getElementById("cf-num").value.trim(),
      jurisdiction: document.getElementById("cf-jur").value,
      process_type: document.getElementById("cf-proc").value,
      role: document.getElementById("cf-role").value,
      juzgado: document.getElementById("cf-court").value.trim(),
      objeto_demanda: document.getElementById("cf-objeto").value.trim(),
      monto_reclamado: Number(document.getElementById("cf-monto").value || 0),
      aseguradora: document.getElementById("cf-aseg").value.trim(),
      poliza_siniestro: document.getElementById("cf-poliza").value.trim(),
      mediador: document.getElementById("cf-mediador").value.trim(),
      fecha_hecho: document.getElementById("cf-fecha-hecho").value,
      fecha_mediacion: document.getElementById("cf-fecha-med").value,
      fecha_ultimo_impulso: document.getElementById("cf-fecha-imp").value,
      tipo_proceso_caducidad: document.getElementById("cf-cad-tipo").value,
      current_stage_id: document.getElementById("cf-stage").value,
      hechos_resumen: document.getElementById("cf-hechos").value.trim(),
      estrategia_notas: document.getElementById("cf-notas").value.trim(),
    };
    try {
      const saved = cid ? await apiPut(`/api/cases/${cid}`, payload) : await apiPost("/api/cases", payload);
      document.getElementById("case-modal").classList.add("hidden");
      await loadCasesList(saved.id);
      showToast("💾 Causa civil guardada");
    } catch (err) {
      showToast(err.message);
    }
  });
}
