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
1200 x 1200 unidades EM (de y=-150 a y=1050) a 0.05 puntos por unidad
(celda densa de 60 pt = 21.2 mm de lado). El borde izquierdo de la celda
es x=0; la tinta puede salirse (valores negativos y mayores que el ancho),
igual que en el archivo original.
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

# Celda densa por defecto: 60 pt de lado ≈ 21.2 mm. Mantiene el mismo
# rango EM vertical (Y_MIN_EM..Y_MIN_EM+1200) y el mismo ancho EM que la
# plantilla original, solo que a escala 0.05 pt/unidad en vez de 0.1.
CELDA_LADO_PT = 60.0
ANCHO_EM = 1200.0                    # rango EM horizontal que cubre la celda
Y_MIN_EM = -150.0                    # borde inferior de la celda en EM
Y_MAX_EM = Y_MIN_EM + ANCHO_EM       # = 1050
ESCALA_PT_POR_UNIDAD = CELDA_LADO_PT / ANCHO_EM  # 0.05 pt/unidad

# Rejilla densa: 8 columnas y las filas que quepan (objetivo 64/pág).
COLUMNAS = 8
SEPARACION_COL_PT = 6.0
SEPARACION_FILA_PT = 4.0

ETIQUETA_ALTO = 12.0                 # alto de la franja de etiqueta
MARCA_LADO = 12.0  # marcas de registro: cuadrados negros de 12x12 pt

# Altura reservada en la parte superior para el título de la página.
TITULO_ALTO = 22.0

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


def _y_pt_desde_em(y_em, y_base_celda_pt, escala_pt_por_unidad):
    """Convierte una y en EM a puntos PDF dentro de una celda."""
    return y_base_celda_pt + (y_em - Y_MIN_EM) * escala_pt_por_unidad


def dibujar_celda(c, x_pt, y_pt, simbolo, variante, fuente,
                  celda_lado_pt, escala_pt_por_unidad):
    """Dibuja una celda: etiqueta, marco, guías y la etiqueta del símbolo."""
    # Etiqueta encima de la celda (8 pt: legible y ocupa ~11-12 pt de alto).
    c.setFont(fuente, 8)
    c.setFillColorRGB(0, 0, 0)
    c.drawString(x_pt, y_pt + celda_lado_pt + 3,
                 "%s · v%d" % (_etiqueta(simbolo, fuente), variante))
    # Marco de la celda (gris claro).
    c.setStrokeColorRGB(0.75, 0.75, 0.75)
    c.setLineWidth(0.4)
    c.rect(x_pt, y_pt, celda_lado_pt, celda_lado_pt, stroke=1, fill=0)
    # Guías en gris claro 0.8 (≈204) para que el vectorizador las ignore:
    # el umbral de tinta es 160. La base también va en 0.8.
    c.setStrokeColorRGB(0.8, 0.8, 0.8)
    # Línea base (continua).
    c.setLineWidth(0.7)
    c.line(x_pt, _y_pt_desde_em(BASELINE, y_pt, escala_pt_por_unidad),
           x_pt + celda_lado_pt,
           _y_pt_desde_em(BASELINE, y_pt, escala_pt_por_unidad))
    # Altura de mayúsculas (discontinua).
    c.setDash(3, 2)
    c.line(x_pt, _y_pt_desde_em(CAP_HEIGHT, y_pt, escala_pt_por_unidad),
           x_pt + celda_lado_pt,
           _y_pt_desde_em(CAP_HEIGHT, y_pt, escala_pt_por_unidad))
    # Altura x (punteada).
    c.setDash(1, 2)
    c.line(x_pt, _y_pt_desde_em(X_HEIGHT, y_pt, escala_pt_por_unidad),
           x_pt + celda_lado_pt,
           _y_pt_desde_em(X_HEIGHT, y_pt, escala_pt_por_unidad))
    # Descendente (punteada).
    c.line(x_pt, _y_pt_desde_em(DESCENDENTE, y_pt, escala_pt_por_unidad),
           x_pt + celda_lado_pt,
           _y_pt_desde_em(DESCENDENTE, y_pt, escala_pt_por_unidad))
    c.setDash()  # sin guiones a partir de aquí


