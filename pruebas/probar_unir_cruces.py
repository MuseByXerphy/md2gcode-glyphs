"""Pruebas sintéticas de unir_en_cruces: X, T, punto de i y punto aislado."""
import os, sys
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import cv2, numpy as np
from vectorizar_simbolos import vectorizar_celda

def lienzo():
    return np.full((200, 200), 255, np.uint8)

def contar(img):
    return len(vectorizar_celda(img))

fallos = []
im = lienzo(); cv2.line(im, (40, 40), (160, 160), 0, 7); cv2.line(im, (160, 40), (40, 160), 0, 7)
if contar(im) != 2: fallos.append("X debe dar 2 trazos, da %d" % contar(im))
im = lienzo(); cv2.line(im, (40, 40), (160, 40), 0, 7); cv2.line(im, (100, 40), (100, 170), 0, 7)
if contar(im) != 2: fallos.append("T debe dar 2 trazos sin perder ramas, da %d" % contar(im))
im = lienzo(); cv2.line(im, (60, 80), (60, 170), 0, 7); cv2.circle(im, (60, 45), 7, 0, -1)
if contar(im) != 2: fallos.append("i con punto debe dar 2 trazos, da %d" % contar(im))
im = lienzo(); cv2.circle(im, (100, 100), 7, 0, -1)
if contar(im) != 1: fallos.append("punto aislado debe conservarse, da %d" % contar(im))
if fallos:
    print("FALLO:", "; ".join(fallos)); sys.exit(1)
print("OK unir_en_cruces: X=2, T=2, i=2, punto aislado=1")
