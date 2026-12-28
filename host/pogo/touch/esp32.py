from __future__ import annotations

import time

import serial  # pyserial

from .base import TouchBackend, clamp01

LOGICAL_MAX = 10000  # debe coincidir con el firmware


class Esp32Touch(TouchBackend):
    """Toques vía ESP32-S3 emparejada al celular como touchscreen BLE."""

    name = "esp32"

    def __init__(self, port: str, baud: int = 115200, timeout_s: float = 3.0):
        self.port = port
        self.baud = baud
        self.timeout_s = timeout_s
        self._ser: serial.Serial | None = None

    def connect(self) -> None:
        self._ser = serial.Serial(self.port, self.baud, timeout=0.2)
        time.sleep(0.3)
        self._ser.reset_input_buffer()
        if self._send("PING") != "PONG":
            raise RuntimeError(f"La ESP32 en {self.port} no respondió PING")
        if self._send("STATUS") != "CONNECTED":
            raise RuntimeError(
                "La ESP32 responde pero no está conectada al celular por Bluetooth. "
                "Emparejá 'PoGo Touch' desde Ajustes > Bluetooth."
            )

    def close(self) -> None:
        if self._ser:
            self._ser.close()
            self._ser = None

    def _send(self, line: str, extra_timeout_s: float = 0.0) -> str:
        assert self._ser, "connect() no fue llamado"
        self._ser.write((line + "\n").encode())
        deadline = time.monotonic() + self.timeout_s + extra_timeout_s
        while time.monotonic() < deadline:
            resp = self._ser.readline().decode(errors="ignore").strip()
            # Ignora líneas sueltas (p. ej. "READY" tras un reset).
            if resp in ("OK", "PONG", "CONNECTED", "DISCONNECTED") or resp.startswith("ERR"):
                return resp
        raise TimeoutError(f"Sin respuesta de la ESP32 a {line!r}")

    def _check(self, line: str, extra_timeout_s: float = 0.0) -> None:
        resp = self._send(line, extra_timeout_s)
        if resp != "OK":
            raise RuntimeError(f"ESP32 respondió {resp!r} a {line!r}")

    @staticmethod
    def _l(v: float) -> int:
        return round(clamp01(v) * LOGICAL_MAX)

    def tap(self, x: float, y: float, duration_ms: int = 60) -> None:
        self._check(f"TAP {self._l(x)} {self._l(y)} {int(duration_ms)}", duration_ms / 1000)

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> None:
        self._check(
            f"SWIPE {self._l(x1)} {self._l(y1)} {self._l(x2)} {self._l(y2)} {int(duration_ms)}",
            duration_ms / 1000,
        )
