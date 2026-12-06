#!/usr/bin/env python3
"""Vectorizador de la plantilla escaneada para ampliar mi_letra.json.

Lee el escaneo de la plantilla (generada con generar_plantilla.py) y el
archivo plantilla.json con la geometría, y produce un fragmento JSON con
los glifos nuevos en el mismo formato de mi_letra.json:

    {"format": "md2gcode-glyphs-v1", "units_per_em": 1000,
     "coordinate_system": "cartesian_y_up",
     "glyphs": {"α": {"width": 350.0, "variants": [[[[x, y], ...], ...]]}}}

Pasos por celda: alinear la página con las 4 marcas de registro (corrige
giro y escala del escaneo), recortar la celda, binarizar (umbral fijo 160:
la tinta negra queda, las guías grises de la plantilla no), limpiar ruido,
esqueletizar a 1 px, trazar polilíneas siguiendo el esqueleto y convertir
a unidades EM (base -> y=250, cap -> y=750, borde izquierdo -> x=0).

Uso:

    python3 vectorizar_simbolos.py escaneo.png plantilla.json
    python3 vectorizar_simbolos.py escaneo.png plantilla.json --salida glifos_nuevos.json
    python3 vectorizar_simbolos.py escaneo.png plantilla.json --dpi 300 --anchos anchos.json

El escaneo no guarda el orden temporal ni los levantamientos de pluma:
cada componente conexa se traza como uno o varios trazos y en los cruces
el trazo se parte (el dibujo final es el mismo). Revisa la vista previa
(vista_previa.png) antes de fusionar: ahí se ven las polilíneas en rojo
sobre el escaneo. Si un trazo quedó mal, corrige glifos_nuevos.json a
mano antes de pasarlo a fusionar_glifos.py.

El ancho (width) es avance, no extensión geométrica: se calcula como el
x máximo de la tinta de todas las variantes + 60 unidades de margen.
Puedes fijar anchos a mano con --anchos archivo.json, p. ej. {"α": 300}.
"""

import argparse
import json
import sys

import cv2
import numpy as np
from skimage.morphology import skeletonize

UMBRAL_TINTA = 160      # < 160 es tinta; las guías (gris ~204) quedan fuera
AREA_MIN_RUIDO = 10     # componentes menores se consideran ruido (px)
EPSILON_SIMPLIFICAR = 1.5  # px, Douglas-Peucker al simplificar trazos
MARGEN_ANCHO = 60.0     # unidades EM que se suman al x máximo para el width


# --------------------------------------------------------------------------
# Alineación con las marcas de registro
# --------------------------------------------------------------------------

def _centros_marcas(img_gris, dpi, marcas_pt, ancho_pag_pt, alto_pag_pt):
    """Busca las 4 marcas de registro negras y devuelve sus centros en px.

    Las marcas son cuadrados de 12 pt en las esquinas de la página. Para
    no confundirlas con letras de las etiquetas, cada candidato se asigna
    a la esquina esperada más cercana (el escaneo está más o menos derecho).

    Devuelve (centros_detectados, centros_esperados) en el orden
    superior-izquierda, superior-derecha, inferior-izquierda,
    inferior-derecha (en coordenadas de imagen, y crece hacia abajo),
    o None si no se encuentran las 4.
    """
    _, binaria = cv2.threshold(img_gris, UMBRAL_TINTA, 255, cv2.THRESH_BINARY_INV)
    contornos, _ = cv2.findContours(binaria, cv2.RETR_EXTERNAL,
                                    cv2.CHAIN_APPROX_SIMPLE)
    escala = dpi / 72.0
    lado_px = 12.0 * escala  # la marca mide 12 pt de lado
    candidatos = []
    for cnt in contornos:
        x, y, w, h = cv2.boundingRect(cnt)
        if abs(w - lado_px) < lado_px * 0.5 and abs(h - lado_px) < lado_px * 0.5:
            candidatos.append((x + w / 2.0, y + h / 2.0))
    if len(candidatos) < 4:
        return None
    # Centros esperados en px de imagen (origen arriba-izquierda).
    # marcas_pt viene en puntos PDF (origen abajo-izquierda); el centro
    # de cada cuadrado está a +6 pt de su esquina inferior-izquierda.
    alto_px = alto_pag_pt * escala
    esquinas = []  # (nombre, centro_esperado)
    for (mx, my) in marcas_pt:
        cx, cy = (mx + 6.0) * escala, alto_px - (my + 6.0) * escala
        if cy < alto_px / 2:
            nombre = "sup-izq" if cx < ancho_pag_pt * escala / 2 else "sup-der"
        else:
            nombre = "inf-izq" if cx < ancho_pag_pt * escala / 2 else "inf-der"
        esquinas.append((nombre, (cx, cy)))
    orden = ["sup-izq", "sup-der", "inf-izq", "inf-der"]
    detectados = {}
    usados = set()
    for nombre, (ex, ey) in esquinas:
        mejor, mejor_d = None, None
        for i, (cx, cy) in enumerate(candidatos):
            if i in usados:
                continue
            d = ((cx - ex) ** 2 + (cy - ey) ** 2) ** 0.5
            if mejor_d is None or d < mejor_d:
                mejor, mejor_d = i, d
        if mejor is None or mejor_d > max(80.0, lado_px * 1.5):
            return None
        usados.add(mejor)
        detectados[nombre] = candidatos[mejor]
    esperados = dict(esquinas)
    return (np.float32([detectados[n] for n in orden]),
            np.float32([esperados[n] for n in orden]))


