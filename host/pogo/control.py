"""Pausa / stop cooperativos, controlados por stdin (lo usa la GUI de Electron).

Con `main.py --control-stdin`, un hilo lee comandos por la entrada estándar:
  pause   -> el programa se frena en el próximo punto de control
  resume  -> sigue
  stop    -> lanza StopRequested en el próximo punto de control

Los puntos de control están en las primitivas del Bot (look, tap, swipe,
sleep), así que el programa nunca queda a mitad de un toque. `clock()` es un
reloj que no avanza mientras está en pausa: los timeouts no vencen por haber
pausado.
"""

from __future__ import annotations

import sys
import threading
import time


class StopRequested(BaseException):
    """BaseException a propósito: no la atrapan los `except Exception` de los flujos."""


_run = threading.Event()
_run.set()
_stop = threading.Event()
_lock = threading.Lock()
_paused_total = 0.0
_paused_since: float | None = None


def _emit(marker: str) -> None:
    # Marcadores que la GUI interpreta (no son logs).
    print(f"@@{marker}", flush=True)


def pause() -> None:
    global _paused_since
    with _lock:
        if _run.is_set():
            _paused_since = time.monotonic()
            _run.clear()
    _emit("PAUSED")


def resume() -> None:
    global _paused_since, _paused_total
    with _lock:
        if not _run.is_set():
            _paused_total += time.monotonic() - (_paused_since or time.monotonic())
            _paused_since = None
            _run.set()
    _emit("RESUMED")


def stop() -> None:
    _stop.set()
    _run.set()  # despierta a quien esté en pausa


def clock() -> float:
    """time.monotonic() sin contar el tiempo en pausa."""
    with _lock:
        paused = _paused_total + (time.monotonic() - _paused_since if _paused_since else 0.0)
    return time.monotonic() - paused


def checkpoint() -> None:
    if _stop.is_set():
        raise StopRequested()
    if not _run.is_set():
        _run.wait()
        if _stop.is_set():
            raise StopRequested()


def sleep(seconds: float) -> None:
    """time.sleep que respeta pausa y stop."""
    end = clock() + seconds
    while True:
        checkpoint()
        left = end - clock()
        if left <= 0:
            return
        time.sleep(min(left, 0.1))


def listen_stdin() -> None:
    def loop() -> None:
        for line in sys.stdin:
            cmd = line.strip().lower()
            if cmd == "pause":
                pause()
            elif cmd == "resume":
                resume()
            elif cmd == "stop":
                stop()
        stop()  # se cerró stdin: la GUI se fue

    threading.Thread(target=loop, name="control-stdin", daemon=True).start()
