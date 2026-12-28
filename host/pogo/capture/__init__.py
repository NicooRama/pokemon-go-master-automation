"""Fuentes de imagen de la pantalla del celular.

Todas devuelven un frame BGR (numpy, formato OpenCV) que debe contener SOLO la
pantalla del celular, sin bordes: las coordenadas normalizadas de la visión se
usan directo como coordenadas de toque.

- scrcpy_stream: sin ventana. Arranca el server de scrcpy en el celular y
          decodifica el video directo (PyAV). Igual de rápido que `scrcpy` y no
          lo tapa nada (notificaciones, otras ventanas). Recomendado.
- scrcpy: abre scrcpy y captura su ventana. Lo más rápido (~20 ms), también
          por ADB inalámbrico. La ventana tiene que quedar visible.
- adb:    `adb exec-out screencap`. Simple pero lento: ~2 s por WiFi con gzip.
- screen: una región del monitor de la PC (p. ej. la ventana de scrcpy o de
          cualquier app de duplicación de pantalla)
- video:  un dispositivo de video (capturadora HDMI, cámara virtual de OBS, ...)
- folder: imágenes de una carpeta, para probar sin celular
"""

from __future__ import annotations

import glob
import gzip
import logging
import os
import random
import re
import shutil
import socket
import subprocess
import threading
import time
from abc import ABC, abstractmethod

import cv2
import numpy as np


class CaptureBackend(ABC):
    name = "base"

    def connect(self) -> None: ...

    def close(self) -> None: ...

    @abstractmethod
    def grab(self) -> np.ndarray: ...


