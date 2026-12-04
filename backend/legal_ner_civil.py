"""Extractor de Entidades Jurídicas Civiles Argentinas (NER + Clasificación + Filtro Estricto 00_Revisar)."""
from __future__ import annotations

import re
from collections import Counter
from pathlib import Path
from typing import Any

# Corrección de caracteres CP850 DOS en nombres de archivos viejos (.rtf / modelos CD)
_CP850_MAP = (
    ("¢", "ó"),
    ("†", "á"),
    ("§", "ñ"),
    ("Ç", "é"),
    ("£", "ú"),
    ("¡", "í"),
    ("¤", "ñ"),
    ("‚", "é"),
    ("¥", "Ñ"),
    ("µ", "Á"),
    (" ", "á"),
    ("¡", "í"),
    ("¢", "ó"),
    ("£", "ú"),
)


def fix_cp850_string(text: str) -> str:
    if not text:
        return ""
    s = text
    for old, new in _CP850_MAP:
        if old in s:
            s = s.replace(old, new)
    return s


def clean_title_from_filename(file_name: str) -> str:
    stem = Path(file_name).stem
    stem = fix_cp850_string(stem)
    stem = re.sub(r"[_\-]+", " ", stem)
    stem = re.sub(r"\s{2,}", " ", stem).strip()
    return stem or file_name


# Jurisdicciones civiles argentinas
JURISDICTION_PATTERNS: dict[str, re.Pattern[str]] = {
    "CABA_NACION_CPCCN": re.compile(
        r"\b(?:cpccn|c\.p\.c\.c\.n\.|ley\s*17\.?454|ley\s*26\.?589|ley\s*27\.?423|c[oó]digo\s+procesal\s+civil\s+y\s+comercial\s+de\s+la\s+naci[oó]n|justicia\s+nacional\s+en\s+lo\s+civil|caba|capital\s+federal|coprec)\b",
        re.IGNORECASE,
    ),
    "PBA_CPCCBA": re.compile(
        r"\b(?:cpccba|cpcc\s*pba|c\.p\.c\.c\.b\.a\.|decreto[\s-]*ley\s*7425|ley\s*7425|ley\s*13\.?951|ley\s*14\.?967|ley\s*13\.?133|ley\s*13\.?928|provincia\s+de\s+buenos\s+aires|dpto\.?\s*judicial|departamento\s+judicial|consejero\s+de\s+familia|etapa\s+previa\s+obligatoria|tasa\s+pasiva\s+bip)\b",
        re.IGNORECASE,
    ),
    "CSJN": re.compile(
        r"\b(?:csjn|corte\s+suprema\s+de\s+justicia\s+de\s+la\s+naci[oó]n|fallos[:\s]+\d{2,3}:\d+|acordada\s*4/2007|recurso\s+extraordinario\s+federal)\b",
        re.IGNORECASE,
    ),
    "SCBA": re.compile(
        r"\b(?:scba|suprema\s+corte\s+de\s+justicia\s+de\s+la\s+provincia\s+de\s+buenos\s+aires|juba|ac\.\s*\d{4,6}|c\.\s*\d{5,6}|recurso\s+extraordinario\s+de\s+inaplicabilidad\s+de\s+ley)\b",
        re.IGNORECASE,
    ),
    "CNCIV": re.compile(
        r"\b(?:cnciv|c[aá]mara\s+nacional\s+(?:de\s+apelaciones\s+)?en\s+lo\s+civil|plenario\s+samudio|plenario\s+obarrio|plenario\s+gauna)\b",
        re.IGNORECASE,
    ),
    "CNCOM": re.compile(
        r"\b(?:cncom|c[aá]mara\s+nacional\s+(?:de\s+apelaciones\s+)?en\s+lo\s+comercial)\b",
        re.IGNORECASE,
    ),
    "FEDERAL": re.compile(
        r"\b(?:justicia\s+federal|fuero\s+civil\s+y\s+comercial\s+federal|cnciv\.?\s*y\s*com\.?\s*fed\.?|ley\s*16\.?986|ley\s*48)\b",
        re.IGNORECASE,
    ),
}

