"""5 Calculadoras Forenses Civiles Reales (Art. 1746 CCCN, Intereses CABA/PBA, Prescripción/Caducidad, Plazos y Honorarios UMA/JUS)."""
from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

# Feriados nacionales fijos de Argentina (MM-DD) + inamovibles más comunes
_FIXED_HOLIDAYS_AR = {
    (1, 1),   # Año Nuevo
    (3, 24),  # Día de la Memoria
    (4, 2),   # Veteranos y Caídos en Malvinas
    (5, 1),   # Día del Trabajador
    (5, 25),  # Revolución de Mayo
    (6, 20),  # Paso a la Inmortalidad Gral. Belgrano
    (7, 9),   # Día de la Independencia
    (12, 8),  # Inmaculada Concepción
    (12, 25), # Navidad
}


def _parse_date(s: str | None) -> date:
    if not s:
        return date.today()
    s = s.strip()
    for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%d-%m-%Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    return date.today()


def _fmt_ar(n: float) -> str:
    return f"$ {n:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def _is_judicial_holiday(d: date, skip_january_feria: bool = True) -> bool:
    if d.weekday() >= 5:  # Sábado / Domingo
        return True
    if (d.month, d.day) in _FIXED_HOLIDAYS_AR:
        return True
    if skip_january_feria and d.month == 1:
        return True
    return False


# =============================================================================
# 1. INCAPACIDAD SOBREVINIENTE (ART. 1746 CCCN): VUOTTO, MÉNDEZ, ACCIARRI + BALTHAZARD
# =============================================================================
def compute_balthazard(secuelas: list[float]) -> dict[str, Any]:
    """Aplica la fórmula de la capacidad restante (Balthazard) a múltiples secuelas incapacitantes."""
    valid = [max(0.0, min(100.0, float(x))) for x in secuelas if float(x) > 0]
    if not valid:
        return {"total_pct": 0.0, "steps": [], "suma_directa_pct": 0.0}
    valid.sort(reverse=True)
    cap_restante = 100.0
    acumulada = 0.0
    steps = []
    for idx, pct in enumerate(valid, start=1):
        aporte = cap_restante * (pct / 100.0)
        acumulada += aporte
        cap_restante -= aporte
        steps.append(
            {
                "orden": idx,
                "secuela_pct": round(pct, 2),
                "aporte_real_pct": round(aporte, 2),
                "capacidad_restante_pct": round(cap_restante, 2),
                "incapacidad_acumulada_pct": round(acumulada, 2),
            }
        )
    return {
        "total_pct": round(min(100.0, acumulada), 2),
        "suma_directa_pct": round(min(100.0, sum(valid)), 2),
        "steps": steps,
    }