def _filas_por_pagina(celda_lado_pt):
    """Calcula cuántas filas de celdas caben en una página Carta."""
    fila_alto = celda_lado_pt + ETIQUETA_ALTO + SEPARACION_FILA_PT
    # Espacio vertical disponible entre el título (arriba) y el margen
    # inferior, dejando sitio para las marcas de registro.
    y_techo = ALTO_PAG - MARGEN - MARCA_LADO - TITULO_ALTO
    y_suelo = MARGEN + MARCA_LADO
    alto_util = y_techo - y_suelo
    filas = int((alto_util + SEPARACION_FILA_PT) // fila_alto)
    return max(1, filas)


def _posiciones_celdas(n_celdas, columnas, celda_lado_pt):
    """Reparte las celdas en páginas de `columnas` columnas.

    Devuelve una lista de (página, x_pt, y_pt) con y_pt = esquina inferior.
    """
    filas = _filas_por_pagina(celda_lado_pt)
    fila_alto = celda_lado_pt + ETIQUETA_ALTO + SEPARACION_FILA_PT
    por_pagina = columnas * filas
    posiciones = []
    for i in range(n_celdas):
        pagina = i // por_pagina + 1
        dentro = i % por_pagina
        fila = dentro // columnas
        col = dentro % columnas
        x_pt = MARGEN + col * (celda_lado_pt + SEPARACION_COL_PT)
        # La primera fila va arriba; y_pt es la esquina inferior de la celda.
        y_sup = (ALTO_PAG - MARGEN - MARCA_LADO - TITULO_ALTO
                 - fila * fila_alto - ETIQUETA_ALTO)
        y_pt = y_sup - celda_lado_pt
        posiciones.append((pagina, x_pt, y_pt))
    return posiciones, filas


def generar(simbolos, variantes, ruta_pdf, ruta_fuente=None,
            aviso_grande=True, columnas=None, celda_lado_pt=None):
    """Genera la plantilla PDF y devuelve la lista de celdas (geometría)."""
    if columnas is None:
        columnas = COLUMNAS
    if celda_lado_pt is None:
        celda_lado_pt = CELDA_LADO_PT
    escala_pt_por_unidad = celda_lado_pt / ANCHO_EM

    fuente = _registrar_fuente(ruta_fuente)
    celdas = []
    for simbolo in simbolos:
        for v in range(1, variantes + 1):
            celdas.append({"simbolo": simbolo, "variante": v})
    posiciones, filas = _posiciones_celdas(len(celdas), columnas, celda_lado_pt)
    por_pagina = columnas * filas
    if aviso_grande and len(celdas) > 200:
        print("AVISO: plantilla grande: %d celdas (%d página(s)). Revisa que "
              "de verdad necesitas tantos símbolos."
              % (len(celdas), (len(celdas) + por_pagina - 1) // por_pagina))

    c = canvas.Canvas(ruta_pdf, pagesize=LETTER)
    c.setTitle("Plantilla de símbolos para md2gcode")
    pagina_actual = 0
    for celda, (pagina, x_pt, y_pt) in zip(celdas, posiciones):
        if pagina != pagina_actual:
            if pagina_actual:
                c.showPage()
            pagina_actual = pagina
            # Título y marcas de registro en cada página. El título
            # empieza a la derecha de la marca superior-izquierda.
            c.setFont(fuente, 11)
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
        dibujar_celda(c, x_pt, y_pt, celda["simbolo"], celda["variante"],
                      fuente, celda_lado_pt, escala_pt_por_unidad)
        celda["pagina"] = pagina
        celda["x_pt"] = round(x_pt, 2)
        celda["y_pt"] = round(y_pt, 2)
        celda["ancho_pt"] = celda_lado_pt
        celda["alto_pt"] = celda_lado_pt
        celda["base_y_pt"] = round(
            _y_pt_desde_em(BASELINE, y_pt, escala_pt_por_unidad), 2)
        celda["cap_y_pt"] = round(
            _y_pt_desde_em(CAP_HEIGHT, y_pt, escala_pt_por_unidad), 2)
        celda["x0_pt"] = round(x_pt, 2)
    c.save()
    return celdas


def guardar_json(celdas, ruta_json, columnas=None, celda_lado_pt=None):
    """Guarda la geometría de la plantilla para el vectorizador."""
    if columnas is None:
        columnas = COLUMNAS
    if celda_lado_pt is None:
        celda_lado_pt = CELDA_LADO_PT
    escala_pt_por_unidad = celda_lado_pt / ANCHO_EM
    filas = _filas_por_pagina(celda_lado_pt)
    datos = {
        "format": "md2gcode-plantilla-v1",
        "units_per_em": UNITS_PER_EM,
        "baseline": BASELINE,
        "cap_height": CAP_HEIGHT,
        "pagina": {"ancho_pt": ANCHO_PAG, "alto_pt": ALTO_PAG,
                   "margen_pt": MARGEN},
        "celda": {"ancho_pt": celda_lado_pt, "alto_pt": celda_lado_pt,
                  "escala_pt_por_unidad": escala_pt_por_unidad,
                  "y_min_em": Y_MIN_EM,
                  "ancho_em": ANCHO_EM},
        "rejilla": {"columnas": columnas,
                    "filas_por_pagina": filas,
                    "celdas_por_pagina": columnas * filas},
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
    # Opciones nuevas (no rompen la CLI existente); por defecto, denso.
    ap.add_argument("--celda-pt", type=float, default=CELDA_LADO_PT,
                    help="Lado de la celda en puntos PDF (por defecto %.1f, "
                         "denso ≈21.2 mm)" % CELDA_LADO_PT)
    ap.add_argument("--columnas", type=int, default=COLUMNAS,
                    help="Columnas por página (por defecto %d, denso)" % COLUMNAS)
    ap.add_argument("--forzar", action="store_true",
                    help="Permite sobrescribir el PDF y el JSON de salida si ya existen")
    args = ap.parse_args(argv)

    # Geometría efectiva (sin tocar globales): por defecto la densa.
    celda_lado_pt = args.celda_pt
    columnas = args.columnas
    if celda_lado_pt <= 0:
        ap.error("--celda-pt debe ser positivo.")
    if columnas <= 0:
        ap.error("--columnas debe ser positivo.")
    ancho_util_pt = ANCHO_PAG - 2 * MARGEN
    if columnas * celda_lado_pt > ancho_util_pt:
        ap.error("La plantilla no cabe en el ancho útil de la hoja Carta: "
                 "%d columnas x %g pt = %g pt; máximo disponible: %g pt."
                 % (columnas, celda_lado_pt, columnas * celda_lado_pt, ancho_util_pt))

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
    ruta_json = os.path.splitext(salida)[0] + ".json"
    existentes = [r for r in (salida, ruta_json) if os.path.exists(r)]
    if existentes and not args.forzar:
        print("ERROR: no se sobrescriben archivos existentes sin --forzar: %s"
              % ", ".join(existentes))
        return 1
    celdas = generar(simbolos, variantes, salida, ruta_fuente=args.fuente,
                     aviso_grande=simbolos != list(ALFABETO),
                     columnas=columnas, celda_lado_pt=celda_lado_pt)
    guardar_json(celdas, ruta_json, columnas=columnas,
                 celda_lado_pt=celda_lado_pt)
    paginas = max(c["pagina"] for c in celdas)
    filas = _filas_por_pagina(celda_lado_pt)
    escala = celda_lado_pt / ANCHO_EM
    print("Plantilla lista: %s (%d celdas, %d página(s))" %
          (salida, len(celdas), paginas))
    print("Rejilla: %d columnas x %d filas = %d celdas/página; celda %.1f pt "
          "(escala %.3f pt/unidad)." %
          (columnas, filas, columnas * filas, celda_lado_pt, escala))
    print("Geometría para el vectorizador: %s" % ruta_json)
    print("Imprime en Carta al 100%, escribe con pluma negra y escanea a 300 DPI.")
    return 0


if __name__ == "__main__":
    sys.exit(main())