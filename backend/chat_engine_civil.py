"""Motor Conversacional Jurídico Civil de LEX CIVIL AR (Memoria Multi-Turno + RAG Diversificado + 5 Calculadoras + LLM opcional 8192 tokens)."""
from __future__ import annotations

import json
import re
import unicodedata
from datetime import date
from typing import Any

import httpx

from .calculators_civil import (
    calculate_civil_deadline,
    calculate_civil_fees,
    calculate_civil_prescription_and_caducidad,
    calculate_incapacity_1746,
    calculate_judicial_interest,
)
from .database import db_session, deserialize_case_row, utc_now
from .legal_ner_civil import extract_legal_entities, fix_cp850_string
from .procedural_knowledge_civil import PROCEDURAL_MAPS, get_process_map
from .real_cases_civil_db import REAL_LEADING_CASES, get_leading_cases_by_ids
from .semantic_index import VECTORS_FILE, hybrid_search

_STOPWORDS = {
    "el", "la", "los", "las", "un", "una", "unos", "unas", "de", "del", "al", "a", "en",
    "por", "para", "con", "sin", "sobre", "entre", "hasta", "desde", "hacia", "que", "quien",
    "como", "donde", "cuando", "cual", "cuales", "mi", "mis", "tu", "tus", "su", "sus",
    "me", "te", "se", "le", "les", "lo", "nos", "yo", "vos", "usted", "ellos", "tengo",
    "tiene", "tener", "hace", "esta", "está", "estan", "están", "este", "esto", "ese", "esa",
    "eso", "fue", "son", "ser", "es", "era", "muy", "mas", "más", "pero", "porque", "si",
    "no", "ya", "todavia", "todavía", "tambien", "también", "todo", "toda", "todos", "todas",
    "algo", "nada", "caso", "causa", "expediente", "biblioteca", "libros", "libro", "doctrina",
    "jurisprudencia", "fallos", "decime", "buscame", "buscar", "armame", "redactame", "haceme",
    "dame", "quiero", "necesito", "puedo", "hacer", "hago", "hay", "puede", "pueden", "debo",
    "favor", "hola", "buenas", "buen", "dia", "día", "tardes", "noches", "che", "mira", "mirá",
    "aca", "acá", "ahi", "ahí", "cliente", "tema", "cuestion", "cuestión", "podes", "podés",
    "ayudame", "ayuda", "ver", "fijate", "decirme", "tras", "luego",
}

_PBA_HINTS = (
    "lomas de zamora", "la plata", "san isidro", "quilmes", "moron", "morón",
    "la matanza", "san martin", "san martín", "avellaneda", "lanus", "lanús", "tigre",
    "mar del plata", "bahia blanca", "bahía blanca", "mercedes", "zarate", "zárate",
    "campana", "junin", "junín", "pergamino", "dolores", "azul", "necochea", "tandil",
    "trenque lauquen", "moreno", "pilar", "escobar", "florencio varela", "berazategui",
    "almirante brown", "esteban echeverria", "ezeiza", "vicente lopez", "provincia de buenos aires",
    "provincia", "pba", "cpccba", "7425", "13.951", "13951", "14.967", "14967", "13.133", "13133",
    "13.928", "13928", "scba", "jus", "barrios", "bip", "consejero de familia", "etapa previa", "ioma",
)

_CABA_HINTS = (
    "caba", "ciudad de buenos aires", "ciudad autónoma", "ciudad autonoma", "capital federal",
    "porteño", "porteña", "cpccn", "17.454", "17454", "26.589", "26589", "27.423", "27423",
    "cnciv", "cncom", "uma", "samudio", "coprec", "nación", "nacion", "justicia nacional",
    "16.986", "16986", "lex 100",
)

