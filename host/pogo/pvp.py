"""Cálculo de rankings PvP por IV, con los stats de pokemon-go-api.

Para una especie y una liga (tope de PC), cada combinación de IV (16³ = 4096) se
sube al nivel más alto que no pase el tope; su "stat product" es
ataque × defensa × PS. El ranking ordena esas 4096 combinaciones y el
porcentaje es el stat product sobre el del número 1.

Datos: https://pokemon-go-api.github.io/pokemon-go-api/api/pokedex.json
(se descarga una vez y queda en caché en `data/pokedex.json`).
"""

from __future__ import annotations

import json
import math
import os
import re
import time
import unicodedata
import urllib.request
from dataclasses import dataclass
from functools import lru_cache

import numpy as np

POKEDEX_URL = "https://pokemon-go-api.github.io/pokemon-go-api/api/pokedex.json"

LEAGUES = {"L": 500, "S": 1500, "U": 2500}   # Little, Super (Great), Ultra

# Multiplicador de PC por nivel entero (1..51). Los medios niveles se interpolan
# como el juego: hasta 40 con la media cuadrática, después con la media simple.
_CPM_WHOLE = [
    0.094, 0.16639787, 0.21573247, 0.25572005, 0.29024988, 0.3210876, 0.34921268, 0.37523559, 0.39956728,
    0.42250001, 0.44310755, 0.46279839, 0.48168495, 0.49985844, 0.51739395, 0.53435433, 0.55079269,
    0.56675452, 0.58227891, 0.59740001, 0.61215729, 0.62656713, 0.64065295, 0.65443563, 0.667934,
    0.68116492, 0.69414365, 0.70688421, 0.71939909, 0.7317, 0.73776948, 0.74378943, 0.74976104,
    0.75568551, 0.76156384, 0.76739717, 0.7731865, 0.77893275, 0.78463697, 0.79030001, 0.79530001,
    0.8003, 0.8053, 0.81029999, 0.81529999, 0.82029999, 0.82529999, 0.83029999, 0.83529999, 0.84029999,
    0.84529999,
]


def _build_cpm() -> dict[float, float]:
    cpm = {}
    for i, v in enumerate(_CPM_WHOLE):
        lvl = i + 1
        cpm[float(lvl)] = v
        if i + 1 < len(_CPM_WHOLE):
            nxt = _CPM_WHOLE[i + 1]
            cpm[lvl + 0.5] = math.sqrt((v * v + nxt * nxt) / 2) if lvl < 40 else (v + nxt) / 2
    return cpm


CPM = _build_cpm()


def cp(base: tuple[int, int, int], iv: tuple[int, int, int], level: float) -> int:
    a, d, s = base[0] + iv[0], base[1] + iv[1], base[2] + iv[2]
    m = CPM[level]
    return max(10, int(a * math.sqrt(d) * math.sqrt(s) * m * m / 10))


def hp(base: tuple[int, int, int], iv: tuple[int, int, int], level: float) -> int:
    return max(10, int((base[2] + iv[2]) * CPM[level]))


# --------------------------------------------------------------------- datos

@dataclass(frozen=True)
class Form:
    id: str              # "VULPIX_ALOLA"
    name: str            # "Vulpix (Alola)"
    base: tuple[int, int, int]   # ataque, defensa, PS
    evolves_to: tuple[str, ...]  # ids de formas


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]", "", s.lower())


class Pokedex:
    def __init__(self, path: str, max_age_days: float = 14):
        if not os.path.exists(path) or time.time() - os.path.getmtime(path) > max_age_days * 86400:
            os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
            try:
                with urllib.request.urlopen(POKEDEX_URL, timeout=60) as r:
                    data = r.read()
                with open(path, "wb") as f:
                    f.write(data)
            except Exception:
                if not os.path.exists(path):
                    raise
        with open(path, encoding="utf-8") as f:
            raw = json.load(f)
        self.forms: dict[str, Form] = {}
        self.by_name: dict[str, list[str]] = {}     # nombre normalizado -> ids de formas
        for p in raw:
            entries = [p] + list((p.get("regionForms") or {}).values())
            for e in entries:
                stats = e.get("stats")
                if not stats:
                    continue
                fid = e["formId"] if e is not p else p["id"]
                region = fid[len(p["id"]):].strip("_").title()
                name = p["names"]["English"] + (f" ({region})" if region else "")
                evo = tuple(x.get("formId") or x["id"] for x in (e.get("evolutions") or []))
                self.forms[fid] = Form(fid, name, (stats["attack"], stats["defense"], stats["stamina"]), evo)
                self.by_name.setdefault(_norm(p["names"]["English"]), []).append(fid)
        # Los ids de evolución a veces vienen como "KIRLIA_NORMAL": se normalizan a los ids conocidos.
        self._alias = {}
        for fid in self.forms:
            self._alias[fid] = fid
            self._alias[fid + "_NORMAL"] = fid

    def form(self, fid: str) -> Form | None:
        return self.forms.get(self._alias.get(fid, fid))

    def lookup(self, name: str) -> list[Form]:
        """Formas cuyo nombre en inglés coincide (sin mayúsculas, acentos ni símbolos)."""
        return [self.forms[f] for f in self.by_name.get(_norm(name), [])]

    def family_members(self, fid: str) -> list[Form]:
        """La forma y todas sus evoluciones (hacia adelante)."""
        out, todo, seen = [], [fid], set()
        while todo:
            f = self.form(todo.pop())
            if not f or f.id in seen:
                continue
            seen.add(f.id)
            out.append(f)
            todo.extend(f.evolves_to)
        return out

    def full_family(self, fid: str) -> list[Form]:
        """Toda la línea evolutiva: sube hasta la base y baja por todas las ramas."""
        if not hasattr(self, "_parent"):
            self._parent = {}
            for f in self.forms.values():
                for e in f.evolves_to:
                    child = self.form(e)
                    if child:
                        self._parent.setdefault(child.id, f.id)
        root, seen = fid, set()
        while root in self._parent and root not in seen:
            seen.add(root)
            root = self._parent[root]
        return self.family_members(root)

    def names_in_text(self, text: str) -> list[Form]:
        """Formas de las especies cuyo nombre aparece como palabra en el texto."""
        out: list[Form] = []
        for word in re.findall(r"[A-Za-z][A-Za-z'.\-]+", text):
            for f in self.lookup(word):
                if f not in out:
                    out.append(f)
        return out

    def family_of_candy(self, candy_name: str) -> list[Form]:
        """'BULBASAUR CANDY' -> Bulbasaur, Ivysaur, Venusaur (con sus formas regionales)."""
        base = re.sub(r"\s*CANDY.*$", "", candy_name.strip(), flags=re.I)
        out: list[Form] = []
        for f in self.lookup(base):
            for m in self.family_members(f.id):
                if m not in out:
                    out.append(m)
        return out


