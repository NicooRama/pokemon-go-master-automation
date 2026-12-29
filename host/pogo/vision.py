"""Reconocimiento de pantallas por template matching (OpenCV).

Cada "template" es un recorte PNG de algo reconocible (un botón, un ícono, un
texto) guardado en profiles/<perfil>/templates/<nombre>.png. Opcionalmente tiene una región de
búsqueda en regions.yaml (misma carpeta) para ser más rápido y evitar falsos positivos.

Variantes: `nombre__2.png`, `nombre__3.png`... son versiones alternativas del
mismo template (p. ej. SEND GIFT en perfiles con distinto diseño). Se usa la que
mejor coincida.

Los frames se reescalan a `reference_width` antes de comparar, así que los
templates hay que recortarlos de capturas del mismo celular: cada pantalla
distinta tiene su perfil (host/profiles/<id>/templates, ver pogo/profiles.py).
"""

from __future__ import annotations

import os
from dataclasses import dataclass

import cv2
import numpy as np
import yaml


@dataclass
class Match:
    name: str
    score: float
    x: float  # centro, normalizado 0..1
    y: float
    box: tuple[int, int, int, int]  # x, y, w, h en píxeles del frame de referencia


@dataclass
class Template:
    name: str
    image: np.ndarray  # BGR (en color: el pin activado es amarillo y el desactivado blanco)
    region: tuple[float, float, float, float] | None  # x0, y0, x1, y1 normalizado
    threshold: float | None


class Vision:
    def __init__(self, templates_dir: str | list[str], reference_width: int = 1080,
                 default_threshold: float = 0.85):
        # Varias carpetas = perfil de pantalla + perfil base: cada template se toma de la
        # primera carpeta que lo tenga (con todas sus variantes de esa misma carpeta).
        self.templates_dirs = [templates_dir] if isinstance(templates_dir, str) else list(templates_dir)
        self.templates_dir = self.templates_dirs[0]
        self.reference_width = reference_width
        self.default_threshold = default_threshold
        self.templates: dict[str, list[Template]] = {}  # nombre -> variantes
        self.reload()

    # ------------------------------------------------------------------ carga

    def reload(self) -> None:
        self.templates.clear()
        for d in self.templates_dirs:
            for name, variants in self._load_dir(d).items():
                self.templates.setdefault(name, variants)

    @staticmethod
    def _load_dir(templates_dir: str) -> dict[str, list[Template]]:
        out: dict[str, list[Template]] = {}
        if not os.path.isdir(templates_dir):
            return out
        meta_path = os.path.join(templates_dir, "regions.yaml")
        meta = {}
        if os.path.exists(meta_path):
            with open(meta_path, encoding="utf-8") as f:
                meta = yaml.safe_load(f) or {}
        for fname in sorted(os.listdir(templates_dir)):
            if not fname.lower().endswith(".png"):
                continue
            stem = os.path.splitext(fname)[0]
            name = stem.split("__")[0]  # btn_send_gift__2 es una variante de btn_send_gift
            img = cv2.imread(os.path.join(templates_dir, fname), cv2.IMREAD_COLOR)
            if img is None:
                continue
            m = meta.get(stem, {}) or {}
            region = tuple(m["region"]) if m.get("region") else None
            out.setdefault(name, []).append(Template(stem, img, region, m.get("threshold")))
        return out

    def has(self, name: str) -> bool:
        return name in self.templates

    # ------------------------------------------------------------- matching

    def prepare(self, frame_bgr: np.ndarray) -> np.ndarray:
        """Reescala a la resolución de referencia (se compara en color)."""
        h, w = frame_bgr.shape[:2]
        if w != self.reference_width:
            scale = self.reference_width / w
            frame_bgr = cv2.resize(frame_bgr, (self.reference_width, round(h * scale)),
                                   interpolation=cv2.INTER_AREA)
        return frame_bgr

    def find(self, frame: np.ndarray, name: str, threshold: float | None = None,
             region: tuple[float, float, float, float] | None = None) -> Match | None:
        """Busca un template. `region` (x0, y0, x1, y1 normalizado) reemplaza la
        región guardada en regions.yaml."""
        variants = self.templates.get(name)
        if not variants:
            raise KeyError(f"Falta el template '{name}' ({self.templates_dir}/{name}.png): entrená esa pantalla")
        best = None
        for t in variants:
            m = self._find_one(frame, name, t, threshold, region)
            if m and (best is None or m.score > best.score):
                best = m
        return best

    def threshold_for(self, name: str) -> float:
        return min((t.threshold or self.default_threshold) for t in self.templates[name])

    def _find_one(self, frame: np.ndarray, name: str, t: Template, threshold: float | None,
                  region: tuple[float, float, float, float] | None = None) -> Match | None:
        H, W = frame.shape[:2]
        ox, oy = 0, 0
        area = frame
        region = region or t.region
        if region:
            x0, y0, x1, y1 = region
            ox, oy = int(x0 * W), int(y0 * H)
            area = frame[oy:int(y1 * H), ox:int(x1 * W)]
        th, tw = t.image.shape[:2]
        if area.shape[0] < th or area.shape[1] < tw:
            return None
        res = cv2.matchTemplate(area, t.image, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        thr = threshold or t.threshold or self.default_threshold
        if score < thr:
            return None
        bx, by = loc[0] + ox, loc[1] + oy
        return Match(name, float(score), (bx + tw / 2) / W, (by + th / 2) / H, (bx, by, tw, th))

    def best_score(self, frame: np.ndarray, name: str) -> float:
        """Score crudo (sin umbral), útil para diagnosticar."""
        m = self.find(frame, name, threshold=-1.0)
        return m.score if m else 0.0

    def find_any(self, frame: np.ndarray, names: list[str]) -> Match | None:
        """Mejor coincidencia entre varios templates. Ignora los que no existen
        (templates opcionales), pero falla si no existe ninguno."""
        available = [n for n in names if n in self.templates]
        if not available:
            raise KeyError(f"No existe ninguno de los templates {names}")
        best = None
        for n in available:
            m = self.find(frame, n)
            if m and (best is None or m.score > best.score):
                best = m
        return best


def crop_signature(frame: np.ndarray, region: tuple[float, float, float, float]) -> np.ndarray:
    """Recorte reducido de una región: sirve para saber si dos pantallas son "la misma"
    (p. ej. si al deslizar seguimos en el mismo amigo)."""
    gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY) if frame.ndim == 3 else frame
    H, W = gray.shape[:2]
    x0, y0, x1, y1 = region
    crop = gray[int(y0 * H):int(y1 * H), int(x0 * W):int(x1 * W)]
    return cv2.resize(crop, (256, 48), interpolation=cv2.INTER_AREA).astype(np.int16)


def same_signature(a: np.ndarray, b: np.ndarray, pixel_diff: int = 40, max_changed: float = 0.005) -> bool:
    """Iguales si cambió menos del 0,5 % de los píxeles (sensible a una sola letra
    distinta, tolerante a ruido leve de compresión)."""
    return float(np.mean(np.abs(a - b) > pixel_diff)) < max_changed
