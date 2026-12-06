#!/usr/bin/env python3
"""Generador de plantillas para ampliar mi_letra.json (md2gcode).

Pregunta qué símbolos quieres añadir y cuántas variantes manuscritas de
cada uno, y genera:

  1. Una plantilla en PDF (Carta) con una celda por variante, rotulada con
     el símbolo y el número de variante, con guías de línea base, altura x,
     altura de mayúsculas y descendente, más 4 marcas de registro en las
     esquinas para que el vectorizador pueda alinear el escaneo.
  2. Un archivo plantilla.json con la geometría exacta de cada celda
     (posición en puntos PDF, base, cap y origen x), que usa
     vectorizar_simbolos.py para recortar y calibrar cada celda.

Uso interactivo (pregunta en consola):

    python3 generar_plantilla.py

Uso directo:

    python3 generar_plantilla.py --simbolos "α β π → $ # / _" --variantes 3
    python3 generar_plantilla.py --simbolos "α β" --variantes 2 --salida mi_plantilla.pdf

Flujo: imprime la plantilla, escribe cada símbolo a mano con pluma negra
respetando las guías (la línea continua es la base, la discontinua de
arriba es la altura de mayúsculas), y escanea la hoja a 300 DPI en gris
o color. Después pasa el escaneo a vectorizar_simbolos.py.

Coordenadas (verificado contra mi_letra.json): unidades EM, Y hacia arriba,
base en y=250, mayúsculas en y=750, altura x en y=605. Cada celda cubre
1200 x 1200 unidades EM (de y=-150 a y=1050) a 0.1 puntos por unidad.
El borde izquierdo de la celda es x=0; la tinta puede salirse (valores
negativos y mayores que el ancho), igual que en el archivo original.
"""

import argparse
import json
import os
import sys

from reportlab.lib.pagesizes import LETTER
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen import canvas

# --- Constantes del formato de mi_letra.json (verificadas en el archivo) ---
UNITS_PER_EM = 1000
BASELINE = 250.0
CAP_HEIGHT = 750.0
X_HEIGHT = 605.0  # altura x medida: la "a" llega a y=605.1
DESCENDENTE = 0.0

# --- Geometría de la plantilla (puntos PDF, 1 pt = 1/72 pulgada) ---
ANCHO_PAG, ALTO_PAG = LETTER  # Carta: 612 x 792 pt
MARGEN = 36.0
CELDA_ANCHO = 120.0
CELDA_ALTO = 120.0
ESCALA_PT_POR_UNIDAD = 0.1  # 120 pt = 1200 unidades EM
Y_MIN_EM = -150.0
COLUMNAS = 4
ETIQUETA_ALTO = 18.0
FILA_ALTO = CELDA_ALTO + ETIQUETA_ALTO + 10.0
MARCA_LADO = 12.0  # marcas de registro: cuadrados negros de 12x12 pt

FUENTE = "DejaVuSans"
# Rutas donde buscar DejaVu Sans según el sistema (Debian/Ubuntu, Arch,
# macOS). Si no está en ninguna, se usa Helvetica y las etiquetas salen
# como código Unicode (U+03B1) en vez del glifo.
RUTAS_FUENTE = [
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/TTF/DejaVuSans.ttf",
    "/System/Library/Fonts/Supplemental/DejaVuSans.ttf",
    "/usr/local/share/fonts/DejaVuSans.ttf",
]

# El alfabeto completo para empezar una letra desde cero: los mismos 87
# símbolos de una fuente típica de md2gcode (minúsculas, acentuadas y ñ,
# mayúsculas, acentuadas y Ñ, dígitos y signos).
ALFABETO = list("abcdefghijklmnopqrstuvwxyzáéíóúñ"
                "ABCDEFGHIJKLMNOPQRSTUVWXYZÁÉÍÓÚÑ"
                "0123456789"
                "!\"'(),-.:;?¡¿")


