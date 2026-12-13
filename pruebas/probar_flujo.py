#!/usr/bin/env python3
"""Prueba del flujo completo con datos sintéticos (sin escribir a mano).

1. Genera una plantilla de prueba (Ω, →, #, $; 2 variantes cada uno).
2. Dibuja trazos sintéticos en las celdas, como si fuera un escaneo a 300 DPI
   (con las 4 marcas de registro y las guías en gris claro). Los trazos se
   escalan a la geometría real de cada celda leída de plantilla.json.
3. Corre el vectorizador y comprueba la estructura de glifos_nuevos.json.
4. Corre el fusionador sobre una copia de la fuente de ejemplo y comprueba
   que la cabecera y los glifos originales quedan intactos. Con --fuente
   ruta/a/mi_letra.json se prueba contra otra fuente (p. ej. la real).
5. Comprueba que la validación rechaza glifos malos sin tocar el archivo.
6. Plantilla de varias páginas (80 celdas): el vectorizador usa una imagen
   por página y junta todas las variantes.
7. Plantilla en blanco: cero glifos (las guías no se leen como tinta).
8. El filtro de motitas: borra el polvo lejos de la tinta, pero no un
   punto pequeño pegado a su trazo.
9. Precisión geométrica: los trazos vectorizados cubren lo mismo que los
   trazos sintéticos de entrada (tolerancia 80 EM).
10. Escaneo girado 1.5° y desplazado: la alineación con las marcas lo
    corrige y los glifos salen con el mismo ancho (tolerancia 15%).
11. Respaldo numerado (.bak, .bak.1...) y rechazo de una fuente truncada
    o con 'glyphs' que no es un objeto, sin tocar el archivo.
12. Alfabeto completo (87 símbolos, 6 páginas con 1 variante) y fusión
    en una fuente que no existe: se crea con la cabecera estándar.

Uso: .venv/bin/python pruebas/probar_flujo.py [--fuente ruta/a/mi_letra.json]
"""

import argparse
import json
import math
import os
import shutil
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import generar_plantilla
import vectorizar_simbolos
import fusionar_glifos

import cv2
from PIL import Image, ImageDraw

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SALIDA = os.path.join(RAIZ, "pruebas", "salida")
DPI = 300
ESCALA = DPI / 72.0
SIMBOLOS = ["Ω", "→", "#", "$"]
VARIANTES = 2

FALLOS = []


def comprobar(cond, mensaje):
    print(("  OK  " if cond else "  FALLO  ") + mensaje)
    if not cond:
        FALLOS.append(mensaje)


def em_a_px_celda(x_em, y_em, escala_pt_por_em):
    """EM -> px dentro de una celda (origen arriba-izquierda de la celda).

    La celda cubre 1200 unidades EM de ancho y de -150 a 1050 EM de alto.
    escala_pt_por_em es pt por unidad EM (p. ej. 0.05 para celdas de 60 pt).
    El desplazamiento vertical desde el borde inferior de la celda es
    (y_em + 150) * escala_pt_por_em; la y en la imagen (que crece hacia
    abajo) se obtiene restándolo del alto de la celda.
    """
    px_pt = x_em * escala_pt_por_em
    py_pt_desde_abajo = (y_em + 150.0) * escala_pt_por_em
    return px_pt * ESCALA, py_pt_desde_abajo * ESCALA


def em_a_px_celda_desde_arriba(x_em, y_em, escala_pt_por_em, alto_pt):
    """Como em_a_px_celda, pero devuelve la y desde el borde SUPERIOR de la
    celda (coordenadas de imagen)."""
    px, py_desde_abajo = em_a_px_celda(x_em, y_em, escala_pt_por_em)
    py_desde_arriba = (alto_pt * ESCALA) - py_desde_abajo
    return px, py_desde_arriba


