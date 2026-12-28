from .base import TouchBackend


def create_touch(cfg: dict) -> TouchBackend:
    """Crea el backend de toques según `touch.backend` en la config."""
    backend = cfg.get("backend", "esp32")
    opts = cfg.get(backend, {}) or {}
    if backend == "esp32":
        from .esp32 import Esp32Touch
        return Esp32Touch(port=opts["port"], baud=opts.get("baud", 115200))
    if backend == "adb":
        from .adb import AdbTouch
        return AdbTouch(serial=opts.get("serial"), adb_path=opts.get("adb_path", "adb"))
    raise ValueError(f"touch.backend desconocido: {backend!r} (opciones: esp32, adb)")


__all__ = ["TouchBackend", "create_touch"]
