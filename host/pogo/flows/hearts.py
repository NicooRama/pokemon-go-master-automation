"""Ganar corazones de compañero, recorriendo los Pokémon con la etiqueta BFU.

Por cada compañero:
  1. Cambio de compañero: pantalla del compañero -> abajo de todo -> SWAP BUDDIES
     -> YES -> grilla. En la grilla (ordenada por PC, de mayor a menor) se busca
     "BFU" la primera vez y después "BFU&cp-N" (N = PC del anterior - 1): el
     siguiente siempre es la PRIMERA celda. Así no hace falta desplazar la grilla
     ni acordarse de posiciones. El PC se lee de la celda (pogo/digits.py).
  2. Alimentar: QUICK TREAT -> Frambu dorada -> tirarla. Sin Frambu dorada, no
     se alimenta.
  3. PLAY!: recoge el souvenir (si hay) y saca una foto.
  4. Batallas contra Blanche (Master League, sin límite de PC): se arma el
     equipo con el compañero en el primer lugar (buscando "BFU&cpN" en el
     selector) y apenas empieza se huye y se rinde. Perder igual da el corazón.

Termina cuando la búsqueda ya no devuelve Pokémon (se acabó la lista) o
cuando el juego no deja cambiar más de compañero (límite diario: después de
SWAP BUDDIES no aparece la confirmación).

La caricia ("Play together") no está: el juego no la tomó ni con ADB ni con
un touchscreen HID virtual, y se dejó para más adelante.

Necesita un backend que escriba texto y tenga la tecla Atrás (hoy: ADB).
"""

from __future__ import annotations

import logging
import os
from dataclasses import dataclass, field

import cv2

from .. import control
from ..bot import Bot, NotFound
from ..digits import DigitReader, binarize, region_crop

log = logging.getLogger("pogo.hearts")

T_MAP = "map_anchor"
T_ROUND_X = "round_x"
T_BUDDY_PLAY = "buddy_play"
T_QUICK_TREAT = "buddy_quick_treat"
T_SWAP = "buddy_swap"
T_SWAP_TITLE = "swap_title"
T_SWAP_YES = "swap_yes"
T_SEARCH = "search_bar"
T_SORT_CP = "sort_fab_cp"
T_SORT_MENU_CP = "sort_menu_cp"
T_GOLDEN = "berry_golden"
T_BERRY_SELECTED = "berry_selected"
T_PLAY_EXIT = "play_exit"
T_CAMERA = "play_camera"
T_SOUVENIR = "souvenir_text"
T_PHOTO_SHARE = "photo_share"
T_PHOTO_EXIT = "photo_exit"
T_MENU_BATTLE = "menu_battle"
T_BLANCHE = "battle_blanche"
T_LEADER_BATTLE = "leader_battle"
T_MASTER = "league_master"
T_PARTY_USE = "party_use"
T_PARTY_EXIT = "party_exit"
T_EXIT_BATTLE = "exit_battle_title"
T_PICKER_DONE = "picker_done"
T_BUDDY_BADGE = "buddy_badge"
T_FLEE = "battle_flee"
T_SURRENDER = "surrender_title"
T_BATTLE_DONE = "battle_done"

REQUIRED = [T_MAP, T_ROUND_X, T_BUDDY_PLAY, T_QUICK_TREAT, T_SWAP, T_SWAP_YES, T_SEARCH, T_SORT_CP,
            T_SORT_MENU_CP, T_GOLDEN, T_BERRY_SELECTED, T_PLAY_EXIT, T_CAMERA, T_PHOTO_SHARE, T_PHOTO_EXIT, T_MENU_BATTLE,
            T_BLANCHE, T_LEADER_BATTLE, T_MASTER, T_PARTY_USE, T_PICKER_DONE, T_BUDDY_BADGE, T_PARTY_EXIT, T_FLEE,
            T_SURRENDER, T_BATTLE_DONE]


class StopRun(Exception):
    """Fin ordenado de la corrida (límite diario, lista terminada, pantalla desconocida)."""


@dataclass
class HeartStats:
    buddies: list[str] = field(default_factory=list)   # PC de cada compañero atendido
    fed: int = 0
    snapshots: int = 0
    souvenirs: int = 0
    battles: int = 0
    stop_reason: str = ""
    errors: list[str] = field(default_factory=list)

    def __str__(self) -> str:
        return (f"compañeros={len(self.buddies)} alimentados={self.fed} fotos={self.snapshots} "
                f"souvenirs={self.souvenirs} batallas={self.battles} fin='{self.stop_reason}'"
                + (f" errores={len(self.errors)}" if self.errors else ""))