# Materias / Procesos Civiles (17 institutos exactos del Master Prompt)
INSTITUTE_PATTERNS: dict[str, re.Pattern[str]] = {
    "danos_perjuicios": re.compile(
        r"\b(?:da[ñn]os\s+y\s+perjuicios|responsabilidad\s+civil|art\.?\s*1746|art\.?\s*1741|incapacidad\s+sobreviniente|da[ñn]o\s+moral|lucro\s+cesante|p[eé]rdida\s+de\s+chance|f[oó]rmula\s+(?:vuotto|m[eé]ndez|acciarri)|reparaci[oó]n\s+plena)\b",
        re.IGNORECASE,
    ),
    "accidentes_transito": re.compile(
        r"\b(?:accidente\s+de\s+tr[aá]nsito|siniestro\s+vial|colisi[oó]n|embistente|prioridad\s+de\s+paso|ley\s*24\.?449|cosa\s+riesgosa|art\.?\s*1757|art\.?\s*1769|privaci[oó]n\s+de\s+uso|desvalorizaci[oó]n\s+venal)\b",
        re.IGNORECASE,
    ),
    "mala_praxis": re.compile(
        r"\b(?:mala\s+praxis|responsabilidad\s+m[eé]dica|historia\s+cl[ií]nica|consentimiento\s+informado|obligaci[oó]n\s+de\s+medios|lex\s+artis|pericia\s+m[eé]dica|iatrogenia)\b",
        re.IGNORECASE,
    ),
    "reclamo_terceros_seguros": re.compile(
        r"\b(?:ley\s*17\.?418|citaci[oó]n\s+en\s+garant[ií]a|art\.?\s*118|art\.?\s*56|art\.?\s*46|art\.?\s*58|reclamo\s+de\s+terceros?|aseguradora|p[oó]liza|franquicia|l[ií]mite\s+de\s+cobertura|suma\s+asegurada|siniestro|ssn|superintendencia\s+de\s+seguros)\b",
        re.IGNORECASE,
    ),
    "sucesiones": re.compile(
        r"\b(?:sucesi[oó]n|sucesorio|declaratoria\s+de\s+herederos|ab[\s-]*intestato|testamentari[oa]|testamento|leg[ií]tima\s+hereditaria|colaci[oó]n|partici[oó]n|tracto\s+abreviado|acervo\s+hereditario|fuero\s+de\s+atracci[oó]n|art\.?\s*2336|art\.?\s*2340|edictos\s+sucesorios)\b",
        re.IGNORECASE,
    ),
    "familia_alimentos": re.compile(
        r"\b(?:alimentos\s+provisorios|cuota\s+alimentaria|responsabilidad\s+parental|cuidado\s+personal|r[eé]gimen\s+de\s+comunicaci[oó]n|art\.?\s*544|art\.?\s*553|deudores\s+alimentarios|retenci[oó]n\s+directa|violencia\s+familiar|filiaci[oó]n|adopci[oó]n|inter[eé]s\s+superior\s+del\s+ni[ñn]o)\b",
        re.IGNORECASE,
    ),
    "divorcio_compensacion": re.compile(
        r"\b(?:divorcio\s+incausado|convenio\s+regulador|compensaci[oó]n\s+econ[oó]mica|art\.?\s*437|art\.?\s*438|art\.?\s*441|art\.?\s*442|uni[oó]n\s+convivencial|liquidaci[oó]n\s+de\s+(?:la\s+)?comunidad|sociedad\s+conyugal|bienes\s+gananciales)\b",
        re.IGNORECASE,
    ),
    "consumidor_dano_punitivo": re.compile(
        r"\b(?:ley\s*24\.?240|defensa\s+del\s+consumidor|relaci[oó]n\s+de\s+consumo|da[ñn]o\s+punitivo|art\.?\s*52\s*bis|art\.?\s*53\s*(?:ldc|ley)|justicia\s+gratuita|coprec|omic|phishing|estafa\s+bancaria|plan\s+de\s+ahorro|trato\s+digno|cl[aá]usula\s+abusiva|deber\s+de\s+informaci[oó]n)\b",
        re.IGNORECASE,
    ),
    "desalojo_locaciones": re.compile(
        r"\b(?:desalojo|locaci[oó]n|locador|locatario|alquileres|comodato|intruso|intrus[io]n|entrega\s+anticipada|desocupaci[oó]n\s+inmediata|art\.?\s*680\s*bis|art\.?\s*684\s*bis|art\.?\s*676\s*bis|lanzamiento|intimaci[oó]n\s+previa)\b",
        re.IGNORECASE,
    ),
    "derechos_reales_usucapion": re.compile(
        r"\b(?:usucapi[oó]n|prescripci[oó]n\s+adquisitiva|ley\s*14\.?159|reivindicaci[oó]n|acci[oó]n\s+reivindicatoria|propiedad\s+horizontal|consorcio|expensas|condominio|hipoteca|servidumbre|posesi[oó]n|animus\s+domini|derecho\s+registral|folio\s+real|inhibici[oó]n)\b",
        re.IGNORECASE,
    ),
    "contratos_incumplimiento": re.compile(
        r"\b(?:incumplimiento\s+contractual|resoluci[oó]n\s+contractual|pacto\s+comisorio|escrituraci[oó]n|boleto\s+de\s+compraventa|se[ñn]a|cl[aá]usula\s+penal|imprevisi[oó]n|vicios\s+redhibitorios|saneamiento|evicci[oó]n|fianza|mandato|fideicomiso)\b",
        re.IGNORECASE,
    ),
    "ejecutivo_cobros": re.compile(
        r"\b(?:juicio\s+ejecutivo|proceso\s+ejecutivo|t[ií]tulo\s+ejecutivo|preparaci[oó]n\s+de\s+la\s+v[ií]a\s+ejecutiva|pagar[eé]|cheque\s+rechazado|certificado\s+de\s+expensas|trance\s+y\s+remate|subasta\s+electr[oó]nica|excepci[oó]n\s+de\s+inhabilidad|cobro\s+de\s+pesos|ejecuci[oó]n\s+hipotecaria)\b",
        re.IGNORECASE,
    ),
    "cautelares_blsg": re.compile(
        r"\b(?:medida\s+cautelar|embargo\s+preventivo|inhibici[oó]n\s+general\s+de\s+bienes|anotaci[oó]n\s+de\s+litis|prohibici[oó]n\s+de\s+innovar|cautelar\s+innovativa|verosimilitud\s+del\s+derecho|peligro\s+en\s+la\s+demora|contracautela|beneficio\s+de\s+litigar\s+sin\s+gastos|blsg)\b",
        re.IGNORECASE,
    ),
    "amparo_salud": re.compile(
        r"\b(?:amparo\s+de\s+salud|acci[oó]n\s+de\s+amparo|ley\s*16\.?986|ley\s*13\.?928|obra\s+social|medicina\s+prepaga|ley\s*26\.?682|ley\s*24\.?901|discapacidad|cobertura\s+100%|pmo|programa\s+m[eé]dico\s+obligatorio|reafiliaci[oó]n|geriatr[ií]a|art\.?\s*43\s*cn)\b",
        re.IGNORECASE,
    ),
    "honorarios_costas": re.compile(
        r"\b(?:honorarios\s+profesionales|ley\s*27\.?423|ley\s*14\.?967|\buma\b|\bjus\b|base\s+regulatoria|costas|pluspetici[oó]n|convenio\s+de\s+honorarios|pacto\s+de\s+cuota\s+litis|aportes\s+previsionales|ley\s*6716)\b",
        re.IGNORECASE,
    ),
    "mediacion_previa": re.compile(
        r"\b(?:mediaci[oó]n\s+previa|ley\s*26\.?589|ley\s*13\.?951|acta\s+de\s+cierre|mediador|art\.?\s*2542|suspensi[oó]n\s+de\s+(?:la\s+)?prescripci[oó]n|etapa\s+previa)\b",
        re.IGNORECASE,
    ),
    "concursos_quiebras": re.compile(
        r"\b(?:concurso\s+preventivo|quiebra|ley\s*24\.?522|verificaci[oó]n\s+de\s+cr[eé]ditos|s[ií]ndico|cesaci[oó]n\s+de\s+pagos|per[ií]odo\s+de\s+exclusividad|cramdown|fuero\s+de\s+atracci[oó]n\s+concursal)\b",
        re.IGNORECASE,
    ),
}

