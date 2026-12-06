# Registro de letras para md2gcode

Añade símbolos nuevos a tu letra manuscrita de md2gcode (`mi_letra.json`):
letras griegas, símbolos matemáticos, flechas, `$`, `_`, `/`, `#` y lo que
quieras. El flujo es: preguntas qué símbolos y cuántas variantes, generas
una plantilla en PDF, la llenas a mano, la escaneas, el vectorizador
convierte tus trazos a glifos en el mismo formato del archivo original y
el fusionador los añade sin tocar la cabecera ni los glifos que ya tienes.

`md2gcode.py` no se modifica: el motor ya admite glifos nuevos sin cambiar
su código.

## El flujo completo

```
1. generar_plantilla.py   → plantilla.pdf + plantilla.json
2. imprimir, escribir a mano con pluma negra, escanear a 300 DPI
3. vectorizar_simbolos.py → glifos_nuevos.json + vista_previa.png
4. revisar la vista previa (y corregir glifos_nuevos.json si hace falta)
5. fusionar_glifos.py     → mi_letra.json con los glifos nuevos (con .bak)
6. probar con md2gcode.py un texto con los símbolos nuevos
```

## Las partes (cada una se puede usar por separado)

### 1. `generar_plantilla.py` — la plantilla para escribir a mano

Pregunta qué símbolos quieres añadir y cuántas variantes manuscritas de
cada uno, y genera una plantilla en PDF tamaño Carta con una celda por
variante, rotulada con el símbolo y el número de variante. Cada celda trae
guías: línea base continua, altura de mayúsculas discontinua, altura x
punteada y descendente punteada, más 4 marcas de registro negras en las
esquinas para que el vectorizador alinee el escaneo.

Además genera `plantilla.json` con la geometría exacta de cada celda
(posición en puntos PDF, base, cap y origen x), que es lo que usa el
vectorizador para recortar y calibrar.

```
python3 generar_plantilla.py
python3 generar_plantilla.py --simbolos "α β π → $ # / _" --variantes 3
python3 generar_plantilla.py --simbolos "α β" --variantes 2 --salida mi_plantilla.pdf
```

Datos del formato (verificados contra `mi_letra.json`): unidades EM, Y
hacia arriba, base en y=250, mayúsculas en y=750, altura x en y=605. Cada
celda cubre 1200 x 1200 unidades EM (de y=-150 a y=1050) a 0.1 puntos por
unidad; el borde izquierdo de la celda es x=0 y la tinta puede salirse,
igual que en el archivo original.

### 2. `vectorizar_simbolos.py` — del escaneo a glifos

Lee el escaneo y `plantilla.json`, alinea la página con las 4 marcas de
registro (corrige giro y escala), recorta cada celda, binariza con umbral
fijo 160 (la tinta negra queda; las guías grises de la plantilla no),
limpia el ruido, esqueletiza a 1 px, traza polilíneas siguiendo el
esqueleto y convierte a unidades EM (base -> y=250, cap -> y=750, borde
izquierdo -> x=0). Produce `glifos_nuevos.json` y una `vista_previa.png`
con las polilíneas en rojo sobre el escaneo.

```
python3 vectorizar_simbolos.py escaneo.png plantilla.json
python3 vectorizar_simbolos.py escaneo.png plantilla.json --dpi 300 --anchos anchos.json
```

Detalles que importan si vas a modificarlo:

- El escaneo no guarda el orden temporal ni los levantamientos de pluma:
  cada componente conexa se traza como uno o varios trazos y en los
  cruces el trazo se parte (el dibujo final es el mismo, solo cambia el
  número de trazos).
- El ancho (`width`) es avance, no extensión geométrica: la tinta se
  corre para que empiece en x=0 (como en la letra original, donde la "a"
  empieza en x=0) y el width es el ancho de la tinta + 60 unidades. Con
  `--anchos archivo.json` (`{"α": 300}`) lo fijas a mano. Revisa el ancho
  antes de fusionar: un punto `.` tiene width 0.0 en el archivo original
  aunque su tinta ocupe unos píxeles, y una flecha puede necesitar
  espacio tras la punta.
- Las motitas del escaneo (polvo, salpicaduras) se quitan: un trazo
  diminuto (menos de 25 unidades EM en su dimensión mayor) se borra
  cuando la variante tiene otros trazos. Un punto real no se borra.
- Una celda vacía se omite con un aviso; un símbolo sin variantes con
  tinta no se emite.
- Las guías de la plantilla se dibujan en gris claro (valor ~204) para que
  el umbral 160 no las tome por tinta. Si cambias el color de las guías,
  revisa ese umbral.

### 3. `fusionar_glifos.py` — añadir los glifos a `mi_letra.json`

Valida cada glifo nuevo antes de tocar nada (clave de un solo carácter
Unicode, width numérico >= 0, al menos una variante, cada trazo con 2 o
más puntos `[x, y]` finitos), hace un respaldo (`mi_letra.json.bak`),
fusiona y escribe en UTF-8 con las claves literales (α, β, →, $...) y en
el mismo formato compacto del archivo original. No toca la cabecera
(`units_per_em`, `baseline`, `cap_height`, `tracking`, `space_w`) ni los
glifos existentes, salvo que se pase `--sobrescribir`.

```
python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json
python3 fusionar_glifos.py glifos_nuevos.json mi_letra.json --sobrescribir
```

Si la validación falla, no se escribe nada y el programa dice qué glifo
está mal.

## Instalación

Python 3.10 o mayor. Se recomienda un entorno virtual (las versiones del
sistema no siempre dejan instalar encima):

```
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

Dependencias (`requirements.txt`): reportlab (la plantilla PDF), Pillow,
numpy, opencv-python-headless (binarización y geometría) y scikit-image
(esqueletizado).

## El caso especial del `$`

En `md2gcode.py` el `$...$` marca expresiones LaTeX (ver `_LATEX_RE`):
un `$` literal en el texto se interpretará como inicio de una expresión
matemática, aunque el glifo `$` exista en el JSON. El generador avisa
cuando pides `$` entre los símbolos. Para usar un dólar literal hay que
tratar ese caso en `md2gcode.py` (por ejemplo, escaparlo o excluirlo del
reconocimiento de LaTeX); eso queda fuera de este proyecto, que solo
amplía el archivo de la letra.

## Probar sin escribir a mano

`pruebas/probar_flujo.py` genera una plantilla de prueba, dibuja trazos
sintéticos en las celdas como si fuera un escaneo a 300 DPI, corre el
vectorizador y el fusionador sobre una copia del `mi_letra.json` real, y
comprueba que la cabecera y los glifos originales quedan intactos y
que la validación rechaza glifos malos:

```
.venv/bin/python pruebas/probar_flujo.py
```

`ejemplo/mi_letra_ejemplo.json` es una fuente mínima sintética (3 glifos
dibujados a propósito con líneas rectas, no letra de nadie) con el formato
real, para probar el fusionador sin tocar tu archivo. En este repositorio
no hay letra manuscrita real de nadie.

## Estructura del repositorio

```
generar_plantilla.py      parte 1: plantilla PDF + plantilla.json
vectorizar_simbolos.py    parte 2: escaneo -> glifos_nuevos.json + vista previa
fusionar_glifos.py        parte 3: glifos nuevos -> mi_letra.json (con .bak)
requirements.txt          dependencias de Python
ejemplo/mi_letra_ejemplo.json   fuente mínima para probar el fusionador
pruebas/probar_flujo.py   prueba del flujo completo con datos sintéticos
```
