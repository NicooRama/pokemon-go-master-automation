from __future__ import annotations

import itertools
import re
import subprocess

from .base import TouchBackend, clamp01


class AdbTouch(TouchBackend):
    """Toques vía `input tap/swipe` sobre un `adb shell` persistente.

    Mantener la shell abierta ahorra la conexión de adb en cada toque
    (~180 ms -> ~100 ms por WiFi). Requiere depuración USB activada.
    """

    name = "adb"

    def __init__(self, serial: str | None = None, adb_path: str = "adb"):
        self.base = [adb_path] + (["-s", serial] if serial else [])
        self.width = 0
        self.height = 0
        self._shell: subprocess.Popen | None = None
        self._seq = itertools.count()

    def _run(self, *args: str) -> str:
        r = subprocess.run(self.base + list(args), capture_output=True, text=True, timeout=30)
        if r.returncode != 0:
            raise RuntimeError(f"adb falló ({r.stderr.strip() or r.stdout.strip()}). "
                               "¿Está el celular conectado, con depuración USB y autorizado? (adb devices)")
        return r.stdout

    def connect(self) -> None:
        out = self._run("shell", "wm", "size")
        # "Override size" (si existe) es la resolución real en uso.
        sizes = dict(re.findall(r"(Physical|Override) size: (\d+x\d+)", out))
        size = sizes.get("Override") or sizes.get("Physical")
        if not size:
            raise RuntimeError(f"No pude leer la resolución con 'adb shell wm size': {out!r}")
        self.width, self.height = map(int, size.split("x"))
        self._open_shell()

    def _open_shell(self) -> None:
        self._shell = subprocess.Popen(self.base + ["shell"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.STDOUT, text=True, bufsize=1)

    def close(self) -> None:
        if self._shell and self._shell.poll() is None:
            try:
                self._shell.stdin.write("exit\n")
                self._shell.stdin.flush()
                self._shell.wait(timeout=2)
            except Exception:
                self._shell.kill()
        self._shell = None

    def _input(self, cmd: str) -> None:
        """Ejecuta `input ...` en la shell persistente y espera a que termine."""
        if self._shell is None or self._shell.poll() is not None:
            self._open_shell()
        marker = f"__done{next(self._seq)}__"
        self._shell.stdin.write(f"input {cmd}; echo {marker}\n")
        self._shell.stdin.flush()
        while True:
            line = self._shell.stdout.readline()
            if not line:
                raise RuntimeError("Se cortó la conexión adb shell")
            if line.strip() == marker:
                return

    def _px(self, x: float, y: float) -> tuple[int, int]:
        return round(clamp01(x) * (self.width - 1)), round(clamp01(y) * (self.height - 1))

    def tap(self, x: float, y: float, duration_ms: int = 60) -> None:
        px, py = self._px(x, y)
        if duration_ms > 150:
            # `input tap` no permite duración; un swipe sin movimiento es un toque sostenido.
            self._input(f"swipe {px} {py} {px} {py} {int(duration_ms)}")
        else:
            self._input(f"tap {px} {py}")

    def swipe(self, x1: float, y1: float, x2: float, y2: float, duration_ms: int = 300) -> None:
        a, b = self._px(x1, y1)
        c, d = self._px(x2, y2)
        self._input(f"swipe {a} {b} {c} {d} {int(duration_ms)}")

    supports_keyboard = True
    KEYCODES = {"back": 4, "enter": 66, "del": 67, "move_end": 123}

    def type_text(self, text: str) -> None:
        # `input text` no acepta espacios (van como %s); el resto va entre comillas
        # simples para que la shell no interprete & | ; etc.
        safe = text.replace(" ", "%s").replace("'", "'\\''")
        self._input(f"text '{safe}'")

    def press_key(self, key: str) -> None:
        self._input(f"keyevent {self.KEYCODES[key]}")
