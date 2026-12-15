"""Afectación oficial por el Evento El Niño 2026 por cantón (Secretaría Nacional de Gestión de Riesgos, SNGR).

Fuente: informes de situación (SitRep) provinciales «Lluvias con incidencia del Evento El Niño, del 29 de agosto de 2026 a
la fecha», sección «4. Detalle de afectaciones por cantones», publicados en
https://www.gestionderiesgos.gob.ec/sitrep-eventos-de-lluvias-por-alerta-roja/ . Cada informe trae, por cantón, el número de
eventos, personas fallecidas/heridas/afectadas/damnificadas, familias (hogares) afectadas y damnificadas, viviendas, etc.

Este módulo NO usa Streamlit: solo lee los PDF (con ``pdftotext -raw``), arma la tabla por cantón, la une con los 88
cantones de la Costa (``cantones_costa.py``) y calcula el ranking. ``actualizar_sngr.py`` genera ``sngr_afectacion.json``
y la app solo lee ese archivo.

Glosario SNGR (importante para interpretar las cifras):
- Afectados: personas que sufrieron daños indirectos o leves (sin perder la vivienda).
- Damnificados: personas que perdieron o tuvieron daño grave en su vivienda o bienes y necesitan apoyo; es lo más cercano a
  «desplazados» que publica la SNGR.
- Impactadas = afectadas + damnificadas (así lo dice la nota al pie de cada tabla).
- Familia = hogar: la SNGR cuenta familias, no hogares del censo.
"""

from __future__ import annotations

import json
import re
import subprocess
import unicodedata
from pathlib import Path

ARCHIVO = Path(__file__).with_name("sngr_afectacion.json")

# Columnas posibles de la tabla por cantón, en el orden en que aparecen en los informes. Un informe omite las columnas que
# no aplican (p. ej. Esmeraldas no trae «fallecidas» ni «heridas» cuando son 0), por eso se leen del encabezado de cada tabla.
# (clave, texto del encabezado sin espacios ni tildes)
COLUMNAS = [
    ("eventos", "nrodeeventos"),
    ("fallecidos", "personasfallecidas"),
    ("heridos", "personasheridas"),
    ("impactadas", "personasimpactadas"),
    ("afectadas", "personasafectadas"),
    ("damnificadas", "personasdamnificadas"),
    ("familias_afectadas", "familiasafectadas"),
    ("familias_damnificadas", "familiasdamnificadas"),
    ("viviendas_afectadas", "viviendasafectadas"),
    ("viviendas_destruidas", "viviendasdestruidas"),
    ("puentes_afectados", "puentesafectados"),
    ("puentes_destruidos", "puentesdestruidos"),
    ("bienes_privados_afectados", "bienesprivadosafectados"),
    ("bienes_publicos_afectados", "bienespublicosafectados"),
    ("bienes_publicos_destruidos", "bienespublicosdestruidos"),
    ("centros_salud_afectados", "centrosdesaludafectados"),
    ("km_vias_afectadas", "kmviasafectadas"),
    ("ha_afectadas", "hectareasafectadas"),
    ("ha_perdidas", "hectareasperdidas"),
    ("animales_afectados", "animalesafectados"),
    ("animales_muertos", "animalesmuertos"),
]
# Columnas que se guardan en el JSON (el resto de la tabla no se usa en la app)
CLAVES_GUARDADAS = [
    "eventos", "fallecidos", "heridos", "impactadas", "afectadas", "damnificadas", "familias_afectadas",
    "familias_damnificadas", "viviendas_afectadas", "viviendas_destruidas", "ha_afectadas", "ha_perdidas",
]
CLAVES_DECIMALES = {"km_vias_afectadas", "ha_afectadas", "ha_perdidas"}

# Indicadores que el usuario puede mapear: clave -> (etiqueta, unidad)
INDICADORES = {
    "impactadas": ("Personas impactadas (afectadas + damnificadas)", "personas"),
    "familias": ("Hogares (familias) afectados y damnificados", "familias"),
    "damnificadas": ("Personas damnificadas (perdieron vivienda o bienes)", "personas"),
    "fallecidos": ("Personas fallecidas", "personas"),
    "viviendas_afectadas": ("Viviendas afectadas", "viviendas"),
    "albergados": ("Personas en albergues temporales", "personas"),
}

_TOKEN = r"(?:-|\d[\d.]*(?:,\d+)?)"


def normalizar(texto: str) -> str:
    """Minúsculas, sin tildes ni espacios ni signos: «San Jacinto De Yaguachi» -> «sanjacintodeyaguachi»."""
    t = unicodedata.normalize("NFKD", str(texto)).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", t.lower())