def calculate_incapacity_1746(
    edad: int,
    ingreso_mensual: float,
    incapacidad_pct: float = 0.0,
    secuelas: list[float] | None = None,
    incluir_sac: bool = True,
    edad_tope_vuotto: int = 65,
    edad_tope_mendez: int = 75,
    tasa_vuotto: float = 0.06,
    tasa_mendez: float = 0.04,
    tasa_acciarri: float = 0.04,
    crecimiento_anual_acciarri: float = 0.02,
    porcentaje_dano_moral: float = 0.40,
) -> dict[str, Any]:
    """Calcula capital por Incapacidad Sobreviniente (art. 1746 CCCN) mediante Vuotto, Méndez y Acciarri + Balthazard."""
    edad = max(1, min(90, int(edad)))
    ingreso_mensual = max(0.0, float(ingreso_mensual))

    balth = None
    if secuelas and len([x for x in secuelas if float(x) > 0]) > 1:
        balth = compute_balthazard(secuelas)
        pct_efectivo = balth["total_pct"]
    elif secuelas and len([x for x in secuelas if float(x) > 0]) == 1 and incapacidad_pct <= 0:
        pct_efectivo = float([x for x in secuelas if float(x) > 0][0])
    else:
        pct_efectivo = max(0.0, min(100.0, float(incapacidad_pct)))

    frac_inc = pct_efectivo / 100.0
    meses_anio = 13.0 if incluir_sac else 12.0
    ingreso_anual = ingreso_mensual * meses_anio

    # 1) Fórmula VUOTTO (CNAT Sala III, 1978): C = a * (1 - V^n) / i, V = 1/(1+i), n = 65 - edad, i = 6%
    n_vuotto = max(1, edad_tope_vuotto - edad)
    a_vuotto = ingreso_anual * frac_inc
    v_v = 1.0 / (1.0 + tasa_vuotto)
    capital_vuotto = a_vuotto * ((1.0 - (v_v ** n_vuotto)) / tasa_vuotto) if tasa_vuotto > 0 else a_vuotto * n_vuotto

    # 2) Fórmula MÉNDEZ (CNAT Sala III, 2008): edad tope 75, i = 4%, ajuste chance = ingreso * (60 / max(edad, 20)) si edad < 60
    n_mendez = max(1, edad_tope_mendez - edad)
    factor_mendez = (60.0 / max(edad, 18)) if edad < 60 else 1.0
    ingreso_anual_mendez = ingreso_anual * factor_mendez
    a_mendez = ingreso_anual_mendez * frac_inc
    v_m = 1.0 / (1.0 + tasa_mendez)
    capital_mendez = a_mendez * ((1.0 - (v_m ** n_mendez)) / tasa_mendez) if tasa_mendez > 0 else a_mendez * n_mendez

    # 3) Fórmula ACCIARRI (ingresos variables proyectados año a año hasta edad 75 con crecimiento salarial hasta los 55 y estabilización)
    n_acciarri = max(1, edad_tope_mendez - edad)
    capital_acciarri = 0.0
    for t in range(1, n_acciarri + 1):
        edad_t = edad + t
        # Crecimiento real proyectado hasta los 55 años, luego meseta salarial
        anios_crec = max(0, min(edad_t, 55) - min(edad, 55))
        ing_t = ingreso_anual * ((1.0 + crecimiento_anual_acciarri) ** anios_crec)
        flujo_t = ing_t * frac_inc
        capital_acciarri += flujo_t / ((1.0 + tasa_acciarri) ** t)

    dano_moral_ref_mendez = capital_mendez * max(0.0, float(porcentaje_dano_moral))
    dano_moral_ref_acciarri = capital_acciarri * max(0.0, float(porcentaje_dano_moral))

    texto_demanda = (
        f"LIQUIDACIÓN DE INCAPACIDAD SOBREVINIENTE (ART. 1746 CCCN):\n"
        f"- Edad de la víctima al hecho: {edad} años | Ingreso mensual computable: {_fmt_ar(ingreso_mensual)} "
        f"({'13 sueldos/año con SAC' if incluir_sac else '12 meses/año'} = {_fmt_ar(ingreso_anual)} anuales).\n"
        + (
            f"- Incapacidad combinada (Fórmula de Balthazard / Capacidad Restante): {pct_efectivo:.2f}% "
            f"(suma directa: {balth['suma_directa_pct']:.2f}%).\n"
            if balth
            else f"- Porcentaje de incapacidad psicofísica: {pct_efectivo:.2f}%.\n"
        )
        + f"1) Fórmula VUOTTO (i={tasa_vuotto*100:.1f}%, tope {edad_tope_vuotto} años, n={n_vuotto}): {_fmt_ar(capital_vuotto)}\n"
        f"2) Fórmula MÉNDEZ (i={tasa_mendez*100:.1f}%, tope {edad_tope_mendez} años, n={n_mendez}, coef. 60/edad={factor_mendez:.2f}): {_fmt_ar(capital_mendez)}\n"
        f"3) Fórmula ACCIARRI (flujos variables, crec. {crecimiento_anual_acciarri*100:.1f}% hasta 55 años, i={tasa_acciarri*100:.1f}%, tope {edad_tope_mendez}): {_fmt_ar(capital_acciarri)}\n"
        f"- Referencia orientativa Daño Moral (art. 1741 CCCN, {porcentaje_dano_moral*100:.0f}% sobre Méndez): {_fmt_ar(dano_moral_ref_mendez)}\n"
        f"Nota forense: Conforme doctrina CSJN ('Arostegui', Fallos 331:570; 'Ontiveros', Fallos 340:1038; 'Grippo', Fallos 344:2256), las fórmulas matemáticas constituyen una pauta orientativa mínima que debe integrarse con las actividades productivas y económicamente valorables de la víctima (art. 1746 CCCN)."
    )

    return {
        "inputs": {
            "edad": edad,
            "ingreso_mensual": ingreso_mensual,
            "ingreso_anual": round(ingreso_anual, 2),
            "incluir_sac": incluir_sac,
            "incapacidad_efectiva_pct": round(pct_efectivo, 2),
        },
        "balthazard": balth,
        "vuotto": {
            "capital": round(capital_vuotto, 2),
            "capital_fmt": _fmt_ar(capital_vuotto),
            "n_anios": n_vuotto,
            "tasa_pct": round(tasa_vuotto * 100, 2),
            "edad_tope": edad_tope_vuotto,
        },
        "mendez": {
            "capital": round(capital_mendez, 2),
            "capital_fmt": _fmt_ar(capital_mendez),
            "n_anios": n_mendez,
            "tasa_pct": round(tasa_mendez * 100, 2),
            "edad_tope": edad_tope_mendez,
            "factor_chance": round(factor_mendez, 4),
            "dano_moral_ref": round(dano_moral_ref_mendez, 2),
            "dano_moral_ref_fmt": _fmt_ar(dano_moral_ref_mendez),
        },
        "acciarri": {
            "capital": round(capital_acciarri, 2),
            "capital_fmt": _fmt_ar(capital_acciarri),
            "n_anios": n_acciarri,
            "tasa_pct": round(tasa_acciarri * 100, 2),
            "crecimiento_anual_pct": round(crecimiento_anual_acciarri * 100, 2),
            "dano_moral_ref": round(dano_moral_ref_acciarri, 2),
            "dano_moral_ref_fmt": _fmt_ar(dano_moral_ref_acciarri),
        },
        "texto_demanda": texto_demanda,
    }