# Autores civiles clásicos y modernos de referencia en Argentina
CIVIL_AUTHORS: list[tuple[str, re.Pattern[str]]] = [
    ("Ricardo L. Lorenzetti", re.compile(r"\blorenzetti\b", re.I)),
    ("Atilio A. Alterini", re.compile(r"\balterini\b", re.I)),
    ("Alberto J. Bueres", re.compile(r"\bbueres\b", re.I)),
    ("Matilde Zavala de González", re.compile(r"\bzavala\s+de\s+gonz[aá]lez\b", re.I)),
    ("Ramón D. Pizarro", re.compile(r"\bpizarro\b", re.I)),
    ("Carlos G. Vallespinos", re.compile(r"\bvallespinos\b", re.I)),
    ("Sebastián Picasso", re.compile(r"\bpicasso\b", re.I)),
    ("Jorge M. Galdós", re.compile(r"\bgald[oó]s\b", re.I)),
    ("Aída Kemelmajer de Carlucci", re.compile(r"\bkemelmajer\b", re.I)),
    ("Marcelo López Mesa", re.compile(r"\bl[oó]pez\s+mesa\b", re.I)),
    ("Jorge Mosset Iturraspe", re.compile(r"\bmosset\s+iturraspe\b", re.I)),
    ("Félix A. Trigo Represas", re.compile(r"\btrigo\s+represas\b", re.I)),
    ("Rubén S. Stiglitz", re.compile(r"\bstiglitz\b", re.I)),
    ("Isaac Halperín", re.compile(r"\bhalper[ií]n\b", re.I)),
    ("Miguel Á. Piedecasas", re.compile(r"\bpiedecasas\b", re.I)),
    ("Waldo Sobrino", re.compile(r"\bsobrino\b", re.I)),
    ("Jorge J. Llambías", re.compile(r"\bllamb[ií]as\b", re.I)),
    ("Guillermo A. Borda", re.compile(r"\bborda\b", re.I)),
    ("Héctor R. Goyena Copello", re.compile(r"\bgoyena\s+copello\b", re.I)),
    ("Graciela Medina", re.compile(r"\bgraciela\s+medina\b|\bmedina\b(?=.*(?:familia|sucesi|da[ñn]o))", re.I)),
    ("Jorge O. Azpiri", re.compile(r"\bazpiri\b", re.I)),
    ("Marcos M. Córdoba", re.compile(r"\bmarcos\s+c[oó]rdoba\b|\bc[oó]rdoba\b(?=.*sucesi)", re.I)),
    ("Lino E. Palacio", re.compile(r"\blino\s+palacio\b|\bpalacio\b(?=.*(?:procesal|cpccn|recurso|demanda))", re.I)),
    ("Roland Arazi", re.compile(r"\barazi\b", re.I)),
    ("Jorge A. Rojas", re.compile(r"\bjorge\s+(?:a\.\s*)?rojas\b|\brojas\b(?=.*procesal)", re.I)),
    ("Jorge L. Kielmanovich", re.compile(r"\bkielmanovich\b", re.I)),
    ("Enrique M. Falcón", re.compile(r"\bfalc[oó]n\b(?=.*(?:procesal|prueba|cpcc|civil))", re.I)),
    ("Carlos E. Camps", re.compile(r"\bcamps\b(?=.*(?:procesal|cpcc|pba|recurso))", re.I)),
    ("Carlos E. Fenochietto", re.compile(r"\bfenochietto\b", re.I)),
    ("Julio C. Rivera", re.compile(r"\brivera\b(?=.*(?:civil|comercial|cccn|contrato|concurso))", re.I)),
    ("Marisa Herrera", re.compile(r"\bmarisa\s+herrera\b|\bherrera\b(?=.*(?:familia|cccn|alimento|divorcio))", re.I)),
    ("Gustavo Caramelo", re.compile(r"\bcaramelo\b", re.I)),
    ("Demetrio A. Chamatropulos", re.compile(r"\bchamatropulos\b", re.I)),
    ("Carlos E. Tambussi", re.compile(r"\btambussi\b", re.I)),
    ("Claudio M. Kiper", re.compile(r"\bkiper\b", re.I)),
    ("Marina Mariani de Vidal", re.compile(r"\bmariani\s+de\s+vidal\b", re.I)),
    ("Gabriel H. Quadri", re.compile(r"\bquadri\b", re.I)),
    ("Víctor De Santo", re.compile(r"\bde\s+santo\b", re.I)),
    ("Enrique L. Abatti", re.compile(r"\babatti\b", re.I)),
    ("Luis A. Rodríguez Saiach", re.compile(r"\brodr[ií]guez\s+saiach\b|\bsaiach\b", re.I)),
    ("Sebastián Sabene", re.compile(r"\bsabene\b", re.I)),
    ("Ricardo A. Nissen", re.compile(r"\bnissen\b", re.I)),
    ("Claudio A. Belluscio", re.compile(r"\bbelluscio\b", re.I)),
    ("Mariano Otero", re.compile(r"\botero\b(?=.*(?:alimento|familia))", re.I)),
    ("Julián E. Jalil", re.compile(r"\bjalil\b", re.I)),
    ("María A. Gelli", re.compile(r"\bgelli\b", re.I)),
    ("Marcelo S. Midón", re.compile(r"\bmid[oó]n\b", re.I)),
    ("Hugo Acciarri", re.compile(r"\bacciarri\b", re.I)),
]

