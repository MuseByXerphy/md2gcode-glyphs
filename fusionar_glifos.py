#!/usr/bin/env python3
"""Fusiona glifos nuevos en mi_letra.json (md2gcode).

Toma el fragmento JSON de vectorizar_simbolos.py (o uno hecho a mano con
el mismo formato) y añade sus glifos a mi_letra.json:

  1. Valida cada glifo nuevo antes de tocar nada: clave de un solo
     carácter Unicode, width numérico >= 0, al menos una variante, cada
     trazo con 2 o más puntos [x, y] finitos. Si algo falla, no se
     escribe nada y se explica qué glifo está mal.
  2. No toca la cabecera (units_per_em, baseline, cap_height, tracking,
     space_w) ni los glifos que ya existen, salvo que se pase
     --sobrescribir para reemplazar una clave existente.
  3. Hace un respaldo (mi_letra.json.bak, numerado .bak.1, .bak.2... si
     ya existe uno) antes de escribir.
  4. Escribe en UTF-8 con ensure_ascii=False (las claves α, β, →, $...
     quedan literales) y en el mismo formato compacto del archivo original.

Uso:

    python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json
    python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json --sobrescribir
    python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json --sin-respaldo

Después comprueba el resultado con md2gcode.py: genera un PDF con los
símbolos nuevos y revisa proporciones, separaciones y variantes.
"""

import argparse
import json
import math
import os
import shutil
import sys
import tempfile
import unicodedata

CABECERA = ("units_per_em", "baseline", "cap_height", "tracking", "space_w")
# Cabecera de una fuente nueva (la misma de mi_letra.json): se usa cuando
# el archivo de destino no existe, para empezar una letra desde cero.
CABECERA_NUEVA = {"units_per_em": 1000, "baseline": 250.0,
                  "cap_height": 750.0, "tracking": 140.0, "space_w": 420.0}


def _es_numero(v):
    return isinstance(v, (int, float)) and not isinstance(v, bool) \
        and math.isfinite(v)


def validar_glifo(simbolo, glifo, existentes, sobrescribir, errores):
    """Valida un glifo nuevo. Añade mensajes a errores y devuelve True/False."""
    if not isinstance(simbolo, str) or len(simbolo) != 1:
        errores.append("clave %r: debe ser un solo carácter" % (simbolo,))
        return False
    if unicodedata.category(simbolo).startswith("C"):
        errores.append("clave %r: es un carácter de control, no imprimible"
                       % (simbolo,))
        return False
    if simbolo in existentes and not sobrescribir:
        errores.append("clave %r: ya existe en mi_letra.json "
                       "(usa --sobrescribir si de verdad quieres reemplazarla)"
                       % simbolo)
        return False
    if not isinstance(glifo, dict):
        errores.append("glifo %r: debe ser un objeto con width y variants" % simbolo)
        return False
    if "width" not in glifo or "variants" not in glifo:
        errores.append("glifo %r: le falta width o variants" % simbolo)
        return False
    if not _es_numero(glifo["width"]) or glifo["width"] < 0:
        errores.append("glifo %r: width debe ser un número >= 0 (es %r)"
                       % (simbolo, glifo["width"]))
        return False
    variantes = glifo["variants"]
    if not isinstance(variantes, list) or not variantes:
        errores.append("glifo %r: variants debe ser una lista no vacía" % simbolo)
        return False
    for i, variante in enumerate(variantes):
        if not isinstance(variante, list) or not variante:
            errores.append("glifo %r variante %d: debe ser una lista de trazos "
                           "no vacía" % (simbolo, i + 1))
            return False
        for j, trazo in enumerate(variante):
            if not isinstance(trazo, list) or len(trazo) < 2:
                errores.append("glifo %r variante %d trazo %d: cada trazo "
                               "necesita 2 o más puntos" % (simbolo, i + 1, j + 1))
                return False
            for k, punto in enumerate(trazo):
                if (not isinstance(punto, (list, tuple)) or len(punto) != 2
                        or not _es_numero(punto[0]) or not _es_numero(punto[1])):
                    errores.append("glifo %r variante %d trazo %d punto %d: "
                                   "debe ser [x, y] con números finitos"
                                   % (simbolo, i + 1, j + 1, k + 1))
                    return False
    return True