# =============================================================================
# 2. INTERESES Y ACTUALIZACIÓN JUDICIAL (CABA vs. PBA)
# =============================================================================
def calculate_judicial_interest(
    capital: float,
    fecha_inicio: str,
    fecha_fin: str | None = None,
    metodo: str = "samudio_activa",
    tasa_anual_pct: float | None = None,
    fecha_valuacion: str | None = None,
    coeficiente_actualizacion: float = 1.0,
) -> dict[str, Any]:
    """
    Calcula liquidación judicial CABA vs. PBA:
    - samudio_activa: Tasa Activa BNA (Plenario CNCiv Samudio de Martínez)
    - doble_tasa_activa: 2x Tasa Activa BNA
    - vera_nidera_bip: Tasa Pura 6% anual hasta valuación (SCBA Vera/Nidera) + Tasa Pasiva BIP PBA desde valuación hasta pago
    - barrios_scba: Doctrina SCBA 'Barrios' (C.124.096, 17/04/2024): Capital * Coeficiente Índice (IPC/CER/RIPTE) + Tasa Pura 6% anual
    """
    capital = max(0.0, float(capital))
    d_ini = _parse_date(fecha_inicio)
    d_fin = _parse_date(fecha_fin) if fecha_fin else date.today()
    if d_fin < d_ini:
        d_fin = d_ini
    dias_totales = (d_fin - d_ini).days

    metodo = (metodo or "samudio_activa").strip().lower()
    # Tasas orientativas editables por el abogado según período concreto
    default_rates = {
        "samudio_activa": 48.0,      # TNA orientativa Activa BNA (editable)
        "doble_tasa_activa": 96.0,   # 2x Activa BNA (editable)
        "vera_nidera_bip": 36.0,     # Tasa Pasiva BIP tramo 2 (editable)
        "barrios_scba": 6.0,         # Tasa Pura 6% anual sobre capital actualizado
    }
    tasa_uso = float(tasa_anual_pct) if (tasa_anual_pct is not None and tasa_anual_pct >= 0) else default_rates.get(metodo, 48.0)

    desglose: list[str] = []
    capital_actualizado = capital
    intereses = 0.0
    doctrina_ref = ""

    if metodo == "samudio_activa":
        intereses = capital * (tasa_uso / 100.0) * (dias_totales / 365.0)
        doctrina_ref = "CNCiv en pleno, 'Samudio de Martínez, Ladislaa c/ Transportes Doscientos Setenta S.A.' (20/04/2009) — Tasa Activa cartera general préstamos BNA desde el hecho hasta el efectivo pago (art. 768 inc. c CCCN)."
        desglose.append(f"Tramo único ({d_ini.strftime('%d/%m/%Y')} a {d_fin.strftime('%d/%m/%Y')} — {dias_totales} días): TNA {tasa_uso:.2f}% -> {_fmt_ar(intereses)}")

    elif metodo == "doble_tasa_activa":
        tasa_doble = tasa_uso if tasa_anual_pct is not None else 96.0
        intereses = capital * (tasa_doble / 100.0) * (dias_totales / 365.0)
        doctrina_ref = "Doble Tasa Activa BNA (criterio Salas CNCiv frente a mora prolongada o incumplimiento de sentencia — verificar criterio CSJN 'García, Javier Omar c/ UGOFE', Fallos 346:143)."
        desglose.append(f"Tramo único ({d_ini.strftime('%d/%m/%Y')} a {d_fin.strftime('%d/%m/%Y')} — {dias_totales} días): Doble TNA {tasa_doble:.2f}% -> {_fmt_ar(intereses)}")

    elif metodo == "vera_nidera_bip":
        d_val = _parse_date(fecha_valuacion) if fecha_valuacion else d_fin
        if d_val < d_ini:
            d_val = d_ini
        if d_val > d_fin:
            d_val = d_fin
        dias_tramo1 = (d_val - d_ini).days
        dias_tramo2 = (d_fin - d_val).days
        int1 = capital * 0.06 * (dias_tramo1 / 365.0)
        int2 = capital * (tasa_uso / 100.0) * (dias_tramo2 / 365.0)
        intereses = int1 + int2
        doctrina_ref = "SCBA 'Vera, Juan Carlos' (C.120.536, 18/04/2018) y 'Nidera S.A.' (C.121.134, 03/05/2018): valores actuales llevan tasa pura del 6% anual desde el hecho hasta la valuación y Tasa Pasiva más alta BIP Banco Provincia desde allí hasta el efectivo pago."
        desglose.append(f"Tramo 1 — Tasa Pura 6% anual ({d_ini.strftime('%d/%m/%Y')} a {d_val.strftime('%d/%m/%Y')}, {dias_tramo1} días): {_fmt_ar(int1)}")
        desglose.append(f"Tramo 2 — Tasa Pasiva BIP ({d_val.strftime('%d/%m/%Y')} a {d_fin.strftime('%d/%m/%Y')}, {dias_tramo2} días, TNA {tasa_uso:.2f}%): {_fmt_ar(int2)}")

    elif metodo == "barrios_scba":
        coef = max(1.0, float(coeficiente_actualizacion or 1.0))
        capital_actualizado = capital * coef
        tasa_pura = float(tasa_anual_pct) if (tasa_anual_pct is not None and tasa_anual_pct > 0) else 6.0
        intereses = capital_actualizado * (tasa_pura / 100.0) * (dias_totales / 365.0)
        doctrina_ref = "SCBA 'Barrios, Héctor Francisco c/ Lascano, Sandra Beatriz y otra s/ Daños y Perjuicios' (C.124.096, 17/04/2024): declara inconstitucionalidad sobreviniente del art. 7 Ley 23.928, habilita actualización del capital por índice oficial (IPC/CER/RIPTE) + interés puro del 6% anual."
        desglose.append(f"Capital histórico: {_fmt_ar(capital)} × Coef. índice ({coef:.4f}) = Capital actualizado {_fmt_ar(capital_actualizado)}")
        desglose.append(f"Interés puro ({tasa_pura:.2f}% anual sobre capital actualizado, {dias_totales} días): {_fmt_ar(intereses)}")
    else:
        intereses = capital * (tasa_uso / 100.0) * (dias_totales / 365.0)
        doctrina_ref = "Liquidación por tasa anual simple configurada."
        desglose.append(f"{dias_totales} días al {tasa_uso:.2f}% anual -> {_fmt_ar(intereses)}")

    total = capital_actualizado + intereses
    pct_incremento = ((total / capital) - 1.0) * 100.0 if capital > 0 else 0.0

    return {
        "metodo": metodo,
        "fecha_inicio": d_ini.isoformat(),
        "fecha_fin": d_fin.isoformat(),
        "dias_totales": dias_totales,
        "capital_historico": round(capital, 2),
        "capital_actualizado": round(capital_actualizado, 2),
        "intereses": round(intereses, 2),
        "total": round(total, 2),
        "capital_historico_fmt": _fmt_ar(capital),
        "capital_actualizado_fmt": _fmt_ar(capital_actualizado),
        "intereses_fmt": _fmt_ar(intereses),
        "total_fmt": _fmt_ar(total),
        "incremento_pct": round(pct_incremento, 2),
        "tasa_anual_usada_pct": round(tasa_uso, 2),
        "doctrina_ref": doctrina_ref,
        "desglose": desglose,
        "advertencia": "Verificá siempre la serie diaria oficial exacta del BNA (CABA) o Calculadora SCBA/BIP e INDEC IPC (PBA) antes de practicar planilla definitiva.",
    }