# Artículos citados (CCCN, CPCCN, CPCCBA, Ley 17.418, Ley 24.240, Ley 14.967, Ley 27.423, etc.)
ARTICLE_REGEX = re.compile(
    r"\bart(?:[ií]culo|s)?\.?\s*(\d{1,4}(?:\s*(?:bis|ter|quater))?)\s*(?:del?\s+)?(cccn|c\.?c\.?y?c\.?n\.?|c[oó]d\.?\s*civil|cpccn|cpccba|cpcc|ley\s*17\.?418|ley\s*24\.?240|ldc|ley\s*14\.?967|ley\s*27\.?423|ley\s*26\.?589|ley\s*13\.?951|ley\s*14\.?159|ley\s*16\.?986|ley\s*13\.?928|ley\s*24\.?522|c\.?n\.?)\b",
    re.IGNORECASE,
)

# Fallos / precedentes citados
CASE_CITE_REGEX = re.compile(
    r"\b(?:Fallos[:\s]+\d{2,3}:\d+|(?:CSJN|SCBA|CNCiv|CNCom)[\s,\-]+[\"«']?[A-ZÁÉÍÓÚÑ][a-zA-ZáéíóúñÑ\.\s]{2,40}(?:c/|s/|y\s+ot)[a-zA-ZáéíóúñÑ\.\s]{2,40}|Plenario\s+[A-ZÁÉÍÓÚÑ][a-zA-ZáéíóúñÑ\s]{3,35})\b"
)

