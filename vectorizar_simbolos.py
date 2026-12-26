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
    python3 vectorizar_simbolos.py escaneo-p1.png escaneo-p2.png plantilla.json
    python3 vectorizar_simbolos.py escaneo.png plantilla.json --dpi 300 --anchos anchos.json

Una plantilla de varias páginas necesita una imagen por página, en orden.

El escaneo no guarda el orden temporal ni los levantamientos de pluma:
cada componente conexa se traza como uno o varios trazos y en los cruces
el trazo se parte (el dibujo final es el mismo). Revisa la vista previa
(vista_previa.png) antes de fusionar: ahí se ven las polilíneas en rojo
sobre el escaneo. Si un trazo quedó mal, corrige glifos_nuevos.json a
mano antes de pasarlo a fusionar_glifos.py.

El ancho (width) es avance, no extensión geométrica: la tinta se corre
para que empiece en x=0 (como en la letra original) y el width es el
ancho de la tinta + 60 unidades de margen. Las motitas del escaneo se
quitan: un trazo diminuto (menos de 25 unidades EM) se borra cuando la
variante tiene otros trazos. Puedes fijar anchos a mano con --anchos
archivo.json, p. ej. {"α": 300}.
"""

import argparse
import json
import math
import os
import sys

import cv2
import numpy as np
from skimage.morphology import skeletonize

UMBRAL_TINTA = 160      # < 160 es tinta; las guías (gris ~204) quedan fuera
AREA_MIN_RUIDO = 10     # componentes menores se consideran ruido (px)
EPSILON_SIMPLIFICAR = 1.5  # px, Douglas-Peucker al simplificar trazos
MARGEN_ANCHO = 60.0     # unidades EM que se suman al x máximo para el width
MARCA_LADO_PT = 12.0    # marcas de registro: cuadrados de 12x12 pt
MARGEN_RECORTE_PT = 10.0  # el recorte se ensancha 10 pt a cada lado: la
                          # tinta puede salirse un poco de la celda


# --------------------------------------------------------------------------
# Alineación con las marcas de registro
# --------------------------------------------------------------------------

def _centros_marcas(img_gris, dpi, marcas_pt, ancho_pag_pt, alto_pag_pt):
    """Busca las marcas de registro negras.

    Devuelve (detectados, esperados): diccionarios por esquina
    ("sup-izq", "sup-der", "inf-izq", "inf-der") con sus centros en px.
    Una esquina puede faltar (marca tapada o dañada); el llamador decide
    si alinea con 4 marcas (perspectiva), con 3 (afín) o sin alinear.
    """
    _, binaria = cv2.threshold(img_gris, UMBRAL_TINTA, 255, cv2.THRESH_BINARY_INV)
    contornos, _ = cv2.findContours(binaria, cv2.RETR_EXTERNAL,
                                    cv2.CHAIN_APPROX_SIMPLE)
    escala = dpi / 72.0
    lado_px = MARCA_LADO_PT * escala  # la marca mide 12 pt de lado
    candidatos = []
    for cnt in contornos:
        x, y, w, h = cv2.boundingRect(cnt)
        if abs(w - lado_px) > lado_px * 0.5 or abs(h - lado_px) > lado_px * 0.5:
            continue
        # Una mancha o un trazo cerca de una esquina puede tener el tamaño
        # de una marca: se exige además que el contorno esté razonablemente
        # relleno (área >= la mitad del rectángulo que lo encierra).
        if cv2.contourArea(cnt) < 0.5 * w * h:
            continue
        candidatos.append((x + w / 2.0, y + h / 2.0))
    # Centros esperados en px de imagen (origen arriba-izquierda).
    # marcas_pt viene en puntos PDF (origen abajo-izquierda); el centro
    # de cada cuadrado está a +6 pt de su esquina inferior-izquierda.
    alto_px = alto_pag_pt * escala
    ancho_px = ancho_pag_pt * escala
    esperados = {}
    for (mx, my) in marcas_pt:
        cx, cy = (mx + 6.0) * escala, alto_px - (my + 6.0) * escala
        if cy < alto_px / 2:
            nombre = "sup-izq" if cx < ancho_px / 2 else "sup-der"
        else:
            nombre = "inf-izq" if cx < ancho_px / 2 else "inf-der"
        esperados[nombre] = (cx, cy)
    detectados = {}
    usados = set()
    for nombre, (ex, ey) in esperados.items():
        mejor, mejor_d = None, None
        for i, (cx, cy) in enumerate(candidatos):
            if i in usados:
                continue
            d = ((cx - ex) ** 2 + (cy - ey) ** 2) ** 0.5
            if mejor_d is None or d < mejor_d:
                mejor, mejor_d = i, d
        if mejor is not None and mejor_d <= max(80.0, lado_px * 1.5):
            usados.add(mejor)
            detectados[nombre] = candidatos[mejor]
    return detectados, esperados


def _intentar_alinear(img_gris, plantilla, dpi):
    """Intenta alinear el escaneo con un DPI dado.

    Devuelve (imagen_alineada, escala_px_por_pt, n_marcas). Con 4 marcas
    usa perspectiva; con 3, afín; con menos, devuelve la imagen tal cual.
    """
    escala = dpi / 72.0
    ancho_px = int(round(plantilla["pagina"]["ancho_pt"] * escala))
    alto_px = int(round(plantilla["pagina"]["alto_pt"] * escala))
    detectados, esperados = _centros_marcas(
        img_gris, dpi, plantilla["marcas_registro_pt"],
        plantilla["pagina"]["ancho_pt"], plantilla["pagina"]["alto_pt"])
    orden = ["sup-izq", "sup-der", "inf-izq", "inf-der"]
    comunes = [n for n in orden if n in detectados]
    if len(comunes) == 4:
        src = np.float32([detectados[n] for n in orden])
        dst = np.float32([esperados[n] for n in orden])
        m = cv2.getPerspectiveTransform(src, dst)
        return (cv2.warpPerspective(img_gris, m, (ancho_px, alto_px),
                                    borderValue=255), escala, 4)
    if len(comunes) == 3:
        print("AVISO: solo se encontraron 3 marcas de registro; "
              "se alineó con esas 3.")
        src = np.float32([detectados[n] for n in comunes])
        dst = np.float32([esperados[n] for n in comunes])
        m = cv2.getAffineTransform(src, dst)
        return (cv2.warpAffine(img_gris, m, (ancho_px, alto_px),
                               borderValue=255), escala, 3)
    return img_gris, escala, len(comunes)


def alinear_pagina(img_gris, plantilla, dpi):
    """Alinea el escaneo a la geometría de la plantilla.

    Devuelve (imagen_alineada, escala_px_por_pt). Si con el DPI indicado
    no se encuentran al menos 3 marcas, reintenta con el DPI estimado del
    tamaño de la imagen (una Carta mide 11 pulgadas de alto). Si tampoco
    así, usa el escaneo tal cual (se asume derecho y al DPI indicado).
    """
    alineada, escala, n = _intentar_alinear(img_gris, plantilla, dpi)
    if n >= 3:
        return alineada, escala
    alto_px_img = img_gris.shape[0]
    dpi_est = alto_px_img / 11.0  # alto de una Carta en pulgadas
    if abs(dpi_est - dpi) > 5:
        print("AVISO: con %d DPI solo se encontraron %d marcas; "
              "reintentando con %d DPI (estimado del tamaño de la imagen)."
              % (dpi, n, round(dpi_est)))
        alineada2, escala2, n2 = _intentar_alinear(img_gris, plantilla,
                                                   dpi_est)
        if n2 >= 3:
            return alineada2, escala2
    # Sin suficientes marcas no se puede alinear: se usa el escaneo tal
    # cual, pero solo vale si la página empieza en la esquina de la
    # imagen y mide lo esperado. Si el escáner añadió márgenes, los
    # recortes salen desplazados.
    alto_esp = plantilla["pagina"]["alto_pt"] * escala
    ancho_esp = plantilla["pagina"]["ancho_pt"] * escala
    alto_img, ancho_img = img_gris.shape[:2]
    if (abs(alto_img - alto_esp) > 0.05 * alto_esp
            or abs(ancho_img - ancho_esp) > 0.05 * ancho_esp):
        print("AVISO: no se encontraron suficientes marcas de registro y "
              "la imagen mide %dx%d px, no %dx%d px (Carta a %d DPI): "
              "parece que el escaneo tiene márgenes. Los glifos pueden "
              "salir desplazados; escanea solo la hoja, sin márgenes."
              % (ancho_img, alto_img, round(ancho_esp), round(alto_esp),
                 dpi))
    else:
        print("AVISO: no se encontraron suficientes marcas de registro; "
              "se usa el escaneo tal cual (revisa que esté derecho y a "
              "%d DPI)." % dpi)
    return img_gris, escala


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
        if len(trazo) >= 1:
            # Lazo cerrado: si el final está junto al inicio, ciérralo.
            if abs(trazo[0][0] - trazo[-1][0]) <= 2 and \
               abs(trazo[0][1] - trazo[-1][1]) <= 2:
                trazo.append(trazo[0])
            trazos.append(trazo)
    return trazos


def unir_en_cruces(trazos, radio=7.0, cola=12.0, giro_max=50.0):
    """Une los trazos que se cortan en un cruce y siguen en la misma dirección.

    Empareja extremos cercanos (hueco <= radio) empezando por los que menos
    giran (giro <= giro_max, dirección medida a `cola` px del extremo) y
    repite el emparejamiento tras cada ronda de uniones, para que un brazo
    ya unido pueda seguir uniéndose al otro lado del cruce. Los pedazos
    diminutos que quedan dentro de un cruce se descartan; un trazo de un
    solo punto (punto de la i, acento) se conserva.
    """
    trazos = [list(t) for t in trazos if t is not None and len(t) >= 1]
    if not trazos:
        return []

    def direccion(trazo, desde_inicio):
        pts = trazo if desde_inicio else list(reversed(trazo))
        p0, p1, acc = pts[0], pts[-1], 0.0
        for p in pts[1:]:
            acc += math.hypot(p[0] - p0[0], p[1] - p0[1])
            if acc >= cola:
                p1 = p
                break
        dx, dy = p1[0] - p0[0], p1[1] - p0[1]
        norma = math.hypot(dx, dy)
        return (0.0, 0.0) if norma < 1e-9 else (dx / norma, dy / norma)

    def giro(u, v):
        coseno = max(-1.0, min(1.0, u[0] * v[0] + u[1] * v[1]))
        return math.degrees(math.acos(coseno))

    def largo(t):
        return sum(math.hypot(b[0] - a[0], b[1] - a[1])
                   for a, b in zip(t, t[1:]))

    def concatenar(a, b, une_inicio_a, une_inicio_b):
        # Orienta a para que termine en el extremo que se une y b para que
        # empiece en el suyo.
        aa = list(a) if une_inicio_a else list(reversed(a))
        bb = list(b) if une_inicio_b else list(reversed(b))
        aa = list(reversed(aa))
        salida = list(reversed(aa))
        if bb and salida and bb[0] == salida[-1]:
            bb = bb[1:]
        return salida + bb

    # Fusiona solo el mejor par por ronda y reempareja: un trazo nunca
    # entra en dos pares a la vez, así no se duplica ni crece sin control.
    for _ronda in range(4096):
        extremos = []
        for i, t in enumerate(trazos):
            if len(t) >= 2:  # un punto no tiene dirección de salida
                extremos.append((i, True, t[0]))
                extremos.append((i, False, t[-1]))
        mejor = None
        for a in range(len(extremos)):
            ia, inia, pa = extremos[a]
            for b in range(a + 1, len(extremos)):
                ib, inib, pb = extremos[b]
                if ia == ib:
                    continue
                hueco = math.hypot(pa[0] - pb[0], pa[1] - pb[1])
                if hueco > radio:
                    continue
                da = direccion(trazos[ia], inia)
                db = direccion(trazos[ib], inib)
                angulo = giro(da, (-db[0], -db[1]))
                if angulo > giro_max:
                    continue
                costo = angulo + hueco
                if mejor is None or costo < mejor[0]:
                    mejor = (costo, ia, inia, ib, inib)
        if mejor is None:
            break
        _costo, ia, inia, ib, inib = mejor
        fusionado = concatenar(trazos[ia], trazos[ib], inia, inib)
        trazos = [t for k, t in enumerate(trazos) if k not in (ia, ib)]
        trazos.append(fusionado)
        if len(trazos) == 1:
            break

    # Residuos de cruce: pedazos cortos pegados a un extremo de trazo largo.
    extremos_largos = [p for t in trazos if largo(t) > radio
                       for p in (t[0], t[-1])]
    return [t for t in trazos
            if len(t) < 2 or largo(t) > radio or not any(
                math.hypot(t[0][0] - e[0], t[0][1] - e[1]) <= radio
                for e in extremos_largos)]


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
    trazos_px = unir_en_cruces(trazar_esqueleto(esqueleto))
    return [simplificar(t) for t in trazos_px if len(t) >= 1]


def _tamano_max(trazo):
    """Dimensión mayor del cuadro que encierra el trazo, en EM."""
    xs = [p[0] for p in trazo]
    ys = [p[1] for p in trazo]
    return max(max(xs) - min(xs), max(ys) - min(ys))


def _hueco_entre(trazo, otros):
    """Distancia en EM entre el cuadro del trazo y el de los otros trazos.

    0 si se tocan o se cruzan; si no, la distancia entre sus cuadros.
    """
    xs = [p[0] for p in trazo]
    ys = [p[1] for p in trazo]
    x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
    ox0 = min(p[0] for t in otros for p in t)
    ox1 = max(p[0] for t in otros for p in t)
    oy0 = min(p[1] for t in otros for p in t)
    oy1 = max(p[1] for t in otros for p in t)
    dx = max(ox0 - x1, x0 - ox1, 0.0)
    dy = max(oy0 - y1, y0 - oy1, 0.0)
    return (dx * dx + dy * dy) ** 0.5


def quitar_motitas(trazos_em):
    """Quita las motitas del escaneo (polvo, salpicaduras).

    Solo se borra un trazo diminuto (menos de 25 unidades EM) si está
    lejos del resto de la tinta (más de 100 EM). Un punto real, como el
    de la "i", está pegado a su trazo aunque sea pequeño, así que no se
    borra. Si todos los trazos son diminutos, se conservan.
    """
    if len(trazos_em) <= 1:
        return trazos_em
    filtrados = []
    for t in trazos_em:
        otros = [o for o in trazos_em if o is not t]
        if _tamano_max(t) >= 25.0 or _hueco_entre(t, otros) <= 100.0:
            filtrados.append(t)
    return filtrados or trazos_em


def a_em(trazos_px, x0_px, base_y_px, escala_em_por_px, baseline=250.0):
    """Convierte trazos en px a unidades EM (Y hacia arriba, base `baseline`)."""
    trazos_em = []
    for trazo in trazos_px:
        pts = []
        for (x, y) in trazo:
            x_em = (x - x0_px) * escala_em_por_px
            y_em = baseline + (base_y_px - y) * escala_em_por_px
            pts.append([round(float(x_em), 1), round(float(y_em), 1)])
        if len(pts) >= 2:
            trazos_em.append(pts)
    return trazos_em


def _validar_plantilla(plantilla):
    """Comprueba que plantilla.json tenga la estructura que se espera.

    Lanza ValueError con el problema. No valida los valores de cada celda
    más allá de que sean números finitos.
    """
    if not isinstance(plantilla, dict):
        raise ValueError("plantilla.json no es un objeto JSON")
    formato = plantilla.get("format")
    if formato is not None and formato != "md2gcode-plantilla-v1":
        raise ValueError("formato de plantilla no reconocido: %r (se esperaba "
                         "'md2gcode-plantilla-v1')" % (formato,))
    pagina = plantilla.get("pagina")
    if not isinstance(pagina, dict):
        raise ValueError("plantilla.json no tiene la clave 'pagina'")
    for k in ("ancho_pt", "alto_pt"):
        v = pagina.get(k)
        if not _es_numero(v) or v <= 0:
            raise ValueError("plantilla.json: 'pagina.%s' debe ser un número "
                             "mayor que 0" % k)
    marcas = plantilla.get("marcas_registro_pt")
    if not isinstance(marcas, list) or len(marcas) != 4:
        raise ValueError("plantilla.json: 'marcas_registro_pt' debe tener "
                         "4 marcas")
    for m in marcas:
        if (not isinstance(m, (list, tuple)) or len(m) != 2
                or not all(_es_numero(v) for v in m)):
            raise ValueError("plantilla.json: cada marca debe ser [x, y] con "
                             "números")
    celdas = plantilla.get("celdas")
    if not isinstance(celdas, list) or not celdas:
        raise ValueError("plantilla.json no tiene celdas")
    for c in celdas:
        if not isinstance(c, dict):
            raise ValueError("plantilla.json: cada celda debe ser un objeto")
        for k in ("simbolo", "variante", "pagina", "x_pt", "y_pt",
                  "ancho_pt", "alto_pt", "base_y_pt", "cap_y_pt"):
            if k not in c:
                raise ValueError("plantilla.json: falta '%s' en una celda" % k)
        for k in ("x_pt", "y_pt", "ancho_pt", "alto_pt", "base_y_pt",
                  "cap_y_pt"):
            if not _es_numero(c[k]):
                raise ValueError("plantilla.json: '%s' de una celda debe ser "
                                 "un número" % k)
        if not isinstance(c["pagina"], int) or c["pagina"] < 1:
            raise ValueError("plantilla.json: 'pagina' de una celda debe ser "
                             "un entero mayor que 0")


def _es_numero(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


# --------------------------------------------------------------------------
# Programa principal
# --------------------------------------------------------------------------

def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Vectoriza el escaneo de la plantilla a glifos nuevos.")
    ap.add_argument("escaneo", nargs="+",
                    help="Imágenes escaneadas, una por página y en orden "
                         "(PNG/JPG). Una plantilla de 2 páginas necesita 2 imágenes.")
    ap.add_argument("plantilla", help="plantilla.json generado por generar_plantilla.py")
    ap.add_argument("--salida", default="glifos_nuevos.json",
                    help="Archivo JSON de salida (por defecto glifos_nuevos.json)")
    ap.add_argument("--vista-previa", default="vista_previa.png",
                    help="Imagen de revisión con las polilíneas (por defecto vista_previa.png; "
                         "con varias páginas se guarda una por página: vista_previa-p1.png, ...)")
    ap.add_argument("--dpi", type=int, default=300,
                    help="DPI del escaneo (por defecto 300). Si con ese DPI no se "
                         "encuentran las marcas, se estima del tamaño de la imagen.")
    ap.add_argument("--anchos", help="JSON opcional {simbolo: width} para fijar anchos")
    ap.add_argument("--sin-filtro-motitas", action="store_true",
                    help="No quita los trazos diminutos lejos de la tinta "
                         "(por defecto se quitan como polvo del escaneo)")
    args = ap.parse_args(argv)

    if args.dpi < 72 or args.dpi > 1200:
        print("ERROR: --dpi debe estar entre 72 y 1200 (se dio %d)."
              % args.dpi)
        return 1

    try:
        with open(args.plantilla, encoding="utf-8") as f:
            plantilla = json.load(f)
        _validar_plantilla(plantilla)
    except (ValueError, json.JSONDecodeError, OSError) as e:
        print("ERROR: plantilla no válida: %s" % e)
        return 1
    n_paginas = max(c.get("pagina", 1) for c in plantilla["celdas"])
    if len(args.escaneo) < n_paginas:
        print("ERROR: la plantilla tiene %d página(s) y solo se dieron %d "
              "imagen(es). Pasa una imagen por página, en orden."
              % (n_paginas, len(args.escaneo)))
        return 1
    if len(args.escaneo) > n_paginas:
        print("AVISO: se dieron %d imágenes para %d página(s); se usan las "
              "primeras %d." % (len(args.escaneo), n_paginas, n_paginas))
    paginas = {}
    vistas = {}
    for n, ruta in enumerate(args.escaneo[:n_paginas], start=1):
        img = cv2.imread(ruta, cv2.IMREAD_GRAYSCALE)
        if img is None:
            print("ERROR: no se pudo leer el escaneo: %s" % ruta)
            return 1
        alineada, escala = alinear_pagina(img, plantilla, args.dpi)
        paginas[n] = (alineada, escala)
        vistas[n] = cv2.cvtColor(alineada, cv2.COLOR_GRAY2BGR)

    anchos_fijos = {}
    if args.anchos:
        try:
            with open(args.anchos, encoding="utf-8") as f:
                anchos_fijos = json.load(f)
        except (json.JSONDecodeError, OSError) as e:
            print("ERROR: no se pudo leer --anchos: %s" % e)
            return 1
        if not isinstance(anchos_fijos, dict):
            print("ERROR: --anchos debe ser un objeto {simbolo: width}.")
            return 1
        for s, w in anchos_fijos.items():
            if not _es_numero(w) or w < 0:
                print("ERROR: --anchos: el width de %r debe ser un número "
                      "mayor o igual que 0." % (s,))
                return 1

    alto_pag_pt = plantilla["pagina"]["alto_pt"]
    baseline = plantilla.get("baseline", 250.0)
    glifos = {}
    orden_simbolos = []

    for celda in plantilla["celdas"]:
        simbolo = celda["simbolo"]
        if simbolo not in glifos:
            glifos[simbolo] = {"width": 0.0, "variants": []}
            orden_simbolos.append(simbolo)
        pagina = celda.get("pagina", 1)
        alineada, escala = paginas[pagina]
        vista = vistas[pagina]
        # Recorte de la celda: puntos PDF (origen abajo-izquierda) a px
        # de imagen (origen arriba-izquierda). El recorte se ensancha
        # MARGEN_RECORTE_PT a cada lado para no perder la tinta que se
        # sale un poco de la celda; x0_px es el borde izquierdo de la
        # celda dentro del recorte.
        x_px = int(round((celda["x_pt"] - MARGEN_RECORTE_PT) * escala))
        y_sup_px = int(round((alto_pag_pt - celda["y_pt"] - celda["alto_pt"]) * escala))
        w_px = int(round((celda["ancho_pt"] + 2 * MARGEN_RECORTE_PT) * escala))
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
        x0_px = MARGEN_RECORTE_PT * escala  # borde izquierdo de la celda = x 0
        trazos_em = a_em(trazos_px, x0_px, base_en_recorte, escala_em,
                         baseline=plantilla.get("baseline", 250.0))
        # Quitar motitas del escaneo (ver quitar_motitas), salvo que se
        # pida lo contrario.
        if not args.sin_filtro_motitas:
            trazos_em = quitar_motitas(trazos_em)
        if not trazos_em:
            print("AVISO: celda vacía (sin tinta): %s variante %d — se omite" %
                  (simbolo, celda["variante"]))
            continue
        glifos[simbolo]["variants"].append(trazos_em)
        # Dibuja la polilínea en la vista previa (rojo). Se dibuja desde
        # trazos_em (ya sin motitas) en coordenadas del escaneo, ANTES de
        # la normalización de x que viene después: así el trazo rojo cae
        # exactamente sobre la tinta negra. En glifos_nuevos.json la x
        # está normalizada (la tinta empieza en x=0), así que las
        # coordenadas del JSON y las de la vista previa difieren en ese
        # desplazamiento; la forma es la misma.
        for trazo in trazos_em:
            pts = []
            for (x_em, y_em) in trazo:
                # x_px es el borde izquierdo del recorte; x0_px, el de la
                # celda dentro del recorte.
                px = x_px + x0_px + x_em / escala_em
                py = y_sup_px + base_en_recorte - (y_em - baseline) / escala_em
                pts.append((px, py))
            pts = np.array(pts, dtype=np.int32).reshape(-1, 1, 2)
            cv2.polylines(vista, [pts], isClosed=False, color=(0, 0, 255),
                          thickness=2)

    # Quita símbolos sin ninguna variante con tinta.
    for simbolo in list(glifos):
        if not glifos[simbolo]["variants"]:
            print("AVISO: símbolo sin variantes con tinta, se omite: %s" % simbolo)
            del glifos[simbolo]

    # Normalizar x por glifo: la tinta empieza en x=0, como en la letra
    # original. Al escribir en el centro de la celda queda un hueco grande
    # a la izquierda; sin esto, cada letra ocuparía la mitad derecha de su
    # avance y el texto quedaría con huecos enormes entre letras.
    for simbolo, g in glifos.items():
        min_x = min(p[0] for v in g["variants"] for t in v for p in t)
        if min_x != 0.0:
            for v in g["variants"]:
                for t in v:
                    for p in t:
                        p[0] = round(p[0] - min_x, 1)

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
    if len(vistas) == 1:
        if not cv2.imwrite(args.vista_previa, vistas[1]):
            print("ERROR: no se pudo escribir la vista previa: %s"
                  % args.vista_previa)
            return 1
        ruta_previa = args.vista_previa
    else:
        base, ext = os.path.splitext(args.vista_previa)
        for n, v in sorted(vistas.items()):
            ruta_n = "%s-p%d%s" % (base, n, ext)
            if not cv2.imwrite(ruta_n, v):
                print("ERROR: no se pudo escribir la vista previa: %s"
                      % ruta_n)
                return 1
        ruta_previa = "%s-p1%s, %s-p2%s, ..." % (base, ext, base, ext)

    n_var = sum(len(g["variants"]) for g in salida["glyphs"].values())
    print("Glifos nuevos: %d símbolos, %d variantes -> %s" %
          (len(salida["glyphs"]), n_var, args.salida))
    for simbolo, g in salida["glyphs"].items():
        print("  %s: width %.1f, %d variante(s)" %
              (simbolo, g["width"], len(g["variants"])))
    print("Revisa la vista previa antes de fusionar: %s" % ruta_previa)
    print("Después: python3 fusionar_glifos.py %s mi_letra.json" % args.salida)
    return 0


if __name__ == "__main__":
    sys.exit(main())