# =============================================================================
# 3. PRESCRIPCIÓN CIVIL, DAÑOS, SEGUROS, FAMILIA Y CADUCIDAD DE INSTANCIA
# =============================================================================
_PRESCRIPTION_RULES: dict[str, dict[str, Any]] = {
    "danos_responsabilidad_civil": {
        "label": "Responsabilidad Civil / Daños y Perjuicios (Tránsito, Mala Praxis)",
        "years": 3,
        "months": 0,
        "norma": "Art. 2561 segundo párrafo CCCN (3 años)",
    },
    "generico_contractual": {
        "label": "Plazo Genérico Civil y Contractual / Cobros",
        "years": 5,
        "months": 0,
        "norma": "Art. 2560 CCCN (5 años)",
    },
    "seguros_ley_17418": {
        "label": "Contrato de Seguro (Asegurado vs. Aseguradora — Ley 17.418)",
        "years": 1,
        "months": 0,
        "norma": "Art. 58 Ley 17.418 (1 año) — Atención: si existe relación de consumo, plantear plazo de 3 o 5 años (arts. 50 LDC y 2560/2561 CCCN; criterio debatido en CSJN/CNCom/SCBA).",
    },
    "consumidor_sanciones_acciones": {
        "label": "Acciones Judiciales de Consumo (LDC + CCCN)",
        "years": 3,
        "months": 0,
        "norma": "Art. 50 Ley 24.240 (texto Ley 26.994 remite a plazos CCCN: 3 años daños art. 2561 / 5 años contractual art. 2560; criterio protectorio art. 1094 CCCN).",
    },
    "compensacion_economica": {
        "label": "Compensación Económica (Divorcio o Cese Unión Convivencial) — CADUCIDAD FATAL",
        "years": 0,
        "months": 6,
        "norma": "Arts. 442 y 525 CCCN — PLAZO DE CADUCIDAD DE 6 MESES (no se suspende ni interrumpe salvo mediación/etapa previa según criterio local; ¡extremar cautela!).",
    },
    "vicios_redhibitorios": {
        "label": "Vicios Redhibitorios / Reclamo por Defectos Ocultos",
        "years": 1,
        "months": 0,
        "norma": "Art. 2564 inc. a) CCCN (1 año desde que el defecto se manifiesta, con tope caducidad art. 1055).",
    },
    "nulidad_relativa": {
        "label": "Acción de Nulidad Relativa / Lesión / Simulación",
        "years": 2,
        "months": 0,
        "norma": "Art. 2562 inc. a) y e) CCCN (2 años).",
    },
    "alimentos_devengados": {
        "label": "Cuotas Alimentarias Devengadas / Prestaciones Periódicas",
        "years": 2,
        "months": 0,
        "norma": "Art. 2562 inc. c) CCCN (2 años por cada cuota devengada; el derecho alimentario en sí es imprescriptible).",
    },
}