def alinear_pagina(img_gris, plantilla, dpi):
    """Alinea el escaneo a la geometría de la plantilla.

    Devuelve (imagen_alineada, escala_px_por_pt). Si no se encuentran las
    marcas, devuelve la imagen tal cual (se asume escaneo ya alineado).
    """
    escala = dpi / 72.0
    ancho_px = int(round(plantilla["pagina"]["ancho_pt"] * escala))
    alto_px = int(round(plantilla["pagina"]["alto_pt"] * escala))
    res = _centros_marcas(img_gris, dpi,
                          plantilla["marcas_registro_pt"],
                          plantilla["pagina"]["ancho_pt"],
                          plantilla["pagina"]["alto_pt"])
    if res is None:
        print("AVISO: no se encontraron las 4 marcas de registro; "
              "se usa el escaneo tal cual (revisa que esté derecho y a %d DPI)."
              % dpi)
        return img_gris, escala
    centros_img, esperados = res
    m = cv2.getPerspectiveTransform(centros_img, esperados)
    alineada = cv2.warpPerspective(img_gris, m, (ancho_px, alto_px))
    return alineada, escala


# --------------------------------------------------------------------------
# Trazado del esqueleto
# --------------------------------------------------------------------------

def _vecinos(esqueleto):
    kernel = np.ones((3, 3), dtype=np.float32)
    kernel[1, 1] = 0
    return cv2.filter2D(esqueleto.astype(np.uint8), -1, kernel,
                        borderType=cv2.BORDER_CONSTANT)


def _caminar(esqueleto, visitado, y0, x0, dy_prev=0, dx_prev=0, parar_en_cruce=True):
    """Camina el esqueleto desde (y0, x0) y devuelve la polilínea [(x, y)].

    En cada paso prefiere seguir en la misma dirección (para no girar en
    un cruce). Si parar_en_cruce es True, se detiene al llegar a un píxel
    con más de 2 vecinos.
    """
    trazo = [(x0, y0)]
    visitado[y0, x0] = True
    y, x = y0, x0
    dy, dx = dy_prev, dx_prev
    alto, ancho = esqueleto.shape
    while True:
        opciones = []
        for ddy in (-1, 0, 1):
            for ddx in (-1, 0, 1):
                if ddx == 0 and ddy == 0:
                    continue
                ny, nx = y + ddy, x + ddx
                if 0 <= ny < alto and 0 <= nx < ancho:
                    if esqueleto[ny, nx] and not visitado[ny, nx]:
                        opciones.append((ddy, ddx, ny, nx))
        if not opciones:
            break
        # Preferir seguir recto; si no, cualquier vecino libre.
        opciones.sort(key=lambda o: 0 if (o[0] == dy and o[1] == dx) else 1)
        dy, dx, y, x = opciones[0]
        trazo.append((x, y))
        visitado[y, x] = True
        if parar_en_cruce:
            # ¿Este píxel es un cruce? Cuenta vecinos de esqueleto.
            n = 0
            for ddy in (-1, 0, 1):
                for ddx in (-1, 0, 1):
                    if ddx == 0 and ddy == 0:
                        continue
                    ny, nx = y + ddy, x + ddx
                    if 0 <= ny < alto and 0 <= nx < ancho and esqueleto[ny, nx]:
                        n += 1
            if n > 2:
                break
    return trazo