def _registrar_fuente(ruta_opcional=None):
    """Registra DejaVu Sans (cubre griegas, flechas y símbolos).

    Si se pasa una ruta .ttf, se usa esa. Si no, se busca DejaVu en las
    rutas habituales del sistema. Si no está en ninguna, usa Helvetica y
    las etiquetas salen como código Unicode (U+03B1) en vez del glifo.
    """
    rutas = ([ruta_opcional] if ruta_opcional else []) + RUTAS_FUENTE
    for ruta in rutas:
        if not ruta or not os.path.exists(ruta):
            continue
        try:
            pdfmetrics.registerFont(TTFont(FUENTE, ruta))
            return FUENTE
        except Exception:
            continue
    print("AVISO: no se encontró DejaVu Sans; las etiquetas saldrán como "
          "código Unicode (U+03B1) en vez del símbolo.")
    return "Helvetica"


def _etiqueta(simbolo, fuente):
    if fuente == FUENTE:
        return simbolo
    return "U+%04X" % ord(simbolo)


def _y_pt_desde_em(y_em, y_base_celda_pt):
    """Convierte una y en EM a puntos PDF dentro de una celda."""
    return y_base_celda_pt + (y_em - Y_MIN_EM) * ESCALA_PT_POR_UNIDAD


def dibujar_celda(c, x_pt, y_pt, simbolo, variante, fuente):
    """Dibuja una celda: etiqueta, marco, guías y la etiqueta del símbolo."""
    # Etiqueta encima de la celda.
    c.setFont(fuente, 14)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(x_pt, y_pt + CELDA_ALTO + 4,
                 "%s  ·  variante %d" % (_etiqueta(simbolo, fuente), variante))
    # Marco de la celda (gris claro).
    c.setStrokeColorRGB(0.75, 0.75, 0.75)
    c.setLineWidth(0.5)
    c.rect(x_pt, y_pt, CELDA_ANCHO, CELDA_ALTO, stroke=1, fill=0)
    # Guías en gris claro 0.8 (≈204) para que el vectorizador las ignore:
    # el umbral de tinta es 160. La base también va en 0.8 (antes iba en
    # 0.6 ≈ 153 y el vectorizador la leía como tinta).
    c.setStrokeColorRGB(0.8, 0.8, 0.8)
    # Línea base (continua).
    c.setLineWidth(1.0)
    c.line(x_pt, _y_pt_desde_em(BASELINE, y_pt),
           x_pt + CELDA_ANCHO, _y_pt_desde_em(BASELINE, y_pt))
    # Altura de mayúsculas (discontinua).
    c.setDash(4, 3)
    c.line(x_pt, _y_pt_desde_em(CAP_HEIGHT, y_pt),
           x_pt + CELDA_ANCHO, _y_pt_desde_em(CAP_HEIGHT, y_pt))
    # Altura x (punteada).
    c.setDash(1, 3)
    c.line(x_pt, _y_pt_desde_em(X_HEIGHT, y_pt),
           x_pt + CELDA_ANCHO, _y_pt_desde_em(X_HEIGHT, y_pt))
    # Descendente (punteada).
    c.line(x_pt, _y_pt_desde_em(DESCENDENTE, y_pt),
           x_pt + CELDA_ANCHO, _y_pt_desde_em(DESCENDENTE, y_pt))
    c.setDash()  # sin guiones a partir de aquí


def _posiciones_celdas(n_celdas):
    """Reparte las celdas en páginas de COLUMNAS columnas.

    Devuelve una lista de (página, x_pt, y_pt) con y_pt = esquina inferior.
    """
    por_pagina = COLUMNAS * 4
    posiciones = []
    for i in range(n_celdas):
        pagina = i // por_pagina + 1
        dentro = i % por_pagina
        fila = dentro // COLUMNAS
        col = dentro % COLUMNAS
        x_pt = MARGEN + col * (CELDA_ANCHO + 10.0)
        # La primera fila va arriba; y_pt es la esquina inferior de la celda.
        y_sup = ALTO_PAG - MARGEN - 24.0 - fila * FILA_ALTO - ETIQUETA_ALTO
        y_pt = y_sup - CELDA_ALTO
        posiciones.append((pagina, x_pt, y_pt))
    return posiciones