def _numero(token: str, decimal: bool = False):
    """«12.130» -> 12130 ; «1.607,52» -> 1607.52 ; «-» -> 0."""
    if token == "-":
        return 0
    if decimal or "," in token:
        return float(token.replace(".", "").replace(",", "."))
    return int(token.replace(".", ""))


# ----------------------------------------------------------------------------------------------
# Lectura del PDF
# ----------------------------------------------------------------------------------------------
def texto_pdf(ruta: str | Path) -> str:
    """Texto del PDF en modo «raw» (una fila de tabla por línea). Requiere ``pdftotext`` (poppler)."""
    salida = subprocess.run(["pdftotext", "-raw", str(ruta), "-"], capture_output=True, text=True, check=True).stdout
    # pdftotext inserta U+2060 (word joiner) dentro de las cifras: «12⁠.⁠130»
    return salida.replace("⁠", "")


def _seccion_cantones(texto: str) -> str:
    """Recorta la sección «4. Detalle de afectaciones por cantones» hasta la tabla mensual."""
    m = re.search(r"Detalle\s*de\s*afectaciones\s*por\s*cantones", texto, flags=re.I)
    if not m:
        raise ValueError("No se encontró la sección «Detalle de afectaciones por cantones».")
    resto = texto[m.end():]
    fin = re.search(r"Recurrencia\s*de\s*eventos", resto, flags=re.I)
    seccion = resto[: fin.start()] if fin else resto
    # «Total\ngeneral» viene partido en dos líneas en algunos informes
    return re.sub(r"Total\s*\n\s*general", "Total general", seccion)


def _columnas_presentes(seccion: str) -> list[str]:
    """Columnas que trae esta tabla, leídas del encabezado (en el orden canónico de COLUMNAS)."""
    # El encabezado es todo lo que está antes de la primera fila numerada «1 Nombre ...»
    primera = re.search(r"^1\s+\S", seccion, flags=re.M)
    cabecera = seccion[: primera.start()] if primera else seccion
    plano = normalizar(cabecera)
    return [clave for clave, enc in COLUMNAS if enc in plano]


def parsear_cantones(texto: str) -> dict:
    """Devuelve {"cantones": {nombre_SNGR: {...}}, "total": {...}} de un informe provincial.

    Las filas se buscan en orden (1, 2, 3, …) sobre el texto con los saltos de línea colapsados, porque en el PDF un nombre
    largo se parte en varias líneas («San / Vicente 11 8 48 …», «Rocafuert / e 11 1 …») y la tabla se corta por página.
    """
    seccion = _seccion_cantones(texto)
    cols = _columnas_presentes(seccion)
    n = len(cols)
    if n < 6:
        raise ValueError(f"Encabezado de tabla no reconocido ({cols}).")
    plano = re.sub(r"\s+", " ", seccion)
    inicio = plano.find("Cantón")
    pos = max(inicio, 0)
    cifras = r"((?:" + _TOKEN + r" ){" + str(n - 1) + r"}" + _TOKEN + r")(?= |$|[A-Za-zÁ-ú])"
    cantones, total, k = {}, None, 1
    while True:
        # lo que venga pegado después de la última cifra (p. ej. «SecretaríaNacional…») se ignora
        m_fila = re.compile(r"(?<!\S)" + str(k) + r" (.{1,60}?) " + cifras).search(plano, pos)
        m_total = re.compile(r"(?<!\S)(?:\d+ )?Total(?: general)? " + cifras).search(plano, pos)
        if m_total and (m_fila is None or m_total.start() <= m_fila.start()):
            total = _fila(cols, m_total.group(1).split())
            break
        if m_fila is None:
            break
        nombre = m_fila.group(1).strip()
        if normalizar(nombre) == "totalgeneral":
            total = _fila(cols, m_fila.group(2).split())
            break
        cantones[nombre] = _fila(cols, m_fila.group(2).split())
        pos = m_fila.end()
        k += 1
    if total is None:
        raise ValueError("No se encontró la fila «Total general» del informe.")
    return {"cantones": cantones, "total": total}


def _fila(cols: list[str], valores: list[str]) -> dict:
    fila = {c: _numero(v, c in CLAVES_DECIMALES) for c, v in zip(cols, valores)}
    return {c: fila.get(c, 0) for c in CLAVES_GUARDADAS}