# Trazos sintéticos en EM (x 0..1200, y -150..1050). Es la caja de
# referencia para la que están pensados; se reescalan a la celda real.
TRAZOS = {
    "Ω": [
        # Lazo (elipse) + cola.
        [(300 + 180 * math.cos(a), 450 + 180 * math.sin(a))
         for a in [i * math.pi / 12 for i in range(25)]],
        [(480, 450), (620, 300), (700, 250)],
    ],
    "→": [
        [(100, 500), (700, 500)],
        [(700, 500), (580, 580)],
        [(700, 500), (580, 420)],
    ],
    "#": [
        [(300, 150), (300, 850)],
        [(550, 150), (550, 850)],
        [(150, 400), (700, 400)],
        [(150, 650), (700, 650)],
    ],
    "$": [
        [(150, 700), (450, 700), (450, 500), (150, 500), (150, 300),
         (450, 300)],
        [(300, 150), (300, 850)],
    ],
}

# Caja EM de referencia de los TRAZOS: x 0..1200, y -150..1050.
EM_ANCHO_REF = 1200.0
EM_Y_MIN_REF = -150.0
EM_Y_MAX_REF = 1050.0


def escala_de_celda(celda):
    """pt por unidad EM de la celda. Se deriva de la geometría real de
    plantilla.json: alto_pt / 1200 (la celda cubre 1200 EM de alto).
    Si el JSON trae 'escala_pt_por_unidad', se usa ese valor.
    """
    if "escala_pt_por_unidad" in celda:
        return celda["escala_pt_por_unidad"]
    return celda["alto_pt"] / (EM_Y_MAX_REF - EM_Y_MIN_REF)


def trazos_en_celda(trazos, celda):
    """Reescala los trazos EM de referencia a la geometría real de la celda.

    La caja de referencia (x 0..EM_ANCHO_REF, y EM_Y_MIN_REF..EM_Y_MAX_REF)
    se mapea a la caja EM real de la celda, que se deduce de ancho_pt,
    alto_pt y la escala pt/EM de la celda. Así la tinta queda dentro de la
    celda en términos relativos, sea cual sea el tamaño de celda.
    """
    esc = escala_de_celda(celda)
    # Caja EM real de la celda (en unidades EM).
    x_em_min = 0.0
    x_em_max = celda["ancho_pt"] / esc
    # El borde inferior de la celda está en y_em = -150; el superior,
    # según alto_pt.
    y_em_min = -150.0
    y_em_max = y_em_min + celda["alto_pt"] / esc
    sx = (x_em_max - x_em_min) / EM_ANCHO_REF
    sy = (y_em_max - y_em_min) / (EM_Y_MAX_REF - EM_Y_MIN_REF)
    salida = []
    for trazo in trazos:
        nuevo = []
        for (xe, ye) in trazo:
            x = x_em_min + (xe - 0.0) * sx
            y = y_em_min + (ye - EM_Y_MIN_REF) * sy
            nuevo.append((x, y))
        salida.append(nuevo)
    return salida