# =============================================================================
# ESCENARIOS JURÍDICOS CIVILES CONCRETOS (Modo Local Offline sin genéricos)
# =============================================================================
CIVIL_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "caducidad_instancia",
        "title": "Caducidad de Instancia Civil (CABA CPCCN vs. PBA CPCCBA)",
        "process_type": "danos_perjuicios",
        "patterns": [
            r"caducidad\s+de\s+(?:la\s+)?instancia", r"perenci[oó]n", r"art\.?\s*310\b",
            r"art\.?\s*315\b", r"intimaci[oó]n\s+previa\s+caducidad", r"expediente\s+(?:parado|inactivo|sin\s+movimiento)",
        ],
        "fts_query": '("caducidad de instancia" OR "perencion" OR "art. 310" OR "art. 315") AND (intimacion OR plazo OR impulso OR procesal)',
        "fts_fallback": '"caducidad de instancia" OR perencion',
        "leading_cases": ["aquino"],
        "headline_norms": "**Plazos fatales — CABA (art. 310 CPCCN):** 6 meses (1ª inst.) / 3 meses (2ª inst., incidentes, sumarísimo) **SIN intimación previa** (descuenta feria art. 311). **PBA (arts. 310 y 315 CPCCBA):** 6 meses (ordinario) / 3 meses (sumario, sumarísimo, Cámara) **CON INTIMACIÓN PREVIA OBLIGATORIA por 5 días** (por única vez).",
        "analysis_by_jur": {
            "PBA": (
                "En **PBA (arts. 310 y 315 CPCCBA — reforma Ley 12.357)**, el juez o la contraria **NO pueden decretar caducidad de instancia sin intimar previamente** por única vez a la parte actora para que en **5 días hábiles** manifieste su intención de continuar la acción y produzca actividad procesal útil.\n"
                "- **Estrategia Actora:** Si te intiman del art. 315, dentro de los 5 días no basta un escrito de 'manifiesto voluntad' vacío: debés impulsar efectivamente el trámite (ej. reiterar oficio, pedir audiencia, librar cédula) para purgar la caducidad.\n"
                "- **Estrategia Demandada:** Pedir la intimación del art. 315 apenas se cumplen 3 meses (sumario) o 6 meses (ordinario); si ya se usó la intimación única anterior y vuelve a paralizarse, se decreta la caducidad directa con costas."
            ),
            "CABA_NACION": (
                "En **CABA / Nación (arts. 310 a 318 CPCCN)** NO existe intimación previa: vencidos **6 meses** (1ª instancia) o **3 meses** (Cámara, incidentes, sumarísimo) sin acto impulsorio útil, la demandada puede acusar caducidad directamente (descontando ferias judiciales art. 311).\n"
                "- **Estrategia Actora:** Si venció el plazo y todavía NO la acusaron, producí un acto útil y lográ que el juzgado lo provea y la demandada lo consienta (purga art. 315 CPCCN). Si el expediente estaba pendiente de resolución del juzgado ('a despacho'), no corre caducidad (art. 313 inc. 3).\n"
                "- **Estrategia Demandada:** Acusar caducidad inmediatamente sin consentir ningún acto posterior al vencimiento."
            ),
        },
        "followup_question": "¿Cuál fue la **fecha del último acto impulsorio útil**, en qué **jurisdicción (CABA o PBA)** tramita y si es **ordinario o sumario**?",
    },
    {
        "id": "reclamo_terceros_art56",
        "title": "Reclamo de Terceros ante Aseguradora, Art. 56 Ley 17.418 y Límite de Cobertura",
        "process_type": "reclamo_terceros",
        "patterns": [
            r"reclamo\s+de\s+terceros?", r"aseguradora", r"art\.?\s*56\b", r"art\.?\s*46\b",
            r"art\.?\s*118\b", r"citaci[oó]n\s+en\s+garant[ií]a", r"l[ií]mite\s+de\s+cobertura",
            r"franquicia", r"exclusi[oó]n\s+de\s+cobertura", r"ley\s*17\.?418", r"siniestro",
        ],
        "fts_query": '("citacion en garantia" OR "art. 56" OR "limite de cobertura" OR "ley 17.418" OR "reclamo de terceros") AND (aseguradora OR poliza OR siniestro OR franquicia)',
        "fts_fallback": '"ley 17.418" OR "citacion en garantia" OR aseguradora',
        "leading_cases": ["martinez_boito_scba", "flores_csjn", "buffoni_csjn", "villarreal_csjn"],
        "headline_norms": "**Normas fatales — Ley 17.418:** Denuncia del asegurado: **3 días** (art. 46) · Pronunciamiento de la aseguradora: **30 días corridos** (art. 56, el silencio = **aceptación tácita**) · Citación en garantía: **art. 118** · Prescripción tercero: **3 años** (art. 2561 CCCN) / asegurado: **1 año** (art. 58 Ley 17.418 vs. 3/5 años LDC).",
        "analysis_by_jur": {
            "PBA": (
                "En **PBA**, tenés dos herramientas decisivas frente a las aseguradoras:\n"
                "1. **Actualización del Límite de Cobertura (SCBA *Martínez c/ Boito*, C.119.088):** El tope histórico licuado de la póliza se actualiza al **límite mínimo vigente de la SSN al momento de la valuación/pago**.\n"
                "2. **Actualización del Capital (SCBA *Barrios*, C.124.096, 2024):** Inconstitucionalidad sobreviniente art. 7 Ley 23.928 -> actualización por índice (IPC/CER/RIPTE) + **6% anual**.\n"
                "3. **Control del art. 56 Ley 17.418:** Si la aseguradora opone exclusión (ej. falta de registro/alcoholemia/mora prima), exigir prueba del rechazo fehaciente dentro de los **30 días corridos**."
            ),
            "CABA_NACION": (
                "En **CABA / Nación (CPCCN + CNCiv)**:\n"
                "1. **Citación en garantía (art. 118 Ley 17.418):** Citar siempre en mediación (Ley 26.589) y en demanda al conductor, titular registral y aseguradora.\n"
                "2. **Límite de cobertura:** Oponer actualización al límite SSN vigente (salas CNCiv) frente a la defensa CSJN *Flores c/ Giménez* (Fallos 340:765) y *Buffoni*, y controlar estrictamente el silencio de **30 días del art. 56 Ley 17.418**.\n"
                "3. **Intereses:** Reclamar **Tasa Activa BNA** (Plenario *Samudio*) desde la fecha del hecho (art. 1748 CCCN)."
            ),
        },
        "followup_question": "¿Cuál es la **aseguradora**, la **fecha del siniestro**, si hay **lesionados** y si ya te hicieron oferta o rechazaron cobertura?",
    },
    {
        "id": "danos_transito_1746",
        "title": "Daños y Perjuicios — Accidente de Tránsito / Mala Praxis (Art. 1746 CCCN e Intereses)",
        "process_type": "danos_perjuicios",
        "patterns": [
            r"da[ñn]os\s+y\s+perjuicios", r"accidente\s+de\s+tr[aá]nsito", r"choque", r"colisi[oó]n",
            r"incapacidad\s+sobreviniente", r"art\.?\s*1746\b", r"vuotto", r"m[eé]ndez", r"acciarri",
            r"balthazard", r"mala\s+praxis", r"historia\s+cl[ií]nica", r"da[ñn]o\s+moral", r"samudio", r"barrios",
        ],
        "fts_query": '("incapacidad sobreviniente" OR "1746" OR "dano moral" OR "accidente de transito" OR "mala praxis") AND (formula OR reparacion OR intereses OR pericia)',
        "fts_fallback": '"danos y perjuicios" OR "incapacidad sobreviniente" OR "1746"',
        "leading_cases": ["grippo", "arostegui", "ontiveros", "barrios_scba", "samudio"],
        "headline_norms": "**Normas y plazos exactos:** Prescripción **3 años** (art. 2561 CCCN) · Traslado demanda **15 días** (Ordinario CABA/PBA) / **10 días** (Sumario PBA) · Cuantificación **art. 1746 CCCN** (Méndez/Acciarri + Balthazard) · Intereses **CABA:** Tasa Activa *Samudio* / **PBA:** actualización SCBA *Barrios* (índice + 6% anual).",
        "analysis_by_jur": {
            "PBA": (
                "En **PBA (CPCCBA — trámite Sumario 10 días / Ordinario 15 días + Oralidad Civil)**:\n"
                "1. **Mediación Previa Obligatoria (Ley 13.951):** Suspende prescripción + 20 días corridos (art. 2542 CCCN).\n"
                "2. **Rubros y Fórmulas:** Cuantificar incapacidad sobreviniente (art. 1746 CCCN) con **Méndez / Acciarri** + Balthazard, daño moral (art. 1741), tratamiento psicológico, gastos médicos/traslados, privación de uso y desvalorización venal.\n"
                "3. **Planteos obligatorios en demanda PBA:** Inconstitucionalidad art. 7 Ley 23.928 (doctrina **SCBA *Barrios*** C.124.096) + actualización límite SSN (**SCBA *Martínez c/ Boito***) + BLSG (arts. 78-86 CPCCBA)."
            ),
            "CABA_NACION": (
                "En **CABA / Nación (CPCCN — Ordinario 15 días, toda la prueba con demanda art. 333)**:\n"
                "1. **Mediación Previa (Ley 26.589):** Citar a todos los demandados y a la aseguradora (art. 118 Ley 17.418).\n"
                "2. **Cuantificación art. 1746 CCCN (CSJN *Grippo*, *Ontiveros*, *Arostegui*):** Explicitar cálculo matemático (Méndez/Acciarri) y sumar daño moral, psicológico y gastos.\n"
                "3. **Intereses:** **Tasa Activa BNA** (Plenario CNCiv *Samudio*) desde el hecho (tener presente límite CSJN *García c/ UGOFE* respecto de doble tasa activa)."
            ),
        },
        "followup_question": "¿Querés que calcule ahora la **incapacidad sobreviniente (Vuotto/Méndez/Acciarri)** o que te arme un **borrador de demanda / reclamo**?",
    },
    {
        "id": "sucesiones_dh_tracto",
        "title": "Proceso Sucesorio (Declaratoria de Herederos, Tasa de Justicia y Tracto Abreviado)",
        "process_type": "sucesiones",
        "patterns": [
            r"sucesi[oó]n", r"sucesorio", r"declaratoria\s+de\s+herederos", r"tracto\s+abreviado",
            r"testamento", r"heredero", r"causante", r"edictos\s+sucesor", r"partici[oó]n",
            r"cesi[oó]n\s+de\s+derechos\s+hereditarios", r"leg[ií]tima", r"colaci[oó]n", r"2336",
        ],
        "fts_query": '("sucesion" OR "declaratoria de herederos" OR "tracto abreviado" OR "particion") AND (edictos OR tasa OR competencia OR 2336 OR honorarios)',
        "fts_fallback": 'sucesion OR "declaratoria de herederos" OR "tracto abreviado"',
        "leading_cases": ["sucesiones_fuero_atraccion_csjn", "sucesiones_honorarios_scba"],
        "headline_norms": "**Normas y plazos exactos:** Competencia último domicilio del causante (**art. 2336 CCCN**) · Edictos **CABA:** 1 día BO (art. 2340 CCCN) / **PBA:** 3 días (art. 734 CPCCBA, pedir 1 día por art. 2340) · Citación **30 días corridos** · Tasa Justicia **CABA:** 1,5% / **PBA:** 2,2% + 10% sobretasa.",
        "analysis_by_jur": {
            "PBA": (
                "En **PBA (CPCCBA arts. 724-770 + CCCN)**:\n"
                "1. **Oficios iniciales:** Planilla al Registro de Juicios Universales (SCBA), Registro de Testamentos (Colegio de Escribanos PBA) e IPS/ANSES si corresponde.\n"
                "2. **Tasa, Sobretasa y Honorarios:** Tasa **2,2% + 10% sobretasa** + Declaración Jurada Patrimonial. Base regulatoria art. 35 Ley 14.967 (**6% a 20%** — hacer reserva de estimar valor real si la valuación fiscal ARBA está baja) + aportes Ley 6716.\n"
                "3. **Inscripción o Venta:** Testimonio/Oficio al RPI PBA o autorización de **Tracto Abreviado** (art. 16 Ley 17.801) con escribano designado."
            ),
            "CABA_NACION": (
                "En **CABA / Nación (CPCCN arts. 689-735 + CCCN)**:\n"
                "1. **Oficios iniciales:** Decreto-Ley 3003/56 (Registro Juicios Universales), Colegio de Escribanos CABA y CPACF.\n"
                "2. **Edictos y Tasa:** 1 día en Boletín Oficial (art. 2340 CCCN) -> vencen 30 días -> **Declaratoria de Herederos**. Tasa de Justicia: **1,5%** (inmuebles CABA; Ley 23.898).\n"
                "3. **Inscripción / Tracto:** Certificados dominio/inhibición RPI CABA, honorarios Ley 27.423 (art. 35) y orden de inscripción o **Tracto Abreviado**."
            ),
        },
        "followup_question": "¿El causante tenía último domicilio en **CABA o PBA**, qué **bienes** integran el acervo y si hay acuerdo entre los herederos para **tracto abreviado**?",
    },
    {
        "id": "consumidor_punitivo",
        "title": "Derecho del Consumidor, Justicia Gratuita y Daño Punitivo (Ley 24.240)",
        "process_type": "consumidor",
        "patterns": [
            r"consumidor", r"ley\s*24\.?240", r"da[ñn]o\s+punitivo", r"52\s*bis", r"coprec",
            r"omic", r"phishing", r"estafa\s+bancaria", r"plan\s+de\s+ahorro", r"veraz",
            r"justicia\s+gratuita", r"adduc", r"cl[aá]usula\s+abusiva", r"trato\s+digno",
        ],
        "fts_query": '("dano punitivo" OR "52 bis" OR "defensa del consumidor" OR "24.240" OR "justicia gratuita") AND (consumo OR proveedor OR banco OR trato)',
        "fts_fallback": '"defensa del consumidor" OR "dano punitivo" OR "24.240"',
        "leading_cases": ["adduc_csjn", "machinandiarena_scba", "castelli_scba", "prevencion_bankboston", "mosca_csjn"],
        "headline_norms": "**Normas y plazos exactos:** Trámite **Sumarísimo** (art. 53 LDC: traslado **5 días**, **apelación 3 días hábiles!**) · **Justicia Gratuita automática** (CSJN *ADDUC*, sin tasa ni costas) · **Daño Punitivo art. 52 bis** (hasta 2.100 CBT Hogar 3 INDEC) · Cargas probatorias dinámicas obligatorias.",
        "analysis_by_jur": {
            "DEFAULT": (
                "En **Derecho del Consumidor (Ley 24.240 + CCCN arts. 1092-1122 + Ley 13.133 PBA)**:\n"
                "1. **Escudo procesal:** Invocar desde el inicio el **Beneficio de Justicia Gratuita** (art. 53 LDC y CSJN *ADDUC*, Fallos 344:2835) y exigir las **cargas probatorias dinámicas** (deber del proveedor de aportar logs, contratos y grabaciones).\n"
                "2. **Cautelar inmediata (phishing/bancos/planes de ahorro):** Solicitar prohibición de innovar para suspender débitos, cuotas de créditos fraudulentos o informes negativos en BCRA/Veraz.\n"
                "3. **Daño Punitivo (art. 52 bis LDC):** Fundamentar con fórmula **Irigoyen Testa**, violación al trato digno (art. 8 bis) y precedentes SCBA *Machinandiarena* y *Castelli c/ Banco Galicia*."
            ),
        },
        "followup_question": "¿Se trata de un caso contra un **banco/tarjeta (phishing/Veraz)**, **plan de ahorro**, **prepaga** o **garantía de producto**, y ya cerraron COPREC/OMIC?",
    },
    {
        "id": "familia_alimentos_divorcio",
        "title": "Derecho de Familia: Alimentos, Divorcio y Compensación Económica",
        "process_type": "familia",
        "patterns": [
            r"alimentos", r"cuota\s+alimentaria", r"divorcio", r"compensaci[oó]n\s+econ[oó]mica",
            r"cuidado\s+personal", r"r[eé]gimen\s+de\s+comunicaci[oó]n", r"etapa\s+previa",
            r"consejero\s+de\s+familia", r"art\.?\s*442\b", r"art\.?\s*553\b", r"art\.?\s*544\b",
            r"deudores\s+alimentarios", r"uni[oó]n\s+convivencial", r"violencia\s+familiar",
        ],
        "fts_query": '("alimentos" OR "divorcio" OR "compensacion economica" OR "cuidado personal") AND (544 OR 553 OR 442 OR 660 OR familia)',
        "fts_fallback": 'alimentos OR divorcio OR "compensacion economica"',
        "leading_cases": ["m_g_alimentos_cnciv", "compensacion_caducidad_cnciv", "s_c_interes_superior_csjn"],
        "headline_norms": "**Plazos fatales — Familia:** **Compensación económica: CADUCIDAD FATAL DE 6 MESES CORRIDOS** desde sentencia firme de divorcio (art. 442 CCCN) o cese convivencial (art. 525) · Alimentos retroactivos desde interpelación si se demanda en **6 meses** (art. 669) · Intereses moratorios alimentos: **tasa más alta bancaria** (art. 552 CCCN).",
        "analysis_by_jur": {
            "PBA": (
                "En **PBA (Juzgados de Familia — arts. 827-853 CPCCBA)**:\n"
                "1. **Etapa Previa ante Consejero de Familia:** Obligatoria para alimentos, cuidado y comunicación, pero pedir **Alimentos Provisorios urgentes (art. 544 CCCN)** al Juez en el mismo escrito inicial.\n"
                "2. **Incumplimiento alimentario:** Aplicar art. 553 CCCN (RDAM, prohibición de salida, suspensión de licencia, bloqueo de billeteras, retención directa al empleador art. 551).\n"
                "3. **Divorcio y Compensación:** El desacuerdo sobre convenio regulador no frena la sentencia (art. 438). Controlar el reloj fatal de **6 meses del art. 442 CCCN**."
            ),
            "CABA_NACION": (
                "En **CABA / Nación (Juzgados Nacionales Civil — Familia)**:\n"
                "1. **Mediación Familiar (Ley 26.589):** Obligatoria en alimentos y régimen comunicacional (exceptuada en divorcio y violencia familiar Ley 24.417).\n"
                "2. **Cuantificación:** Invocar valor económico de tareas de cuidado (**art. 660 CCCN**) y Canasta de Crianza INDEC + retención directa de haberes.\n"
                "3. **Compensación económica:** Promover reclamo antes de los **6 meses corridos** desde la sentencia firme de divorcio (art. 442 CCCN)."
            ),
        },
        "followup_question": "¿Es un reclamo de **alimentos/incumplimiento (art. 553)**, **divorcio con bienes** o **compensación económica** (indicar fecha de divorcio/cese)?",
    },
    {
        "id": "desalojo_usucapion",
        "title": "Desalojo (Entrega Anticipada) y Derechos Reales (Usucapión Ley 14.159)",
        "process_type": "desalojo_reales",
        "patterns": [
            r"desalojo", r"locaci[oó]n", r"alquiler", r"entrega\s+anticipada", r"desocupaci[oó]n\s+inmediata",
            r"680\s*bis", r"684\s*bis", r"676\s*bis", r"lanzamiento", r"usucapi[oó]n",
            r"prescripci[oó]n\s+adquisitiva", r"14\.?159", r"reivindicaci[oó]n", r"comodato", r"intruso",
        ],
        "fts_query": '(desalojo OR "entrega anticipada" OR usucapion OR "prescripcion adquisitiva" OR reivindicacion) AND (1222 OR 684 OR 676 OR 14159 OR posesion)',
        "fts_fallback": 'desalojo OR usucapion OR locacion',
        "leading_cases": ["usucapion_prueba_compuesta_scba"],
        "headline_norms": "**Normas y plazos exactos:** Intimación previa falta de pago locación habitacional: **10 días corridos por CD** (art. 1222 CCCN) · Entrega anticipada: **arts. 680 bis / 684 bis CPCCN** (CABA) y **676 bis / 676 ter CPCCBA** (PBA) · Mediación en desalojo: **OPTATIVA** en CABA y PBA · Usucapión: **20 años** + plano mensura + **prueba compuesta** (Ley 14.159).",
        "analysis_by_jur": {
            "DEFAULT": (
                "Ejes forenses en **Desalojo y Derechos Reales**:\n"
                "1. **Desalojo rápido:** Enviar CD intimando por **10 días corridos** (art. 1222 CCCN) si es falta de pago habitacional. No perder meses en mediación (es optativa en desalojo tanto en Ley 26.589 como Ley 13.951!). Apenas se traba la litis, pedir **entrega anticipada** (684 bis CPCCN / 676 ter CPCCBA) con caución real.\n"
                "2. **Usucapión Veinteañal (Ley 14.159 y arts. 1899/1905 CCCN):** Exige **plano de mensura aprobado**, informe de dominio para demandar al titular registral, anotación de litis y **prueba compuesta** (prohibido fundar la sentencia solo en testigos)."
            ),
        },
        "followup_question": "¿Querés iniciar un **desalojo (falta de pago / vencimiento / intrusión)** con entrega anticipada o una **usucapión**?",
    },
    {
        "id": "ejecutivo_cautelares",
        "title": "Procesos Ejecutivos, Pagaré de Consumo y Medidas Cautelares",
        "process_type": "ejecutivo_cautelares",
        "patterns": [
            r"ejecutivo", r"pagar[eé]", r"cheque", r"expensas", r"embargo", r"inhibici[oó]n",
            r"medida\s+cautelar", r"anotaci[oó]n\s+de\s+litis", r"trance\s+y\s+remate",
            r"inhabilidad\s+de\s+t[ií]tulo", r"subasta", r"preparaci[oó]n\s+de\s+la\s+v[ií]a",
        ],
        "fts_query": '("juicio ejecutivo" OR pagare OR "medida cautelar" OR embargo OR "inhabilidad de titulo") AND (544 OR 542 OR 207 OR 36 OR consumo)',
        "fts_fallback": '"juicio ejecutivo" OR embargo OR "medida cautelar"',
        "leading_cases": ["asociacion_mutual_asis_scba", "auton_pagare_cncom"],
        "headline_norms": "**Plazos fatales — Ejecutivo y Cautelares:** Excepciones ejecutivas: **5 días hábiles** (art. 542 CPCCN / 540 CPCCBA) · Caducidad cautelar previa a demanda: **10 días hábiles** (art. 207 CPCCN/CPCCBA) · Pagaré de consumo: control obligatorio **art. 36 LDC** y competencia domicilio del deudor.",
        "analysis_by_jur": {
            "DEFAULT": (
                "En **Procesos Ejecutivos y Cautelares (CPCCN y CPCCBA)**:\n"
                "1. **Control de Pagaré de Consumo:** Por doctrina **SCBA *Asociación Mutual Asís*** y **Plenario CNCom 2011**, si el deudor es consumidor hay que integrar el contrato subyacente cumpliendo el **art. 36 LDC** y demandar en su domicilio real.\n"
                "2. **Cautelares inaudita parte:** Si trabás embargo preventivo o inhibición antes de demandar, recordá iniciar la demanda dentro de los **10 días hábiles** (art. 207) para evitar caducidad.\n"
                "3. **Excepciones (5 días):** Inhabilidad de título, pago documentado, prescripción (3 años pagaré / 1 año cheque rechazado / 2 años expensas) o falsedad."
            ),
        },
        "followup_question": "¿Qué **título** querés ejecutar o defender (pagaré, cheque, expensas, alquileres) y en qué **jurisdicción**?",
    },
    {
        "id": "amparo_salud",
        "title": "Amparo de Salud y Cautelar Innovativa Urgente (Obras Sociales y Prepagas)",
        "process_type": "amparo_salud",
        "patterns": [
            r"amparo", r"obra\s+social", r"prepaga", r"discapacidad", r"24\.?901", r"cud\b",
            r"medicaci[oó]n", r"geriatr[ií]a", r"reafiliaci[oó]n", r"16\.?986", r"13\.?928",
            r"ioma", r"osde", r"swiss\s+medical", r"galeno", r"pami", r"cautelar\s+innovativa",
        ],
        "fts_query": '("amparo de salud" OR "amparo" OR "obra social" OR "prepaga" OR "24.901") AND (cautelar OR discapacidad OR 16986 OR 13928 OR cobertura)',
        "fts_fallback": '"amparo de salud" OR amparo OR prepaga',
        "leading_cases": ["campodonico_csjn", "cambiaso_peres_csjn", "asociacion_benghalensis", "etcheverry_omint", "l_e_h_salud_csjn"],
        "headline_norms": "**PLAZOS CRÍTICOS AMPARO — Nación/Federal (Ley 16.986):** Caducidad **15 días hábiles** (no corre en tracto sucesivo salud) · **Apelación: 48 HORAS fundada** (art. 15). **PBA (Ley 13.928):** Caducidad **30 días hábiles** · **Apelación: 3 DÍAS HÁBILES fundada** (art. 17). Honorarios mínimos: **20 UMA / 20 JUS**.",
        "analysis_by_jur": {
            "DEFAULT": (
                "En **Amparo de Salud (Art. 43 CN + Ley 16.986 Federal / Ley 13.928 PBA + Ley 24.901)**:\n"
                "1. **Competencia:** Prepagas y Obras Sociales Nacionales -> **Fuero Civil y Comercial Federal** (Ley 16.986). IOMA / Provincia -> **Justicia Provincial PBA** (Ley 13.928).\n"
                "2. **Cautelar Innovativa Inaudita Parte (24-72 hs):** Acompañar CD previa (48/72 hs), prescripción médica fundada con urgencia y CUD si hay discapacidad (cobertura 100% — CSJN *Cambiaso Péres* y *Campodónico de Beviacqua*). Pedir habilitación de días y horas.\n"
                "3. **Cumplimiento:** Si la obra social/prepaga demora la cautelar, pedir **astreintes diarias** (art. 804 CCCN) y denuncia por desobediencia (art. 239 CP)."
            ),
        },
        "followup_question": "¿Cuál es la **obra social o prepaga**, qué **prestación/medicación** negaron y si el afiliado cuenta con **CUD**?",
    },
]