# Filtro estricto de relevancia jurídica civil para 00_Revisar (excluye historia/política/religión/penal/laboral puro)
CIVIL_RELEVANCE_REGEX = re.compile(
    r"\b(?:c[oó]digo\s+civil|cccn|cpccn|cpccba|procesal\s+civil|da[ñn]os\s+y\s+perjuicios|responsabilidad\s+civil|sucesiones|sucesorio|derecho\s+de\s+familia|alimentos|divorcio|seguros|ley\s*17\.?418|consumidor|ley\s*24\.?240|desalojo|locaciones|derechos\s+reales|usucapi[oó]n|derecho\s+comercial|societario|concursos|quiebras|registral|contratos|obligaciones|honorarios|mediaci[oó]n|amparo|jurisprudencia|tratado\s+de\s+derecho|manual\s+de\s+derecho|pr[aá]ctica\s+forense|modelos\s+de\s+escritos|cautelares|ejecutivo)\b",
    re.IGNORECASE,
)

NON_CIVIL_BLOCKLIST_REGEX = re.compile(
    r"\b(?:per[oó]n|eva\s+per[oó]n|genta|calder[oó]n\s+bouchet|revista\s+cabildo|el\s+caudillo|el\s+lucero|el\s+monitor|castellani|revista\s+jauja|tesis\s+tomistas|metaf[ií]sica|religi[oó]n|modernismo|ser\s+nacional|juan\s+manuel\s+de\s+rosas|cuentos\s+cortos|novela|poes[ií]a|teolog[ií]a|evangelio|biblia|cat[oó]lic[oa]|comunismo|marxismo|masoner[ií]a|historia\s+argentina|guerra\s+mundial|malvinas|derecho\s+laboral|ley\s+de\s+contrato\s+de\s+trabajo|riesgos\s+del\s+trabajo|\blct\b|\blrt\b|derecho\s+penal|c[oó]digo\s+penal|procesal\s+penal)\b",
    re.IGNORECASE,
)


