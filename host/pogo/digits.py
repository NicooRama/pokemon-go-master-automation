"""Lectura de números chicos (los PC de las grillas de Pokémon) sin OCR externo.

Los dígitos se comparan contra plantillas binarias de 0-9 sacadas de capturas
reales (profiles/<perfil>/templates/digits/<d>.png). El texto de los PC es gris oscuro sobre
fondo claro: se binariza por oscuridad, se separan los caracteres por
componentes conexas y se descartan las letras "CP" (más bajas que los dígitos).
"""

from __future__ import annotations

import os

import cv2
import numpy as np

GLYPH_W, GLYPH_H = 24, 36
DARK = 160            # gris < DARK = tinta (el texto está en ~95, el fondo en ~250)


def binarize(crop_bgr: np.ndarray) -> np.ndarray:
    g = cv2.cvtColor(crop_bgr, cv2.COLOR_BGR2GRAY)
    return (g < DARK).astype(np.uint8)


def glyph_boxes(mask: np.ndarray) -> list[tuple[int, int, int, int]]:
    """Cajas (x, y, w, h) de los dígitos, de izquierda a derecha."""
    n, _, stats, _ = cv2.connectedComponentsWithStats(mask, connectivity=8)
    boxes = [tuple(int(v) for v in stats[i][:4]) for i in range(1, n) if stats[i][4] >= 15]
    if not boxes:
        return []
    tallest = max(b[3] for b in boxes)
    # Los dígitos son los caracteres altos; "CP" mide ~60 % de su alto.
    digits = [b for b in boxes if b[3] >= 0.8 * tallest]
    return sorted(digits, key=lambda b: b[0])


def normalize(mask: np.ndarray, box: tuple[int, int, int, int]) -> np.ndarray:
    x, y, w, h = box
    g = mask[y:y + h, x:x + w].astype(np.float32)
    # Respetar la proporción: el "1" es angosto y no tiene que estirarse.
    scale = GLYPH_H / h
    nw = max(1, min(GLYPH_W, int(round(w * scale))))
    g = cv2.resize(g, (nw, GLYPH_H), interpolation=cv2.INTER_AREA)
    out = np.zeros((GLYPH_H, GLYPH_W), np.float32)
    x0 = (GLYPH_W - nw) // 2
    out[:, x0:x0 + nw] = g
    return out


class DigitReader:
    def __init__(self, digits_dir: str):
        self.glyphs: dict[str, np.ndarray] = {}
        if os.path.isdir(digits_dir):
            for f in os.listdir(digits_dir):
                d = os.path.splitext(f)[0]
                if len(d) == 1 and d.isdigit():
                    img = cv2.imread(os.path.join(digits_dir, f), cv2.IMREAD_GRAYSCALE)
                    self.glyphs[d] = img.astype(np.float32) / 255.0

    @property
    def ready(self) -> bool:
        return len(self.glyphs) == 10

    def classify(self, glyph: np.ndarray) -> tuple[str, float]:
        best, best_score = "?", -1.0
        for d, t in self.glyphs.items():
            inter = float(np.minimum(glyph, t).sum())
            union = float(np.maximum(glyph, t).sum()) or 1.0
            s = inter / union
            if s > best_score:
                best, best_score = d, s
        return best, best_score

    def read(self, crop_bgr: np.ndarray, min_score: float = 0.6) -> int | None:
        """Número escrito en el recorte, o None si no se puede leer con confianza."""
        mask = binarize(crop_bgr)
        boxes = glyph_boxes(mask)
        if not boxes or len(boxes) > 5:
            return None
        text = ""
        for b in boxes:
            d, s = self.classify(normalize(mask, b))
            if s < min_score:
                return None
            text += d
        return int(text)


def region_crop(frame: np.ndarray, region: tuple[float, float, float, float]) -> np.ndarray:
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = region
    return frame[int(y1 * h):int(y2 * h), int(x1 * w):int(x2 * w)]