def _fold(s: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFD", (s or "").lower()) if unicodedata.category(c) != "Mn")


def _extract_search_keywords(text: str, max_words: int = 8) -> str:
    tokens = re.findall(r"[a-zA-ZáéíóúÁÉÍÓÚñÑ0-9]{3,}", text or "")
    out = []
    seen = set()
    for t in tokens:
        tl = _fold(t)
        if tl in _STOPWORDS or tl in seen:
            continue
        seen.add(tl)
        out.append(t)
        if len(out) >= max_words:
            break
    return " ".join(out)


def _is_ocr_garbage(snippet: str) -> bool:
    s = re.sub(r"<[^>]+>", "", snippet or "").strip()
    if len(s) < 35:
        return True
    alnum = sum(1 for c in s if c.isalnum())
    if alnum / max(len(s), 1) < 0.45:
        return True
    weird = sum(1 for c in s if c in "~`|\\^_{}[]<>§¤")
    return (weird / max(len(s), 1)) > 0.08


# =============================================================================
# PERSISTENCIA HISTORIAL Y CONFIGURACIÓN IA
# =============================================================================
def list_chat_history(limit: int = 80) -> list[dict[str, Any]]:
    with db_session() as conn:
        rows = conn.execute(
            "SELECT * FROM chat_messages ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    msgs = []
    for r in reversed(rows):
        d = dict(r)
        try:
            d["metadata"] = json.loads(d.get("metadata_json") or "{}")
        except Exception:
            d["metadata"] = {}
        msgs.append(d)
    return msgs


def clear_chat_history() -> None:
    with db_session() as conn:
        conn.execute("DELETE FROM chat_messages")


def _save_message(role: str, content: str, metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    now = utc_now()
    meta_json = json.dumps(metadata or {}, ensure_ascii=False)
    with db_session() as conn:
        cur = conn.execute(
            "INSERT INTO chat_messages (role, content, metadata_json, created_at) VALUES (?, ?, ?, ?)",
            (role, content, meta_json, now),
        )
        mid = cur.lastrowid
    return {"id": mid, "role": role, "content": content, "metadata": metadata or {}, "created_at": now}


def get_chat_settings() -> dict[str, Any]:
    defaults = {
        "provider": "offline",
        "api_key": "",
        "model": "gemini-2.5-flash",
        "ollama_url": "http://127.0.0.1:11434",
        "ollama_model": "llama3.1:8b",
    }
    with db_session() as conn:
        rows = conn.execute("SELECT key, value FROM chat_settings").fetchall()
    for r in rows:
        defaults[r["key"]] = r["value"]
    return defaults


def get_chat_settings_public() -> dict[str, Any]:
    s = get_chat_settings()
    key = s.get("api_key") or ""
    masked = (key[:6] + "••••••••" + key[-4:]) if len(key) >= 12 else ("••••" if key else "")
    return {
        "provider": s.get("provider", "offline"),
        "model": s.get("model", "gemini-2.5-flash"),
        "api_key_masked": masked,
        "has_api_key": bool(key),
        "ollama_url": s.get("ollama_url", "http://127.0.0.1:11434"),
        "ollama_model": s.get("ollama_model", "llama3.1:8b"),
    }


def save_chat_settings(payload: dict[str, Any]) -> dict[str, Any]:
    cur = get_chat_settings()
    for k in ("provider", "model", "ollama_url", "ollama_model"):
        if payload.get(k) is not None and str(payload.get(k)).strip() != "":
            cur[k] = str(payload[k]).strip()
    new_key = (payload.get("api_key") or "").strip()
    if new_key and "••••" not in new_key:
        cur["api_key"] = new_key

    with db_session() as conn:
        for k, v in cur.items():
            conn.execute(
                "INSERT INTO chat_settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
                (k, str(v)),
            )
    return get_chat_settings_public()


# =============================================================================
# MEMORIA CONVERSACIONAL MULTI-TURNO Y DETECCIÓN DE CONTEXTO
# =============================================================================
def _build_conversation_context(msg: str, history: list[dict[str, Any]]) -> dict[str, Any]:
    prev_jur = None
    prev_proc = None
    prev_role = None
    prev_stage = None
    prev_user_msgs: list[str] = []

    for h in reversed(history[-8:]):
        meta = h.get("metadata") or {}
        if h.get("role") == "assistant":
            prev_jur = prev_jur or meta.get("jurisdiction")
            prev_proc = prev_proc or meta.get("process_type")
            prev_role = prev_role or meta.get("role")
            prev_stage = prev_stage or meta.get("stage_id")
        elif h.get("role") == "user" and len(prev_user_msgs) < 2:
            prev_user_msgs.append(h.get("content", ""))

    low = msg.lower()
    is_followup = bool(
        prev_user_msgs
        and (
            len(msg) < 130
            or re.search(r"\b(ese|esa|eso|mismo|misma|y si|adem[aá]s|tambi[eé]n|en este caso|para este caso|y en pba|y en caba|ahora|entonces)\b", low)
        )
    )
    combined = (prev_user_msgs[0] + " " + msg) if (is_followup and prev_user_msgs) else msg
    return {
        "combined_text": combined,
        "is_followup": is_followup,
        "prev_jur": prev_jur,
        "prev_proc": prev_proc,
        "prev_role": prev_role,
        "prev_stage_id": prev_stage,
    }


def _detect_jurisdiction(text: str, active_case: dict[str, Any] | None, prev_jur: str | None) -> str:
    low = (text or "").lower()
    if any(h in low for h in _PBA_HINTS):
        return "PBA"
    if any(h in low for h in _CABA_HINTS):
        return "CABA_NACION"
    if active_case and active_case.get("jurisdiction"):
        return active_case["jurisdiction"]
    return prev_jur or "PBA"


def _detect_role(text: str, active_case: dict[str, Any] | None, prev_role: str | None) -> str:
    low = (text or "").lower()
    if any(w in low for w in ("demandada", "demandado", "aseguradora", "citada en garantía", "citada en garantia", "contestar demanda", "contestación")):
        return "demandada"
    if any(w in low for w in ("actora", "actor", "reclamante", "víctima", "victima", "damnificado", "heredero", "consumidor", "amparista")):
        return "actora"
    if active_case and active_case.get("role"):
        return active_case["role"]
    return prev_role or "actora"


def _detect_scenarios(text: str) -> list[dict[str, Any]]:
    scored = []
    for sc in CIVIL_SCENARIOS:
        hits = sum(1 for p in sc["patterns"] if re.search(p, text, re.IGNORECASE))
        if hits > 0:
            scored.append((hits, sc))
    scored.sort(key=lambda x: -x[0])
    return [x[1] for x in scored[:2]]


def _match_best_stage(process_type: str, text: str, fallback_stage_id: str | None = None) -> dict[str, Any] | None:
    pmap = get_process_map(process_type) or get_process_map("danos_perjuicios")
    if not pmap:
        return None
    low = _fold(text)
    best_node = None
    best_score = 0
    for n in pmap["nodes"]:
        tokens = set(re.findall(r"[a-z0-9]{4,}", _fold(n["title"] + " " + n.get("search_terms", ""))))
        score = sum(1 for t in tokens if t in low)
        if score > best_score:
            best_score = score
            best_node = n
    if best_node:
        return best_node
    if fallback_stage_id:
        for n in pmap["nodes"]:
            if n["id"] == fallback_stage_id:
                return n
    return pmap["nodes"][0]


def _search_library_diversified(
    combined_text: str,
    scenarios: list[dict[str, Any]],
    want_only_doctrine: bool = False,
    want_models: bool = False,
    want_own_cases: bool = False,
    limit: int = 7,
) -> list[dict[str, Any]]:
    """RAG diversificado: max_per_doc = 1, deduplicación de snippets, filtra expedientes privados y basura OCR."""
    exclude_private = not want_own_cases
    cat_filter = "modelo_escrito" if want_models else ("doctrina" if want_only_doctrine else None)

    queries: list[str] = []
    if scenarios:
        queries.append(scenarios[0]["fts_query"])
        queries.append(scenarios[0]["fts_fallback"])
    kw = _extract_search_keywords(combined_text, max_words=8)
    if kw:
        queries.append(kw)

    picked: list[dict[str, Any]] = []
    seen_docs: set[int] = set()
    seen_snips: set[str] = set()

    for q in queries:
        if len(picked) >= limit:
            break
        res = hybrid_search(
            query=q,
            mode="hybrid",
            category=cat_filter,
            exclude_private=exclude_private,
            limit=25,
        )
        for hit in res.get("results", []):
            did = int(hit["document_id"])
            if did in seen_docs:
                continue  # max_per_doc = 1 estricto
            if exclude_private and hit.get("is_private_study"):
                continue
            snip_clean = re.sub(r"<[^>]+>", "", hit.get("snippet") or "").strip()
            if _is_ocr_garbage(snip_clean):
                continue
            snip_sig = _fold(snip_clean[:95])
            if snip_sig in seen_snips:
                continue
            seen_docs.add(did)
            seen_snips.add(snip_sig)
            hit_copy = dict(hit)
            hit_copy["title"] = fix_cp850_string(hit_copy.get("title", ""))
            hit_copy["snippet"] = snip_clean[:320]
            picked.append(hit_copy)
            if len(picked) >= limit:
                break

    return picked


# =============================================================================
# INTENTS DIRECTOS (SOLO PROMPTS CORTOS <= 280 CHARS)
# =============================================================================
def _handle_audit_intent() -> tuple[str, dict[str, Any]]:
    with db_session() as conn:
        row = conn.execute(
            """
            SELECT
                COUNT(*) AS total_files,
                SUM(CASE WHEN status='done' THEN 1 ELSE 0 END) AS docs_done,
                SUM(CASE WHEN status='pending' THEN 1 ELSE 0 END) AS docs_pending,
                SUM(CASE WHEN status='duplicate' THEN 1 ELSE 0 END) AS docs_dup,
                SUM(CASE WHEN status='error' THEN 1 ELSE 0 END) AS docs_err,
                COALESCE(SUM(CASE WHEN status='done' THEN total_pages ELSE 0 END), 0) AS total_pages,
                COALESCE(SUM(CASE WHEN status='done' THEN pages_text ELSE 0 END), 0) AS pages_text,
                COALESCE(SUM(CASE WHEN status='done' THEN pages_ocr ELSE 0 END), 0) AS pages_ocr,
                COALESCE(SUM(CASE WHEN status='done' THEN pages_needs_ocr ELSE 0 END), 0) AS pages_needs_ocr,
                COALESCE(SUM(CASE WHEN status='done' THEN total_words ELSE 0 END), 0) AS total_words
            FROM documents
            """
        ).fetchone()
        sem_chunks = conn.execute("SELECT COUNT(*) FROM semantic_chunks").fetchone()[0]

    done = row["docs_done"] or 0
    pending = row["docs_pending"] or 0
    needs_ocr = row["pages_needs_ocr"] or 0
    pct_done = "100% COMPLETO" if (done > 0 and pending == 0 and needs_ocr == 0) else (
        f"Pasada 1 completada — faltan {needs_ocr:,} páginas OCR en Pasada 2" if (done > 0 and pending == 0) else "Pendiente de ingesta"
    )

    reply = (
        f"### 📊 Auditoría de Lectura — LEX CIVIL AR\n"
        f"- **Estado general:** **{pct_done}**\n"
        f"- **Archivos únicos leídos:** `{done:,}` (pendientes: `{pending:,}` · duplicados SHA-256 omitidos: `{row['docs_dup'] or 0:,}` · errores: `{row['docs_err'] or 0:,}`)\n"
        f"- **Páginas totales indexadas:** `{row['total_pages'] or 0:,}` (`{row['pages_text'] or 0:,}` texto nativo · `{row['pages_ocr'] or 0:,}` OCR hechas · **`{needs_ocr:,}` páginas OCR pendientes**)\n"
        f"- **Palabras exactas leídas:** `{row['total_words'] or 0:,}`\n"
        f"- **Índice Semántico IA (`potion-multilingual-128M`):** {'Activo (' + str(sem_chunks) + ' fragmentos vectorizados)' if VECTORS_FILE.exists() else 'Pendiente de construir'}"
    )
    return reply, {
        "intent": "audit",
        "actions": [{"type": "switch_view", "view": "audit", "label": "📊 Abrir Panel de Auditoría 100%"}],
    }


def _handle_create_case_intent(msg: str, ctx: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    jur = _detect_jurisdiction(msg, None, ctx["prev_jur"])
    role = _detect_role(msg, None, ctx["prev_role"])
    scenarios = _detect_scenarios(msg)
    proc_type = scenarios[0]["process_type"] if scenarios else "danos_perjuicios"

    m_car = re.search(r"(?:causa(?:\s+nueva)?|expediente|caso)\s*[:\-]?\s*([^\n,;]+)", msg, re.IGNORECASE)
    caratula = m_car.group(1).strip() if m_car else msg[:75].strip()
    caratula = re.sub(r"\b(?:en\s+pba|en\s+caba|actora|demandada)\b.*$", "", caratula, flags=re.I).strip(" .,-:") or "Causa Civil Nueva"

    m_aseg = re.search(r"(?:aseguradora|compa[ñn][ií]a|seguro)\s*[:\-]?\s*([A-ZÁÉÍÓÚÑa-z0-9\s\.]{3,40})", msg, re.I)
    aseguradora = m_aseg.group(1).strip() if m_aseg else ""

    m_monto = re.search(r"\$\s*([\d\.,]+)", msg)
    monto = 0.0
    if m_monto:
        try:
            monto = float(m_monto.group(1).replace(".", "").replace(",", "."))
        except Exception:
            monto = 0.0

    pmap = get_process_map(proc_type) or get_process_map("danos_perjuicios")
    stage_id = pmap["nodes"][0]["id"] if pmap and pmap["nodes"] else ""
    now = utc_now()

    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO cases (
                caratula, expediente_num, jurisdiction, process_type, role, juzgado,
                objeto_demanda, monto_reclamado, aseguradora, poliza_siniestro, mediador,
                fecha_hecho, fecha_mediacion, fecha_ultimo_impulso, tipo_proceso_caducidad,
                current_stage_id, hechos_resumen, estrategia_notas,
                plazos_json, actos_procesales_json, citas_guardadas_json, created_at, updated_at
            ) VALUES (?, '', ?, ?, ?, '', ?, ?, ?, '', '', ?, '', ?, 'ordinario', ?, ?, '', '[]', '[]', '[]', ?, ?)
            """,
            (
                caratula,
                jur,
                proc_type,
                role,
                pmap["name"] if pmap else proc_type,
                monto,
                aseguradora,
                date.today().isoformat(),
                date.today().isoformat(),
                stage_id,
                msg,
                now,
                now,
            ),
        )
        cid = cur.lastrowid

    reply = (
        f"### 📁 Causa Civil Creada (#{cid})\n"
        f"- **Carátula:** {caratula}\n"
        f"- **Jurisdicción:** `{jur}` | **Proceso:** `{pmap['name'] if pmap else proc_type}` | **Rol:** `{role}`\n"
        + (f"- **Aseguradora:** {aseguradora}\n" if aseguradora else "")
        + (f"- **Monto reclamado:** $ {monto:,.2f}\n" if monto > 0 else "")
        + f"- **Etapa inicial:** {pmap['nodes'][0]['title'] if pmap else ''}\n\n"
        f"Ya quedó guardada en **Mis Causas Reales** con monitoreo de prescripción y caducidad."
    )
    return reply, {
        "intent": "create_case",
        "created_case_id": cid,
        "jurisdiction": jur,
        "process_type": proc_type,
        "actions": [
            {"type": "open_case", "case_id": cid, "label": f"📁 Abrir Causa #{cid}"},
            {"type": "open_map", "process_type": proc_type, "label": "🗺 Ver Mapa Procesal"},
        ],
    }


def _handle_calculator_intent(msg: str, active_case: dict[str, Any] | None, ctx: dict[str, Any]) -> tuple[str, dict[str, Any]] | None:
    low = msg.lower()
    jur = _detect_jurisdiction(msg, active_case, ctx["prev_jur"])

    # 1) Incapacidad Sobreviniente (Art. 1746 CCCN: Vuotto / Méndez / Acciarri)
    if any(k in low for k in ("vuotto", "mendez", "méndez", "acciarri", "1746", "balthazard", "calcula incapacidad", "calcular incapacidad")):
        m_edad = re.search(r"(\d{2})\s*a[ñn]os", low)
        m_pct = re.search(r"(\d+(?:[.,]\d+)?)\s*%", low)
        m_ing = re.search(r"(?:\$|pesos|ingreso\w*|sueldo\w*)\s*\$?\s*([\d\.,]{4,})", low)
        edad = int(m_edad.group(1)) if m_edad else 35
        pct = float(m_pct.group(1).replace(",", ".")) if m_pct else 15.0
        ing = 1_000_000.0
        if m_ing:
            raw = m_ing.group(1).replace(".", "").replace(",", ".")
            try:
                ing = float(raw)
            except Exception:
                pass
        res = calculate_incapacity_1746(edad=edad, ingreso_mensual=ing, incapacidad_pct=pct)
        reply = (
            f"### 🧮 Incapacidad Sobreviniente — Art. 1746 CCCN\n"
            f"Parámetros: **Edad {edad} años** · **Ingreso mensual $ {ing:,.0f}** (con SAC) · **Incapacidad {pct}%**\n\n"
            f"- **Vuotto** (6%, tope 65): **{res['vuotto']['capital_fmt']}**\n"
            f"- **Méndez** (4%, tope 75, ajuste chance): **{res['mendez']['capital_fmt']}**\n"
            f"- **Acciarri** (4%, flujos variables): **{res['acciarri']['capital_fmt']}**\n"
            f"- **Referencia Daño Moral (40% Méndez):** {res['mendez']['dano_moral_ref_fmt']}\n\n"
            f"```text\n{res['texto_demanda']}\n```"
        )
        return reply, {
            "intent": "calculator_incapacity",
            "jurisdiction": jur,
            "actions": [{"type": "switch_view", "view": "calculators", "label": "🧮 Abrir Calculadora 1746 Completa"}],
        }

    # 2) Intereses Judiciales (Samudio / Barrios / Vera-Nidera)
    if re.search(r"\b(calcul\w*|liquid\w*)\b.*\b(inter[eé]s|intereses|samudio|barrios|tasa\s+activa|tasa\s+pasiva)\b", low):
        m_cap = re.search(r"\$\s*([\d\.,]+)", low)
        cap = float(m_cap.group(1).replace(".", "").replace(",", ".")) if m_cap else 5_000_000.0
        m_date = re.search(r"(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})", low)
        f_ini = m_date.group(1) if m_date else "2024-01-15"
        metodo = "barrios_scba" if "barrios" in low else ("vera_nidera_bip" if ("vera" in low or "pasiva" in low) else "samudio_activa")
        res = calculate_judicial_interest(capital=cap, fecha_inicio=f_ini, metodo=metodo, coeficiente_actualizacion=2.2 if metodo == "barrios_scba" else 1.0)
        reply = (
            f"### 💹 Intereses / Actualización Judicial ({metodo.upper()})\n"
            f"- **Período:** {res['fecha_inicio']} al {res['fecha_fin']} (`{res['dias_totales']}` días)\n"
            f"- **Capital histórico:** {res['capital_historico_fmt']} | **Capital actualizado:** {res['capital_actualizado_fmt']}\n"
            f"- **Intereses:** {res['intereses_fmt']} -> **TOTAL: {res['total_fmt']}**\n"
            f"- **Base jurisprudencial:** {res['doctrina_ref']}"
        )
        return reply, {
            "intent": "calculator_interest",
            "jurisdiction": jur,
            "actions": [{"type": "switch_view", "view": "calculators", "label": "🧮 Ajustar en Calculadora de Intereses"}],
        }

    # 3) Plazos Procesales Civiles (días hábiles + cargo de gracia)
    if re.search(r"\b(cu[aá]ndo\s+vence|vencimiento|plazo\s+de\s+\d+\s+d[ií]as|cargo\s+de\s+gracia)\b", low):
        m_days = re.search(r"(\d{1,3})\s*d[ií]as?", low)
        days = int(m_days.group(1)) if m_days else 5
        mode = "corridos" if "corrid" in low else "habiles"
        m_date = re.search(r"(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})", low)
        start = m_date.group(1) if m_date else date.today().isoformat()
        res = calculate_civil_deadline(start_date=start, days=days, mode=mode, jurisdiction=jur)
        reply = (
            f"### 📅 Vencimiento de Plazo Procesal Civil ({jur})\n"
            f"- **Inicio:** {res['start_date']} | **Plazo:** {days} días {mode}\n"
            f"- **Vencimiento ordinario:** **{res['due_date_ar']}**\n"
            f"- **Cargo de Gracia:** **{res['grace_deadline']}**\n"
            f"- **Normativa:** {res['norma']}"
        )
        return reply, {
            "intent": "calculator_deadline",
            "jurisdiction": jur,
            "actions": [{"type": "switch_view", "view": "calculators", "label": "🧮 Abrir Calculadora de Plazos"}],
        }

    # 4) Prescripción Civil / Caducidad
    if re.search(r"\b(prescribi[oó]|prescripci[oó]n|cu[aá]ndo\s+prescribe)\b", low):
        m_date = re.search(r"(\d{1,2}[/-]\d{1,2}[/-]\d{4}|\d{4}-\d{2}-\d{2})", low)
        f_hecho = m_date.group(1) if m_date else "2024-01-10"
        tipo = (
            "compensacion_economica" if "compensaci" in low
            else "seguros_ley_17418" if "seguro" in low
            else "generico_contractual" if ("contrato" in low or "contractual" in low)
            else "danos_responsabilidad_civil"
        )
        res = calculate_civil_prescription_and_caducidad(
            tipo_accion=tipo,
            fecha_hecho=f_hecho,
            hubo_interpelacion_cd=("carta documento" in low or "cd" in low),
            jurisdiction=jur,
        )
        reply = (
            f"### ⏳ Control de Prescripción Civil ({res['estado']})\n"
            f"- **Acción:** {res['label']} ({res['norma']})\n"
            f"- **Fecha inicio:** {res['fecha_hecho']} -> **Vencimiento:** **{res['vencimiento_con_suspensiones']}** (`{res['dias_restantes']}` días)\n"
        )
        return reply, {
            "intent": "calculator_prescription",
            "jurisdiction": jur,
            "actions": [{"type": "switch_view", "view": "calculators", "label": "🧮 Abrir Calculadora de Prescripción y Caducidad"}],
        }

    # 5) Honorarios Profesionales (UMA / JUS)
    if re.search(r"\b(calcul\w*|cu[aá]nto\w*)\b.*\b(honorarios|uma|jus|regulaci[oó]n)\b", low):
        m_base = re.search(r"\$\s*([\d\.,]+)", low)
        base = float(m_base.group(1).replace(".", "").replace(",", ".")) if m_base else 20_000_000.0
        tp = "sucesorio" if "sucesi" in low else ("ejecutivo" if "ejecut" in low else "ordinario")
        res = calculate_civil_fees(base_regulatoria=base, jurisdiction=jur, tipo_proceso=tp)
        reply = (
            f"### 💼 Honorarios Profesionales Orientativos ({res['unit_name']} — {res['jurisdiction']})\n"
            f"- **Base regulatoria:** {res['base_regulatoria_fmt']} (`{res['base_en_unidades']}` {res['unit_name']}) · Escala: **{res['escala_pct']}**\n"
            f"- **Mínimo:** {res['honorario_min_fmt']} (`{res['unidades_min']}` {res['unit_name']})\n"
            f"- **Promedio:** **{res['honorario_med_fmt']}** (`{res['unidades_med']}` {res['unit_name']})\n"
            f"- **Máximo:** {res['honorario_max_fmt']} (`{res['unidades_max']}` {res['unit_name']})\n"
            f"- **Norma:** {res['norma']}"
        )
        return reply, {
            "intent": "calculator_fees",
            "jurisdiction": jur,
            "actions": [{"type": "switch_view", "view": "calculators", "label": "🧮 Ajustar Valor UMA/JUS en Calculadora"}],
        }

    return None


def _handle_draft_intent(msg: str, active_case: dict[str, Any] | None, ctx: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    jur = _detect_jurisdiction(ctx["combined_text"], active_case, ctx["prev_jur"])
    low = msg.lower()

    if "carta documento" in low or re.search(r"\bcd\b", low):
        title = "CARTA DOCUMENTO — INTIMACIÓN FEHACIENTE"
        body = (
            "CARTA DOCUMENTO — INTIMACIÓN FEHACIENTE\n\n"
            "REMITENTE: [NOMBRE Y APELLIDO / DNI / DOMICILIO]\n"
            "DESTINATARIO: [RAZÓN SOCIAL / ASEGURADORA / LOCATARIO / DOMICILIO]\n\n"
            "Por la presente intimo a Ud. en plazo perentorio e improrrogable de [48 HORAS / 10 DÍAS CORRIDOS — art. 1222 CCCN / 5 DÍAS HÁBILES] "
            "a fin de que proceda a [CUMPLIR PRESTACIÓN / ABONAR SUMAS ADEUDADAS / EXPEDIRSE CONFORME ART. 56 LEY 17.418], "
            "bajo expreso apercibimiento de iniciar de inmediato las acciones judiciales pertinentes (mediación previa / demanda judicial / medida cautelar / amparo), "
            "con expresa reserva de reclamar daños y perjuicios, daño moral, daño punitivo (art. 52 bis Ley 24.240), intereses y costas.\n\n"
            "La presente suspende el curso de la prescripción conforme art. 2541 CCCN.\n"
            "QUEDA UD. DEBIDAMENTE NOTIFICADO E INTIMADO."
        )
        proc = "reclamo_terceros"
    elif "sucesi" in low:
        title = f"PROMUEVE SUCESIÓN AB-INTESTATO ({jur})"
        organo = "Sr. Juez en lo Civil y Comercial:" if jur == "PBA" else "Sr. Juez Nacional en lo Civil:"
        body = (
            f"{organo}\n\n"
            "[NOMBRE DEL HEREDERO], por derecho propio, con el patrocinio letrado del Dr./Dra. [LETRADO] (T° ___ F° ___), "
            "constituyendo domicilio procesal y electrónico, a V.S. respetuosamente digo:\n\n"
            "I. OBJETO.\nQue vengo a promover el juicio sucesorio ab-intestato de quien en vida fuera [NOMBRE DEL CAUSANTE], DNI ___, "
            "fallecido el día [FECHA], con último domicilio real en [DOMICILIO] (art. 2336 CCCN).\n\n"
            "II. VÍNCULO Y DOCUMENTAL.\nAcompaño certificado de defunción original y partidas que acreditan el vínculo hereditario.\n\n"
            "III. OFICIOS Y EDICTOS.\nSolicito se declare abierto el proceso sucesorio, se libren oficios al Registro de Juicios Universales y Registro de Testamentos, "
            "y se ordene la publicación de edictos por 1 día en el Boletín Oficial conforme art. 2340 CCCN.\n\n"
            "IV. PETITORIO.\n1) Me tenga por presentado y parte. 2) Declare abierto el sucesorio. 3) Oportunamente dicte Declaratoria de Herederos.\n\nProveer de conformidad,\nSERÁ JUSTICIA."
        )
        proc = "sucesiones"
    elif "amparo" in low:
        title = f"PROMUEVE ACCIÓN DE AMPARO DE SALUD — SOLICITA MEDIDA CAUTELAR INNOVATIVA ({jur})"
        norma_amp = "Ley 13.928 PBA" if jur == "PBA" else "Ley 16.986"
        body = (
            "Sr. Juez Federal / Sr. Juez:\n\n"
            "[NOMBRE DEL AMPARISTA], por derecho propio, con patrocinio letrado, constituyendo domicilio electrónico, a V.S. digo:\n\n"
            f"I. OBJETO.\nPromuevo acción expedita de amparo de salud (art. 43 CN y {norma_amp}) contra [OBRA SOCIAL / PREPAGA], "
            "a fin de que se ordene la cobertura integral al 100% de [MEDICACIÓN / PRESTACIÓN / DISCAPACIDAD LEY 24.901].\n\n"
            "II. MEDIDA CAUTELAR INNOVATIVA URGENTE (INAUDITA PARTE).\nEstando acreditada la verosimilitud del derecho (orden médica fundada + CUD) "
            "y el peligro irreparable en la demora para la vida y salud (CSJN 'Campodónico de Beviacqua', 'Cambiaso Péres', 'L., E. H.'), "
            "solicito cautelar innovativa con habilitación de días y horas y caución juratoria.\n\n"
            "III. RESERVA DEL CASO FEDERAL.\nDejo introducida la cuestión federal (art. 14 Ley 48 y arts. 33 y 75 inc. 22 CN).\n\n"
            "IV. PETITORIO.\n1) Se habiliten días y horas y se decrete la medida cautelar urgente. 2) Se requiera informe circunstanciado. 3) Se haga lugar al amparo con costas.\n\nSERÁ JUSTICIA."
        )
        proc = "amparo_salud"
    elif "reclamo" in low and ("tercero" in low or "aseguradora" in low or "seguro" in low):
        title = "RECLAMO ADMINISTRATIVO DE TERCERO ANTE ASEGURADORA"
        body = (
            "SEÑORES [NOMBRE DE LA ASEGURADORA] — DEPTO. DE SINIESTROS / RECLAMOS DE TERCEROS\n\n"
            "Ref.: Siniestro ocurrido el [FECHA] · Asegurado: [NOMBRE / PATENTE] · Póliza N° [NÚMERO]\n\n"
            "I. OBJETO.\nEn representación de [NOMBRE DEL DAMNIFICADO], formulo reclamo administrativo extrajudicial por los daños materiales y/o lesiones sufridos en el siniestro vial de referencia.\n\n"
            "II. DOCUMENTAL ADJUNTA.\nSe acompañan: DNI, cédula verde/título, registro de conducir, denuncia administrativa, fotografías de daños, presupuestos de taller actualizados, constancias médicas e historia clínica.\n\n"
            "III. LIQUIDACIÓN Y PLAZO.\nSe cuantifica el reclamo en la suma de $[MONTO] (daños materiales, privación de uso, desvalorización venal y/o incapacidad art. 1746 CCCN), "
            "solicitando pronunciamiento y propuesta transaccional seria dentro del plazo de 10 días hábiles, bajo apercibimiento de iniciar Mediación Previa y Demanda Judicial con Citación en Garantía (art. 118 Ley 17.418)."
        )
        proc = "reclamo_terceros"
    else:
        title = f"PROMUEVE DEMANDA DE DAÑOS Y PERJUICIOS — CITA EN GARANTÍA ({jur})"
        organo = "Sr. Juez en lo Civil y Comercial:" if jur == "PBA" else "Sr. Juez Nacional en lo Civil:"
        intereses_txt = (
            "actualización del capital conforme doctrina SCBA 'Barrios' (C.124.096, inconstitucionalidad art. 7 Ley 23.928) + 6% anual, y actualización del límite de cobertura SSN conforme SCBA 'Martínez c/ Boito'"
            if jur == "PBA"
            else "intereses a Tasa Activa cartera general préstamos del Banco de la Nación Argentina (Plenario CNCiv 'Samudio de Martínez') desde la fecha del hecho (art. 1748 CCCN)"
        )
        body = (
            f"{organo}\n\n"
            "[NOMBRE ACTOR], con patrocinio letrado, constituyendo domicilio procesal y electrónico, a V.S. respetuosamente digo:\n\n"
            "I. OBJETO.\nPromuevo formal demanda de daños y perjuicios contra [DEMANDADO/S] y cito en garantía a [ASEGURADORA] (art. 118 Ley 17.418) "
            "por la suma de $[MONTO], y/o lo que en más o en menos resulte de la prueba a producirse, con más intereses y costas.\n\n"
            "II. MEDIACIÓN PREVIA.\nSe acredita el cierre de la instancia de mediación previa obligatoria con el acta que se adjunta.\n\n"
            "III. HECHOS Y RESPONSABILIDAD.\nConforme arts. 1757, 1758 y 1769 CCCN rige la responsabilidad objetiva derivada del riesgo de la cosa.\n\n"
            f"IV. RUBROS E INTERESES.\nIncapacidad sobreviniente (art. 1746 CCCN — CSJN 'Grippo', 'Arostegui', 'Ontiveros'), daño moral (art. 1741), daño psicológico y gastos. "
            f"Se solicita expresamente {intereses_txt}.\n\n"
            "V. PRUEBA.\nDocumental, informativa, testimonial y pericial (médica, psicológica, mecánica y contable con control art. 56 Ley 17.418).\n\n"
            "VI. RESERVA DEL CASO FEDERAL Y PETITORIO.\nSolicito se corra traslado de demanda y oportunamente se dicte sentencia condenatoria con costas.\n\nSERÁ JUSTICIA."
        )
        proc = "danos_perjuicios"

    now = utc_now()
    with db_session() as conn:
        cur = conn.execute(
            """
            INSERT INTO drafts (case_id, title, jurisdiction, process_type, stage_id, body_text, citations_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, '', ?, '[]', ?, ?)
            """,
            (active_case["id"] if active_case else None, title, jur, proc, body, now, now),
        )
        did = cur.lastrowid

    reply = (
        f"### ✍ Borrador Forense Guardado: {title}\n"
        f"```text\n{body}\n```\n"
        f"Podés editarlo en el **Taller de Escritos** o descargarlo directo en **Word (.docx)** con márgenes forenses argentinos:"
    )
    return reply, {
        "intent": "draft",
        "draft_id": did,
        "jurisdiction": jur,
        "process_type": proc,
        "actions": [
            {"type": "export_docx", "draft_id": did, "label": "📄 Descargar Word (.docx) ahora"},
            {"type": "open_draft", "draft_id": did, "label": "✍ Abrir y Editar en Taller"},
        ],
    }


# =============================================================================
# MOTOR IA OPCIONAL (GEMINI / OPENAI / OLLAMA — 8.192 TOKENS, TIMEOUT 120s)
# =============================================================================
async def _call_optional_llm(
    settings: dict[str, Any],
    user_message: str,
    verified_context: str,
    history: list[dict[str, Any]],
) -> str | None:
    provider = (settings.get("provider") or "offline").lower().strip()
    if provider == "offline":
        return None

    system_prompt = (
        "Sos LEX CIVIL AR, abogado senior especialista en Derecho Civil, Comercial, Procesal Civil, Daños y Perjuicios, "
        "Seguros (Ley 17.418), Sucesiones, Familia, Consumidor (Ley 24.240), Reales/Desalojos, Ejecutivos y Amparos de Salud "
        "en CABA/Nación (CPCCN) y Provincia de Buenos Aires (CPCCBA).\n"
        "REGLAS INNEGOCIABLES:\n"
        "1. CERO ALUCINACIONES: citá ÚNICAMENTE leyes vigentes verificadas, los fallos provistos y los extractos reales de la biblioteca del usuario provistos abajo.\n"
        "2. Respondé siempre con precisión forense práctica diferenciando CABA (CPCCN) y PBA (CPCCBA) en plazos, mediación, caducidad, intereses y honorarios.\n"
        "3. Si el usuario pide redactar un escrito o estrategia extensa, entregalo completo, riguroso y estructurado en formato forense argentino."
    )

    recent_turns = []
    for h in history[-6:]:
        recent_turns.append(f"{'USUARIO' if h['role'] == 'user' else 'ASISTENTE'}: {(h.get('content') or '')[:900]}")
    hist_block = "\n".join(recent_turns)

    full_prompt = (
        f"CONTEXTO VERIFICADO (BIBLIOTECA LOCAL + NORMATIVA + PRECEDENTES):\n{verified_context}\n\n"
        + (f"HISTORIAL RECIENTE:\n{hist_block}\n\n" if hist_block else "")
        + f"CONSULTA ACTUAL DEL ABOGADO:\n{user_message}"
    )

    try:
        if provider == "gemini":
            api_key = (settings.get("api_key") or "").strip()
            model = (settings.get("model") or "gemini-2.5-flash").strip()
            if not api_key:
                return None
            url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
            body = {
                "system_instruction": {"parts": [{"text": system_prompt}]},
                "contents": [{"role": "user", "parts": [{"text": full_prompt}]}],
                "generationConfig": {"temperature": 0.2, "maxOutputTokens": 8192},
            }
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(url, json=body)
                r.raise_for_status()
                data = r.json()
            cands = data.get("candidates") or []
            if cands:
                parts = (cands[0].get("content") or {}).get("parts") or []
                txt = "".join(p.get("text", "") for p in parts).strip()
                if txt:
                    return txt

        elif provider == "openai":
            api_key = (settings.get("api_key") or "").strip()
            model = (settings.get("model") or "gpt-4o-mini").strip()
            if not api_key:
                return None
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(
                    "https://api.openai.com/v1/chat/completions",
                    headers={"Authorization": f"Bearer {api_key}"},
                    json={
                        "model": model,
                        "temperature": 0.2,
                        "max_tokens": 8192,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": full_prompt},
                        ],
                    },
                )
                r.raise_for_status()
                data = r.json()
            txt = ((data.get("choices") or [{}])[0].get("message") or {}).get("content", "").strip()
            if txt:
                return txt

        elif provider == "ollama":
            base = (settings.get("ollama_url") or "http://127.0.0.1:11434").rstrip("/")
            model = (settings.get("ollama_model") or "llama3.1:8b").strip()
            async with httpx.AsyncClient(timeout=120.0) as client:
                r = await client.post(
                    f"{base}/api/chat",
                    json={
                        "model": model,
                        "stream": False,
                        "options": {"num_predict": 8192, "temperature": 0.2},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": full_prompt},
                        ],
                    },
                )
                r.raise_for_status()
                data = r.json()
            txt = (data.get("message") or {}).get("content", "").strip()
            if txt:
                return txt
    except Exception:
        return None
    return None


# =============================================================================
# PUNTO DE ENTRADA PRINCIPAL DEL CHAT CIVIL
# =============================================================================
async def process_chat_message(message: str, case_id: int | None = None) -> dict[str, Any]:
    msg = (message or "").strip()
    if not msg:
        raise ValueError("El mensaje no puede estar vacío.")

    active_case = None
    if case_id:
        with db_session() as conn:
            row = conn.execute("SELECT * FROM cases WHERE id = ?", (case_id,)).fetchone()
            if row:
                active_case = deserialize_case_row(row)

    history = list_chat_history(limit=12)
    ctx = _build_conversation_context(msg, history)
    user_saved = _save_message("user", msg, {"case_id": case_id})
    low = msg.lower()

    # REGLA ANTI-ERROR: prompts largos (>280 caracteres) NUNCA disparan calculadoras ni atajos cortos
    is_complex_prompt = len(msg) > 280
    settings = get_chat_settings()
    has_llm = (settings.get("provider") or "offline").lower() != "offline"

    # 1. Auditoría de lectura
    if not is_complex_prompt and any(
        k in low
        for k in (
            "leíste todo", "leiste todo", "leíste toda", "leiste toda", "cuánto leíste", "cuanto leiste",
            "cuantos libros", "cuántos libros", "estado de lectura", "terminó la ingesta", "termino la ingesta",
            "cuánto falta", "cuanto falta", "falta de ocr", "auditoría de lectura", "auditoria de lectura",
        )
    ):
        reply_text, meta = _handle_audit_intent()
        assistant_saved = _save_message("assistant", reply_text, meta)
        return {"user_message": user_saved, "assistant_message": assistant_saved}

    # 2. Crear causa civil desde chat
    if not is_complex_prompt and re.search(
        r"\b(crea(?:me)?|carga(?:me)?|agrega(?:me)?|nueva|nuevo|abr[ií](?:me)?|registra(?:me)?)\s+(?:una\s+|un\s+)?(causa|expediente|caso)\b",
        low,
    ):
        reply_text, meta = _handle_create_case_intent(msg, ctx)
        assistant_saved = _save_message("assistant", reply_text, meta)
        return {"user_message": user_saved, "assistant_message": assistant_saved}

    # 3. Las 5 Calculadoras Civiles
    if not is_complex_prompt:
        calc_res = _handle_calculator_intent(msg, active_case, ctx)
        if calc_res is not None:
            reply_text, meta = calc_res
            assistant_saved = _save_message("assistant", reply_text, meta)
            return {"user_message": user_saved, "assistant_message": assistant_saved}

    # 4. Borrador rápido offline (si no hay LLM conectado y prompt <= 280)
    if not has_llm and not is_complex_prompt and re.search(
        r"\b(arma(?:me)?|redacta(?:me)?|hace(?:me)?|prepara(?:me)?|genera(?:me)?|escrib[ií](?:me)?)\s+(?:un\s+|una\s+|el\s+)?(escrito|borrador|carta\s+documento|cd\b|demanda|reclamo|sucesi[oó]n|sucesorio|amparo|alimentos|desalojo)",
        low,
    ):
        reply_text, meta = _handle_draft_intent(msg, active_case, ctx)
        assistant_saved = _save_message("assistant", reply_text, meta)
        return {"user_message": user_saved, "assistant_message": assistant_saved}

    # 5. Análisis Civil Profundo + RAG Diversificado + IA Opcional
    full_txt = ctx["combined_text"]
    jur = _detect_jurisdiction(full_txt, active_case, ctx["prev_jur"])
    role = _detect_role(full_txt, active_case, ctx["prev_role"])
    scenarios = _detect_scenarios(full_txt)
    proc_type = (
        scenarios[0]["process_type"]
        if scenarios
        else (active_case["process_type"] if active_case else (ctx["prev_proc"] or "danos_perjuicios"))
    )
    stage = _match_best_stage(proc_type, full_txt, fallback_stage_id=ctx["prev_stage_id"])

    want_only_doctrine = any(w in full_txt.lower() for w in ("doctrina", "autor", "autores", "libro", "libros", "manual", "tratado"))
    want_models = any(w in low for w in ("modelo", "modelos", "escrito tipo", "plantilla", "carta documento"))
    want_own_cases = any(w in low for w in ("mis causas", "mis escritos", "estudio", "expediente mio", "expediente mío", "mis reclamos"))

    source_cards = _search_library_diversified(
        combined_text=full_txt,
        scenarios=scenarios,
        want_only_doctrine=want_only_doctrine,
        want_models=want_models,
        want_own_cases=want_own_cases,
        limit=7,
    )

    leading_ids: list[str] = []
    if scenarios:
        leading_ids.extend(scenarios[0].get("leading_cases", []))
    if stage:
        leading_ids.extend(stage.get("leading_cases", []))
    seen_lc = []
    for lid in leading_ids:
        if lid not in seen_lc:
            seen_lc.append(lid)
    leading = get_leading_cases_by_ids(seen_lc[:4])

    _ = extract_legal_entities(full_txt, "", "doctrina")

    j_label = "Provincia de Buenos Aires (CPCCBA)" if jur == "PBA" else "CABA / Nación (CPCCN)"
    ctx_parts = [f"Jurisdicción: {j_label} | Proceso: {proc_type} | Rol: {role} | Hilo: {full_txt}"]
    if active_case:
        ctx_parts.append(
            f"Expediente activo: {active_case['caratula']} | Aseguradora: {active_case.get('aseguradora', '')} | Monto: ${active_case.get('monto_reclamado', 0):,.2f}"
        )
    if scenarios:
        p = scenarios[0]
        ctx_parts.append(f"Normas/plazos clave: {p['headline_norms']}")
        ctx_parts.append(p["analysis_by_jur"].get(jur) or p["analysis_by_jur"].get("DEFAULT") or next(iter(p["analysis_by_jur"].values())))
    if stage:
        ctx_parts.append(f"Etapa: {stage['title']} ({', '.join(stage.get('articles', []))}) — {stage.get('deadlines', '')}")
    if source_cards:
        ctx_parts.append("EXTRACTOS VERIFICADOS DE LA BIBLIOTECA LOCAL (1 POR LIBRO):")
        for sc in source_cards:
            ctx_parts.append(f"- [{sc['title']} | {sc['folder_label']} | Pág. {sc['page_number']}]: \"{sc['snippet']}\"")
    if leading:
        ctx_parts.append("FALLOS SEÑEROS VERIFICADOS:")
        for lc in leading:
            ctx_parts.append(f"- {lc['name']} ({lc['court']} — {lc['citation']}): {lc['holding']}")

    llm_reply = await _call_optional_llm(settings, msg, "\n".join(ctx_parts), history)
    if llm_reply:
        reply_text = llm_reply
        used_llm = settings.get("provider", "offline")
    else:
        used_llm = "offline"
        lines: list[str] = []
        if scenarios:
            p = scenarios[0]
            # Primera línea SIEMPRE con plazos y normas exactas CABA y PBA
            lines.append(p["headline_norms"])
            lines.append(f"\n### 🏛 {p['title']} ({j_label})")
            if ctx["is_followup"]:
                lines.append("> *Continuando el mismo caso conversacional:*")
            if is_complex_prompt:
                lines.append(
                    "> ℹ️ *Modo Local Offline activo: podés conectar Gemini / OpenAI / Ollama en **⚙️ Motor** para redacción libre extensa (hasta 8.192 tokens) sobre estas mismas fuentes verificadas.*\n"
                )
            analysis = p["analysis_by_jur"].get(jur) or p["analysis_by_jur"].get("DEFAULT") or next(iter(p["analysis_by_jur"].values()))
            lines.append(analysis)
        else:
            if stage:
                lines.append(f"**Plazos y normativa exacta ({stage['title']}):** {', '.join(stage.get('articles', []))} — {stage.get('deadlines', '')}")
            lines.append(f"\n### 🏛 Encuadre Civil ({j_label} · {role.title()})")
            if stage:
                tactics = stage.get("actora_tactics") if role == "actora" else stage.get("demandada_tactics")
                if tactics:
                    lines.append("**Estrategia práctica:**")
                    for t in tactics[:3]:
                        lines.append(f"- {t}")

        if source_cards:
            lines.append(f"\n**📚 Fuentes verificadas de tu biblioteca ({len(source_cards)} libros distintos — clic abajo para abrir el PDF):**")
            for sc in source_cards[:5]:
                lines.append(f"- **{sc['title']}** *(Pág. {sc['page_number']} — {sc['folder_label']})*: \"{sc['snippet'][:210]}...\"")
        else:
            lines.append("\n**📚 Biblioteca local:** Sin coincidencias exactas aún (ejecutá la ingesta en **Auditoría** o ampliá los términos de búsqueda).")

        if leading:
            lines.append("\n**⚖ Fallos señeros aplicables:**")
            for lc in leading[:4]:
                lines.append(f"- **{lc['name']}** ({lc['court']} — `{lc['citation']}`): {lc['holding']}")

        if scenarios and scenarios[0].get("followup_question"):
            lines.append(f"\n**Siguiente paso:** {scenarios[0]['followup_question']}")

        reply_text = "\n".join(lines)

    actions = []
    if stage:
        actions.append({"type": "open_map", "process_type": proc_type, "stage_id": stage["id"], "label": f"🗺 Ver {stage['title'][:30]} en Mapa"})
    actions.append({"type": "prompt", "text": f"Armame un borrador de escrito en {jur} para este caso", "label": "✍ Armar Borrador Forense (.docx)"})
    actions.append({"type": "switch_view", "view": "calculators", "label": "🧮 Calculadoras Civiles"})

    meta = {
        "intent": "qa_strategy",
        "jurisdiction": jur,
        "process_type": proc_type,
        "role": role,
        "stage_id": stage["id"] if stage else "",
        "scenarios": [s["id"] for s in scenarios],
        "llm_provider": used_llm,
        "sources": source_cards,
        "leading_cases": leading,
        "actions": actions,
    }
    assistant_saved = _save_message("assistant", reply_text, meta)
    return {"user_message": user_saved, "assistant_message": assistant_saved}