def is_civil_archive_relevant(file_name: str) -> bool:
    """Verifica por nombre ANTES de descomprimir .rar/.zip en 00_Revisar."""
    cleaned = re.sub(r"[_\-\.]+", " ", fix_cp850_string(file_name))
    if NON_CIVIL_BLOCKLIST_REGEX.search(cleaned):
        return False
    return bool(CIVIL_RELEVANCE_REGEX.search(cleaned))


def is_civil_or_legal_relevant(file_path: str, text_sample: str) -> bool:
    """Filtro estricto para 00_Revisar: exige vocabulario jurídico civil/comercial/procesal y bloquea no-jurídicos."""
    fname = re.sub(r"[_\-\.]+", " ", fix_cp850_string(Path(file_path).name))
    if NON_CIVIL_BLOCKLIST_REGEX.search(fname) and not CIVIL_RELEVANCE_REGEX.search(fname):
        return False
    head = (fname + "\n" + (text_sample or "")[:12000])
    hits = len(CIVIL_RELEVANCE_REGEX.findall(head))
    if hits >= 3:
        return True
    if hits >= 1 and not NON_CIVIL_BLOCKLIST_REGEX.search(head[:3000]):
        return True
    return False


def _infer_category(file_path: str, full_text: str, folder_default: str) -> str:
    low_path = fix_cp850_string(file_path).lower()
    if folder_default == "escrito_estudio":
        return "escrito_estudio"
    if "modelos de escritos" in low_path or "modelo" in Path(low_path).name or "carta documento" in Path(low_path).name:
        return "modelo_escrito"
    if "legislaci" in low_path or re.search(r"\b(?:c[oó]digo\s+civil\s+y\s+comercial|ley\s+\d{2}\.\d{3})\b", Path(low_path).name):
        if "comentad" not in low_path and "tratado" not in low_path and "manual" not in low_path:
            return "legislacion"
    if "jurisprudencia" in low_path or "fallo" in Path(low_path).name or "plenario" in Path(low_path).name:
        return "jurisprudencia"
    return folder_default or "doctrina"


def extract_legal_entities(
    full_text: str,
    file_path: str,
    folder_default_category: str = "doctrina",
) -> dict[str, Any]:
    """Extrae jurisdicciones, materias civiles, autores, artículos y fallos citados."""
    sample = (fix_cp850_string(file_path) + "\n" + (full_text or ""))
    # Para libros de >500 págs, analizar primeros 160k + últimos 40k caracteres para precisión sin lentitud
    if len(sample) > 220_000:
        scan_text = sample[:160_000] + "\n" + sample[-50_000:]
    else:
        scan_text = sample

    jurisdictions = [j for j, pat in JURISDICTION_PATTERNS.items() if pat.search(scan_text)]
    institutes = [inst for inst, pat in INSTITUTE_PATTERNS.items() if pat.search(scan_text)]

    # Autores: priorizar match en título/ruta y cabecera del libro
    header_zone = fix_cp850_string(file_path) + "\n" + (full_text or "")[:25_000]
    authors = [name for name, pat in CIVIL_AUTHORS if pat.search(header_zone)]
    if not authors:
        authors = [name for name, pat in CIVIL_AUTHORS if pat.search(scan_text)][:6]

    art_counter: Counter[str] = Counter()
    for m in ARTICLE_REGEX.finditer(scan_text):
        num = re.sub(r"\s+", " ", m.group(1).strip())
        code = re.sub(r"\s+", " ", m.group(2).strip().upper())
        art_counter[f"Art. {num} {code}"] += 1

    case_counter: Counter[str] = Counter()
    for m in CASE_CITE_REGEX.finditer(scan_text):
        val = re.sub(r"\s+", " ", m.group(0).strip())
        if len(val) >= 8:
            case_counter[val[:90]] += 1

    category = _infer_category(file_path, full_text, folder_default_category)

    return {
        "category": category,
        "jurisdictions": jurisdictions,
        "institutes": institutes,
        "authors": authors[:10],
        "articles_cited": [k for k, _ in art_counter.most_common(60)],
        "article_counts": dict(art_counter.most_common(60)),
        "cases_cited": [k for k, _ in case_counter.most_common(60)],
        "case_counts": dict(case_counter.most_common(60)),
    }
