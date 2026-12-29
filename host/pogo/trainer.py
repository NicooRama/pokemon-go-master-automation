"""Entrenar un perfil de pantalla nuevo (lo usa la interfaz: `main.py train ...`).

Por cada pantalla del manifiesto (pogo/train_manifest.py):
  1. `shot`: captura del celular (resolución completa, reescalada a 1080 de ancho)
     y sugerencias automáticas: cada template del perfil base se busca a varias
     escalas en la captura nueva; las coordenadas del base se trasladan usando el
     template encontrado más cercano (así lo que está pegado abajo sigue abajo en
     una pantalla más alta o más baja).
  2. `save`: con los recuadros y puntos ya corregidos en la interfaz, recorta los
     templates, calcula su región de búsqueda y guarda las coordenadas.
"""

from __future__ import annotations

import os
import subprocess

import cv2
import numpy as np
import yaml

from . import profiles as P
from .capture import AdbCapture
from .train_manifest import BY_ID, SCREENS, template_file
from .vision import Vision

REF_W = 1080
SCALES = np.round(np.arange(0.6, 1.61, 0.04), 3)
MIN_SCORE = 0.55


def rel(path: str) -> str:
    """Ruta relativa a host/profiles (la que sirve la interfaz)."""
    return os.path.relpath(path, P.PROFILES_DIR).replace("\\", "/")


def frame_size(p: dict) -> tuple[int, int]:
    fs = p.get("frame_size")
    if fs:
        return int(fs[0]), int(fs[1])
    d = p.get("device") or {}
    if d.get("width") and d.get("height"):
        return REF_W, round(REF_W * d["height"] / d["width"])
    return REF_W, round(REF_W * 20 / 9)


# --------------------------------------------------------------- dispositivo

def device_info(serial: str | None, adb: str = "adb") -> dict:
    base = [adb] + (["-s", serial] if serial else [])

    def sh(*cmd: str) -> str:
        r = subprocess.run(base + ["shell", *cmd], capture_output=True, text=True, timeout=15)
        return r.stdout.strip()

    info: dict = {"model": sh("getprop", "ro.product.model")}
    size = sh("wm", "size")   # "Physical size: 1080x2400" (+ "Override size: ..." si hay)
    for line in size.splitlines()[::-1]:
        if "x" in line:
            w, h = line.split(":")[-1].strip().split("x")
            info["width"], info["height"] = int(w), int(h)
            break
    return info


def grab(serial: str | None) -> np.ndarray:
    img = AdbCapture(serial=serial, mode="png").grab()
    if img.mean() < 4:
        raise RuntimeError("La captura salió negra: desbloqueá el celular y dejá la pantalla prendida")
    h, w = img.shape[:2]
    if w > h:
        raise RuntimeError("El celular está en horizontal: ponelo vertical")
    return cv2.resize(img, (REF_W, round(h * REF_W / w)), interpolation=cv2.INTER_AREA)


# ------------------------------------------------------------------ estado

def _ref_profile(pid: str, screen_id: str) -> dict:
    """Perfil que sirve de referencia para una pantalla: el primer base que la tenga
    entrenada (o el propio, si es el perfil raíz)."""
    ch = P.chain(pid)
    for p in ch[1:] + ch[:1]:
        if screen_id in p.get("trained", []) and os.path.exists(_ref_path(p["id"], screen_id)):
            return p
    return ch[-1]


def _ref_path(pid: str, screen_id: str) -> str:
    return os.path.join(P.profile_dir(pid), "ref", f"{screen_id}.jpg")


def _shot_path(pid: str, screen_id: str) -> str:
    return os.path.join(P.profile_dir(pid), "shots", f"{screen_id}.png")


def _template_path(pid: str, stem: str) -> str | None:
    for p in P.chain(pid):
        f = os.path.join(P.profile_dir(p["id"]), "templates", f"{stem}.png")
        if os.path.exists(f):
            return f
    return None


def status(pid: str) -> dict:
    prof = P.load(pid)
    own_coords = prof.get("coords") or {}
    screens = []
    for s in SCREENS:
        refp = _ref_profile(pid, s["id"])
        ref_coords = P.merged_coords(refp["id"])
        items = []
        for t in s["templates"]:
            stem = template_file(s, t)
            own = os.path.join(P.profile_dir(pid), "templates", f"{stem}.png")
            tpl = _template_path(refp["id"], stem)
            items.append({
                "type": "template", "id": stem, "name": t["name"], "optional": t["optional"],
                "label": t["name"],
                "base_box": (refp.get("anchors") or {}).get(stem),
                "base_img": rel(tpl) if tpl else None,
                "box": (prof.get("anchors") or {}).get(stem) if os.path.exists(own) else None,
            })
        for c in s["coords"]:
            k = c["keys"][0]
            items.append({
                "type": "coord", "id": k, "kind": c["kind"], "keys": c["keys"], "label": c["label"],
                "anchor": c["anchor"], "optional": False,
                "base_value": P.get_coord(ref_coords, k),
                "value": P.get_coord(own_coords, k),
            })
        shot = _shot_path(pid, s["id"])
        own_ref = _ref_path(pid, s["id"])
        screens.append({
            "id": s["id"], "group": s["group"], "title": s["title"], "how": s["how"],
            "trained": s["id"] in prof.get("trained", []),
            "ref_profile": refp["id"], "ref_img": rel(_ref_path(refp["id"], s["id"])),
            "shot_img": rel(shot) if os.path.exists(shot) else (rel(own_ref) if os.path.exists(own_ref) else None),
            "items": items,
        })
    return {"profile": {k: v for k, v in prof.items() if k not in ("coords", "anchors")},
            "frame_size": frame_size(prof), "screens": screens}