def trazar_esqueleto(esqueleto):
    """Convierte un esqueleto booleano en una lista de trazos [(x, y), ...]."""
    nvec = _vecinos(esqueleto)
    extremos = esqueleto & (nvec == 1)
    visitado = np.zeros_like(esqueleto, dtype=bool)
    trazos = []
    ys, xs = np.where(extremos)
    for y0, x0 in zip(ys, xs):
        if visitado[y0, x0]:
            continue
        trazo = _caminar(esqueleto, visitado, int(y0), int(x0))
        if len(trazo) >= 2:
            trazos.append(trazo)
    # Restos: lazos cerrados y ramas entre cruces (sin extremo libre).
    ys, xs = np.where(esqueleto & ~visitado)
    for y0, x0 in zip(ys, xs):
        if visitado[y0, x0]:
            continue
        trazo = _caminar(esqueleto, visitado, int(y0), int(x0),
                         parar_en_cruce=False)
        if len(trazo) >= 2:
            # Lazo cerrado: si el final está junto al inicio, ciérralo.
            if abs(trazo[0][0] - trazo[-1][0]) <= 2 and \
               abs(trazo[0][1] - trazo[-1][1]) <= 2:
                trazo.append(trazo[0])
            trazos.append(trazo)
    return trazos


def simplificar(trazo):
    """Simplifica una polilínea (Douglas-Peucker) y garantiza >= 2 puntos."""
    pts = np.array(trazo, dtype=np.float32).reshape(-1, 1, 2)
    simp = cv2.approxPolyDP(pts, EPSILON_SIMPLIFICAR, closed=False)
    puntos = [(float(p[0][0]), float(p[0][1])) for p in simp]
    if len(puntos) == 1:
        # Un punto aislado (un punto de "i" o "."): hazlo un trazo de 2 px.
        x, y = puntos[0]
        puntos.append((x + 1.0, y))
    return puntos


# --------------------------------------------------------------------------
# Vectorización de una celda
# --------------------------------------------------------------------------

def vectorizar_celda(celda_img):
    """Devuelve los trazos de una celda en coordenadas de píxel [(x, y)]."""
    _, binaria = cv2.threshold(celda_img, UMBRAL_TINTA, 255,
                               cv2.THRESH_BINARY_INV)
    tinta = (binaria > 0).astype(np.uint8)
    # Limpieza: quita componentes conexas muy pequeñas (ruido/polvo).
    n, etiquetas, stats, _ = cv2.connectedComponentsWithStats(tinta, 8)
    limpia = np.zeros_like(tinta)
    for i in range(1, n):
        if stats[i, cv2.CC_STAT_AREA] >= AREA_MIN_RUIDO:
            limpia[etiquetas == i] = 1
    if not np.any(limpia):
        return []
    esqueleto = skeletonize(limpia > 0)
    trazos_px = trazar_esqueleto(esqueleto)
    return [simplificar(t) for t in trazos_px if len(t) >= 2]


