"""Pruebas sin red de la lectura de los informes de la SNGR (afectación por El Niño por cantón).

Ejecutar:  python -m unittest test_sngr -v
Los textos de prueba reproducen lo que entrega ``pdftotext -raw`` en los informes reales: nombres de cantón partidos en
varias líneas, tabla cortada por página con el encabezado repetido, columnas que algunos informes omiten y el total sin
número de fila.
"""
import json
import unittest

import cantones_costa as cc
import sngr_afectacion as sa

# Esmeraldas: sin columnas «fallecidas» ni «heridas»; «Total general» partido en dos líneas
TEXTO_ESMERALDAS = """4. Detallede afectaciones por cantones
Los cantonescon mayor impacto: Esmeraldas con 15.322 personas.
No.
Cantón
Nro. de eventos
Personas impactadas
Personas afectadas
Personas damnificadas
Familias afectadas
Familias damnificadas
Viviendas afectadas
Viviendas destruidas
Puentes afectados
1 Esmeraldas 83 15⁠.⁠322 2⁠.⁠714 12⁠.⁠608 1⁠.⁠400 7.454 5⁠.⁠196 8 2
2 EloyAlfaro 24 6⁠.⁠841 6⁠.⁠841 - 1⁠.⁠953 - 1⁠.⁠953 - -
3 Total
general 107 22.163 9.555 12.608 3.353 7.454 7.149 8 2
Fuente: Unidades de Monitoreo SNGR.
Recurrencia de eventos vs personas impactadas por mes
"""

# Manabí: nombres partidos en varias líneas; el número de fila a veces va solo en su línea
TEXTO_MANABI = """4. Detalle de afectaciones por cantones
No.
Cantón
Nro. de eventos
Personas fallecidas
Personas heridas
Personas impactadas
Personas afectadas
Personas damnificadas
Familias afectadas
Familias damnificadas
Viviendas afectadas
Viviendas destruidas
1
San
Vicente 11 8 48 10.442 5.410 5.032 1.468 2.382 6.864 61
2 Tosagua 10 - - 3.236 1.704 1.532 726 680 1.309 10
3 Rocafuert
e
11 1 - 1.967 700 1.267 286 467 563 -
4 24De
Mayo 6 - - 5 - 5 - 2 - 2
5 Total
general 38 9 48 15.650 7.814 7.836 2.480 3.531 8.736 73
Fuente: SNGR.
Recurrencia de eventos vs personas impactadas por mes
"""

# El Oro: tabla cortada por página (encabezado repetido) y total «Total 219 …» sin número de fila ni «general»
TEXTO_EL_ORO = """4. Detalle de afectaciones por cantones
No.
Cantón
Nro. de eventos
Personas fallecidas
Personas impactadas
Personas afectadas
Personas damnificadas
Familias afectadas
Familias damnificadas
Viviendas afectadas
Viviendas destruidas
1 Machala 22 1 14.208 3.725 10.483 1.983 7.229 5.022 -
2 Piñas 36 1 16 15 1 5 1 6 -SecretaríaNacional De Gestión de Riesgos
Fecha y hora de publicación: lunes, 14 de diciembre de 2026 - 15:40:02 / página 3 de 7 No.
Cantón
Nro. de eventos
Personas fallecidas
Personas impactadas
3 Atahualpa 10 - 13 9 4 6 1 7 -
Total 68 2 14.237 3.749 10.488 1.994 7.231 5.035 0
Fuente: SNGR.
Recurrencia de eventos vs personas impactadas por mes
"""


