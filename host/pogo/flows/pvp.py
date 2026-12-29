"""Evalúa Pokémon para PvP y renombra los aptos: S2-99.5%  (liga, ranking, porcentaje).

Recorre el resultado de una búsqueda en el almacenamiento (por defecto `age0`,
los capturados hoy). Por cada Pokémon, desde su pantalla de detalle:

1. Lee con OCR el nombre, el PC, los PS y el caramelo.
2. Abre la tasación y lee las 3 barras de IV.
3. Identifica la especie y el nivel: la que da exactamente ese PC y esos PS con
   esos IV (entre el nombre leído o la familia del caramelo).
4. Calcula el ranking en cada liga para la especie y todas sus evoluciones
   (pogo/pvp.py, con los stats de pokemon-go-api).
5. Si alguna liga llega al porcentaje mínimo, lo renombra con la de mejor ranking.
6. Desliza al siguiente; termina cuando el deslizamiento ya no cambia de Pokémon.

Necesita touch.backend: adb (escribe el nombre) y el OCR de Windows.
"""

from __future__ import annotations

import json
import logging
import os
import re
import time
from datetime import datetime
from dataclasses import dataclass, field

import cv2
import numpy as np

from ..bot import Bot, NotFound
from .. import pvp
from ..ocr import WindowsOcr

log = logging.getLogger("pogo.pvp")

T_MAP = "map_anchor"
T_MENU_POKEMON = "menu_pokemon"
T_SEARCH = "search_bar"
T_DETAIL = "detail_appraise"
T_APPRAISE = "appraise_attack"
T_RENAME = "rename_title"
T_RENAME_OK = "rename_ok"
T_ROUND_X = "round_x"

REQUIRED = [T_MAP, T_MENU_POKEMON, T_SEARCH, T_DETAIL, T_APPRAISE, T_RENAME, T_RENAME_OK]

NAMED_RE = re.compile(r"^[LSU]\d{1,4}-\d{1,3}(\.\d)?%$")


class StopRun(Exception):
    pass


def _bar_run(row: np.ndarray, start: int, gap: int) -> tuple[int, int] | None:
    """Tramo de barra que arranca cerca de `start`: píxeles de barra seguidos, tolerando
    los huecos blancos entre los 3 segmentos (hasta `gap` píxeles)."""
    idx = np.flatnonzero(row[max(0, start - gap):start + 2 * gap])
    if not len(idx):
        return None
    a = max(0, start - gap) + int(idx[0])
    end, miss = a, 0
    for x in range(a, len(row)):
        if row[x]:
            end, miss = x, 0
        else:
            miss += 1
            if miss > gap:
                break
    return a, end + 1