def a_em(trazos_px, x0_px, base_y_px, escala_em_por_px):
    """Convierte trazos en px a unidades EM (Y hacia arriba, base 250)."""
    trazos_em = []
    for trazo in trazos_px:
        pts = []
        for (x, y) in trazo:
            x_em = (x - x0_px) * escala_em_por_px
            y_em = 250.0 + (base_y_px - y) * escala_em_por_px
            pts.append([round(float(x_em), 1), round(float(y_em), 1)])
        if len(pts) >= 2:
            trazos_em.append(pts)
    return trazos_em


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Vectoriza el escaneo de la plantilla a glifos nuevos.")
    ap.add_argument("escaneo", help="Imagen escaneada de la plantilla (PNG/JPG)")
    ap.add_argument("plantilla", help="plantilla.json generado por generar_plantilla.py")
    ap.add_argument("--salida", default="glifos_nuevos.json",
                    help="Archivo JSON de salida (por defecto glifos_nuevos.json)")
    ap.add_argument("--vista-previa", default="vista_previa.png",
                    help="Imagen de revisión con las polilíneas (por defecto vista_previa.png)")
    ap.add_argument("--dpi", type=int, default=300,
                    help="DPI del escaneo (por defecto 300)")
    ap.add_argument("--anchos", help="JSON opcional {simbolo: width} para fijar anchos")
    args = ap.parse_args(argv)

    with open(args.plantilla, encoding="utf-8") as f:
        plantilla = json.load(f)
    img = cv2.imread(args.escaneo, cv2.IMREAD_GRAYSCALE)
    if img is None:
        print("ERROR: no se pudo leer el escaneo: %s" % args.escaneo)
        return 1
    alineada, escala = alinear_pagina(img, plantilla, args.dpi)

    anchos_fijos = {}
    if args.anchos:
        with open(args.anchos, encoding="utf-8") as f:
            anchos_fijos = json.load(f)

    alto_pag_pt = plantilla["pagina"]["alto_pt"]
    glifos = {}
    orden_simbolos = []
    vista = cv2.cvtColor(alineada, cv2.COLOR_GRAY2BGR)

    for celda in plantilla["celdas"]:
        simbolo = celda["simbolo"]
        if simbolo not in glifos:
            glifos[simbolo] = {"width": 0.0, "variants": []}
            orden_simbolos.append(simbolo)
        # Recorte de la celda: puntos PDF (origen abajo-izquierda) a px
        # de imagen (origen arriba-izquierda).
        x_px = int(round(celda["x_pt"] * escala))
        y_sup_px = int(round((alto_pag_pt - celda["y_pt"] - celda["alto_pt"]) * escala))
        w_px = int(round(celda["ancho_pt"] * escala))
        h_px = int(round(celda["alto_pt"] * escala))
        recorte = alineada[y_sup_px:y_sup_px + h_px, x_px:x_px + w_px]
        if recorte.size == 0:
            print("AVISO: celda fuera de la imagen: %s variante %d" %
                  (simbolo, celda["variante"]))
            continue
        trazos_px = vectorizar_celda(recorte)
        # Calibración EM: 500 unidades entre base y cap.
        base_y_px = (celda["base_y_pt"] - celda["y_pt"]) * escala
        cap_y_px = (celda["cap_y_pt"] - celda["y_pt"]) * escala
        # En el recorte, la y crece hacia abajo: base está abajo.
        base_en_recorte = h_px - base_y_px
        cap_en_recorte = h_px - cap_y_px
        escala_em = 500.0 / max(1.0, (base_en_recorte - cap_en_recorte))
        x0_px = 0.0  # borde izquierdo de la celda = x 0
        trazos_em = a_em(trazos_px, x0_px, base_en_recorte, escala_em)
        if not trazos_em:
            print("AVISO: celda vacía (sin tinta): %s variante %d — se omite" %
                  (simbolo, celda["variante"]))
            continue
        glifos[simbolo]["variants"].append(trazos_em)
        # Dibuja la polilínea en la vista previa (rojo).
        for trazo in trazos_px:
            pts = np.array([(x_px + x, y_sup_px + y) for (x, y) in trazo],
                           dtype=np.int32).reshape(-1, 1, 2)
            cv2.polylines(vista, [pts], isClosed=False, color=(0, 0, 255),
                          thickness=2)

    # Quita símbolos sin ninguna variante con tinta.
    for simbolo in list(glifos):
        if not glifos[simbolo]["variants"]:
            print("AVISO: símbolo sin variantes con tinta, se omite: %s" % simbolo)
            del glifos[simbolo]

    # Ancho por símbolo: x máximo de la tinta + margen (o el fijo, si lo hay).
    for simbolo, g in glifos.items():
        if simbolo in anchos_fijos:
            g["width"] = float(anchos_fijos[simbolo])
            continue
        max_x = 0.0
        for variante in g["variants"]:
            for trazo in variante:
                for (x, _y) in trazo:
                    max_x = max(max_x, x)
        g["width"] = round(max(0.0, max_x + MARGEN_ANCHO), 1)

    salida = {"format": "md2gcode-glyphs-v1",
              "units_per_em": plantilla.get("units_per_em", 1000),
              "coordinate_system": "cartesian_y_up",
              "glyphs": {s: glifos[s] for s in orden_simbolos if s in glifos}}
    with open(args.salida, "w", encoding="utf-8") as f:
        json.dump(salida, f, ensure_ascii=False, indent=2)
    cv2.imwrite(args.vista_previa, vista)

    n_var = sum(len(g["variants"]) for g in salida["glyphs"].values())
    print("Glifos nuevos: %d símbolos, %d variantes -> %s" %
          (len(salida["glyphs"]), n_var, args.salida))
    for simbolo, g in salida["glyphs"].items():
        print("  %s: width %.1f, %d variante(s)" %
              (simbolo, g["width"], len(g["variants"])))
    print("Revisa la vista previa antes de fusionar: %s" % args.vista_previa)
    print("Después: python3 fusionar_glifos.py %s mi_letra.json" % args.salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
