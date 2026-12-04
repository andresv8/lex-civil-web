// Módulo de las 5 Calculadoras Forenses Civiles Reales
import { apiPost, esc, showToast } from "./api.js";

let lastDemandaText = "";

export function initCalculatorsModule() {
  const todayIso = new Date().toISOString().slice(0, 10);
  const c2fin = document.getElementById("c2-fin");
  const c4start = document.getElementById("c4-start");
  if (c2fin && !c2fin.value) c2fin.value = todayIso;
  if (c4start && !c4start.value) c4start.value = todayIso;

  // Tabs switcher
  document.querySelectorAll("#calc-tabs .jur-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      const target = tab.dataset.calc;
      document.querySelectorAll("#calc-tabs .jur-tab").forEach((b) => b.classList.toggle("active", b === tab));
      document.querySelectorAll(".calc-pane").forEach((p) => p.classList.toggle("hidden", p.id !== `calc-pane-${target}`));
    });
  });

  // Auto-update unit reference value when changing jurisdiction in Fees calc
  document.getElementById("c5-jur")?.addEventListener("change", (e) => {
    const unitInp = document.getElementById("c5-unit");
    if (unitInp) unitInp.value = e.target.value === "CABA_NACION" ? "66436" : "38500";
  });

  // 1) Incapacidad Art. 1746 CCCN
  document.getElementById("btn-run-c1")?.addEventListener("click", async () => {
    const secStr = document.getElementById("c1-secuelas").value.trim();
    const secuelas = secStr
      ? secStr
          .split(/[,;+\s]+/)
          .map((x) => Number(x.replace(",", ".")))
          .filter((x) => !Number.isNaN(x) && x > 0)
      : null;

    try {
      const res = await apiPost("/api/calc/incapacity", {
        edad: Number(document.getElementById("c1-edad").value),
        ingreso_mensual: Number(document.getElementById("c1-ingreso").value),
        incapacidad_pct: Number(document.getElementById("c1-inc").value),
        secuelas,
        incluir_sac: document.getElementById("c1-sac").checked,
        porcentaje_dano_moral: Number(document.getElementById("c1-moral").value) / 100.0,
      });
      lastDemandaText = res.texto_demanda || "";
      document.getElementById("btn-copy-c1")?.classList.remove("hidden");

      const balthHtml = res.balthazard
        ? `<div class="alert-box alert-ok" style="margin-top:10px;">
            <strong>Fórmula de Balthazard (Capacidad Restante):</strong> Incapacidad combinada = <strong>${res.balthazard.total_pct}%</strong> (suma directa: ${res.balthazard.suma_directa_pct}%).
          </div>`
        : "";

      document.getElementById("res-c1").innerHTML = `
        ${balthHtml}
        <div class="calc-grid-cards">
          <div class="calc-metric">
            <div class="lbl">Fórmula VUOTTO (6%, tope 65)</div>
            <div class="val">${esc(res.vuotto.capital_fmt)}</div>
            <div class="muted" style="font-size:0.75rem;">n = ${res.vuotto.n_anios} años</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Fórmula MÉNDEZ (4%, tope 75)</div>
            <div class="val" style="color:var(--gold);">${esc(res.mendez.capital_fmt)}</div>
            <div class="muted" style="font-size:0.75rem;">n = ${res.mendez.n_anios} años · Coef. 60/edad: ${res.mendez.factor_chance}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Fórmula ACCIARRI (Variables)</div>
            <div class="val">${esc(res.acciarri.capital_fmt)}</div>
            <div class="muted" style="font-size:0.75rem;">Crecimiento ${res.acciarri.crecimiento_anual_pct}% hasta 55 años</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Ref. Daño Moral (Art. 1741)</div>
            <div class="val" style="color:#38bdf8;">${esc(res.mendez.dano_moral_ref_fmt)}</div>
            <div class="muted" style="font-size:0.75rem;">Sobre base Méndez</div>
          </div>
        </div>
        <pre class="calc-pre">${esc(res.texto_demanda)}</pre>
      `;
    } catch (err) {
      showToast(err.message);
    }
  });

  document.getElementById("btn-copy-c1")?.addEventListener("click", async () => {
    if (!lastDemandaText) return;
    await navigator.clipboard.writeText(lastDemandaText).catch(() => {});
    showToast("📋 Liquidación Art. 1746 copiada lista para la demanda");
  });

  // 2) Intereses CABA vs. PBA
  document.getElementById("btn-run-c2")?.addEventListener("click", async () => {
    const tasaRaw = document.getElementById("c2-tasa").value.trim();
    try {
      const res = await apiPost("/api/calc/interest", {
        capital: Number(document.getElementById("c2-capital").value),
        fecha_inicio: document.getElementById("c2-inicio").value,
        fecha_fin: document.getElementById("c2-fin").value || null,
        metodo: document.getElementById("c2-metodo").value,
        tasa_anual_pct: tasaRaw !== "" ? Number(tasaRaw) : null,
        fecha_valuacion: document.getElementById("c2-val").value || null,
        coeficiente_actualizacion: Number(document.getElementById("c2-coef").value || 1.0),
      });
      document.getElementById("res-c2").innerHTML = `
        <div class="calc-grid-cards">
          <div class="calc-metric">
            <div class="lbl">Capital Histórico</div>
            <div class="val" style="color:var(--text);">${esc(res.capital_historico_fmt)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Capital Actualizado</div>
            <div class="val">${esc(res.capital_actualizado_fmt)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Intereses (${res.dias_totales} días)</div>
            <div class="val" style="color:#38bdf8;">${esc(res.intereses_fmt)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">TOTAL LIQUIDADO (+${res.incremento_pct}%)</div>
            <div class="val" style="color:var(--gold);">${esc(res.total_fmt)}</div>
          </div>
        </div>
        <div class="alert-box alert-ok" style="margin-top:12px;">
          <strong>Base Doctrinal/Jurisprudencial:</strong> ${esc(res.doctrina_ref)}
          <ul style="margin:6px 0 0 18px;">${(res.desglose || []).map((x) => `<li>${esc(x)}</li>`).join("")}</ul>
          <div class="muted" style="margin-top:6px;font-size:0.78rem;">⚠️ ${esc(res.advertencia)}</div>
        </div>
      `;
    } catch (err) {
      showToast(err.message);
    }
  });

  // 3) Prescripción y Caducidad
  document.getElementById("btn-run-c3")?.addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/calc/prescription", {
        tipo_accion: document.getElementById("c3-tipo").value,
        fecha_hecho: document.getElementById("c3-fecha-hecho").value,
        hubo_interpelacion_cd: document.getElementById("c3-cd").checked,
        dias_suspension_mediacion: Number(document.getElementById("c3-med-dias").value || 0),
        jurisdiction: document.getElementById("c3-jur").value,
        fecha_ultimo_impulso: document.getElementById("c3-impulso").value || null,
        tipo_proceso_caducidad: document.getElementById("c3-proc").value,
      });
      const cls = res.semaforo === "rojo" ? "alert-danger" : res.semaforo === "amarillo" ? "alert-warn" : "alert-ok";
      let cadHtml = "";
      if (res.caducidad_instancia) {
        const c = res.caducidad_instancia;
        const cCls = c.semaforo === "rojo" ? "alert-danger" : c.semaforo === "amarillo" ? "alert-warn" : "alert-ok";
        cadHtml = `
          <div class="alert-box ${cCls}" style="margin-top:10px;">
            <strong>⏱ Caducidad de Instancia (${esc(c.jurisdiction)} — ${esc(c.tipo_proceso)}): ${esc(c.estado)}</strong><br/>
            Último impulso: ${esc(c.fecha_ultimo_impulso)} · Vencimiento estimado (${c.meses_plazo} meses): <strong>${esc(c.vencimiento_estimado)}</strong> (${c.dias_restantes} días).<br/>
            <span class="muted">${esc(c.norma)}</span>
          </div>
        `;
      }
      document.getElementById("res-c3").innerHTML = `
        <div class="alert-box ${cls}" style="margin-top:12px;">
          <strong>⏳ Prescripción / Caducidad de Derecho: ${esc(res.estado)}</strong><br/>
          Acción: ${esc(res.label)}<br/>
          Vencimiento base: <strong>${esc(res.vencimiento_base)}</strong> · Con suspensiones: <strong>${esc(res.vencimiento_con_suspensiones)}</strong> (${res.dias_restantes} días restantes)<br/>
          <div class="muted" style="margin-top:4px;">${esc(res.norma)}</div>
          ${(res.suspensiones_aplicadas || []).length ? `<ul style="margin:6px 0 0 18px;">${res.suspensiones_aplicadas.map((s) => `<li>${esc(s)}</li>`).join("")}</ul>` : ""}
        </div>
        ${cadHtml}
      `;
    } catch (err) {
      showToast(err.message);
    }
  });

  // 4) Plazos Procesales Civiles
  document.getElementById("btn-run-c4")?.addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/calc/deadline", {
        start_date: document.getElementById("c4-start").value,
        days: Number(document.getElementById("c4-days").value),
        mode: document.getElementById("c4-mode").value,
        jurisdiction: document.getElementById("c4-jur").value,
        skip_january_feria: document.getElementById("c4-feria").checked,
      });
      document.getElementById("res-c4").innerHTML = `
        <div class="alert-box alert-ok" style="margin-top:12px;">
          <strong>📅 Vencimiento ordinario: ${esc(res.due_date_ar)}</strong><br/>
          <strong>⏰ Cargo de Gracia: ${esc(res.grace_deadline)}</strong><br/>
          <div class="muted" style="margin-top:4px;">${esc(res.norma)}<br/>⚠️ ${esc(res.nota)}</div>
        </div>
      `;
    } catch (err) {
      showToast(err.message);
    }
  });

  // 5) Honorarios Profesionales UMA / JUS
  document.getElementById("btn-run-c5")?.addEventListener("click", async () => {
    try {
      const res = await apiPost("/api/calc/fees", {
        base_regulatoria: Number(document.getElementById("c5-base").value),
        jurisdiction: document.getElementById("c5-jur").value,
        valor_unidad: Number(document.getElementById("c5-unit").value),
        etapas_cumplidas: Number(document.getElementById("c5-et-cum").value),
        etapas_totales: Number(document.getElementById("c5-et-tot").value),
        tipo_proceso: document.getElementById("c5-proc").value,
        caracter: document.getElementById("c5-car").value,
      });
      document.getElementById("res-c5").innerHTML = `
        <div class="calc-grid-cards">
          <div class="calc-metric">
            <div class="lbl">Honorario Mínimo (${esc(res.escala_pct)})</div>
            <div class="val">${esc(res.honorario_min_fmt)}</div>
            <div class="muted">${res.unidades_min} ${esc(res.unit_name)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Honorario Promedio (${esc(res.etapas)} etapas)</div>
            <div class="val" style="color:var(--gold);">${esc(res.honorario_med_fmt)}</div>
            <div class="muted">${res.unidades_med} ${esc(res.unit_name)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Honorario Máximo</div>
            <div class="val">${esc(res.honorario_max_fmt)}</div>
            <div class="muted">${res.unidades_max} ${esc(res.unit_name)}</div>
          </div>
          <div class="calc-metric">
            <div class="lbl">Aportes Previsionales (ref.)</div>
            <div class="val" style="color:#38bdf8;">${esc(res.aportes_ley_6716_med_fmt)}</div>
            <div class="muted">Base: ${res.base_en_unidades} ${esc(res.unit_name)}</div>
          </div>
        </div>
        <div class="alert-box alert-ok" style="margin-top:12px;">
          <strong>Normativa:</strong> ${esc(res.norma)}<br/>
          <strong>Aportes:</strong> ${esc(res.aportes_info)}<br/>
          <span class="muted">${esc(res.nota)}</span>
        </div>
      `;
    } catch (err) {
      showToast(err.message);
    }
  });
}
