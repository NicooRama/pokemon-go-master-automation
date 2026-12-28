"""Interfaz común para "tocar" la pantalla del celular.

Todas las coordenadas son NORMALIZADAS: (0, 0) es la esquina superior izquierda
de la pantalla y (1, 1) la inferior derecha. Así el resto del programa no sabe
ni le importa si los toques salen por ADB, por la ESP32 o por otra cosa.
"""

from __future__ import annotations

from abc import ABC, abstractmethod


class TouchBackend(ABC):
    name = "base"

    def connect(self) -> None:
        """Abre la conexión. Lanza excepción si el dispositivo no responde."""

    def close(self) -> None:
        """Libera recursos."""

    @abstractmethod
    def tap(self, x: float, y: float, duration_ms: int = 60) -> None: ...

    @abstractmethod
    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> None: ...

    def long_press(self, x: float, y: float, duration_ms: int = 800) -> None:
        self.tap(x, y, duration_ms)

    # Teclado: no todos los backends lo tienen (la ESP32 hoy es solo touchscreen).
    supports_keyboard = False

    def type_text(self, text: str) -> None:
        """Escribe texto en el campo que tenga el foco."""
        raise NotImplementedError(f"El backend '{self.name}' no puede escribir texto")

    def press_key(self, key: str) -> None:
        """Tecla del sistema: 'back' o 'enter'."""
        raise NotImplementedError(f"El backend '{self.name}' no tiene teclas")

    def __enter__(self):
        self.connect()
        return self

    def __exit__(self, *exc):
        self.close()


def clamp01(v: float) -> float:
    return 0.0 if v < 0 else 1.0 if v > 1 else v