# -------------------------------------------------------------- sugerencias

def _find_multiscale(frame: np.ndarray, tpl: np.ndarray) -> tuple[float, tuple[int, int, int, int], float]:
    """Mejor coincidencia del template a varias escalas (trabaja a media resolución)."""
    f = 0.5
    small = cv2.resize(frame, None, fx=f, fy=f, interpolation=cv2.INTER_AREA)
    best = (-1.0, (0, 0, 0, 0), 1.0)
    for s in SCALES:
        tw, th = round(tpl.shape[1] * s * f), round(tpl.shape[0] * s * f)
        if tw < 6 or th < 6 or tw >= small.shape[1] or th >= small.shape[0]:
            continue
        t = cv2.resize(tpl, (tw, th), interpolation=cv2.INTER_AREA)
        res = cv2.matchTemplate(small, t, cv2.TM_CCOEFF_NORMED)
        _, score, _, loc = cv2.minMaxLoc(res)
        if score > best[0]:
            best = (float(score), (round(loc[0] / f), round(loc[1] / f), round(tw / f), round(th / f)), float(s))
    return best


def suggest(pid: str, screen_id: str, frame: np.ndarray) -> dict:
    s = BY_ID[screen_id]
    refp = _ref_profile(pid, screen_id)
    bw, bh = frame_size(refp)
    H, W = frame.shape[:2]
    anchors_base = refp.get("anchors") or {}
    found, pairs = {}, []
    for t in s["templates"]:
        stem = template_file(s, t)
        path = _template_path(refp["id"], stem) or _template_path(refp["id"], t["name"])
        if not path:
            continue
        tpl = cv2.imread(path, cv2.IMREAD_COLOR)
        score, (x, y, w, h), scale = _find_multiscale(frame, tpl)
        if score < MIN_SCORE:
            found[stem] = {"box": None, "score": round(score, 3)}
            continue
        found[stem] = {"box": [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)],
                       "score": round(score, 3), "scale": scale}
        ab = anchors_base.get(stem)
        if ab:
            pairs.append(((ab[0] + ab[2] / 2) * bw, (ab[1] + ab[3] / 2) * bh, x + w / 2, y + h / 2, scale))

    scale = float(np.median([p[4] for p in pairs])) if pairs else W / bw

    def move(nx: float, ny: float) -> tuple[float, float]:
        px, py = nx * bw, ny * bh
        if pairs:
            b = min(pairs, key=lambda p: abs(p[1] - py))
            qx, qy = b[2] + scale * (px - b[0]), b[3] + scale * (py - b[1])
        else:   # sin referencias: lo de abajo queda pegado abajo
            qx = px * W / bw
            qy = py * scale if ny < 0.5 else H - (bh - py) * scale
        return round(min(1, max(0, qx / W)), 4), round(min(1, max(0, qy / H)), 4)

    coords = {}
    ref_coords = P.merged_coords(refp["id"])
    for c in s["coords"]:
        v = P.get_coord(ref_coords, c["keys"][0])
        if v is None:
            continue
        if c["kind"] == "point":
            coords[c["keys"][0]] = list(move(*v))
        elif c["kind"] == "rect":
            coords[c["keys"][0]] = [*move(v[0], v[1]), *move(v[2], v[3])]
        elif c["kind"] == "swipe":
            coords[c["keys"][0]] = [*move(v[0], v[1]), *move(v[2], v[3]), v[4]]
        elif c["kind"] == "dy":
            coords[c["keys"][0]] = round(v * bh * scale / H, 4)
    return {"templates": found, "coords": coords, "scale": round(scale, 3)}


def shot(pid: str, screen_id: str, serial: str | None) -> dict:
    P.load(pid)
    frame = grab(serial)
    path = _shot_path(pid, screen_id)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    cv2.imwrite(path, frame)
    out = suggest(pid, screen_id, frame)
    out["shot_img"] = rel(path)
    out["size"] = [frame.shape[1], frame.shape[0]]
    return out


# ------------------------------------------------------------------ guardar

