# md2gcode-glyphs

Añade símbolos a tu letra de md2gcode (`mi_letra.json`): griegas,
matemáticas, flechas, `$`, `_`, `/`, `#`. Flujo:

1. `generar_plantilla.py` → plantilla.pdf + plantilla.json
2. Imprime, escribe a mano con pluma negra, escanea a 300 DPI
3. `vectorizar_simbolos.py` → glifos_nuevos.json + vista_previa.png
4. Revisa la vista previa. Corrige glifos_nuevos.json si hace falta.
5. `fusionar_glifos.py` → mi_letra.json con los glifos nuevos (con .bak)
6. Prueba con md2gcode un texto con los símbolos nuevos.

md2gcode es otro proyecto (no está aquí): de ahí sale `mi_letra.json` y
ahí se comprueba el resultado. Generar y vectorizar no necesitan md2gcode.

## Instalación

Python 3.12 o mayor.

Linux/macOS:

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Windows:

```
py -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
```

Para las pruebas, además:

```
.venv/bin/pip install -r requirements-dev.txt
```

## 1. generar_plantilla.py

Pregunta los símbolos y cuántas variantes por símbolo. Genera un PDF
Carta con una celda por variante, rotulada con el símbolo y la variante.
Cada celda trae guías (base, altura x, mayúsculas, descendente) y 4
marcas de registro en las esquinas. 64 celdas por página (celdas de
60x60 pt, unos 21x21 mm: la mayúscula queda de unos 9 mm, como escribir
en libreta); si son más, salta de página. El alfabeto completo
(`--alfabeto`, 87 símbolos) cabe en 2 páginas con 1 variante por símbolo
y en 3 páginas con 2 variantes. También genera `plantilla.json` con la
geometría de cada celda (posición en puntos, base, cap, página), que usa
el vectorizador.

```
python3 generar_plantilla.py
python3 generar_plantilla.py --simbolos "α β π → $ # / _" --variantes 3
python3 generar_plantilla.py --simbolos "α β" --variantes 2 --salida mi_plantilla.pdf
python3 generar_plantilla.py --alfabeto --variantes 2 --salida alfabeto.pdf
```

Con `--alfabeto` genera el alfabeto completo (87 símbolos: a-z,
acentuadas y ñ, A-Z, acentuadas y Ñ, 0-9 y signos). En modo interactivo
escribe `alfabeto` cuando pregunte los símbolos.

Reglas:

- Un símbolo = un solo carácter Unicode. Nada de `"->"` ni `"alpha"`.
  Tampoco caracteres de control. El fusionador lo exige.
- La coma sí vale: los símbolos se separan por espacios.
- Variantes: 1-6. Fuera de rango se recorta y avisa.
- La salida debe terminar en `.pdf`; si no, no genera nada.
- Las etiquetas usan DejaVu Sans si está en el sistema (se busca en las
  rutas habituales de Linux y macOS). Si no está, usa Helvetica y la
  etiqueta sale como `U+03B1`. Con `--fuente ruta/a/fuente.ttf` usas otra.
- Cada celda cubre 1200x1200 EM (y de -150 a 1050), base en 250,
  mayúsculas en 750, altura x en 605. El borde izquierdo es x=0. La tinta
  puede salirse ~10 pt a los lados; más allá se pierde.

## 2. vectorizar_simbolos.py

Lee los escaneos y `plantilla.json`, alinea cada página con las marcas
de registro, recorta cada celda, binariza (umbral 160: tinta negra sí,
guías grises ~204 no), esqueletiza a 1 px, traza polilíneas y convierte
a EM (base -> 250, cap -> 750, borde izquierdo -> x=0). Escribe
`glifos_nuevos.json` y `vista_previa.png` (trazos en rojo sobre el
escaneo).

Una imagen por página, en orden:

```
python3 vectorizar_simbolos.py escaneo.png plantilla.json
python3 vectorizar_simbolos.py escaneo-p1.png escaneo-p2.png plantilla.json
python3 vectorizar_simbolos.py escaneo.png plantilla.json --dpi 300 --anchos anchos.json
```

Detalles:

- El escaneo no guarda el orden temporal ni los levantamientos de pluma:
  cada componente se traza como uno o varios trazos; en los cruces el
  trazo se parte. El dibujo final es el mismo, cambia el número de trazos.
- El ancho (`width`) es avance, no extensión: la tinta se corre para que
  empiece en x=0 y el width es el ancho de la tinta + 60. Con
  `--anchos {"α": 300}` lo fijas a mano. Un `.` tiene width 0.0 en el
  archivo original aunque su tinta ocupe píxeles.
- Las variantes de un símbolo comparten la misma normalización: se usa
  el mínimo x de todas las variantes, así que solo la más a la izquierda
  empieza en 0. Es a propósito, para que las variantes queden alineadas
  entre sí.