# ------------------------------------------------------------------ rankings

@dataclass
class LeagueRank:
    league: str          # "S"
    form: Form
    rank: int            # 1..4096
    percent: float       # stat product / mejor stat product × 100
    level: float
    cp: int


_LEVELS = sorted(CPM)
_IVS = np.array([(a, d, s) for a in range(16) for d in range(16) for s in range(16)])


@lru_cache(maxsize=4096)
def _table(base: tuple[int, int, int], cap: int, max_level: float) -> tuple[np.ndarray, np.ndarray, np.ndarray] | None:
    """Stat product, nivel y PC de las 4096 combinaciones en la liga. None si ni a nivel 1 entra."""
    levels = np.array([lv for lv in _LEVELS if lv <= max_level])
    cpms = np.array([CPM[lv] for lv in levels])
    a = (base[0] + _IVS[:, 0])[:, None] * cpms
    d = (base[1] + _IVS[:, 1])[:, None] * cpms
    s = (base[2] + _IVS[:, 2])[:, None] * cpms
    cps = np.maximum(10, np.floor(a * np.sqrt(d) * np.sqrt(s) / 10)).astype(int)
    ok = cps <= cap
    if not ok[:, 0].all():
        return None
    idx = ok.shape[1] - 1 - np.argmax(ok[:, ::-1], axis=1)     # último nivel que entra
    rows = np.arange(len(_IVS))
    sp = a[rows, idx] * d[rows, idx] * np.floor(s[rows, idx])
    return sp, levels[idx], cps[rows, idx]


def league_rank(form: Form, iv: tuple[int, int, int], league: str, max_level: float = 50,
                require_cap: bool = True) -> LeagueRank | None:
    """Ranking en la liga. None si la especie no entra ni a nivel 1, o (require_cap) si
    ni con 15/15/15 al nivel máximo llega al tope: ahí el tope no la limita y el
    "ranking" sería solo el de IV perfectos, no uno de PvP."""
    if require_cap and cp(form.base, (15, 15, 15), max_level) <= LEAGUES[league]:
        return None
    t = _table(form.base, LEAGUES[league], max_level)
    if t is None:
        return None
    sp, levels, cps = t
    i = iv[0] * 256 + iv[1] * 16 + iv[2]
    rank = int((sp > sp[i]).sum()) + 1
    return LeagueRank(league, form, rank, float(sp[i] / sp.max() * 100), float(levels[i]), int(cps[i]))


def solve_form(candidates: list[Form], iv: tuple[int, int, int], cp_seen: int | None, hp_seen: int | None,
               max_level: float = 51) -> list[tuple[Form, float]]:
    """Formas (y niveles) de la lista que dan exactamente ese PC y esos PS con esos IV.
    Con cp_seen=None se compara solo por PS (puede dar varios niveles)."""
    out = []
    for f in candidates:
        for lv in _LEVELS:
            if lv > max_level:
                break
            if cp_seen is not None and cp(f.base, iv, lv) != cp_seen:
                continue
            if hp_seen is not None and hp(f.base, iv, lv) != hp_seen:
                continue
            if cp_seen is None and hp_seen is None:
                continue
            out.append((f, lv))
    return out


def format_name(r: LeagueRank) -> str:
    """S2-99.5%  (un decimal, sin ceros de más: 100%, 99%)."""
    pct = math.floor(r.percent * 10) / 10
    txt = f"{pct:.1f}".rstrip("0").rstrip(".")
    return f"{r.league}{r.rank}-{txt}%"