def metadatos_informe(texto: str) -> dict:
    """Número de SitRep, provincia y corte («hasta el 14/12/2026, 17:50»)."""
    corte = re.search(r"desde\s*el\s*29/08/2026,?\s*00:00\s*hasta\s*el\s*(\d{2})/(\d{2})/(\d{4}),?\s*(\d{2}:\d{2})", texto)
    prov = re.search(r"INFORME\s*DE\s*SITUACI[ÓO]N\s*PROVINCIAL\s*-\s*([^\n]+)", texto)
    num = re.search(r"SitRep\s*(\d+)", texto)
    # En modo «raw» el nombre sale pegado y en mayúsculas («LOSRÍOS»): se reconoce con la lista de provincias
    provincia = None
    if prov:
        bruto = normalizar(prov.group(1))
        provincia = next((p for p in PROVINCIAS if bruto.startswith(normalizar(p))), prov.group(1).strip())
    return {
        "sitrep": int(num.group(1)) if num else None,
        "provincia": provincia,
        "corte": f"{corte.group(3)}-{corte.group(2)}-{corte.group(1)} {corte.group(4)}" if corte else None,
    }


# ----------------------------------------------------------------------------------------------
# Albergues temporales abiertos (sección 5.1 del informe nacional)
# ----------------------------------------------------------------------------------------------
def parsear_albergues(texto: str, cantones_por_provincia: dict[str, list[str]]) -> dict[str, dict]:
    """Suma familias y personas de los alojamientos temporales ABIERTOS por (provincia, cantón).

    Lee la sección «5.1 Alojamientos temporales abiertos» del informe NACIONAL. ``cantones_por_provincia`` =
    {provincia: [nombres de cantón]} para separar el cantón del resto de la fila («Los Ríos Babahoyo Pimocha Refugio temporal
    …»). Devuelve {«provincia|canton_normalizado»: {familias, personas}} y levanta ValueError si la suma de TODAS las filas del
    informe no coincide con la fila de totales (así se detecta una fila mal leída).
    """
    m = re.search(r"Alojamientos\s*Temporales\s*Abiertos(.*?)(?:5\.2\.|Alojamientos\s*Temporales\s*Cerrados)", texto, flags=re.S | re.I)
    if not m:
        return {}
    plano = re.sub(r"\s+", " ", m.group(1))
    # Cada fila: «k provincia cantón parroquia tipo nombre AAAA-MM-DD familias personas», en orden 1, 2, 3…
    pos, k, suma, todas = 0, 1, {}, [0, 0]
    alias_prov = {"stodomingo": "Santo Domingo de los Tsáchilas"}
    while True:
        fila = re.compile(r"(?<!\S)" + str(k) + r" (.{1,250}?) (\d{4}-\d{2}-\d{2}) (\d+) (\d+)(?= |$)").search(plano, pos)
        if not fila:
            break
        pos, k = fila.end(), k + 1
        familias, personas = int(fila.group(3)), int(fila.group(4))
        todas[0] += familias
        todas[1] += personas
        resto = normalizar(fila.group(1))
        for prov, lista in cantones_por_provincia.items():
            pn = normalizar(prov)
            alias = next((a for a, p in alias_prov.items() if p == prov), None)
            for ini in filter(None, (pn, alias)):
                if not resto.startswith(ini):
                    continue
                candidatos = [c for c in lista if resto[len(ini):].startswith(normalizar(re.sub(r"\(.*?\)", "", c)))]
                if candidatos:
                    c = max(candidatos, key=lambda x: len(normalizar(x)))
                    d = suma.setdefault(f"{prov}|{normalizar(c)}", {"familias": 0, "personas": 0})
                    d["familias"] += familias
                    d["personas"] += personas
    tot = re.search(r" - (\d[\d.]*) (\d[\d.]*) Fuente", plano)
    if tot and (int(tot.group(1).replace(".", "")), int(tot.group(2).replace(".", ""))) != tuple(todas):
        raise ValueError(f"Alojamientos temporales: la suma de filas {tuple(todas)} no coincide con el total del informe {tot.groups()}.")
    return suma


# ----------------------------------------------------------------------------------------------
# Unión con los cantones de la Costa
# ----------------------------------------------------------------------------------------------
# Nombre SNGR (normalizado) -> nombre en CANTONES_COSTA, solo donde la normalización simple no alcanza.
_ALIAS_NATURALES = {
    "Gnral. Antonio Elizalde (cucay)": "General Antonio Elizalde (Bucay)",
    "Crnel. Marcelino Maridueña": "Coronel Marcelino Maridueña",
    "Salitre (Urbina Jado)": "Salitre",
    "Alfredo Baquerizo Moreno (Jujan)": "Alfredo Baquerizo Moreno",
    "San Jacinto De Yaguachi": "San Jacinto de Yaguachi",
}
ALIAS = {normalizar(k): v for k, v in _ALIAS_NATURALES.items()}
# Cantones del modelo de riesgo que en el catálogo de polígonos se llaman distinto
NOMBRE_MODELO = {"Bucay": "General Antonio Elizalde (Bucay)"}