def generar(simbolos, variantes, ruta_pdf, ruta_fuente=None,
            aviso_grande=True):
    """Genera la plantilla PDF y devuelve la lista de celdas (geometría)."""
    fuente = _registrar_fuente(ruta_fuente)
    celdas = []
    for simbolo in simbolos:
        for v in range(1, variantes + 1):
            celdas.append({"simbolo": simbolo, "variante": v})
    if aviso_grande and len(celdas) > 100:
        print("AVISO: plantilla grande: %d celdas (%d página(s)). Revisa que "
              "de verdad necesitas tantos símbolos."
              % (len(celdas), (len(celdas) + 15) // 16))
    posiciones = _posiciones_celdas(len(celdas))

    c = canvas.Canvas(ruta_pdf, pagesize=LETTER)
    c.setTitle("Plantilla de símbolos para md2gcode")
    pagina_actual = 0
    for celda, (pagina, x_pt, y_pt) in zip(celdas, posiciones):
        if pagina != pagina_actual:
            if pagina_actual:
                c.showPage()
            pagina_actual = pagina
            # Título y marcas de registro en cada página. El título
            # empieza en x=60 porque la marca superior-izquierda ocupa
            # x 36-48: si empieza en el margen, las letras se pegan a la
            # marca y el vectorizador no la detecta.
            c.setFont(fuente, 12)
            c.setFillColorRGB(0, 0, 0)
            c.drawString(MARGEN + MARCA_LADO + 12, ALTO_PAG - MARGEN - 16,
                         "Símbolos para md2gcode — escribe con pluma negra")
            c.setFillColorRGB(0, 0, 0)
            for mx, my in ((MARGEN, MARGEN),
                           (ANCHO_PAG - MARGEN - MARCA_LADO, MARGEN),
                           (MARGEN, ALTO_PAG - MARGEN - MARCA_LADO),
                           (ANCHO_PAG - MARGEN - MARCA_LADO,
                            ALTO_PAG - MARGEN - MARCA_LADO)):
                c.rect(mx, my, MARCA_LADO, MARCA_LADO, stroke=0, fill=1)
        dibujar_celda(c, x_pt, y_pt, celda["simbolo"], celda["variante"], fuente)
        celda["pagina"] = pagina
        celda["x_pt"] = round(x_pt, 2)
        celda["y_pt"] = round(y_pt, 2)
        celda["ancho_pt"] = CELDA_ANCHO
        celda["alto_pt"] = CELDA_ALTO
        celda["base_y_pt"] = round(_y_pt_desde_em(BASELINE, y_pt), 2)
        celda["cap_y_pt"] = round(_y_pt_desde_em(CAP_HEIGHT, y_pt), 2)
        celda["x0_pt"] = round(x_pt, 2)
    c.save()
    return celdas


def guardar_json(celdas, ruta_json):
    """Guarda la geometría de la plantilla para el vectorizador."""
    datos = {
        "format": "md2gcode-plantilla-v1",
        "units_per_em": UNITS_PER_EM,
        "baseline": BASELINE,
        "cap_height": CAP_HEIGHT,
        "pagina": {"ancho_pt": ANCHO_PAG, "alto_pt": ALTO_PAG,
                   "margen_pt": MARGEN},
        "celda": {"ancho_pt": CELDA_ANCHO, "alto_pt": CELDA_ALTO,
                  "escala_pt_por_unidad": ESCALA_PT_POR_UNIDAD,
                  "y_min_em": Y_MIN_EM},
        "marcas_registro_pt": [
            [MARGEN, MARGEN],
            [ANCHO_PAG - MARGEN - MARCA_LADO, MARGEN],
            [MARGEN, ALTO_PAG - MARGEN - MARCA_LADO],
            [ANCHO_PAG - MARGEN - MARCA_LADO,
             ALTO_PAG - MARGEN - MARCA_LADO],
        ],
        "celdas": celdas,
    }
    with open(ruta_json, "w", encoding="utf-8") as f:
        json.dump(datos, f, ensure_ascii=False, indent=2)
    return datos


def _limitar_variantes(v):
    """Limita las variantes a 1..6, avisando si hubo que recortar."""
    if v < 1 or v > 6:
        print("AVISO: variantes fuera de rango (1-6); se usa %d."
              % max(1, min(6, v)))
    return max(1, min(6, v))


def _preguntar():
    print("¿Qué símbolos quieres añadir a tu letra?")
    print("Escríbelos separados por espacios. Ejemplos: α β π → ∑ √ $ # / _")
    print("O escribe 'alfabeto' para el alfabeto completo (87 símbolos).")
    texto = input("Símbolos: ").strip()
    if texto.lower() == "alfabeto":
        simbolos = list(ALFABETO)
    else:
        simbolos = []
        for s in texto.split():
            if s not in simbolos:
                simbolos.append(s)
    while not simbolos:
        print("No escribiste ningún símbolo.")
        texto = input("Símbolos: ").strip()
        if texto.lower() == "alfabeto":
            simbolos = list(ALFABETO)
        else:
            for s in texto.split():
                if s not in simbolos:
                    simbolos.append(s)
    try:
        variantes = int(input("¿Cuántas variantes manuscritas por símbolo? [3]: ")
                        .strip() or "3")
    except ValueError:
        variantes = 3
    variantes = _limitar_variantes(variantes)
    salida = input("Nombre del PDF [plantilla.pdf]: ").strip() or "plantilla.pdf"
    return simbolos, variantes, salida


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Genera la plantilla PDF para escribir nuevos símbolos a mano.")
    ap.add_argument("--simbolos", help='Símbolos separados por espacios, p. ej. "α β →"')
    ap.add_argument("--alfabeto", action="store_true",
                    help="Usa el alfabeto completo (87 símbolos: a-z, "
                         "acentuadas y ñ, A-Z, acentuadas y Ñ, 0-9 y signos)")
    ap.add_argument("--variantes", type=int, default=3,
                    help="Variantes manuscritas por símbolo (1-6, por defecto 3)")
    ap.add_argument("--salida", default="plantilla.pdf",
                    help="Ruta del PDF (por defecto plantilla.pdf)")
    ap.add_argument("--fuente",
                    help="Ruta a un archivo .ttf para las etiquetas de la "
                         "plantilla (por defecto busca DejaVu Sans en el sistema)")
    args = ap.parse_args(argv)

    if args.alfabeto:
        simbolos = list(ALFABETO)
        variantes = _limitar_variantes(args.variantes)
        salida = args.salida
    elif args.simbolos:
        simbolos = []
        for s in args.simbolos.split():
            if s not in simbolos:
                simbolos.append(s)
        variantes = _limitar_variantes(args.variantes)
        salida = args.salida
    else:
        simbolos, variantes, salida = _preguntar()

    if not simbolos:
        print("ERROR: no se dio ningún símbolo.")
        return 1
    if not salida.lower().endswith(".pdf"):
        print("ERROR: la salida debe ser un PDF (terminar en .pdf): %s"
              % salida)
        return 1

    # Cada símbolo debe ser un solo carácter: el formato de la fuente
    # usa la clave literal (α, →, $...) y el fusionador lo exige.
    malos = [s for s in simbolos if len(s) != 1]
    if malos:
        print("ERROR: estos símbolos no son un solo carácter: %s"
              % ", ".join(malos))
        print("Escribe cada símbolo por separado (p. ej. \"α β\" y no \"αβ\").")
        return 1

    # Crea la carpeta de salida si no existe.
    carpeta = os.path.dirname(os.path.abspath(salida))
    os.makedirs(carpeta, exist_ok=True)

    if "$" in simbolos:
        print("AVISO: el símbolo $ es especial en md2gcode: $...$ marca "
              "expresiones LaTeX. El glifo se puede crear igual, pero un $ "
              "literal en el texto se interpretará como LaTeX; revisa el "
              "README, sección 'El caso especial del $'.")
    celdas = generar(simbolos, variantes, salida, ruta_fuente=args.fuente,
                     aviso_grande=simbolos != list(ALFABETO))
    ruta_json = os.path.splitext(salida)[0] + ".json"
    guardar_json(celdas, ruta_json)
    paginas = max(c["pagina"] for c in celdas)
    print("Plantilla lista: %s (%d celdas, %d página(s))" %
          (salida, len(celdas), paginas))
    print("Geometría para el vectorizador: %s" % ruta_json)
    print("Imprime en Carta al 100%, escribe con pluma negra y escanea a 300 DPI.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