class AdbCapture(CaptureBackend):
    """`screencap` por ADB. mode: gzip (default, el más rápido por WiFi), raw o png."""

    name = "adb"

    def __init__(self, serial: str | None = None, adb_path: str = "adb", mode: str = "gzip"):
        base = [adb_path] + (["-s", serial] if serial else []) + ["exec-out"]
        self.mode = mode
        self.cmd = base + {"gzip": ["screencap | gzip -1 -c"], "raw": ["screencap"], "png": ["screencap", "-p"]}[mode]

    def grab(self) -> np.ndarray:
        r = subprocess.run(self.cmd, capture_output=True, timeout=30)
        if r.returncode != 0 or not r.stdout:
            raise RuntimeError(f"adb screencap falló ({r.stderr.decode(errors='ignore').strip()}). "
                               "¿Está el celular conectado, con depuración USB y autorizado? (adb devices)")
        if self.mode == "png":
            img = cv2.imdecode(np.frombuffer(r.stdout, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise RuntimeError("screencap no devolvió una imagen válida")
            return img
        data = gzip.decompress(r.stdout) if self.mode == "gzip" else r.stdout
        # Formato crudo: cabecera (ancho, alto, formato[, espacio de color]) + RGBA.
        w, h = (int(v) for v in np.frombuffer(data[:8], np.uint32))
        header = len(data) - w * h * 4
        if header not in (12, 16):
            raise RuntimeError(f"screencap crudo inesperado ({len(data)} bytes para {w}x{h})")
        rgba = np.frombuffer(data, np.uint8, offset=header).reshape(h, w, 4)
        return cv2.cvtColor(rgba, cv2.COLOR_RGBA2BGR)


log = logging.getLogger("pogo.capture")


class ScrcpyStreamCapture(CaptureBackend):
    """Video del celular sin ventana: el mismo server que usa scrcpy, leído directo.

    Sube `scrcpy-server` (el que viene con scrcpy) al celular, lo arranca por
    `adb shell` en modo `raw_stream` (H.264 crudo, sin cabeceras) y lo recibe por
    un `adb forward`. Un hilo decodifica con PyAV y se queda con el último
    cuadro; `grab()` devuelve ese cuadro al instante.
    """

    name = "scrcpy_stream"
    REMOTE = "/data/local/tmp/scrcpy-server.jar"

    def __init__(self, serial: str | None = None, adb_path: str = "adb", scrcpy_path: str = "scrcpy",
                 server_path: str | None = None, version: str | None = None, max_fps: int = 30,
                 bitrate: str = "8M", max_size: int = 0, port: int = 27183, first_frame_timeout: float = 15.0):
        self.serial, self.adb_path, self.scrcpy_path = serial, adb_path, scrcpy_path
        self.server_path, self.version = server_path, version
        self.max_fps, self.bitrate, self.max_size = max_fps, bitrate, max_size
        self.port, self.first_frame_timeout = port, first_frame_timeout
        self._proc: subprocess.Popen | None = None
        self._sock: socket.socket | None = None
        self._thread: threading.Thread | None = None
        self._frame: np.ndarray | None = None
        self._frame_count = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._error: str | None = None
        self._server_log: list[str] = []
        self._forwarded = False

    # -------------------------------------------------------------- arranque

    def _adb(self, *args: str, timeout: float = 30) -> subprocess.CompletedProcess:
        cmd = [self.adb_path] + (["-s", self.serial] if self.serial else []) + list(args)
        return subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)

    def _find_server(self) -> tuple[str, str]:
        """Ruta de scrcpy-server y su versión (tiene que coincidir exacto con la que se le pasa)."""
        path = self.server_path or os.environ.get("SCRCPY_SERVER_PATH")
        exe = shutil.which(self.scrcpy_path)
        if not path:
            if not exe:
                raise RuntimeError("No encuentro scrcpy: instalalo o poné capture.scrcpy_stream.server_path")
            path = os.path.join(os.path.dirname(os.path.realpath(exe)), "scrcpy-server")
        if not os.path.isfile(path):
            raise RuntimeError(f"No existe {path} (capture.scrcpy_stream.server_path)")
        version = self.version
        if not version:
            if not exe:
                raise RuntimeError("Poné capture.scrcpy_stream.version (la versión de scrcpy-server)")
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=15).stdout
            m = re.search(r"scrcpy (\S+)", out)
            if not m:
                raise RuntimeError(f"No pude leer la versión de scrcpy: {out[:200]!r}")
            version = m.group(1)
        return path, version

    def connect(self) -> None:
        import av  # noqa: F401  (falla temprano si falta PyAV)

        path, version = self._find_server()
        r = self._adb("push", path, self.REMOTE, timeout=60)
        if r.returncode != 0:
            raise RuntimeError(f"No pude subir scrcpy-server: {r.stderr.strip()}")
        scid = "%08x" % random.randint(0, 0x7FFFFFFF)
        r = self._adb("forward", f"tcp:{self.port}", f"localabstract:scrcpy_{scid}")
        if r.returncode != 0:
            raise RuntimeError(f"adb forward falló: {r.stderr.strip()}")
        self._forwarded = True
        args = ["shell", f"CLASSPATH={self.REMOTE}", "app_process", "/", "com.genymobile.scrcpy.Server", version,
                f"scid={scid}", "log_level=info", "tunnel_forward=true", "audio=false", "control=false",
                "raw_stream=true", "video_codec=h264", f"max_fps={self.max_fps}",
                f"video_bit_rate={_bitrate(self.bitrate)}", f"max_size={self.max_size}", "cleanup=true"]
        cmd = [self.adb_path] + (["-s", self.serial] if self.serial else []) + args
        self._proc = subprocess.Popen(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                      errors="ignore")
        threading.Thread(target=self._read_server_log, daemon=True).start()

        first = self._open_socket()
        self._thread = threading.Thread(target=self._decode_loop, args=(first,), daemon=True)
        self._thread.start()
        deadline = time.monotonic() + self.first_frame_timeout
        while self._frame is None and time.monotonic() < deadline:
            if self._error:
                break
            time.sleep(0.05)
        if self._frame is None:
            self.close()
            raise RuntimeError("scrcpy-server no mandó video" + (f": {self._error}" if self._error else "")
                               + "\n" + "\n".join(self._server_log[-10:]))
        log.debug("scrcpy_stream: %dx%d", self._frame.shape[1], self._frame.shape[0])

    def _read_server_log(self) -> None:
        for line in self._proc.stdout:
            line = line.rstrip()
            if line:
                self._server_log.append(line)
                # El "IllegalArgumentException" del primer intento es normal: el server
                # reintenta con los límites del codificador.
                log.debug("scrcpy-server: %s", line)

    def _open_socket(self) -> bytes:
        """Con adb forward la conexión TCP se acepta aunque el server no escuche todavía:
        se reintenta hasta recibir los primeros bytes."""
        deadline = time.monotonic() + 15
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError("scrcpy-server terminó al arrancar:\n" + "\n".join(self._server_log[-10:]))
            try:
                s = socket.create_connection(("127.0.0.1", self.port), timeout=3)
                s.settimeout(5)
                data = s.recv(1 << 16)
                if data:
                    s.settimeout(None)
                    self._sock = s
                    return data
                s.close()
            except OSError:
                pass
            time.sleep(0.2)
        raise RuntimeError("No pude conectarme a scrcpy-server:\n" + "\n".join(self._server_log[-10:]))

    def _decode_loop(self, data: bytes) -> None:
        import av

        codec = av.CodecContext.create("h264", "r")
        try:   # sin retener cuadros en el decodificador: el último cuadro es el de ahora
            from av.codec.context import Flags
            codec.flags |= Flags.low_delay
        except Exception:
            pass
        try:
            while not self._stop.is_set():
                for packet in codec.parse(data):
                    try:
                        frames = codec.decode(packet)
                    except av.error.InvalidDataError:
                        continue   # cuadros previos al primer keyframe
                    for frame in frames:
                        img = frame.to_ndarray(format="bgr24")
                        with self._lock:
                            self._frame = img
                            self._frame_count += 1
                data = self._sock.recv(1 << 16)
                if not data:
                    self._error = "el video se cortó"
                    break
        except OSError as e:
            if not self._stop.is_set():
                self._error = f"el video se cortó ({e})"

    # ------------------------------------------------------------------ uso

    def grab(self) -> np.ndarray:
        if self._proc is None:
            self.connect()
        if self._error:
            raise RuntimeError(f"scrcpy_stream: {self._error}")
        with self._lock:
            return self._frame.copy()

    def close(self) -> None:
        self._stop.set()
        if self._sock:
            try:
                self._sock.close()
            except OSError:
                pass
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()
        if self._forwarded:
            try:
                self._adb("forward", "--remove", f"tcp:{self.port}", timeout=10)
            except Exception:
                pass
            self._forwarded = False