- Motitas (polvo del escaneo): un trazo menor de 25 EM se borra solo si
  está a más de 100 EM del resto de la tinta. Un punto real pegado a su
  trazo no se borra. Con `--sin-filtro-motitas` no se quita nada.
- Celda vacía: se omite con aviso. Símbolo sin variantes con tinta: no
  se emite.
- Marcas: con 4 usa perspectiva; con 3, afín (avisa). Con menos, usa el
  escaneo tal cual y avisa: revisa que esté derecho, a 300 DPI y sin
  márgenes. Si el DPI no cuadra, lo estima del tamaño de la imagen
  (una Carta mide 11 pulgadas de alto). `--dpi` acepta 72-1200.
- La vista previa se dibuja en coordenadas del escaneo (antes de la
  normalización de x), para que el rojo caiga sobre la tinta. En el JSON
  la x está normalizada; la forma es la misma.

## 3. fusionar_glifos.py

Valida cada glifo nuevo antes de tocar nada, hace respaldo, fusiona y
escribe en UTF-8 con las claves literales y el formato compacto del
archivo original. No toca la cabecera ni los glifos que ya existen,
salvo `--sobrescribir`.

```
python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json
python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json --sobrescribir
```

- Valida: clave de un carácter imprimible, width numérico >= 0, al menos
  una variante, cada trazo con 2 o más puntos `[x, y]` finitos. Si algo
  falla, no escribe nada y dice qué glifo está mal.
- Valida la fuente: debe ser un objeto con `glyphs` como objeto; la
  cabecera, si está, debe ser numérica. Si falta una clave de cabecera,
  no se inventa como null.
- El archivo de glifos nuevos debe ser `md2gcode-glyphs-v1` (o un
  diccionario directo `{símbolo: glifo}`).
- Si el archivo de destino no existe, se crea una fuente nueva con la
  cabecera estándar (`units_per_em` 1000, `baseline` 250, `cap_height`
  750, `tracking` 140, `space_w` 420). Sin respaldo, porque no había
  nada que respaldar.
- Respaldo: `mi_letra.json.bak`; si ya existe, `.bak.1`, `.bak.2`...
  La escritura es atómica (temporal + reemplazo). Para recuperar el
  respaldo: copia `mi_letra.json.bak` sobre `mi_letra.json`.
- `--sobrescribir` reemplaza glifos que ya existen: cambia todos los
  textos que usan ese carácter. Usa el respaldo si te arrepientes.

## Formatos

`plantilla.json` (`md2gcode-plantilla-v1`): geometría, no datos
personales. Se puede borrar tras vectorizar.

```
{"format": "md2gcode-plantilla-v1", "units_per_em": 1000,
 "baseline": 250, "cap_height": 750,
 "pagina": {"ancho_pt": 612, "alto_pt": 792, "margen_pt": 36},
 "celda": {"ancho_pt": 120, "alto_pt": 120,
           "escala_pt_por_unidad": 0.1, "y_min_em": -150},
 "marcas_registro_pt": [[36, 36], [564, 36], [36, 744], [564, 744]],
 "celdas": [{"simbolo": "α", "variante": 1, "pagina": 1,
             "x_pt": 36, "y_pt": 594, "ancho_pt": 120, "alto_pt": 120,
             "base_y_pt": 634, "cap_y_pt": 684, "x0_pt": 36}]}
```

`glifos_nuevos.json` (`md2gcode-glyphs-v1`): un glifo = width + variantes;
una variante = lista de trazos; un trazo = lista de puntos `[x, y]` en EM,
y hacia arriba. Se puede editar a mano antes de fusionar.

```
{"format": "md2gcode-glyphs-v1", "units_per_em": 1000,
 "coordinate_system": "cartesian_y_up",
 "glyphs": {"α": {"width": 350.0,
    "variants": [[[[0.0, 250.0], [100.0, 400.0], [200.0, 250.0]]]]}}}
```

`mi_letra.json`: cabecera `units_per_em`, `baseline`, `cap_height`,
`tracking`, `space_w` y `glyphs` con la misma estructura. Es el formato
de md2gcode; este proyecto solo le añade glifos.

## Constantes (dónde ajustar qué)

- `generar_plantilla.py`: `COLUMNAS = 4` (16 celdas por página),
  celda 120x120 pt, `MARGEN = 36`, `MARCA_LADO = 12`.
- `vectorizar_simbolos.py`: `UMBRAL_TINTA = 160`,
  `AREA_MIN_RUIDO = 10` px, `EPSILON_SIMPLIFICAR = 1.5` px,
  `MARGEN_ANCHO = 60` EM, `MARCA_LADO_PT = 12`,
  `MARGEN_RECORTE_PT = 10`.

## Archivos que genera (y dónde van)