class PruebasLectura(unittest.TestCase):
    def test_normalizar(self):
        self.assertEqual(sa.normalizar("San Jacinto De Yaguachi"), "sanjacintodeyaguachi")
        self.assertEqual(sa.normalizar("Marcabelí"), "marcabeli")
        self.assertEqual(sa.normalizar("24 de Mayo"), "24demayo")

    def test_numeros(self):
        self.assertEqual(sa._numero("12.130"), 12130)
        self.assertEqual(sa._numero("-"), 0)
        self.assertEqual(sa._numero("1.607,52"), 1607.52)

    def test_esmeraldas_sin_columnas_de_fallecidos(self):
        d = sa.parsear_cantones(TEXTO_ESMERALDAS.replace("⁠", ""))
        self.assertEqual(list(d["cantones"]), ["Esmeraldas", "EloyAlfaro"])
        self.assertEqual(d["cantones"]["Esmeraldas"]["impactadas"], 15322)
        self.assertEqual(d["cantones"]["Esmeraldas"]["fallecidos"], 0)     # la columna no existe: cuenta como 0
        self.assertEqual(d["total"]["impactadas"], 22163)

    def test_nombres_partidos_en_varias_lineas(self):
        d = sa.parsear_cantones(TEXTO_MANABI)
        self.assertEqual([sa.normalizar(n) for n in d["cantones"]], ["sanvicente", "tosagua", "rocafuerte", "24demayo"])
        self.assertEqual(d["cantones"]["San\nVicente".replace("\n", " ")]["fallecidos"], 8)
        suma = sum(f["impactadas"] for f in d["cantones"].values())
        self.assertEqual(suma, d["total"]["impactadas"])

    def test_total_sin_numero_y_tabla_cortada_por_pagina(self):
        d = sa.parsear_cantones(TEXTO_EL_ORO)
        self.assertEqual(list(d["cantones"]), ["Machala", "Piñas", "Atahualpa"])
        self.assertEqual(d["cantones"]["Piñas"]["viviendas_afectadas"], 6)    # la última cifra va pegada a otro texto
        self.assertEqual(d["total"]["impactadas"], 14237)
        self.assertEqual(sum(f["impactadas"] for f in d["cantones"].values()), 14237)

    def test_sin_seccion_levanta_error(self):
        with self.assertRaises(ValueError):
            sa.parsear_cantones("texto sin la sección")

    def test_metadatos(self):
        t = ("SitRep 52 – Lluvias con incidencia del Evento El Niño INFORME DE SITUACIÓN PROVINCIAL - LOSRÍOS\n"
             "Este informe cubre el período desde el 29/08/2026, 00:00 hasta el 14/12/2026, 15:39")
        m = sa.metadatos_informe(t)
        self.assertEqual((m["sitrep"], m["provincia"], m["corte"]), (52, "Los Ríos", "2026-12-14 15:39"))


class PruebasUnionConCantones(unittest.TestCase):
    def test_nombres_de_la_sngr_se_emparejan_con_el_catalogo(self):
        casos = [
            ("Guayas", "Salitre (Urbina Jado)", "Salitre"),
            ("Guayas", "Gnral. Antonio Elizalde (cucay)", "General Antonio Elizalde (Bucay)"),
            ("Guayas", "Crnel. Marcelino Maridueña", "Coronel Marcelino Maridueña"),
            ("Guayas", "San Jacinto De Yaguachi", "San Jacinto de Yaguachi"),
            ("Guayas", "Duran", "Durán"),
            ("Guayas", "Simon Bolivar", "Simón Bolívar"),
            ("Esmeraldas", "Quininde", "Quinindé"),
            ("Manabí", "24 De Mayo", "24 de Mayo"),
            ("Santo Domingo de los Tsáchilas", "Santo Domingo", "Santo Domingo"),
        ]
        for prov, sngr, esperado in casos:
            with self.subTest(sngr):
                self.assertEqual(sa.emparejar(sngr, cc.CANTONES_COSTA, prov), esperado)

    def test_cantones_del_modelo_existen_en_el_catalogo(self):
        import modelo_riesgo as mr
        nombres = {c["n"] for c in cc.CANTONES_COSTA}
        for c in mr.CANTONES:
            self.assertIn(sa.NOMBRE_MODELO.get(c["canton"], c["canton"]), nombres)

    def test_construir_avisa_si_la_suma_no_cuadra(self):
        datos = {"cantones": {"Esmeraldas": {k: 0 for k in sa.CLAVES_GUARDADAS} | {"impactadas": 10}},
                 "total": {k: 0 for k in sa.CLAVES_GUARDADAS} | {"impactadas": 99}}
        out = sa.construir([{"provincia": "Esmeraldas", "datos": datos, "meta": {"corte": "2026-12-14 10:00"}}], cc.CANTONES_COSTA)
        self.assertTrue(any("no coincide" in a for a in out["avisos"]))

    def test_mas_afectado_y_desempate(self):
        c = {
            "A": {"impactadas": 100, "fallecidos": 2},
            "B": {"impactadas": 300, "fallecidos": 2},
            "C": {"impactadas": 50, "fallecidos": 0},
        }
        self.assertEqual(sa.mas_afectado(c, "impactadas"), "B")
        self.assertEqual(sa.mas_afectado(c, "fallecidos"), "B")            # empate en 2 fallecidos: manda impactadas
        self.assertEqual(sa.mas_afectado(c, "impactadas", entre=["A", "C"]), "A")
        self.assertIsNone(sa.mas_afectado({"X": {"impactadas": 0}}, "impactadas"))