def _region_for(refp: dict, stem: str, name: str, box_px, W: int, H: int, scale: float):
    """Región de búsqueda del template nuevo: el mismo margen (escalado) que tenía en
    el perfil de referencia alrededor de su recorte. Sin región en el base = toda la pantalla."""
    meta_path = None
    for p in P.chain(refp["id"]):
        mp = os.path.join(P.profile_dir(p["id"]), "templates", "regions.yaml")
        if os.path.exists(os.path.join(P.profile_dir(p["id"]), "templates", f"{stem}.png")):
            meta_path = mp
            break
    meta = {}
    if meta_path and os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}
    entry = dict(meta.get(stem) or meta.get(name) or {})
    x, y, w, h = box_px
    ab = (refp.get("anchors") or {}).get(stem)
    if not entry.get("region") or not ab:
        if not entry:
            m = 0.05   # como `main.py template`
            entry["region"] = [round(max(0.0, x / W - m), 3), round(max(0.0, y / H - m), 3),
                               round(min(1.0, (x + w) / W + m), 3), round(min(1.0, (y + h) / H + m), 3)]
        return entry
    bw, bh = frame_size(refp)
    r = entry["region"]
    bx, by, bw_, bh_ = ab[0] * bw, ab[1] * bh, ab[2] * bw, ab[3] * bh
    left, top = (bx - r[0] * bw) * scale, (by - r[1] * bh) * scale
    right, bottom = (r[2] * bw - (bx + bw_)) * scale, (r[3] * bh - (by + bh_)) * scale
    entry["region"] = [round(max(0.0, (x - left) / W), 3), round(max(0.0, (y - top) / H), 3),
                       round(min(1.0, (x + w + right) / W), 3), round(min(1.0, (y + h + bottom) / H), 3)]
    return entry


def save(pid: str, screen_id: str, payload: dict) -> dict:
    s = BY_ID[screen_id]
    prof = P.load(pid)
    frame = cv2.imread(_shot_path(pid, screen_id))
    if frame is None:
        raise RuntimeError("Primero capturá esta pantalla")
    H, W = frame.shape[:2]
    refp = _ref_profile(pid, screen_id)
    bw, _ = frame_size(refp)
    tdir = os.path.join(P.profile_dir(pid), "templates")
    os.makedirs(tdir, exist_ok=True)
    meta_path = os.path.join(tdir, "regions.yaml")
    meta = {}
    if os.path.exists(meta_path):
        with open(meta_path, encoding="utf-8") as f:
            meta = yaml.safe_load(f) or {}

    boxes = payload.get("templates") or {}
    saved, missing = [], []
    for t in s["templates"]:
        stem = template_file(s, t)
        nb = boxes.get(stem)
        if not nb:
            if not t["optional"] and not os.path.exists(os.path.join(tdir, f"{stem}.png")):
                missing.append(stem)
            continue
        x, y = round(nb[0] * W), round(nb[1] * H)
        w, h = max(4, round(nb[2] * W)), max(4, round(nb[3] * H))
        x, y = min(max(0, x), W - w), min(max(0, y), H - h)
        cv2.imwrite(os.path.join(tdir, f"{stem}.png"), frame[y:y + h, x:x + w])
        ab = (refp.get("anchors") or {}).get(stem)
        scale = (w / (ab[2] * bw)) if ab else 1.0
        meta[stem] = _region_for(refp, stem, t["name"], (x, y, w, h), W, H, scale)
        prof["anchors"][stem] = [round(x / W, 4), round(y / H, 4), round(w / W, 4), round(h / H, 4)]
        saved.append(stem)
    with open(meta_path, "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(meta, f, sort_keys=True)

    values = payload.get("coords") or {}
    for c in s["coords"]:
        v = values.get(c["keys"][0])
        if v is None:
            if P.get_coord(prof["coords"], c["keys"][0]) is None:
                missing.append(c["keys"][0])
            continue
        for k in c["keys"]:
            P.set_coord(prof["coords"], k, v)

    prof["frame_size"] = [W, H]
    if not missing and screen_id not in prof["trained"]:
        prof["trained"].append(screen_id)
    if missing and screen_id in prof["trained"]:
        prof["trained"].remove(screen_id)
    os.makedirs(os.path.join(P.profile_dir(pid), "ref"), exist_ok=True)
    small = cv2.resize(frame, (540, round(H * 540 / W)), interpolation=cv2.INTER_AREA)
    cv2.imwrite(_ref_path(pid, screen_id), small, [cv2.IMWRITE_JPEG_QUALITY, 82])
    P.save(prof)
    return {"saved": saved, "missing": missing, "trained": screen_id in prof["trained"]}


def check(pid: str, screen_id: str) -> dict:
    """Prueba los templates del perfil (con sus regiones) contra la última captura de la pantalla."""
    frame = cv2.imread(_shot_path(pid, screen_id))
    if frame is None:
        raise RuntimeError("Primero capturá esta pantalla")
    v = Vision(P.templates_dirs(pid))
    s = BY_ID[screen_id]
    out = {}
    for t in s["templates"]:
        stem = template_file(s, t)
        tl = [x for x in v.templates.get(t["name"], []) if x.name == stem]
        if not tl:
            out[stem] = None
            continue
        m = v._find_one(frame, t["name"], tl[0], -1.0)
        out[stem] = round(m.score, 3) if m else 0.0
    return out