def _add_years_months(d: date, years: int, months: int) -> date:
    total_m = d.month - 1 + months + years * 12
    y = d.year + total_m // 12
    m = total_m % 12 + 1
    max_day = [31, 29 if (y % 4 == 0 and (y % 100 != 0 or y % 400 == 0)) else 28, 31, 30, 31, 30, 31, 31, 30, 31, 30, 31][m - 1]
    return date(y, m, min(d.day, max_day))


def calculate_civil_prescription_and_caducidad(
    tipo_accion: str = "danos_responsabilidad_civil",
    fecha_hecho: str = "",
    hubo_interpelacion_cd: bool = False,
    dias_suspension_mediacion: int = 0,
    jurisdiction: str = "PBA",
    fecha_ultimo_impulso: str | None = None,
    tipo_proceso_caducidad: str = "ordinario",
) -> dict[str, Any]:
    """Calcula prescripción civil (con suspensiones arts. 2541/2542 CCCN) y semáforo de caducidad de instancia CABA vs. PBA."""
    rule = _PRESCRIPTION_RULES.get(tipo_accion, _PRESCRIPTION_RULES["danos_responsabilidad_civil"])
    d_hecho = _parse_date(fecha_hecho) if fecha_hecho else date.today()
    today = date.today()

    base_vto = _add_years_months(d_hecho, rule["years"], rule["months"])
    extra_days = 0
    suspension_notes: list[str] = []

    is_caducidad_derecho = (tipo_accion == "compensacion_economica")
    if hubo_interpelacion_cd:
        if is_caducidad_derecho:
            suspension_notes.append("⚠️ Art. 2567 CCCN: la caducidad del art. 442 NO se suspende por carta documento.")
        else:
            extra_days += 183  # 6 meses por única vez (art. 2541 CCCN)
            suspension_notes.append("+6 meses por interpelación fehaciente / Carta Documento (art. 2541 CCCN, por única vez).")

    if dias_suspension_mediacion and int(dias_suspension_mediacion) > 0:
        med_d = int(dias_suspension_mediacion)
        extra_days += med_d + 20  # duración mediación + 20 días corridos desde acta de cierre (art. 2542 CCCN)
        suspension_notes.append(
            f"+{med_d} días de trámite de Mediación Previa + 20 días corridos posteriores al acta de cierre (art. 2542 CCCN)."
        )

    vto_final = base_vto + timedelta(days=extra_days)
    dias_restantes = (vto_final - today).days

    if dias_restantes < 0:
        estado = "PRESCRIPTA / VENCIDA"
        semaforo = "rojo"
    elif dias_restantes <= 90:
        estado = "ALERTA CRÍTICA (< 90 días)"
        semaforo = "amarillo"
    else:
        estado = "VIGENTE"
        semaforo = "verde"

    caducidad_info = None
    if fecha_ultimo_impulso:
        d_imp = _parse_date(fecha_ultimo_impulso)
        tp = (tipo_proceso_caducidad or "ordinario").lower()
        jur = (jurisdiction or "PBA").upper()
        if "CABA" in jur or "NACION" in jur or "CPCCN" in jur:
            meses_cad = 6 if tp == "ordinario" else 3
            norma_cad = f"Art. 310 CPCCN ({meses_cad} meses — SIN intimación previa; se descuenta feria judicial art. 311)."
            intimacion_previa = False
        else:
            meses_cad = 6 if tp == "ordinario" else 3
            norma_cad = f"Arts. 310 y 315 CPCCBA ({meses_cad} meses — CON INTIMACIÓN PREVIA OBLIGATORIA por 5 días por única vez antes de decretar caducidad)."
            intimacion_previa = True

        vto_cad = _add_years_months(d_imp, 0, meses_cad)
        dias_cad = (vto_cad - today).days
        cad_estado = "CADUCIDAD EXPUESTA" if dias_cad < 0 else ("RIESGO PRÓXIMO (< 30 días)" if dias_cad <= 30 else "ACTIVO")
        cad_semaforo = "rojo" if dias_cad < 0 else ("amarillo" if dias_cad <= 30 else "verde")
        caducidad_info = {
            "jurisdiction": jur,
            "tipo_proceso": tp,
            "meses_plazo": meses_cad,
            "fecha_ultimo_impulso": d_imp.isoformat(),
            "vencimiento_estimado": vto_cad.isoformat(),
            "dias_restantes": dias_cad,
            "estado": cad_estado,
            "semaforo": cad_semaforo,
            "intimacion_previa_obligatoria": intimacion_previa,
            "norma": norma_cad,
        }

    return {
        "tipo_accion": tipo_accion,
        "label": rule["label"],
        "norma": rule["norma"],
        "fecha_hecho": d_hecho.isoformat(),
        "vencimiento_base": base_vto.isoformat(),
        "vencimiento_con_suspensiones": vto_final.isoformat(),
        "dias_restantes": dias_restantes,
        "estado": estado,
        "semaforo": semaforo,
        "suspensiones_aplicadas": suspension_notes,
        "caducidad_instancia": caducidad_info,
    }