def fusionar(ruta_nuevos, ruta_fuente, sobrescribir=False, respaldo=True):
    """Fusiona y devuelve (n_antes, n_nuevos, n_despues, ruta_bak).

    Lanza ValueError si algo falla. ruta_bak es None si no se hizo respaldo.
    """
    with open(ruta_nuevos, encoding="utf-8") as f:
        nuevos = json.load(f)
    if isinstance(nuevos, dict):
        formato = nuevos.get("format")
        if formato is not None and formato != "md2gcode-glyphs-v1":
            raise ValueError("formato de glifos nuevos no reconocido: %r (se "
                             "esperaba 'md2gcode-glyphs-v1')" % (formato,))
        upe = nuevos.get("units_per_em")
        if upe is not None and (not _es_numero(upe) or upe <= 0):
            raise ValueError("el campo 'units_per_em' debe ser un número "
                             "mayor que 0")
    if isinstance(nuevos, dict) and "glyphs" in nuevos:
        nuevos = nuevos["glyphs"]
    if not isinstance(nuevos, dict):
        raise ValueError("el archivo de glifos nuevos debe ser un objeto "
                         "{simbolo: glifo} o {\"glyphs\": {...}}")
    if os.path.exists(ruta_fuente):
        with open(ruta_fuente, encoding="utf-8") as f:
            fuente = json.load(f)
        existia = True
    else:
        # No hay fuente: se crea una nueva con la cabecera estándar.
        # Es el primer paso para hacer tu propia letra desde cero.
        fuente = dict(CABECERA_NUEVA)
        fuente["glyphs"] = {}
        existia = False
    if not isinstance(fuente, dict) or not isinstance(fuente.get("glyphs"),
                                                      dict):
        raise ValueError("%s no es un objeto JSON con 'glyphs' como objeto"
                         % ruta_fuente)
    # La cabecera, si está, debe ser numérica; si falta una clave, se
    # tolera (no se inventa como null, se deja como estaba).
    for k in CABECERA:
        if k in fuente and not _es_numero(fuente[k]):
            raise ValueError("%s: la cabecera '%s' debe ser un número"
                             % (ruta_fuente, k))
    # Solo se restauran las claves de cabecera que ya existían: si la
    # fuente no trae tracking o space_w, no se inventan como null.
    cabecera_antes = {k: fuente[k] for k in CABECERA if k in fuente}
    existentes = set(fuente["glyphs"])
    n_antes = len(existentes)

    errores = []
    validos = {}
    for simbolo, glifo in nuevos.items():
        if validar_glifo(simbolo, glifo, existentes, sobrescribir, errores):
            validos[simbolo] = glifo
    if errores:
        raise ValueError("glifos nuevos no válidos:\n  - " + "\n  - ".join(errores))
    if not validos:
        raise ValueError("no hay glifos nuevos que fusionar")

    if respaldo and existia:
        # Respaldo numerado si ya existe uno: cada fusión guarda el
        # estado anterior, no se pisa el .bak de la vez anterior.
        ruta_bak = ruta_fuente + ".bak"
        if os.path.exists(ruta_bak):
            n = 1
            while os.path.exists("%s.bak.%d" % (ruta_fuente, n)):
                n += 1
            ruta_bak = "%s.bak.%d" % (ruta_fuente, n)
        shutil.copy2(ruta_fuente, ruta_bak)
    else:
        ruta_bak = None

    for simbolo, glifo in validos.items():
        fuente["glyphs"][simbolo] = glifo
    # La cabecera no se toca: si el archivo nuevo trajera otros valores, se ignoran.
    for k, v in cabecera_antes.items():
        fuente[k] = v

    # Escritura atómica: se escribe a un temporal en la misma carpeta y
    # luego se reemplaza, para no dejar el archivo a medias si algo falla.
    carpeta = os.path.dirname(os.path.abspath(ruta_fuente))
    fd, ruta_tmp = tempfile.mkstemp(dir=carpeta, prefix=".mi_letra-",
                                    suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(fuente, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(ruta_tmp, ruta_fuente)
    except BaseException:
        try:
            os.unlink(ruta_tmp)
        except OSError:
            pass
        raise
    return n_antes, len(validos), len(fuente["glyphs"]), ruta_bak


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Fusiona glifos nuevos en mi_letra.json.")
    ap.add_argument("nuevos", help="glifos_nuevos.json (de vectorizar_simbolos.py)")
    ap.add_argument("fuente", help="mi_letra.json al que se añaden los glifos")
    ap.add_argument("--sobrescribir", action="store_true",
                    help="Permite reemplazar glifos que ya existen")
    ap.add_argument("--sin-respaldo", action="store_true",
                    help="No crea el respaldo mi_letra.json.bak (no recomendado)")
    args = ap.parse_args(argv)

    if not os.path.exists(args.nuevos):
        print("ERROR: no existe el archivo de glifos nuevos: %s" % args.nuevos)
        return 1
    # La fuente no tiene que existir: si no existe, se crea una nueva
    # con la cabecera estándar (empezar una letra desde cero).
    existia_fuente = os.path.exists(args.fuente)
    try:
        n_antes, n_nuevos, n_despues, ruta_bak = fusionar(
            args.nuevos, args.fuente, args.sobrescribir,
            respaldo=not args.sin_respaldo)
    except (ValueError, TypeError, json.JSONDecodeError, OSError) as e:
        print("ERROR: no se fusionó nada.\n%s" % e)
        return 1
    if not existia_fuente:
        print("Fuente nueva: se creó %s con la cabecera estándar." % args.fuente)
    if ruta_bak:
        print("Respaldo: %s" % ruta_bak)
    print("Glifos antes: %d | añadidos: %d | total ahora: %d" %
          (n_antes, n_nuevos, n_despues))
    print("Comprueba el resultado con md2gcode.py y un texto con los símbolos nuevos.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