def _bitrate(v) -> int:
    """'8M' -> 8000000."""
    if isinstance(v, (int, float)):
        return int(v)
    v = str(v).strip().upper()
    mult = {"K": 1_000, "M": 1_000_000}.get(v[-1:], 1)
    return int(float(v.rstrip("KM")) * mult)


class ScrcpyCapture(CaptureBackend):
    """Lanza scrcpy (solo video, sin control) y captura su ventana.

    scrcpy manda la pantalla como video comprimido, así que cada captura es
    instantánea aunque el celular esté por ADB inalámbrico. La ventana queda
    "siempre visible" y no hay que taparla ni minimizarla.
    """

    name = "scrcpy"
    TITLE = "pogo-capture"

    def __init__(self, serial: str | None = None, scrcpy_path: str = "scrcpy", adb_path: str = "adb",
                 height: int = 1360, x: int | None = None, y: int = 30, max_fps: int = 30,
                 bitrate: str = "16M", extra_args: list[str] | None = None):
        self.serial, self.scrcpy_path, self.adb_path = serial, scrcpy_path, adb_path
        self.height, self.x, self.y = height, x, y
        self.max_fps, self.bitrate, self.extra_args = max_fps, bitrate, extra_args or []
        self._proc: subprocess.Popen | None = None
        self._sct = None
        self._user32 = None
        self._hwnd = None
        self._aspect: float | None = None   # ancho / alto de la pantalla del celular

    def _device_aspect(self) -> float | None:
        import re
        cmd = [self.adb_path] + (["-s", self.serial] if self.serial else []) + ["shell", "wm", "size"]
        try:
            out = subprocess.run(cmd, capture_output=True, text=True, timeout=15).stdout
        except Exception:
            return None
        # "Override size" (si existe) es la resolución en uso.
        sizes = {kind: (int(w), int(h)) for kind, w, h in re.findall(r"(Physical|Override) size: (\d+)x(\d+)", out)}
        w, h = sizes.get("Override") or sizes.get("Physical") or (0, 0)
        return w / h if w and h else None

    def connect(self) -> None:
        import ctypes
        import mss

        self._aspect = self._device_aspect()

        self._user32 = ctypes.windll.user32
        self._user32.SetProcessDPIAware()  # coordenadas en píxeles reales, como mss
        if self.x is None:
            screen_w = self._user32.GetSystemMetrics(0)
            self.x = screen_w - round(self.height * 0.45) - 20  # a la derecha del monitor
        args = [self.scrcpy_path, "--no-control", "--no-audio", "--window-borderless", "--always-on-top",
                f"--window-title={self.TITLE}", f"--window-x={self.x}", f"--window-y={self.y}",
                f"--window-height={self.height}", f"--max-fps={self.max_fps}",
                f"--video-bit-rate={self.bitrate}"] + (["-s", self.serial] if self.serial else []) + self.extra_args
        env = dict(os.environ)
        # scrcpy trae su propio adb; si su versión no coincide con la del sistema,
        # se pelean por el servidor de adb. Se le pasa el mismo adb que usa el resto.
        adb = shutil.which(self.adb_path)
        if adb:
            env["ADB"] = adb
        self._proc = subprocess.Popen(args, env=env, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        deadline = time.monotonic() + 20
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                err = self._proc.stderr.read().decode(errors="ignore")
                raise RuntimeError(f"scrcpy terminó al arrancar:\n{err}")
            self._hwnd = self._user32.FindWindowW(None, self.TITLE)
            if self._hwnd and self._client_rect()[2] > 50:
                break
            time.sleep(0.2)
        else:
            raise RuntimeError("No apareció la ventana de scrcpy")
        self._sct = mss.mss()
        time.sleep(1.0)  # primer frame de video

    def _client_rect(self) -> tuple[int, int, int, int]:
        import ctypes
        from ctypes import wintypes

        rect = wintypes.RECT()
        self._user32.GetClientRect(self._hwnd, ctypes.byref(rect))
        pt = wintypes.POINT(0, 0)
        self._user32.ClientToScreen(self._hwnd, ctypes.byref(pt))
        return pt.x, pt.y, rect.right, rect.bottom

    def close(self) -> None:
        if self._sct:
            self._sct.close()
        if self._proc and self._proc.poll() is None:
            self._proc.terminate()

    def grab(self) -> np.ndarray:
        if self._proc is None:
            self.connect()
        if self._proc.poll() is not None:
            raise RuntimeError("scrcpy se cerró")
        left, top, w, h = self._client_rect()
        img = cv2.cvtColor(np.array(self._sct.grab({"left": left, "top": top, "width": w, "height": h})),
                           cv2.COLOR_BGRA2BGR)
        if self._aspect:
            return _fit_aspect(img, self._aspect)
        return _trim_black(img)


def _fit_aspect(img: np.ndarray, aspect: float) -> np.ndarray:
    """Recorta las bandas que scrcpy agrega (centradas) si la ventana no tiene la proporción del celular.

    No mira el contenido: una pantalla del juego con el borde negro (p. ej. el
    menú de batalla) no tiene que perder esas filas.
    """
    h, w = img.shape[:2]
    if w / h > aspect:                       # sobra ancho
        nw = round(h * aspect)
        x0 = (w - nw) // 2
        return img[:, x0:x0 + nw]
    nh = round(w / aspect)                   # sobra alto
    y0 = (h - nh) // 2
    return img[y0:y0 + nh]


def _trim_black(img: np.ndarray, thr: int = 8) -> np.ndarray:
    """Saca las bandas negras que scrcpy agrega si la ventana no tiene la proporción exacta."""
    mask = img.max(axis=2) > thr
    rows, cols = np.where(mask.any(axis=1))[0], np.where(mask.any(axis=0))[0]
    if len(rows) == 0 or len(cols) == 0:
        return img
    return img[rows[0]:rows[-1] + 1, cols[0]:cols[-1] + 1]


class ScreenCapture(CaptureBackend):
    name = "screen"

    def __init__(self, region: list[int] | None = None, monitor: int = 1):
        self.region = region  # [left, top, width, height] en píxeles del escritorio
        self.monitor = monitor
        self._sct = None

    def connect(self) -> None:
        import mss
        self._sct = mss.mss()

    def close(self) -> None:
        if self._sct:
            self._sct.close()

    def grab(self) -> np.ndarray:
        if self._sct is None:
            self.connect()
        if self.region:
            left, top, w, h = self.region
            area = {"left": left, "top": top, "width": w, "height": h}
        else:
            area = self._sct.monitors[self.monitor]
        return cv2.cvtColor(np.array(self._sct.grab(area)), cv2.COLOR_BGRA2BGR)


class VideoCapture(CaptureBackend):
    name = "video"

    def __init__(self, device: int | str = 0, width: int | None = None, height: int | None = None,
                 crop: list[int] | None = None):
        self.device, self.width, self.height, self.crop = device, width, height, crop
        self._cap = None

    def connect(self) -> None:
        self._cap = cv2.VideoCapture(self.device)
        if self.width:
            self._cap.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        if self.height:
            self._cap.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        if not self._cap.isOpened():
            raise RuntimeError(f"No pude abrir el dispositivo de video {self.device!r}")

    def close(self) -> None:
        if self._cap:
            self._cap.release()

    def grab(self) -> np.ndarray:
        if self._cap is None:
            self.connect()
        self._cap.grab()  # descarta un frame en buffer para no ver imagen vieja
        ok, frame = self._cap.read()
        if not ok:
            raise RuntimeError("No se pudo leer un frame del video")
        if self.crop:
            x, y, w, h = self.crop
            frame = frame[y:y + h, x:x + w]
        return frame


class FolderCapture(CaptureBackend):
    """Devuelve las imágenes de una carpeta en orden (y repite la última)."""

    name = "folder"

    def __init__(self, path: str):
        files = []
        for ext in ("png", "jpg", "jpeg"):
            files += glob.glob(os.path.join(path, f"*.{ext}"))
        self.files = sorted(files)
        if not self.files:
            raise RuntimeError(f"No hay imágenes en {path!r}")
        self._i = 0

    def grab(self) -> np.ndarray:
        f = self.files[min(self._i, len(self.files) - 1)]
        self._i += 1
        return cv2.imread(f)


def create_capture(cfg: dict) -> CaptureBackend:
    backend = cfg.get("backend", "adb")
    o = cfg.get(backend, {}) or {}
    if backend == "scrcpy_stream":
        return ScrcpyStreamCapture(serial=o.get("serial"), adb_path=o.get("adb_path", "adb"),
                                   scrcpy_path=o.get("scrcpy_path", "scrcpy"), server_path=o.get("server_path"),
                                   version=o.get("version"), max_fps=o.get("max_fps", 30),
                                   bitrate=o.get("bitrate", "8M"), max_size=o.get("max_size", 0),
                                   port=o.get("port", 27183))
    if backend == "scrcpy":
        return ScrcpyCapture(serial=o.get("serial"), scrcpy_path=o.get("scrcpy_path", "scrcpy"),
                             height=o.get("height", 1360), x=o.get("x"), y=o.get("y", 30),
                             max_fps=o.get("max_fps", 30), bitrate=o.get("bitrate", "16M"),
                             extra_args=o.get("extra_args"))
    if backend == "adb":
        return AdbCapture(serial=o.get("serial"), adb_path=o.get("adb_path", "adb"), mode=o.get("mode", "gzip"))
    if backend == "screen":
        return ScreenCapture(region=o.get("region"), monitor=o.get("monitor", 1))
    if backend == "video":
        return VideoCapture(device=o.get("device", 0), width=o.get("width"), height=o.get("height"),
                            crop=o.get("crop"))
    if backend == "folder":
        return FolderCapture(path=o["path"])
    raise ValueError(f"capture.backend desconocido: {backend!r} (opciones: scrcpy_stream, scrcpy, adb, screen, video, folder)")
