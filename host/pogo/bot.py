from __future__ import annotations

import logging
import os
import random
import time

import cv2
import numpy as np

from . import control
from .capture import CaptureBackend
from .touch import TouchBackend
from .vision import Match, Vision

log = logging.getLogger("pogo")


class NotFound(Exception):
    pass


class Bot:
    """Primitivas de alto nivel: mirar la pantalla, buscar cosas y tocarlas."""

    def __init__(self, capture: CaptureBackend, touch: TouchBackend, vision: Vision,
                 humanize: dict | None = None, debug_dir: str | None = "debug"):
        self.capture = capture
        self.touch = touch
        self.vision = vision
        h = humanize or {}
        self.tap_jitter = h.get("tap_jitter", 0.004)      # fracción de pantalla
        self.delay_jitter = h.get("delay_jitter", 0.25)   # ±25 % en las esperas
        self.debug_dir = debug_dir
        self._last_bgr: np.ndarray | None = None
        self.frame: np.ndarray | None = None

    # ---------------------------------------------------------------- visión

    def look(self) -> np.ndarray:
        """Captura un frame nuevo y lo deja en self.frame."""
        control.checkpoint()
        self._last_bgr = self.capture.grab()
        self.frame = self.vision.prepare(self._last_bgr)
        return self.frame

    def find(self, name: str, fresh: bool = True) -> Match | None:
        if fresh or self.frame is None:
            self.look()
        return self.vision.find(self.frame, name)

    def find_any(self, names: list[str], fresh: bool = True) -> Match | None:
        if fresh or self.frame is None:
            self.look()
        return self.vision.find_any(self.frame, names)

    def wait_for(self, names: str | list[str], timeout: float = 8.0, interval: float = 0.3) -> Match:
        """Espera hasta ver alguno de los templates. Lanza NotFound si vence el tiempo."""
        names = [names] if isinstance(names, str) else names
        deadline = control.clock() + timeout
        while True:
            m = self.find_any(names)
            if m:
                return m
            if control.clock() > deadline:
                self.save_debug(f"notfound_{'_'.join(names)}")
                raise NotFound(f"No apareció ninguno de {names} en {timeout}s")
            control.sleep(interval)

    def wait_gone(self, name: str, timeout: float = 8.0, interval: float = 0.3) -> bool:
        deadline = control.clock() + timeout
        while control.clock() < deadline:
            if not self.find(name):
                return True
            control.sleep(interval)
        return False

    # ---------------------------------------------------------------- toques

    def _j(self, v: float) -> float:
        return v + random.uniform(-self.tap_jitter, self.tap_jitter)

    def tap(self, x: float, y: float, duration_ms: int | None = None) -> None:
        control.checkpoint()
        d = duration_ms or random.randint(50, 110)
        self.touch.tap(self._j(x), self._j(y), d)

    def tap_match(self, m: Match) -> None:
        log.debug("tap %s (%.2f) @ %.3f,%.3f", m.name, m.score, m.x, m.y)
        self.tap(m.x, m.y)

    def tap_template(self, name: str | list[str], timeout: float = 8.0) -> Match:
        m = self.wait_for(name, timeout)
        self.tap_match(m)
        return m

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> None:
        control.checkpoint()
        self.touch.swipe(self._j(x1), self._j(y1), self._j(x2), self._j(y2), duration_ms)

    def sleep(self, seconds: float) -> None:
        f = 1 + random.uniform(-self.delay_jitter, self.delay_jitter)
        control.sleep(max(0.0, seconds * f))

    # ---------------------------------------------------------------- debug

    def save_debug(self, tag: str) -> str | None:
        if not self.debug_dir or self._last_bgr is None:
            return None
        os.makedirs(self.debug_dir, exist_ok=True)
        path = os.path.join(self.debug_dir, f"{time.strftime('%Y%m%d-%H%M%S')}_{tag}.png")
        cv2.imwrite(path, self._last_bgr)
        log.warning("Captura guardada en %s", path)
        return path