def read_bars(frame: np.ndarray, label_box: tuple[int, int, int, int]) -> tuple[int, int, int]:
    """IV de las 3 barras de la tasación, sin posiciones fijas: debajo del texto "Attack"
    busca las 3 primeras franjas de barra que arrancan alineadas con el texto (relleno de
    color + gris vacío) y en cada una mide la fracción coloreada. Sirve para cualquier pantalla."""
    H, W = frame.shape[:2]
    lx, ly, lw, lh = label_box
    y0, y1 = ly + lh // 2, min(H, ly + lh * 9)
    hsv = cv2.cvtColor(frame[y0:y1], cv2.COLOR_BGR2HSV)
    s, v = hsv[..., 1].astype(int), hsv[..., 2].astype(int)
    filled = s > 80
    empty = (s < 40) & (v > 180) & (v < 240)
    bar = filled | empty
    gap = max(4, int(0.015 * W))
    min_len = 0.2 * W                      # una barra ocupa ~1/3 del ancho; el texto mucho menos
    runs = []
    for r in range(bar.shape[0]):
        run = _bar_run(bar[r], lx, gap)
        runs.append(run if run and run[1] - run[0] >= min_len else None)
    bands, start = [], None
    for i, run in enumerate(runs + [None]):
        if run and start is None:
            start = i
        elif not run and start is not None:
            if i - start >= 3:
                bands.append((start, i))
            start = None
    if len(bands) < 3:
        raise NotFound(f"No encontré las 3 barras de IV ({len(bands)} franjas)")
    out = []
    for a, b2 in bands[:3]:
        vals = []
        for r in range(a + (b2 - a) // 4, b2 - (b2 - a) // 4 or b2):
            x0, x1 = runs[r]
            f, e = int(filled[r, x0:x1].sum()), int(empty[r, x0:x1].sum())
            vals.append(15 * f / max(1, f + e))
        out.append(int(round(float(np.median(vals)))))
    return out[0], out[1], out[2]


@dataclass
class PvpStats:
    seen: int = 0
    renamed: int = 0
    captured: int = 0
    not_apt: int = 0
    skipped: int = 0
    unknown: int = 0
    results: list[str] = field(default_factory=list)
    stop_reason: str = ""

    def __str__(self) -> str:
        return (f"vistos={self.seen} renombrados={self.renamed} capturados={self.captured} no_aptos={self.not_apt} "
                f"ya_nombrados={self.skipped} sin_identificar={self.unknown} fin={self.stop_reason!r}")


@dataclass
class Info:
    name: str
    cp: int | None
    hp: int | None
    candy: str                       # texto de la zona de caramelo / megaenergía
    cp_alt: tuple[int, ...] = ()     # otras lecturas posibles del PC
    size: str = ""                   # peso y altura ("8.37kg 0.79m"): distinguen individuos

    @property
    def key(self) -> tuple:
        return self.name, self.cp, self.hp, self.size

    @property
    def complete(self) -> bool:
        return bool(self.name and self.hp and self.candy and self.size)   # el PC puede estar tapado


class PvpRunner:
    def __init__(self, bot: Bot, cfg: dict, pokedex_path: str):
        c = cfg
        self.bot = bot
        self.search_query = c.get("search", "age0")
        self.leagues = [x.upper() for x in c.get("leagues", ["L", "S", "U"])]
        self.min_percent = float(c.get("min_percent", 99.0))
        self.max_level = float(c.get("max_level", 50))
        self.respect_level = c.get("respect_current_level", True)
        self.skip_named = c.get("skip_named", True)
        self.require_cap = c.get("require_cap", True)
        self.dry_run = c.get("dry_run", False)
        # capture: en vez de renombrar, guarda la captura de la tasación + un .json con los datos.
        self.capture_mode = c.get("capture", False)
        self.captures_dir = c.get("captures_dir", "captures/pvp")
        self._appraisal_frame = None
        self.max_pokemon = c.get("max_pokemon", 1000)
        self.menu_point = c.get("menu_point", [0.5, 0.935])
        self.first_cell = c.get("first_cell_point", [0.18, 0.29])
        self.name_point = c.get("name_point", [0.5, 0.412])
        self.dismiss_point = c.get("appraise_dismiss_point", [0.5, 0.3])
        self.next_swipe = c.get("next_swipe", [0.85, 0.35, 0.15, 0.35, 250])
        self.settle_s = c.get("settle_s", 1.2)
        # Zonas de OCR en la pantalla de detalle (normalizadas).
        self.r_cp = c.get("cp_region", [0.3, 0.04, 0.7, 0.1])
        self.r_name = c.get("name_region", [0.12, 0.385, 0.88, 0.44])
        self.r_body = c.get("body_region", [0.03, 0.44, 0.97, 0.88])
        self.pokedex = pvp.Pokedex(pokedex_path)
        self.ocr = WindowsOcr(c.get("ocr_language", "en-US"))
        self.stats = PvpStats()

    # ------------------------------------------------------------- lectura

    def crop(self, r) -> np.ndarray:
        f = self.bot.frame
        h, w = f.shape[:2]
        return f[int(r[1] * h):int(r[3] * h), int(r[0] * w):int(r[2] * w)]

    def read_info_once(self) -> Info:
        self.bot.look()
        # PC: blanco sobre fondos que cambian. Se lee filtrando el blanco (negro sobre
        # blanco) y también crudo; la primera lectura que sirva gana.
        crop = self.crop(self.r_cp)
        hsv = cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)
        white = ((hsv[..., 2] > 225) & (hsv[..., 1] < 50)).astype(np.uint8) * 255
        cps = []
        for img in (cv2.cvtColor(255 - white, cv2.COLOR_GRAY2BGR), crop):
            digits = re.sub(r"\D", "", self.ocr.text(img).replace("O", "0").replace("o", "0"))
            if digits and 10 <= int(digits) <= 9999 and int(digits) not in cps:
                cps.append(int(digits))
        name = self.ocr.text(self.crop(self.r_name)).split("\n")[0].strip()
        # Una sola lectura para PS, peso/altura y caramelos (su posición cambia según
        # el Pokémon: "LUCKY POKÉMON", etiquetas, Gigantamax... corren todo hacia abajo).
        body = self.ocr.text(self.crop(self.r_body))
        m = re.search(r"(\d+)\s*/\s*(\d+)\s*HP", body, re.I)
        hp_val = int(m.group(2)) if m else None
        size = " ".join(re.findall(r"\d+(?:[.,]\d+)?\s*(?:kg|m)\b", body))
        candy = " ".join(body.split()) if "CANDY" in body.upper() else ""
        return Info(name, cps[0] if cps else None, hp_val, candy, tuple(cps[1:]), size)

    def read_info(self, timeout: float = 4.0) -> Info:
        """Lee hasta que dos lecturas seguidas coinciden y están completas (no a mitad de una animación)."""
        deadline = time.monotonic() + timeout
        prev = None
        info = self.read_info_once()
        while time.monotonic() < deadline:
            if info.complete and prev is not None and info.key == prev.key:
                return info
            prev = info
            time.sleep(0.25)
            info = self.read_info_once()
        return info

    def read_ivs(self) -> tuple[int, int, int]:
        """Lee las 3 barras (0..15) de la tasación abierta."""
        b = self.bot
        m = b.wait_for(T_APPRAISE, timeout=6)
        b.sleep(0.6)                 # las barras se llenan con una animación
        m = b.find(T_APPRAISE) or m
        self._appraisal_frame = b.frame.copy()     # PC, nombre y barras a la vista (para --capture)
        return read_bars(b.frame, m.box)

    # ---------------------------------------------------------- navegación

    def on_detail(self) -> bool:
        b = self.bot
        b.look()
        return (b.find(T_DETAIL, fresh=False) is not None and b.find(T_RENAME, fresh=False) is None
                and b.find(T_APPRAISE, fresh=False) is None)

    def wait_detail(self, timeout: float = 8.0) -> None:
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.on_detail():
                return
            time.sleep(0.3)
        self.bot.save_debug("pvp_sin_detalle")
        raise NotFound("No apareció la pantalla del Pokémon")

    def open_search(self) -> None:
        """Del mapa (o del almacenamiento) al primer Pokémon de la búsqueda."""
        b = self.bot
        b.look()
        if float(b.frame.mean()) < 4:
            raise StopRun("La pantalla del celular está apagada o bloqueada (la imagen llega negra)")
        if not b.find(T_SEARCH, fresh=False):
            if not b.find(T_MAP, fresh=False):
                raise StopRun("Dejá el juego en el mapa o en la lista de Pokémon")
            b.tap(*self.menu_point)
            b.tap_template(T_MENU_POKEMON, timeout=5)
            b.wait_for(T_SEARCH, timeout=8)
        b.tap_template(T_SEARCH, timeout=5)
        b.sleep(1.0)
        b.touch.type_text(self.search_query)
        b.touch.press_key("enter")
        b.sleep(2.0)
        b.tap(*self.first_cell)
        try:
            self.wait_detail(8)
        except NotFound:
            raise StopRun(f"La búsqueda '{self.search_query}' no tiene resultados (o no abrió el primero)")

    def appraise(self) -> tuple[int, int, int]:
        b = self.bot
        b.tap_template(T_DETAIL, timeout=4)
        try:
            return self.read_ivs()
        finally:
            for _ in range(5):
                if not b.find(T_APPRAISE):
                    break
                b.tap(*self.dismiss_point)
                b.sleep(0.8)
            self.wait_detail(6)

    def rename(self, new: str) -> bool:
        b = self.bot
        b.tap(*self.name_point)
        b.wait_for(T_RENAME, timeout=5)
        b.sleep(0.8)                          # que aparezca el teclado
        b.touch.press_key("move_end")
        for _ in range(16):                   # apodos de hasta 12 caracteres
            b.touch.press_key("del")
        b.touch.type_text(new)
        b.sleep(0.3)
        b.touch.press_key("enter")            # cierra el teclado
        b.sleep(0.8)                          # el diálogo baja a su lugar
        b.tap_template(T_RENAME_OK, timeout=5)
        b.wait_gone(T_RENAME, timeout=5)
        self.wait_detail(6)
        got = self.read_info().name
        if got.replace(" ", "") != new:
            log.warning("El nombre quedó '%s' (esperaba '%s')", got, new)
            return False
        return True

    def next_pokemon(self, prev: Info) -> Info | None:
        """Desliza al siguiente. None si ya no cambia (fin de la lista)."""
        b = self.bot
        for _ in range(2):
            b.swipe(*self.next_swipe)
            b.sleep(self.settle_s)
            try:
                self.wait_detail(5)
            except NotFound:
                continue
            info = self.read_info()
            if info.key != prev.key:
                return info
        return None

    # ---------------------------------------------------------- evaluación

    def identify(self, info: Info, iv) -> list[tuple[pvp.Form, float]]:
        """Especie y nivel: la familia sale del nombre (si no está renombrado) y de los
        nombres que aparecen en caramelos / megaenergía; se queda con la forma y el nivel
        que dan exactamente el PC y los PS leídos con esos IV."""
        dx = self.pokedex
        cands: list[pvp.Form] = []
        for f in dx.lookup(info.name) + dx.names_in_text(info.candy):
            for m in dx.full_family(f.id):
                if m not in cands:
                    cands.append(m)
        if not cands:
            return []
        for cp_val in ([info.cp] if info.cp else []) + list(info.cp_alt):
            found = pvp.solve_form(cands, iv, cp_val, info.hp)
            if found:
                return found
        if info.hp:
            found = pvp.solve_form(cands, iv, None, info.hp)
            if found and len({f.id for f, _ in found}) == 1:
                log.debug("PC ilegible: identifico solo por PS (%s)", found[0][0].name)
                return found[:1]   # el nivel más bajo posible
        return []

    def evaluate(self, matches, iv) -> tuple[pvp.LeagueRank | None, list[pvp.LeagueRank]]:
        """Mejor ranking apto entre las ligas y la familia (hacia adelante)."""
        all_ranks: list[pvp.LeagueRank] = []
        for form, level in matches:
            for member in self.pokedex.family_members(form.id):
                for lg in self.leagues:
                    if lg not in pvp.LEAGUES:
                        continue
                    if self.respect_level and pvp.cp(member.base, iv, level) > pvp.LEAGUES[lg]:
                        continue    # ya está por encima del tope: no se puede bajar de nivel
                    r = pvp.league_rank(member, iv, lg, self.max_level, self.require_cap)
                    if r:
                        all_ranks.append(r)
        apt = [r for r in all_ranks if r.percent >= self.min_percent]
        best = min(apt, key=lambda r: (r.rank, -r.percent)) if apt else None
        return best, all_ranks

    def process(self, info: Info) -> None:
        st = self.stats
        st.seen += 1
        label = info.name or "?"
        if self.skip_named and NAMED_RE.match(info.name.replace(" ", "")):
            st.skipped += 1
            log.info("%-14s ya evaluado, lo salteo", label)
            return
        iv = self.appraise()
        matches = self.identify(info, iv)
        if not matches:
            st.unknown += 1
            self.bot.save_debug("pvp_sin_identificar")
            log.warning("%-14s PC %s PS %s IV %s caramelo %r: no pude identificar la especie",
                        label, info.cp, info.hp, iv, info.candy)
            return
        best, ranks = self.evaluate(matches, iv)
        form, level = matches[0]
        per_league = {}
        for r in ranks:
            cur = per_league.get(r.league)
            if cur is None or (r.rank, -r.percent) < (cur.rank, -cur.percent):
                per_league[r.league] = r
        summary = ", ".join(f"{lg}:{r.form.name} #{r.rank} {r.percent:.1f}%" for lg, r in sorted(per_league.items()))
        log.info("%-14s %s nv %s IV %d/%d/%d | %s", label, form.name, level, *iv, summary or "-")
        if not best:
            st.not_apt += 1
            return
        new = pvp.format_name(best)
        st.results.append(f"{form.name} {iv[0]}/{iv[1]}/{iv[2]} -> {new} ({best.form.name})")
        if self.dry_run:
            log.info("   apto: sería '%s' (%s) [prueba, no renombro]", new, best.form.name)
            st.renamed += 1
            return
        if self.capture_mode:
            path = self.save_capture(info, form, level, iv, best, per_league)
            st.captured += 1
            log.info("   apto: %s (%s) -> captura %s", new, best.form.name, os.path.basename(path))
            return
        if self.rename(new):
            st.renamed += 1
            log.info("   renombrado: %s (%s)", new, best.form.name)

    def save_capture(self, info: Info, form, level, iv, best, per_league) -> str:
        """Guarda la captura de la tasación (JPG) y un .json al lado con los datos."""
        os.makedirs(self.captures_dir, exist_ok=True)
        now = datetime.now()
        stem = now.strftime("%Y%m%d-%H%M%S")
        safe = re.sub(r"[^A-Za-z0-9]+", "_", form.name).strip("_")
        base = os.path.join(self.captures_dir, f"{stem}_{safe}")
        n = 2
        while os.path.exists(base + ".jpg"):
            base = os.path.join(self.captures_dir, f"{stem}_{safe}_{n}")
            n += 1
        frame = self._appraisal_frame if self._appraisal_frame is not None else self.bot.frame
        cv2.imwrite(base + ".jpg", frame, [cv2.IMWRITE_JPEG_QUALITY, 88])
        meta = {
            "time": now.isoformat(timespec="seconds"),
            "image": os.path.basename(base + ".jpg"),
            "nickname": info.name,
            "cp": info.cp,
            "hp": info.hp,
            "species": form.name,
            "level": level,
            "iv": list(iv),
            "result": pvp.format_name(best),
            "best": {"league": best.league, "form": best.form.name, "rank": best.rank,
                     "percent": round(best.percent, 2), "level": best.level, "cp": best.cp},
            "leagues": {lg: {"form": r.form.name, "rank": r.rank, "percent": round(r.percent, 2)}
                        for lg, r in sorted(per_league.items())},
        }
        with open(base + ".json", "w", encoding="utf-8") as f:
            json.dump(meta, f, ensure_ascii=False, indent=2)
        return base + ".jpg"

    # -------------------------------------------------------------- corrida

    def check_ready(self) -> None:
        missing = [t for t in REQUIRED if not self.bot.vision.has(t)]
        if missing:
            raise SystemExit(f"Faltan templates: {', '.join(missing)}")
        if not getattr(self.bot.touch, "supports_keyboard", False):
            raise SystemExit("Este programa necesita escribir texto: usá touch.backend adb o esp32")

    def run(self) -> PvpStats:
        self.check_ready()
        st = self.stats
        try:
            if self.on_detail():
                log.info("Arranco desde el Pokémon abierto")
            else:
                self.open_search()
            info = self.read_info()
            while st.seen < self.max_pokemon:
                try:
                    self.process(info)
                except NotFound as e:
                    st.unknown += 1
                    log.warning("%s: %s (sigo con el siguiente)", info.name, e)
                    self.wait_detail(8)
                nxt = self.next_pokemon(info)
                if nxt is None:
                    st.stop_reason = "fin de la lista"
                    break
                info = nxt
            else:
                st.stop_reason = f"max_pokemon={self.max_pokemon}"
        except StopRun as e:
            st.stop_reason = str(e)
            log.warning("Fin: %s", e)
        except NotFound as e:
            st.stop_reason = f"pantalla inesperada: {e}"
            log.error("Frené: %s", e)
        return st
