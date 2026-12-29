from __future__ import annotations

import time

import serial  # pyserial

from .base import TouchBackend, clamp01

LOGICAL_MAX = 10000  # debe coincidir con el firmware


# press_key() -> nombre de tecla del firmware (KEY ...). "back" es la tecla Atrás de
# Android (consumer AC Back), el resto son teclas del teclado HID.
KEYS = {"back": "BACK", "enter": "ENTER", "del": "BACKSPACE", "move_end": "END", "home": "HOME",
        "esc": "ESC", "tab": "TAB"}
TEXT_CHUNK = 60          # caracteres por orden TEXT (el firmware acepta líneas de hasta 200)
KEY_S = 0.03             # lo que tarda el firmware por tecla (apretar + soltar)


class Esp32Touch(TouchBackend):
    """Toques y teclado vía ESP32-S3 emparejada al celular como touchscreen + teclado BLE.

    El teclado escribe con distribución US: en el celular, Ajustes > Idioma >
    Teclado físico > "PoGo Touch" tiene que estar en English (US), si no
    símbolos como & - % salen cambiados.
    """

    name = "esp32"
    supports_keyboard = True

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
        if resp == "ERR bad_command" and line.split()[0] in ("TEXT", "KEY"):
            raise RuntimeError("La ESP32 tiene el firmware viejo (sin teclado): flasheá el de firmware/ "
                               "y volvé a vincular PoGo Touch en el celular")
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

    def type_text(self, text: str) -> None:
        bad = sorted({ch for ch in text if not (" " <= ch <= "~")})
        if bad:
            raise ValueError(f"La ESP32 solo escribe ASCII imprimible (no {''.join(bad)!r} en {text!r})")
        for i in range(0, len(text), TEXT_CHUNK):
            chunk = text[i:i + TEXT_CHUNK]
            self._check(f"TEXT {chunk}", len(chunk) * KEY_S)

    def press_key(self, key: str) -> None:
        name = KEYS.get(key)
        if not name:
            raise ValueError(f"Tecla desconocida para la ESP32: {key!r} (hay: {', '.join(KEYS)})")
        self._check(f"KEY {name}")