class PruebasAlbergues(unittest.TestCase):
    TEXTO = ("5.1. Alojamientos Temporales Abiertos\nDesde el 29 de agosto se han activado 3 alojamientos.\n"
             "No. Provincia Canton Parroquia Tipo Nombre Apertura Familias Personas\n"
             "1 Los Ríos Babahoyo Pimocha Albergue temporal Sala De Catequesis De La Iglesia San Juan 2026-11-26 Bautista 6 15\n"
             "2 Los Ríos Babahoyo Dr. Camilo Ponce Albergue temporal Coliseo 2026-11-25 36 112\n"
             "3 Sto Domingo Santo Domingo Santo Domingo De Los Colorados Albergue temporal Unidad 2026-12-07 5 20\n"
             "- 47 147\nFuente: SNGR\n5.2. Alojamientos Temporales Cerrados")

    def test_suma_por_canton(self):
        # la fila 1 trae «Bautista» después de la fecha: no cuadra con el patrón; se deja fuera de la suma de totales a propósito
        texto = self.TEXTO.replace("2026-11-26 Bautista 6 15", "2026-11-26 6 15")
        prov = {"Los Ríos": ["Babahoyo"], "Santo Domingo de los Tsáchilas": ["Santo Domingo"]}
        a = sa.parsear_albergues(texto, prov)
        self.assertEqual(a["Los Ríos|babahoyo"], {"familias": 42, "personas": 127})
        self.assertEqual(a["Santo Domingo de los Tsáchilas|santodomingo"], {"familias": 5, "personas": 20})

    def test_fila_mal_leida_levanta_error(self):
        prov = {"Los Ríos": ["Babahoyo"]}
        with self.assertRaises(ValueError):
            sa.parsear_albergues(self.TEXTO, prov)


class PruebasArchivoJson(unittest.TestCase):
    """Comprobaciones sobre el sngr_afectacion.json que viaja en el repositorio (si existe)."""

    def setUp(self):
        self.datos = sa.cargar()
        if not self.datos:
            self.skipTest("todavía no existe sngr_afectacion.json")

    def test_cantones_conocidos(self):
        nombres = {c["n"] for c in cc.CANTONES_COSTA}
        self.assertFalse(set(self.datos["cantones"]) - nombres)

    def test_sin_avisos_de_lectura(self):
        self.assertEqual([a for a in self.datos["avisos"] if "no coincide" in a], [])

    def test_impactadas_es_afectadas_mas_damnificadas(self):
        for nombre, r in self.datos["cantones"].items():
            with self.subTest(nombre):
                self.assertLessEqual(abs(r["impactadas"] - (r["afectadas"] + r["damnificadas"])), 1)

    def test_es_json_valido_y_tiene_corte(self):
        json.dumps(self.datos)
        self.assertRegex(self.datos["corte"], r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}$")


if __name__ == "__main__":
    unittest.main()