def dibujar_escaneo(plantilla, pagina=1, trazos=TRAZOS,
                    nombre="escaneo.png"):
    """Dibuja una página a 300 DPI y la guarda. Solo dibuja las celdas de
    esa página; con trazos={} queda en blanco (guías y marcas, sin tinta).
    """
    ancho_px = int(round(612 * ESCALA))
    alto_px = int(round(792 * ESCALA))
    img = Image.new("L", (ancho_px, alto_px), 255)
    d = ImageDraw.Draw(img)
    # Marcas de registro (cuadrados negros de 12 pt).
    for (mx, my) in plantilla["marcas_registro_pt"]:
        x0, y0 = mx * ESCALA, (792 - my - 12) * ESCALA
        d.rectangle([x0, y0, x0 + 12 * ESCALA, y0 + 12 * ESCALA], fill=0)
    # Celdas: guías en gris claro (204) y trazos en negro.
    for celda in plantilla["celdas"]:
        if celda.get("pagina", 1) != pagina:
            continue
        esc = escala_de_celda(celda)
        x0 = celda["x_pt"] * ESCALA
        y0 = (792 - celda["y_pt"] - celda["alto_pt"]) * ESCALA
        # Guías horizontales en EM: 0, 250, 605, 750.
        for y_em in (0.0, 250.0, 605.0, 750.0):
            _, py = em_a_px_celda_desde_arriba(y_em and 0 or 0, y_em, esc,
                                               celda["alto_pt"])
            d.line([x0, y0 + py, x0 + celda["ancho_pt"] * ESCALA, y0 + py],
                   fill=204, width=2)
        trazos_celda = trazos_en_celda(trazos.get(celda["simbolo"], []),
                                       celda)
        for trazo in trazos_celda:
            pts = []
            for (xe, ye) in trazo:
                px, py = em_a_px_celda_desde_arriba(xe, ye, esc,
                                                    celda["alto_pt"])
                pts.append((x0 + px, y0 + py))
            d.line(pts, fill=0, width=8, joint="curve")
    ruta = os.path.join(SALIDA, nombre)
    img.save(ruta)
    return ruta


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Prueba del flujo completo con datos sintéticos.")
    ap.add_argument("--fuente",
                    default=os.path.join(RAIZ, "ejemplo",
                                         "mi_letra_ejemplo.json"),
                    help="Fuente contra la que se prueba la fusión "
                         "(por defecto, la de ejemplo)")
    args = ap.parse_args(argv)
    ruta_real = args.fuente
    if not os.path.exists(ruta_real):
        print("ERROR: no existe la fuente: %s" % ruta_real)
        return 1
    os.makedirs(SALIDA, exist_ok=True)
    print("1. Generar plantilla de prueba")
    ruta_pdf = os.path.join(SALIDA, "plantilla.pdf")
    celdas = generar_plantilla.generar(SIMBOLOS, VARIANTES, ruta_pdf)
    ruta_json = os.path.join(SALIDA, "plantilla.json")
    plantilla = generar_plantilla.guardar_json(celdas, ruta_json)
    comprobar(len(celdas) == 8, "plantilla con 8 celdas (4 símbolos x 2 variantes)")
    comprobar(os.path.exists(ruta_pdf), "PDF generado")

    print("2. Dibujar escaneo sintético a 300 DPI")
    ruta_escaneo = dibujar_escaneo(plantilla)
    comprobar(os.path.exists(ruta_escaneo), "escaneo.png generado")

    print("3. Vectorizar")
    ruta_nuevos = os.path.join(SALIDA, "glifos_nuevos.json")
    ruta_previa = os.path.join(SALIDA, "vista_previa.png")
    rc = vectorizar_simbolos.main([ruta_escaneo, ruta_json,
                                   "--salida", ruta_nuevos,
                                   "--vista-previa", ruta_previa,
                                   "--dpi", str(DPI)])
    comprobar(rc == 0, "vectorizador termina sin error")
    with open(ruta_nuevos, encoding="utf-8") as f:
        nuevos = json.load(f)
    glifos = nuevos["glyphs"]
    comprobar(set(glifos) == set(SIMBOLOS), "los 4 símbolos están en glifos_nuevos.json")
    for simbolo in SIMBOLOS:
        g = glifos[simbolo]
        comprobar(len(g["variants"]) == VARIANTES,
                  "%s tiene %d variantes" % (simbolo, VARIANTES))
        comprobar(isinstance(g["width"], (int, float)) and g["width"] >= 0,
                  "%s tiene width >= 0 (%.1f)" % (simbolo, g["width"]))
        for variante in g["variants"]:
            for trazo in variante:
                comprobar(len(trazo) >= 2, "%s: cada trazo tiene >= 2 puntos" % simbolo)
                for (x, y) in trazo:
                    comprobar(math.isfinite(x) and math.isfinite(y),
                              "%s: puntos finitos" % simbolo)
                    comprobar(-300 <= x <= 1500 and -300 <= y <= 1300,
                              "%s: puntos en rango EM razonable (%.1f, %.1f)"
                              % (simbolo, x, y))
    comprobar(os.path.exists(ruta_previa), "vista previa generada")

    print("4. Fusionar sobre una copia de la fuente (%s)" % ruta_real)
    ruta_copia = os.path.join(SALIDA, "mi_letra_copia.json")
    shutil.copy2(ruta_real, ruta_copia)
    with open(ruta_real, encoding="utf-8") as f:
        original = json.load(f)
    n_esperado = len(original["glyphs"])
    n_antes, n_nuevos, n_despues, bak = fusionar_glifos.fusionar(
        ruta_nuevos, ruta_copia)
    with open(ruta_copia, encoding="utf-8") as f:
        fusionado = json.load(f)
    comprobar(n_antes == n_esperado, "antes: %d glifos" % n_esperado)
    comprobar(n_nuevos == len(SIMBOLOS),
              "añadidos: %d glifos" % len(SIMBOLOS))
    comprobar(n_despues == n_esperado + len(SIMBOLOS),
              "después: %d glifos" % (n_esperado + len(SIMBOLOS)))
    for k in ("units_per_em", "baseline", "cap_height", "tracking", "space_w"):
        comprobar(fusionado[k] == original[k], "cabecera intacta: %s" % k)
    for k, v in original["glyphs"].items():
        comprobar(fusionado["glyphs"][k] == v, "glifo original intacto: %s" % k)
    for simbolo in SIMBOLOS:
        comprobar(simbolo in fusionado["glyphs"], "glifo nuevo presente: %s" % simbolo)
    comprobar(bak is not None and os.path.exists(bak), "respaldo .bak creado")

    print("5. La validación rechaza glifos malos sin tocar el archivo")
    with open(ruta_copia, "rb") as f:
        antes_bytes = f.read()
    malos = {
        "trazo de 1 punto": {"x": {"width": 10, "variants": [[[[0, 0]]]]}},
        "width negativo": {"y": {"width": -5, "variants": [[[[0, 0], [10, 10]]]]}},
        "clave existente": {"a": {"width": 10, "variants": [[[[0, 0], [10, 10]]]]}},
        "sin variantes": {"z": {"width": 10, "variants": []}},
    }
    for nombre, fragmento in malos.items():
        ruta_malo = os.path.join(SALIDA, "malo.json")
        with open(ruta_malo, "w", encoding="utf-8") as f:
            json.dump(fragmento, f, ensure_ascii=False)
        try:
            fusionar_glifos.fusionar(ruta_malo, ruta_copia)
            comprobar(False, "rechaza glifo malo: %s" % nombre)
        except ValueError:
            comprobar(True, "rechaza glifo malo: %s" % nombre)
    with open(ruta_copia, "rb") as f:
        comprobar(f.read() == antes_bytes,
                  "el archivo no cambió tras los rechazos")

    print("6. Plantilla de varias páginas (80 celdas)")
    # Con celdas densas (64 por página) hacen falta 80 celdas para desbordar
    # una página y tener al menos 2 páginas de verdad.
    ruta_pdf2 = os.path.join(SALIDA, "plantilla-multipag.pdf")
    celdas2 = generar_plantilla.generar(SIMBOLOS, 20, ruta_pdf2)
    ruta_json2 = os.path.join(SALIDA, "plantilla-multipag.json")
    plantilla2 = generar_plantilla.guardar_json(celdas2, ruta_json2)
    comprobar(len(celdas2) == 80, "plantilla multipágina con 80 celdas")
    n_paginas = max(c["pagina"] for c in celdas2)
    comprobar(n_paginas >= 2, "repartida en al menos 2 páginas (%d)" % n_paginas)
    rutas_esc = []
    for pag in range(1, n_paginas + 1):
        rutas_esc.append(dibujar_escaneo(
            plantilla2, pagina=pag,
            nombre="escaneo-multipag-p%d.png" % pag))
    ruta_nuevos2 = os.path.join(SALIDA, "glifos_nuevos-multipag.json")
    ruta_previa2 = os.path.join(SALIDA, "vista_previa-multipag.png")
    rc = vectorizar_simbolos.main(rutas_esc + [ruta_json2,
                                               "--salida", ruta_nuevos2,
                                               "--vista-previa", ruta_previa2,
                                               "--dpi", str(DPI)])
    comprobar(rc == 0, "vectorizador multipágina termina sin error")
    with open(ruta_nuevos2, encoding="utf-8") as f:
        nuevos2 = json.load(f)
    glifos2 = nuevos2["glyphs"]
    comprobar(set(glifos2) == set(SIMBOLOS),
              "los 4 símbolos están en la fusión multipágina")
    for simbolo in SIMBOLOS:
        comprobar(len(glifos2[simbolo]["variants"]) == 20,
                  "%s tiene 20 variantes (multipágina)" % simbolo)

    print("7. Plantilla en blanco: cero glifos")
    ruta_blanco = dibujar_escaneo(plantilla, pagina=1, trazos={},
                                  nombre="escaneo-blanco.png")
    ruta_nuevos_b = os.path.join(SALIDA, "glifos_nuevos-blanco.json")
    ruta_previa_b = os.path.join(SALIDA, "vista_previa-blanco.png")
    rc = vectorizar_simbolos.main([ruta_blanco, ruta_json,
                                   "--salida", ruta_nuevos_b,
                                   "--vista-previa", ruta_previa_b,
                                   "--dpi", str(DPI)])
    comprobar(rc == 0, "vectorizador de plantilla en blanco termina sin error")
    with open(ruta_nuevos_b, encoding="utf-8") as f:
        nuevos_b = json.load(f)
    comprobar(nuevos_b["glyphs"] == {},
              "plantilla en blanco: 0 glifos (las guías no son tinta)")

    print("8. El filtro de motitas no borra puntos reales")
    tallo = [[100.0, 200.0], [100.0, 800.0]]
    punto = [[150.0, 850.0], [165.0, 850.0], [165.0, 865.0], [150.0, 865.0]]
    motita = [[500.0, 200.0], [512.0, 202.4]]
    limpios = vectorizar_simbolos.quitar_motitas([tallo, punto, motita])
    comprobar(len(limpios) == 2,
              "motita lejos se borra, punto pegado se queda")
    comprobar(punto in limpios, "el punto pequeño de la 'i' se conserva")
    comprobar(vectorizar_simbolos.quitar_motitas([punto, motita]) != [],
              "si todos son diminutos, no se borra nada")

    print("9. Precisión geométrica de los trazos vectorizados")
    # Los trazos sintéticos se reescalan a la celda real antes de dibujar;
    # tras vectorizar, cada símbolo debe cubrir casi lo mismo (la x se
    # normaliza a 0). Comparamos contra los trazos ya reescalados.
    for simbolo in SIMBOLOS:
        celda = next(c for c in celdas if c["simbolo"] == simbolo)
        trazos_reales = trazos_en_celda(TRAZOS[simbolo], celda)
        xs = [p[0] for t in trazos_reales for p in t]
        ys = [p[1] for t in trazos_reales for p in t]
        esp_x1, esp_y0, esp_y1 = max(xs) - min(xs), min(ys), max(ys)
        oxs = [p[0] for v in glifos[simbolo]["variants"] for t in v for p in t]
        oys = [p[1] for v in glifos[simbolo]["variants"] for t in v for p in t]
        obs = (min(oxs), max(oxs), min(oys), max(oys))
        comprobar(abs(obs[0]) <= 80 and abs(obs[1] - esp_x1) <= 80
                  and abs(obs[2] - esp_y0) <= 80
                  and abs(obs[3] - esp_y1) <= 80,
                  "%s cubre x 0-%.0f, y %.0f-%.0f (observado %.0f-%.0f, "
                  "%.0f-%.0f)" % (simbolo, esp_x1, esp_y0, esp_y1,
                                  obs[0], obs[1], obs[2], obs[3]))

    print("10. Escaneo girado y desplazado: la alineación lo corrige")
    img = cv2.imread(ruta_escaneo, cv2.IMREAD_GRAYSCALE)
    alto, ancho = img.shape
    matriz = cv2.getRotationMatrix2D((ancho / 2, alto / 2), 1.5, 1.0)
    matriz[0, 2] += 30
    matriz[1, 2] += -20
    girada = cv2.warpAffine(img, matriz, (ancho, alto), borderValue=255)
    ruta_gir = os.path.join(SALIDA, "escaneo-girado.png")
    cv2.imwrite(ruta_gir, girada)
    ruta_nuevos_g = os.path.join(SALIDA, "glifos_nuevos-girado.json")
    ruta_previa_g = os.path.join(SALIDA, "vista_previa-girado.png")
    rc = vectorizar_simbolos.main([ruta_gir, ruta_json,
                                   "--salida", ruta_nuevos_g,
                                   "--vista-previa", ruta_previa_g,
                                   "--dpi", str(DPI)])
    comprobar(rc == 0, "vectorizador del escaneo girado termina sin error")
    with open(ruta_nuevos_g, encoding="utf-8") as f:
        nuevos_g = json.load(f)
    glifos_g = nuevos_g["glyphs"]
    comprobar(set(glifos_g) == set(SIMBOLOS),
              "los 4 símbolos están en el escaneo girado")
    for simbolo in SIMBOLOS:
        w0 = glifos[simbolo]["width"]
        w1 = glifos_g[simbolo]["width"]
        comprobar(abs(w1 - w0) <= 0.15 * w0,
                  "%s: width %.1f con el escaneo girado (era %.1f)"
                  % (simbolo, w1, w0))

    print("11. Respaldo numerado y fuente inválida")
    ruta_f11 = os.path.join(SALIDA, "mi_letra_f11.json")
    shutil.copy2(os.path.join(RAIZ, "ejemplo", "mi_letra_ejemplo.json"),
                 ruta_f11)
    with open(ruta_f11, encoding="utf-8") as f:
        antes11 = f.read()
    rc = fusionar_glifos.main([ruta_nuevos, ruta_f11])
    comprobar(rc == 0, "primera fusión termina sin error")
    comprobar(os.path.exists(ruta_f11 + ".bak"),
              "primera fusión crea .bak")
    rc = fusionar_glifos.main([ruta_nuevos, ruta_f11, "--sobrescribir"])
    comprobar(rc == 0, "segunda fusión (sobrescribir) termina sin error")
    comprobar(os.path.exists(ruta_f11 + ".bak.1"),
              "segunda fusión crea .bak.1, no pisa el .bak")
    with open(ruta_f11 + ".bak", encoding="utf-8") as f:
        comprobar(f.read() == antes11, "el .bak guarda la fuente original")
    ruta_trunc = os.path.join(SALIDA, "truncado.json")
    with open(ruta_trunc, "w", encoding="utf-8") as f:
        f.write('{"glyphs": {"a": ')
    try:
        fusionar_glifos.fusionar(ruta_nuevos, ruta_trunc)
        comprobar(False, "fuente truncada: se rechaza")
    except (ValueError, json.JSONDecodeError):
        comprobar(True, "fuente truncada: se rechaza")
    ruta_lista = os.path.join(SALIDA, "lista.json")
    with open(ruta_lista, "w", encoding="utf-8") as f:
        json.dump({"glyphs": []}, f)
    try:
        fusionar_glifos.fusionar(ruta_nuevos, ruta_lista)
        comprobar(False, "'glyphs' como lista: se rechaza")
    except ValueError:
        comprobar(True, "'glyphs' como lista: se rechaza")

    print("12. Alfabeto completo y fuente nueva desde cero")
    ruta_pdf_a = os.path.join(SALIDA, "plantilla-alfabeto.pdf")
    celdas_a = generar_plantilla.generar(generar_plantilla.ALFABETO, 1,
                                         ruta_pdf_a)
    comprobar(len(celdas_a) == 87, "el alfabeto tiene 87 símbolos")
    n_paginas_a = max(c["pagina"] for c in celdas_a)
    comprobar(n_paginas_a >= 2, "el alfabeto ocupa al menos 2 páginas (%d)"
              % n_paginas_a)
    comprobar(set(c["simbolo"] for c in celdas_a)
              == set(generar_plantilla.ALFABETO),
              "los 87 símbolos están en la plantilla")
    ruta_f12 = os.path.join(SALIDA, "mi_letra_nueva.json")
    rc = fusionar_glifos.main([ruta_nuevos, ruta_f12])
    comprobar(rc == 0, "fusión en fuente nueva termina sin error")
    comprobar(os.path.exists(ruta_f12), "se creó mi_letra_nueva.json")
    comprobar(not os.path.exists(ruta_f12 + ".bak"),
              "fuente nueva: no hay .bak (no había nada que respaldar)")
    with open(ruta_f12, encoding="utf-8") as f:
        nueva = json.load(f)
    comprobar(nueva["units_per_em"] == 1000
              and nueva["baseline"] == 250.0
              and nueva["cap_height"] == 750.0
              and nueva["tracking"] == 140.0
              and nueva["space_w"] == 420.0,
              "la fuente nueva tiene la cabecera estándar")
    comprobar(set(nueva["glyphs"]) == set(SIMBOLOS),
              "la fuente nueva tiene los glifos fusionados")

    print()
    if FALLOS:
        print("PRUEBA FALLIDA: %d comprobación(es) fallaron." % len(FALLOS))
        return 1
    print("PRUEBA COMPLETA: todo bien.")
    return 0


if __name__ == "__main__":
    sys.exit(main())