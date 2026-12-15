"""Descarga los informes de situación (SitRep) más recientes de la SNGR y genera ``sngr_afectacion.json``.

Uso:  python actualizar_sngr.py            (necesita ``pdftotext``: «brew install poppler» o «apt install poppler-utils»)

Qué hace, en orden:
1. Lee la página oficial «SITREP: Eventos por Lluvias con incidencia del Evento El Niño» de la SNGR.
2. Toma, para cada provincia de la Costa, el informe provincial MÁS RECIENTE (primer enlace de su bloque) y el SitRep nacional más
   reciente (para los alojamientos temporales).
3. Extrae la tabla «Detalle de afectaciones por cantones» de cada PDF y comprueba que la suma de los cantones coincide con la
   fila «Total general» del propio informe. Si un informe no se puede leer (la SNGR cambió el formato), conserva los datos
   anteriores de esa provincia y lo deja anotado en ``avisos`` en vez de publicar cifras dudosas.
4. Escribe ``sngr_afectacion.json`` solo si algo cambió.

Fuente: Secretaría Nacional de Gestión de Riesgos (SNGR), https://www.gestionderiesgos.gob.ec/ . Las cifras están sujetas a
variación por el levantamiento continuo de información (así lo indica cada informe).
"""

from __future__ import annotations

import html
import json
import re
import sys
import tempfile
import urllib.request
from pathlib import Path

import sngr_afectacion as sngr
from cantones_costa import CANTONES_COSTA

URL_INDICE = "https://www.gestionderiesgos.gob.ec/sitrep-eventos-de-lluvias-por-alerta-roja/"
CLIENTE = "monitoreo-enso-ecuador (GeoCiencias; lectura de informes publicos)"


def _leer(url: str, binario: bool = False):
    peticion = urllib.request.Request(url, headers={"User-Agent": CLIENTE})
    with urllib.request.urlopen(peticion, timeout=90) as r:
        datos = r.read()
    return datos if binario else datos.decode("utf-8", errors="replace")


def enlaces_mas_recientes(pagina: str) -> dict[str, str]:
    """{provincia: url del informe provincial más reciente, "nacional": url del SitRep nacional más reciente}."""
    enlaces: dict[str, str] = {}
    nacional = re.search(r'<a href="([^"]+\.pdf)">\s*SITREP\s+Nacional\s+No\.\s*(\d+)', pagina, flags=re.I)
    if nacional:
        enlaces["nacional"] = nacional.group(1)
    # Cada bloque empieza en un <h4> «SITREP PROVINCIALES – NOMBRE:»; el primer informe del bloque es el más nuevo.
    for bloque in re.split(r"(?=<h4)", pagina):
        titulo = re.match(r"<h4[^>]*>(.*?)</h4>", bloque, flags=re.S)
        if not titulo:
            continue
        texto = sngr.normalizar(html.unescape(re.sub(r"<[^>]+>", "", titulo.group(1))))
        if not texto.startswith("sitrepprovinciales"):
            continue
        # el nombre de Santo Domingo puede ir abreviado en el título; se reconoce con «santodomingo»
        prov = next((p for p in sngr.PROVINCIAS if texto.endswith(sngr.normalizar(p))), None)
        if prov is None and "santodomingo" in texto:
            prov = "Santo Domingo de los Tsáchilas"
        if prov is None:
            continue
        enlaces_prov = re.findall(r'<a href="([^"]+\.pdf)">\s*Informe de Situaci[óo]n No\.\s*(\d+)', bloque)
        if enlaces_prov:
            enlaces[prov] = max(enlaces_prov, key=lambda e: int(e[1]))[0]
    return enlaces


def main() -> int:
    anterior = sngr.cargar()
    pagina = _leer(URL_INDICE)
    enlaces = enlaces_mas_recientes(pagina)
    avisos, informes, fuentes = [], [], {}
    cantones_por_prov: dict[str, list[str]] = {}
    for c in CANTONES_COSTA:
        cantones_por_prov.setdefault(c["p"], []).append(c["n"])

    with tempfile.TemporaryDirectory() as tmp:
        for prov in sngr.PROVINCIAS:
            url = enlaces.get(prov)
            if not url:
                avisos.append(f"{prov}: no se encontró el informe en la página de la SNGR; se conservan los datos anteriores.")
                continue
            try:
                ruta = Path(tmp) / f"{sngr.normalizar(prov)}.pdf"
                ruta.write_bytes(_leer(url, binario=True))
                texto = sngr.texto_pdf(ruta)
                meta = sngr.metadatos_informe(texto)
                datos = sngr.parsear_cantones(texto)
                informes.append({"provincia": prov, "datos": datos, "meta": meta})
                fuentes[prov] = {"sitrep": meta["sitrep"], "corte": meta["corte"], "url": url}
            except Exception as error:  # noqa: BLE001 - un informe ilegible no debe tumbar a los demás
                avisos.append(f"{prov}: no se pudo leer el informe ({type(error).__name__}: {error}); se conservan los datos anteriores.")

        albergues = {}
        if enlaces.get("nacional"):
            try:
                ruta = Path(tmp) / "nacional.pdf"
                ruta.write_bytes(_leer(enlaces["nacional"], binario=True))
                texto = sngr.texto_pdf(ruta)
                albergues = sngr.parsear_albergues(texto, cantones_por_prov)
                meta = sngr.metadatos_informe(texto)
                fuentes["nacional"] = {"sitrep": meta["sitrep"], "corte": meta["corte"], "url": enlaces["nacional"]}
            except Exception as error:  # noqa: BLE001
                avisos.append(f"Albergues: no se pudo leer el informe nacional ({type(error).__name__}: {error}).")

    if not informes:
        print("No se pudo leer ningún informe provincial; no se modifica sngr_afectacion.json.", file=sys.stderr)
        return 1

    nuevo = sngr.construir(informes, CANTONES_COSTA, albergues, fuentes)
    nuevo["avisos"] = avisos + nuevo["avisos"]
    # Conserva lo anterior de las provincias que esta vez no se pudieron leer
    leidas = {inf["provincia"] for inf in informes}
    for nombre, reg in (anterior.get("cantones") or {}).items():
        if reg.get("provincia") not in leidas and nombre not in nuevo["cantones"]:
            nuevo["cantones"][nombre] = reg
    for prov, fuente in (anterior.get("fuentes") or {}).items():
        nuevo["fuentes"].setdefault(prov, fuente)

    salida = json.dumps(nuevo, ensure_ascii=False, indent=1, sort_keys=True)
    destino = sngr.ARCHIVO
    if destino.exists() and destino.read_text(encoding="utf-8") == salida + "\n":
        print("Sin cambios en la afectación oficial.")
        return 0
    destino.write_text(salida + "\n", encoding="utf-8")
    print(f"sngr_afectacion.json actualizado: {len(nuevo['cantones'])} cantones, corte {nuevo['corte']}.")
    for a in nuevo["avisos"]:
        print("AVISO:", a)
    return 0


if __name__ == "__main__":
    sys.exit(main())