# =============================================================================
# 4. PLAZOS PROCESALES CIVILES (CPCCN y CPCCBA) + CARGO DE GRACIA
# =============================================================================
def calculate_civil_deadline(
    start_date: str,
    days: int,
    mode: str = "habiles",
    jurisdiction: str = "PBA",
    skip_january_feria: bool = True,
) -> dict[str, Any]:
    """Calcula vencimiento de plazo procesal civil (CPCCN o CPCCBA) + Cargo de Gracia (2 hs CABA/Nación vs. 4 hs PBA)."""
    d_start = _parse_date(start_date)
    days = max(1, min(365, int(days)))
    jur = (jurisdiction or "PBA").upper()
    mode = (mode or "habiles").lower()

    cur = d_start
    if mode == "corridos":
        cur = d_start + timedelta(days=days)
        while _is_judicial_holiday(cur, skip_january_feria=skip_january_feria):
            cur += timedelta(days=1)
    else:
        counted = 0
        while counted < days:
            cur += timedelta(days=1)
            if not _is_judicial_holiday(cur, skip_january_feria=skip_january_feria):
                counted += 1

    # Día siguiente hábil para Cargo de Gracia
    grace_day = cur + timedelta(days=1)
    while _is_judicial_holiday(grace_day, skip_january_feria=skip_january_feria):
        grace_day += timedelta(days=1)

    if "CABA" in jur or "NACION" in jur or "CPCCN" in jur:
        grace_text = f"{grace_day.strftime('%d/%m/%Y')} hasta las 09:30 hs (2 primeras horas hábiles — Art. 124 CPCCN)"
        norma_gracia = "Art. 124 tercer párrafo CPCCN (2 primeras horas del día hábil inmediato siguiente)."
    else:
        grace_text = f"{grace_day.strftime('%d/%m/%Y')} hasta las 12:00 hs (4 primeras horas hábiles — Art. 124 CPCCBA)"
        norma_gracia = "Art. 124 último párrafo CPCCBA (4 primeras horas hábiles del día hábil inmediato siguiente)."

    return {
        "start_date": d_start.isoformat(),
        "days": days,
        "mode": mode,
        "jurisdiction": jur,
        "due_date": cur.isoformat(),
        "due_date_ar": cur.strftime("%d/%m/%Y"),
        "grace_date": grace_day.isoformat(),
        "grace_deadline": grace_text,
        "norma": norma_gracia,
        "nota": "No incluye feriados puente/locales departamentales ni feria judicial de invierno de julio (verificar calendario SCBA/CSJN del año en curso).",
    }


