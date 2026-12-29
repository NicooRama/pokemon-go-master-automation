"""Perfiles de pantalla: todo lo que depende del celular (templates y coordenadas).

    host/profiles/<id>/
        profile.yaml     nombre, dispositivo, perfil base, coordenadas, pantallas entrenadas
        templates/       recortes PNG + regions.yaml (+ digits/ para leer PC)
        ref/             captura de referencia de cada pantalla entrenada (jpg)
        shots/           capturas del entrenamiento (no se versionan)

Lo que un perfil no tiene (pantallas sin entrenar) se toma de su perfil base
(`based_on`), en cadena. Las coordenadas del perfil pisan las de config.yaml.
"""

from __future__ import annotations

import os
import re
import shutil
import unicodedata

import yaml

HERE = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PROFILES_DIR = os.path.join(HERE, "profiles")
DEFAULT_PROFILE = "moto_g85"


def profile_dir(pid: str) -> str:
    if not re.fullmatch(r"[a-z0-9_]+", pid or ""):
        raise ValueError(f"Perfil inválido: {pid!r}")
    return os.path.join(PROFILES_DIR, pid)


def exists(pid: str) -> bool:
    try:
        return os.path.exists(os.path.join(profile_dir(pid), "profile.yaml"))
    except ValueError:
        return False


def load(pid: str) -> dict:
    path = os.path.join(profile_dir(pid), "profile.yaml")
    if not os.path.exists(path):
        raise FileNotFoundError(f"No existe el perfil de pantalla '{pid}' ({path})")
    with open(path, encoding="utf-8") as f:
        data = yaml.safe_load(f) or {}
    data.setdefault("coords", {})
    data.setdefault("anchors", {})
    data.setdefault("trained", [])
    data["id"] = pid
    return data


def save(data: dict) -> None:
    pid = data["id"]
    os.makedirs(profile_dir(pid), exist_ok=True)
    out = {k: v for k, v in data.items() if k != "id"}
    with open(os.path.join(profile_dir(pid), "profile.yaml"), "w", encoding="utf-8", newline="\n") as f:
        yaml.safe_dump(out, f, sort_keys=False, allow_unicode=True, default_flow_style=None, width=120)


def list_profiles() -> list[dict]:
    if not os.path.isdir(PROFILES_DIR):
        return []
    out = []
    for pid in sorted(os.listdir(PROFILES_DIR)):
        if exists(pid):
            out.append(load(pid))
    return out


def chain(pid: str) -> list[dict]:
    """El perfil y sus bases, del más específico al más general."""
    out, seen = [], set()
    while pid and pid not in seen:
        seen.add(pid)
        p = load(pid)
        out.append(p)
        pid = p.get("based_on")
    return out


def templates_dirs(pid: str) -> list[str]:
    return [os.path.join(profile_dir(p["id"]), "templates") for p in chain(pid)]


def digits_dir(pid: str) -> str:
    for d in templates_dirs(pid):
        dd = os.path.join(d, "digits")
        if os.path.exists(os.path.join(dd, "0.png")):
            return dd
    return os.path.join(templates_dirs(pid)[0], "digits")


def merged_coords(pid: str) -> dict:
    out: dict = {}
    for p in reversed(chain(pid)):
        for section, values in (p.get("coords") or {}).items():
            out.setdefault(section, {}).update(values or {})
    return out


def apply(cfg: dict, pid: str) -> dict:
    """Configura `cfg` para el perfil: carpetas de templates y coordenadas."""
    cfg["profile"] = pid
    cfg.setdefault("vision", {})["templates_dirs"] = templates_dirs(pid)
    for section, values in merged_coords(pid).items():
        cfg[section] = {**(cfg.get(section) or {}), **values}
    return cfg


# ------------------------------------------------------------- coordenadas

def _split(key: str) -> tuple[str, str, int | None]:
    parts = key.split(".")
    section, name = parts[0], parts[1]
    idx = int(parts[2]) if len(parts) > 2 else None
    return section, name, idx


def get_coord(coords: dict, key: str):
    section, name, idx = _split(key)
    v = (coords.get(section) or {}).get(name)
    if idx is not None:
        return v[idx] if isinstance(v, list) and len(v) > idx else None
    return v


def set_coord(coords: dict, key: str, value) -> None:
    section, name, idx = _split(key)
    sec = coords.setdefault(section, {})
    if idx is None:
        sec[name] = value
        return
    cur = list(sec.get(name) or [])
    while len(cur) <= idx:
        cur.append(None)
    cur[idx] = value
    sec[name] = cur


# ------------------------------------------------------------------- crear

def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "_", s).strip("_") or "perfil"
    base, i = s, 2
    while exists(s):
        s, i = f"{base}_{i}", i + 1
    return s


def create(name: str, based_on: str | None, device: dict | None = None) -> dict:
    pid = slugify(name)
    d = profile_dir(pid)
    os.makedirs(os.path.join(d, "templates"), exist_ok=True)
    if based_on:
        load(based_on)   # que exista
        # Los dígitos se normalizan de tamaño al comparar: sirven para cualquier pantalla.
        src = digits_dir(based_on)
        if os.path.isdir(src):
            shutil.copytree(src, os.path.join(d, "templates", "digits"), dirs_exist_ok=True)
    data = {"id": pid, "name": name, "device": device or {}, "based_on": based_on,
            "coords": {}, "anchors": {}, "trained": []}
    save(data)
    return data


def delete(pid: str) -> None:
    if pid == DEFAULT_PROFILE:
        raise ValueError("El perfil original no se puede borrar")
    for p in list_profiles():
        if p.get("based_on") == pid:
            raise ValueError(f"El perfil '{p['id']}' se basa en este: borralo primero")
    shutil.rmtree(profile_dir(pid))