- `plantilla.pdf` y `plantilla.json`: en la ruta que le des (`--salida`).
- `glifos_nuevos.json` y `vista_previa.png`: en el directorio actual
  (o `--salida` y `--vista-previa`). Con varias páginas, una vista
  previa por página (`vista_previa-p1.png`, ...).
- `mi_letra.json.bak` (`.bak.1`...): junto a `mi_letra.json`.

## Privacidad

Tu letra es dato personal. No subas a Git: `mi_letra.json`, escaneos,
plantillas rellenadas, `glifos_nuevos.json`, `vista_previa.png`,
`*.bak`. El `.gitignore` ya los excluye. La prueba usa solo el ejemplo
sintético (ver abajo); si quieres probar con tu letra, pasa
`--fuente ruta/a/mi_letra.json`. En este repositorio no hay letra real
de nadie: `ejemplo/mi_letra_ejemplo.json` son 3 glifos de líneas rectas.

## Empezar desde cero

Si no tienes letra, el alfabeto genera tu propia `mi_letra.json`:

```
python3 generar_plantilla.py --alfabeto --variantes 2 --salida alfabeto.pdf
# imprime, escribe a mano, escanea a 300 DPI (una imagen por página)
python3 vectorizar_simbolos.py escaneo-p1.png ... escaneo-p6.png alfabeto.json
python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json
```

El fusionador crea `mi_letra.json` si no existe. Después añade más
símbolos igual que siempre (griegas, flechas, `$`...). Con 3 variantes,
el alfabeto son 17 páginas; con 2, 11.

## El caso especial del `$`

En md2gcode, `$...$` marca expresiones LaTeX (`_LATEX_RE`): un `$`
literal se interpreta como LaTeX aunque el glifo exista. El generador
avisa cuando pides `$`. Para usar un dólar literal hay que tratarlo en
md2gcode; fuera de este proyecto.

## Probar sin escribir a mano

```
.venv/bin/python pruebas/probar_flujo.py
.venv/bin/python pruebas/probar_flujo.py --fuente ruta/a/mi_letra.json
```

12 comprobaciones con datos sintéticos: plantilla, escaneo a 300 DPI,
vectorización, fusión sobre una copia de la fuente de ejemplo (por
defecto; `--fuente` para otra), rechazo de glifos malos, plantilla de
2 páginas, plantilla en blanco (0 glifos), filtro de motitas, precisión
geométrica, escaneo girado, respaldo numerado y fuente inválida,
alfabeto completo y fuente nueva desde cero. Los archivos van a
`pruebas/salida/` (ignorado por Git).

## Problemas habituales

- Solo 3 marcas: algo tapa la cuarta (título, mancha); alinea con 3
  (afín) y avisa. Revisa la esquina superior izquierda.
- 0 marcas: el escaneo tiene márgenes o el DPI no cuadra. Escanea solo
  la hoja, a 300 DPI, sin márgenes.
- Guías como tinta: no pasa con las plantillas actuales (guías en gris
  204, umbral 160). Si cambias el gris de las guías, revisa el umbral.
- Celda vacía: se omite con aviso. Escribe dentro de la celda; la tinta
  solo se puede salir ~10 pt a los lados.
- Ancho raro: revisa la vista previa; el width es tinta + 60, o fíjalo
  con `--anchos`.
- El fusionador rechaza un glifo: lee el mensaje, dice qué está mal
  (clave, width, trazo).
- Fuente sin DejaVu: las etiquetas salen como `U+03B1`. Instala DejaVu
  Sans o pasa `--fuente`.

## Estructura

```
generar_plantilla.py            parte 1: plantilla PDF + plantilla.json
vectorizar_simbolos.py          parte 2: escaneo -> glifos_nuevos.json + vista previa
fusionar_glifos.py              parte 3: glifos nuevos -> mi_letra.json (con .bak)
requirements.txt                dependencias de ejecución
requirements-dev.txt            dependencias de las pruebas (Pillow)
ejemplo/mi_letra_ejemplo.json   fuente sintética para probar el fusionador
pruebas/probar_flujo.py         prueba del flujo completo con datos sintéticos
LICENSE                         MIT
.gitignore                      excluye letra real, escaneos y salidas
```

## Dudas o errores

Si tienes una duda, si algo no te funciona o si encuentras un error en el
programa, abre un aviso (issue) en este repositorio:
https://github.com/MuseByXerphy/md2gcode-glyphs/issues

Describe qué hiciste, qué esperabas y qué pasó. Así queda registrado y se
puede corregir.

## Hazlo crecer

Si modificas el programa, le añades una integración nueva o corriges algo,
no dudes en subirlo al repositorio principal con un pull request. El punto
es que esto vaya creciendo entre todos. Si no sabes si tu cambio encaja,
abre primero un aviso (issue) y lo platicamos.

## Licencia

MIT. Ver LICENSE.