# =============================================================================
# 5. HONORARIOS PROFESIONALES: LEY 27.423 (UMA NACIÓN) Y LEY 14.967 (JUS PBA)
# =============================================================================
def calculate_civil_fees(
    base_regulatoria: float,
    jurisdiction: str = "PBA",
    valor_unidad: float | None = None,
    etapas_cumplidas: int = 3,
    etapas_totales: int = 3,
    tipo_proceso: str = "ordinario",
    caracter: str = "ganador",
) -> dict[str, Any]:
    """Calcula escala orientativa de honorarios profesionales Ley 14.967 PBA (JUS) y Ley 27.423 Nación (UMA) por etapas."""
    base = max(0.0, float(base_regulatoria))
    jur = (jurisdiction or "PBA").upper()
    etapas_totales = max(1, min(3, int(etapas_totales)))
    etapas_cumplidas = max(1, min(etapas_totales, int(etapas_cumplidas)))
    frac_etapas = etapas_cumplidas / etapas_totales
    is_caba = ("CABA" in jur or "NACION" in jur or "27423" in jur or "UMA" in jur)

    # Valores de referencia editables por el abogado (siempre modificables en UI)
    unit_name = "UMA" if is_caba else "JUS"
    unit_val = float(valor_unidad) if (valor_unidad and float(valor_unidad) > 0) else (66436.0 if is_caba else 38500.0)
    base_en_unidades = base / unit_val if unit_val > 0 else 0.0

    if is_caba:
        # Ley 27.423 art. 21 — Escala progresiva orientativa por tramos de UMA
        if base_en_unidades <= 15:
            min_pct, max_pct = 22.0, 33.0
        elif base_en_unidades <= 45:
            min_pct, max_pct = 20.0, 26.0
        elif base_en_unidades <= 90:
            min_pct, max_pct = 18.0, 24.0
        elif base_en_unidades <= 150:
            min_pct, max_pct = 17.0, 22.0
        elif base_en_unidades <= 450:
            min_pct, max_pct = 15.0, 20.0
        elif base_en_unidades <= 750:
            min_pct, max_pct = 13.0, 17.0
        else:
            min_pct, max_pct = 12.0, 15.0
        min_units_floor = 10.0 if tipo_proceso == "ordinario" else 6.0
        norma = "Ley 27.423 (art. 21 escala en UMA, art. 29 división en 3 etapas ordinario / 2 etapas ejecutivo-sucesorio art. 35, art. 58 mínimos)."
        aportes_info = "En CABA/Nación no rige el adicional del 10%+10% de Caja PBA (verificar bono ley y situación IVA del letrado)."
        aportes_cliente_pct = 0.0
    else:
        # Ley 14.967 PBA — art. 21: 10% a 25% (sucesiones art. 35: 6% a 20% sobre acervo ganancial/propio)
        if tipo_proceso == "sucesorio":
            min_pct, max_pct = 6.0, 20.0
            norma = "Ley 14.967 PBA (art. 35 procesos sucesorios: 6% a 20% sobre el valor real de los bienes transmitidos; art. 28 inc. c: 3 etapas)."
        elif tipo_proceso == "ejecutivo":
            min_pct, max_pct = 10.0, 25.0
            norma = "Ley 14.967 PBA (arts. 21 y 34 procesos ejecutivos: escala del 10% al 25%, reducción si no hubo excepciones; 2 etapas)."
        else:
            min_pct, max_pct = 10.0, 25.0
            norma = "Ley 14.967 PBA (art. 21: 10% a 25% de la base regulatoria; art. 22 mínimo 7 JUS; art. 28 división en 3 etapas)."
        min_units_floor = 7.0
        aportes_info = "Ley 6716 PBA (art. 12 inc. a): +10% de aportes previsionales a cargo del obligado al pago (+10% retenido al letrado; 5% en sucesiones voluntarias)."
        aportes_cliente_pct = 0.05 if tipo_proceso == "sucesorio" else 0.10

    # Ajuste si actuó por parte vencida (reducción orientativa art. 21/26)
    if caracter == "vencido":
        min_pct *= 0.70
        max_pct *= 0.70

    hon_min = max(base * (min_pct / 100.0) * frac_etapas, min_units_floor * unit_val * frac_etapas)
    hon_max = max(base * (max_pct / 100.0) * frac_etapas, hon_min)
    hon_med = (hon_min + hon_max) / 2.0

    return {
        "jurisdiction": "CABA_NACION" if is_caba else "PBA",
        "unit_name": unit_name,
        "unit_value": unit_val,
        "base_regulatoria": round(base, 2),
        "base_regulatoria_fmt": _fmt_ar(base),
        "base_en_unidades": round(base_en_unidades, 2),
        "etapas": f"{etapas_cumplidas}/{etapas_totales}",
        "tipo_proceso": tipo_proceso,
        "escala_pct": f"{min_pct:.1f}% a {max_pct:.1f}%",
        "honorario_min": round(hon_min, 2),
        "honorario_med": round(hon_med, 2),
        "honorario_max": round(hon_max, 2),
        "honorario_min_fmt": _fmt_ar(hon_min),
        "honorario_med_fmt": _fmt_ar(hon_med),
        "honorario_max_fmt": _fmt_ar(hon_max),
        "unidades_min": round(hon_min / unit_val, 2) if unit_val else 0.0,
        "unidades_med": round(hon_med / unit_val, 2) if unit_val else 0.0,
        "unidades_max": round(hon_max / unit_val, 2) if unit_val else 0.0,
        "aportes_ley_6716_med": round(hon_med * aportes_cliente_pct, 2),
        "aportes_ley_6716_med_fmt": _fmt_ar(hon_med * aportes_cliente_pct),
        "aportes_info": aportes_info,
        "norma": norma,
        "nota": f"Actualizá el valor vigente del {unit_name} (Acordada CSJN / SCBA) en el casillero superior para obtener el cálculo exacto al día de hoy.",
    }