class HeartsRunner:
    def __init__(self, bot: Bot, cfg: dict, digits_dir: str):
        self.bot = bot
        c = cfg
        self.tag = c.get("tag", "BFU")
        self.battles = c.get("battles", 3)
        self.step_retries = c.get("step_retries", 2)
        self.swap_grey_sat = c.get("swap_grey_sat", 12)
        self.feed = c.get("feed", True)
        self.snapshot = c.get("snapshot", True)
        self.below_cp = c.get("start_below_cp")          # retomar: solo PC menores a este
        self.max_buddies = c.get("max_buddies", 40)
        self.battle_start_s = c.get("battle_start_s", 6.0)
        self.berry_ready_s = c.get("berry_ready_s", 2.5)
        self.golden_icon_dy = c.get("golden_icon_dy", -0.065)
        self.throw_swipe = c.get("throw_swipe", [0.5, 0.66, 0.5, 0.42, 500])
        self.buddy_point = c.get("buddy_point", [0.245, 0.935])
        self.menu_point = c.get("menu_point", [0.5, 0.935])
        self.souvenir_point = c.get("souvenir_point", [0.5, 0.738])
        self.dismiss_point = c.get("dismiss_point", [0.5, 0.3])
        self.party_slot_point = c.get("party_slot_point", [0.231, 0.73])
        self.picker_first_cell = c.get("picker_first_cell", [0.18, 0.39])
        self.grid_first_cell = c.get("grid_first_cell", [0.18, 0.29])
        self.grid_cp_regions = c.get("grid_cp_regions", [[0.083, 0.231, 0.315, 0.26],
                                                         [0.398, 0.231, 0.63, 0.26]])
        self.grid_cell_region = c.get("grid_cell_region", [0.04, 0.23, 0.32, 0.37])
        self.surrender_ok_point = c.get("surrender_ok_point", [0.5, 0.517])
        self.picker_cancel_point = c.get("picker_cancel_point", [0.28, 0.932])
        self.exit_battle_yes_point = c.get("exit_battle_yes_point", [0.5, 0.502])
        self.sort_fab_point = c.get("sort_fab_point", [0.865, 0.94])
        self.bottom_swipe = c.get("bottom_swipe", [0.5, 0.83, 0.5, 0.2, 150])
        self.battle_scroll = c.get("battle_scroll", [0.5, 0.8, 0.5, 0.3, 400])
        self.digits = DigitReader(digits_dir)
        self.stats = HeartStats()

    # ------------------------------------------------------------ utilidades

    def tap_point(self, p) -> None:
        self.bot.tap(p[0], p[1])

    def tap_until(self, tap: str, expect: str | list[str], tries: int = 3, timeout: float = 6.0):
        """Toca `tap` hasta que aparezca `expect` (por si el toque cae durante una animación)."""
        b = self.bot
        for i in range(tries):
            b.tap_template(tap, timeout=timeout)
            try:
                return b.wait_for(expect, timeout=timeout)
            except NotFound:
                if i == tries - 1:
                    raise
                log.debug("'%s' no llevó a %s; reintento", tap, expect)

    def to_map(self, tries: int = 20) -> None:
        """Vuelve al mapa cerrando lo que haya encima (carteles, foto, pantallas con X)."""
        b = self.bot
        for _ in range(tries):
            b.look()
            if b.find(T_MAP, fresh=False):
                return
            if b.find(T_PICKER_DONE, fresh=False):          # selector de equipo: CANCEL
                self.tap_point(self.picker_cancel_point)
                b.sleep(1.8)
                continue
            if b.find(T_EXIT_BATTLE, fresh=False):          # "Exit the Trainer Battle?" -> YES
                self.tap_point(self.exit_battle_yes_point)
                b.sleep(2.0)
                continue
            for t_seen, t_tap in ((T_PHOTO_SHARE, T_PHOTO_EXIT), (T_CAMERA, T_PLAY_EXIT),
                                  (T_PARTY_USE, T_PARTY_EXIT), (T_MASTER, T_PARTY_EXIT),
                                  (T_BATTLE_DONE, T_BATTLE_DONE),
                                  (T_ROUND_X, T_ROUND_X), (T_PLAY_EXIT, T_PLAY_EXIT)):
                if b.find(t_seen, fresh=False):
                    m = b.find(t_tap, fresh=False)
                    if m:
                        b.tap_match(m)
                        break
            else:
                control.sleep(1.0)
                continue
            b.sleep(1.8)
        b.save_debug("hearts_no_mapa")
        raise StopRun("No pude volver al mapa")

    def open_buddy(self) -> None:
        """Del mapa a la pantalla del compañero."""
        self.from_map(self.buddy_point, T_BUDDY_PLAY)

    def from_map(self, point, expect: str, tap: bool = False, tries: int = 3) -> None:
        """Toca `point` en el mapa y espera `expect`. Si un cartel tardío (p. ej.
        "Good Buddies!") tapa el mapa, vuelve a pasar por to_map y reintenta."""
        b = self.bot
        for attempt in range(tries):
            self.to_map()
            self.tap_point(point)
            try:
                if tap:
                    b.tap_template(expect, timeout=5)
                else:
                    b.wait_for(expect, timeout=8)
                return
            except NotFound:
                if attempt == tries - 1:
                    raise
                log.debug("No apareció %s desde el mapa; reintento", expect)

    def read_cp(self, region) -> int | None:
        return self.digits.read(region_crop(self.bot.frame, region))

    def cell_is_empty(self) -> bool:
        crop = region_crop(self.bot.frame, self.grid_cell_region)
        return binarize(crop).mean() < 0.003

    # ------------------------------------------------------- cambio de compañero

    def is_greyed(self, m) -> bool:
        """El botón SWAP BUDDIES deshabilitado es igual pero gris (sin saturación)."""
        x, y, w, h = m.box
        crop = self.bot.frame[y:y + h, x:x + w]
        sat = float(cv2.cvtColor(crop, cv2.COLOR_BGR2HSV)[..., 1].mean())
        log.debug("Saturación de SWAP BUDDIES: %.0f", sat)
        return sat < self.swap_grey_sat

    def swap_to_next(self) -> int | None:
        """Cambia al siguiente compañero BFU. Devuelve su PC, o None si no quedan."""
        b = self.bot
        self.open_buddy()
        for _ in range(4):
            b.swipe(*self.bottom_swipe)
            b.sleep(1.2)
            if b.find(T_SWAP):
                break
        m = b.wait_for(T_SWAP, timeout=3)
        if self.is_greyed(m):
            b.save_debug("hearts_swap_gris")
            raise StopRun("Límite diario de cambios de compañero (SWAP BUDDIES en gris)")
        b.tap_match(m)
        try:
            b.wait_for([T_SWAP_YES, T_SWAP_TITLE], timeout=6)
        except NotFound:
            # El juego dice que no se puede cambiar más hoy (u otra cosa): frenar.
            raise StopRun("No apareció la confirmación de cambio de compañero (¿límite diario?)")
        b.tap_template(T_SWAP_YES, timeout=3)
        b.wait_for(T_SEARCH, timeout=10)
        query = self.tag if self.below_cp is None else f"{self.tag}&cp-{self.below_cp - 1}"
        self.search(query)
        self.ensure_cp_sort()   # después de buscar: las regiones de PC son las de la grilla filtrada
        cp = self.read_cp(self.grid_cp_regions[0])
        if cp is None:
            if self.cell_is_empty():
                b.tap_template(T_ROUND_X, timeout=3)   # cerrar la grilla sin cambiar
                return None
            b.save_debug("hearts_pc_ilegible")
            raise StopRun("No pude leer el PC de la primera celda")
        log.info("Siguiente compañero: PC %d (búsqueda '%s')", cp, query)
        self.tap_point(self.grid_first_cell)
        try:
            b.wait_for(T_BUDDY_PLAY, timeout=15)       # "I choose you!" -> pantalla del compañero
        except NotFound:
            self.stats.errors.append(f"PC {cp}: no terminó el cambio")
            log.warning("El cambio al PC %d no terminó; sigo con el próximo", cp)
            self.below_cp = cp
            self.to_map()
            return self.swap_to_next()
        self.below_cp = cp
        return cp

    def search(self, query: str) -> None:
        b = self.bot
        b.tap_template(T_SEARCH, timeout=5)
        b.sleep(1.0)
        b.touch.type_text(query)
        b.touch.press_key("enter")
        b.sleep(1.8)

    def ensure_cp_sort(self) -> None:
        """La grilla (ya filtrada) tiene que estar ordenada por PC, de mayor a menor."""
        b = self.bot
        for attempt in range(3):
            b.look()
            if b.find(T_SORT_CP, fresh=False):
                a = self.read_cp(self.grid_cp_regions[0])
                c = self.read_cp(self.grid_cp_regions[1])
                if a is None or c is None or a >= c:
                    return
                log.info("La grilla está por PC ascendente: la invierto")
            self.tap_point(self.sort_fab_point)
            b.tap_template(T_SORT_MENU_CP, timeout=4)   # tocar la opción activa invierte el orden
            b.sleep(1.5)
        b.save_debug("hearts_orden")
        raise StopRun("No pude ordenar la grilla por PC")

    # ------------------------------------------------------------- cuidados

    def do_feed(self) -> None:
        """Desde la pantalla del compañero: QUICK TREAT con Frambu dorada."""
        b = self.bot
        b.tap_template(T_QUICK_TREAT, timeout=5)
        selected = False
        for _ in range(3):
            try:
                b.wait_for(T_GOLDEN, timeout=4)
            except NotFound:
                break
            b.sleep(1.0)                          # que termine de subir el panel de bayas
            m = b.wait_for(T_GOLDEN, timeout=2)
            # El template es el nombre; lo que se toca es la baya, que está arriba del nombre.
            b.tap(m.x, m.y + self.golden_icon_dy)
            try:
                b.wait_for(T_BERRY_SELECTED, timeout=3)
                selected = True
                break
            except NotFound:
                log.debug("La Frambu dorada no quedó elegida; reintento")
        if not selected:
            log.warning("No hay Frambu dorada (o no tiene hambre): no lo alimento")
            b.save_debug("hearts_sin_frambu")
            m = b.find(T_PLAY_EXIT)
            if m:
                b.tap_match(m)
                b.sleep(1.5)
            return
        # Después de comer vuelve solo al mapa (a veces con el cartel de subir de nivel).
        for attempt in range(3):
            b.sleep(self.berry_ready_s)          # la baya tarda en quedar lista para tirar
            b.swipe(*self.throw_swipe)
            # Si la baya llegó, desaparece la píldora de "baya elegida". Si sigue, se tira otra vez.
            if b.wait_gone(T_BERRY_SELECTED, timeout=6):
                self.stats.fed += 1
                try:
                    b.wait_for([T_MAP, T_ROUND_X], timeout=15)
                except NotFound:
                    log.warning("Después de comer no volvió al mapa")
                return
            log.warning("La baya no llegó (intento %d); la tiro de nuevo", attempt + 1)
        b.save_debug("hearts_baya")
        self.stats.errors.append("no pude alimentar")

    def do_play(self) -> None:
        """PLAY!: souvenir (si hay) y foto. Termina en el mapa."""
        b = self.bot
        self.open_buddy()
        b.tap_template(T_BUDDY_PLAY, timeout=3)
        b.wait_for(T_CAMERA, timeout=12)
        b.sleep(2.0)
        # El souvenir aparece en el piso delante del Pokémon; si no hay, el toque no hace nada.
        self.tap_point(self.souvenir_point)
        b.sleep(1.5)
        if b.find(T_SOUVENIR):
            self.stats.souvenirs += 1
            self.tap_point(self.dismiss_point)
            b.sleep(2.0)
        if self.snapshot:
            b.tap_template(T_CAMERA, timeout=5)
            b.sleep(1.5)
            self.stats.snapshots += 1
        b.tap_template(T_PLAY_EXIT, timeout=5)
        b.sleep(2.0)
        self.to_map()

    # ------------------------------------------------------------- batallas

    def open_training(self) -> None:
        """Del mapa al menú de batalla, desplazado hasta los líderes."""
        b = self.bot
        self.from_map(self.menu_point, T_MENU_BATTLE, tap=True)
        b.sleep(2.0)
        for _ in range(5):
            if b.find(T_BLANCHE):
                break
            b.swipe(*self.battle_scroll)
            b.sleep(1.0)
        b.sleep(1.0)   # que termine la inercia del desplazamiento antes de tocar
        b.wait_for(T_BLANCHE, timeout=2)

    def battle_once(self, cp: int) -> bool:
        """Una batalla contra Blanche con el compañero en el equipo. Termina en el menú de batalla."""
        b = self.bot
        self.tap_until(T_BLANCHE, T_LEADER_BATTLE)
        self.tap_until(T_LEADER_BATTLE, T_MASTER)
        self.tap_until(T_MASTER, T_PARTY_USE, timeout=8)

        # Primer lugar del equipo = el compañero (búsqueda exacta por etiqueta y PC).
        self.tap_point(self.party_slot_point)
        b.wait_for(T_PICKER_DONE, timeout=8)
        self.search(f"{self.tag}&cp{cp}")
        if not b.find(T_BUDDY_BADGE):
            b.save_debug("hearts_sin_compa_en_selector")
            self.stats.errors.append(f"PC {cp}: no apareció en el selector de equipo")
            log.error("El compañero (PC %d) no aparece en el selector: no peleo con él", cp)
            return False
        self.tap_point(self.picker_first_cell)
        b.sleep(0.8)
        b.tap_template(T_PICKER_DONE, timeout=4)
        b.tap_template(T_PARTY_USE, timeout=8)

        # Apenas empieza: Atrás muestra el botón de huir -> rendirse.
        b.sleep(self.battle_start_s)
        for _ in range(12):
            b.touch.press_key("back")
            b.sleep(1.5)
            m = b.find(T_FLEE)
            if m:
                b.tap_match(m)
                break
        else:
            b.save_debug("hearts_sin_huir")
            raise StopRun("No apareció el botón para huir de la batalla")
        b.wait_for(T_SURRENDER, timeout=5)
        self.tap_point(self.surrender_ok_point)
        b.wait_for(T_BATTLE_DONE, timeout=20)
        self.stats.battles += 1                 # rendirse ya cuenta como batalla
        b.sleep(1.0)
        self.tap_until(T_BATTLE_DONE, T_BLANCHE, tries=4, timeout=6)
        return True

    def do_battles(self, cp: int) -> None:
        """Las batallas pedidas; si una se traba (pantalla tapada, toque perdido)
        vuelve al mapa y reintenta, hasta `step_retries` fallas."""
        b = self.bot
        done = fails = 0
        self.open_training()
        while done < self.battles:
            log.info("Batalla %d/%d contra Blanche", done + 1, self.battles)
            try:
                if not self.battle_once(cp):
                    break
                done += 1
            except NotFound as e:
                fails += 1
                self.stats.errors.append(f"PC {cp}: batalla: {e}")
                log.warning("Batalla trabada (%s); reintento (%d/%d)", e, fails, self.step_retries)
                if fails > self.step_retries:
                    break
                self.to_map()
                self.open_training()
        b.sleep(1.0)
        self.to_map()

    def retry_step(self, name: str, fn, *args) -> None:
        """Corre un paso; si una pantalla no aparece vuelve al mapa y lo reintenta."""
        for attempt in range(self.step_retries + 1):
            try:
                fn(*args)
                return
            except NotFound as e:
                self.stats.errors.append(f"{name}: {e}")
                log.warning("%s trabado (%s); vuelvo al mapa%s", name, e,
                            " y reintento" if attempt < self.step_retries else "")
                self.to_map()

    # ------------------------------------------------------------- corrida

    def check_ready(self) -> None:
        missing = [t for t in REQUIRED if not self.bot.vision.has(t)]
        if missing:
            raise SystemExit(f"Faltan templates: {', '.join(missing)}")
        if not self.digits.ready:
            raise SystemExit("Faltan los dígitos en profiles/<perfil>/templates/digits/ (0.png ... 9.png)")
        if not getattr(self.bot.touch, "supports_keyboard", False):
            raise SystemExit("Este programa necesita escribir texto y la tecla Atrás: usá touch.backend adb o esp32")

    def run(self) -> HeartStats:
        self.check_ready()
        try:
            while len(self.stats.buddies) < self.max_buddies:
                cp = self.swap_to_next()
                if cp is None:
                    self.stats.stop_reason = f"no quedan compañeros {self.tag}"
                    break
                self.stats.buddies.append(str(cp))
                log.info("== Compañero %d (PC %d) ==", len(self.stats.buddies), cp)
                if self.feed:
                    self.retry_step("alimentar", self.do_feed)
                self.to_map()
                if self.snapshot:
                    self.retry_step("foto", self.do_play)
                if self.battles:
                    self.do_battles(cp)
            else:
                self.stats.stop_reason = f"max_buddies={self.max_buddies}"
        except StopRun as e:
            self.stats.stop_reason = str(e)
            log.warning("Fin: %s", e)
        except NotFound as e:
            self.stats.stop_reason = f"pantalla inesperada: {e}"
            log.error("Frené: %s", e)
        if self.stats.buddies:
            log.info("Para retomar desde el siguiente: hearts --below-cp %s", self.below_cp)
        return self.stats