# Provincias de la Costa que cubre el estudio (nombre canónico del catálogo de polígonos)
PROVINCIAS = ["Esmeraldas", "Manabí", "Santo Domingo de los Tsáchilas", "Santa Elena", "Guayas", "Los Ríos", "El Oro"]
PROVINCIA_SNGR = {
    "Sto Domingo": "Santo Domingo de los Tsáchilas",
    "Santo Domingo de los Tsáchilas": "Santo Domingo de los Tsáchilas",
}


def emparejar(nombre_sngr: str, catalogo: list[dict], provincia: str) -> str | None:
    """Nombre del cantón en ``catalogo`` (lista de {n, p}) que corresponde al nombre del informe, o None."""
    clave = normalizar(re.sub(r"\(.*?\)", "", nombre_sngr))
    clave_completa = normalizar(nombre_sngr)
    if clave_completa in ALIAS:
        return ALIAS[clave_completa]
    if clave in ALIAS:
        return ALIAS[clave]
    propios = [c["n"] for c in catalogo if c["p"] == provincia]
    for c in propios:
        if normalizar(re.sub(r"\(.*?\)", "", c)) == clave:
            return c
    return None


def construir(informes: list[dict], catalogo: list[dict], albergues: dict | None = None, fuentes: dict | None = None) -> dict:
    """Arma el contenido de ``sngr_afectacion.json``.

    ``informes`` = lista de {"provincia": str, "datos": parsear_cantones(...), "meta": metadatos_informe(...)}.
    """
    cantones, sin_emparejar, cortes = {}, [], []
    for inf in informes:
        prov = PROVINCIA_SNGR.get(inf["provincia"], inf["provincia"])
        cortes.append(inf["meta"].get("corte"))
        suma = {k: 0 for k in CLAVES_GUARDADAS}
        for nombre, fila in inf["datos"]["cantones"].items():
            destino = emparejar(nombre, catalogo, prov)
            if destino is None:
                sin_emparejar.append(f"{prov}: {nombre}")
                continue
            reg = dict(fila)
            reg["provincia"] = prov
            reg["nombre_sngr"] = nombre
            cantones[destino] = reg
            for k in CLAVES_GUARDADAS:
                suma[k] += fila[k]
        # control: la suma de los cantones debe coincidir con el «Total general» del informe
        for k in ("eventos", "fallecidos", "impactadas", "afectadas", "damnificadas"):
            esperado = inf["datos"]["total"][k]
            if suma[k] != esperado and not (k == "eventos"):
                sin_emparejar.append(f"{prov}: la suma de «{k}» ({suma[k]}) no coincide con el total del informe ({esperado})")
    # albergados por cantón
    for destino, reg in cantones.items():
        a = (albergues or {}).get(f"{reg['provincia']}|{normalizar(destino)}")
        reg["albergados"] = a["personas"] if a else 0
        reg["familias_albergadas"] = a["familias"] if a else 0
        reg["familias"] = reg["familias_afectadas"] + reg["familias_damnificadas"]
    return {
        "evento": "Evento El Niño 2026 (lluvias desde el 29 de agosto de 2026)",
        "corte": max(c for c in cortes if c) if any(cortes) else None,
        "fuentes": fuentes or {},
        "avisos": sin_emparejar,
        "cantones": cantones,
    }


# ----------------------------------------------------------------------------------------------
# Lectura y ranking (lo usa la app)
# ----------------------------------------------------------------------------------------------
def cargar(ruta: str | Path = ARCHIVO) -> dict:
    """Lee ``sngr_afectacion.json``; devuelve un diccionario vacío si todavía no existe."""
    try:
        return json.loads(Path(ruta).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def valor(reg: dict, indicador: str) -> int:
    return int(reg.get(indicador, 0) or 0)


def mas_afectado(cantones: dict, indicador: str = "impactadas", entre: list[str] | None = None) -> str | None:
    """Cantón con el mayor valor del indicador (entre los nombres de ``entre`` si se indican). None si todo es 0."""
    candidatos = {n: r for n, r in cantones.items() if entre is None or n in entre}
    if not candidatos:
        return None
    n, r = max(candidatos.items(), key=lambda kv: (valor(kv[1], indicador), valor(kv[1], "impactadas")))
    return n if valor(r, indicador) > 0 else None
