"""Abrir y enviar regalos, recorriendo los perfiles de amigos.

Cómo se comporta el juego (visto en capturas reales, cliente en inglés):
- Al entrar al perfil de un amigo que te mandó un regalo, la pantalla del
  regalo (postal + OPEN + pin + X) aparece SOLA encima del perfil.
- Si ya llegaste al límite diario, en vez de esa pantalla aparece un cartel
  rosa "Daily limit reached" sobre el perfil.
- En el perfil: SEND GIFT -> lista "Which Gift do you want to send?" -> se
  elige un regalo -> pantalla con SEND + pin + X.
- El pin está en el mismo lugar en la pantalla de OPEN y en la de SEND.

Por cada amigo:
  1. Si apareció la pantalla del regalo: pin -> `pin_hold_s` -> despin -> OPEN.
     (Si no hay que abrir más, se cierra con la X.)
  2. SEND GIFT -> primer regalo -> (pin/despin en los primeros
     `pin_first_sends` envíos) -> SEND.
  3. Deslizar al siguiente amigo. Si el nombre no cambia, se terminó la lista.

Punto de partida: el mapa, tu perfil, la lista de amigos o el perfil de un
amigo. Si pasa por la lista de amigos, la ordena sola: por "GIFT" para abrir y
por "CAN RECEIVE A GIFT" para enviar (siempre con la flecha hacia abajo: tocar
la opción ya elegida invierte el orden). Si arrancás en un perfil, no se ordena.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field

from .. import control
from ..bot import Bot, NotFound
from ..vision import crop_signature, same_signature

log = logging.getLogger("pogo.gifts")

T_MAP = "map_anchor"
T_FRIENDS_TAB = "friends_tab"
T_FRIENDS_LIST = "friends_list_anchor"
T_FIRST_FRIEND = "first_friend"
T_PROFILE = "profile_anchor"
T_PIN_OFF = "pin_off"
T_PIN_ON = "pin_on"
T_BTN_OPEN = "btn_open"
T_OPEN_LIMIT = "popup_open_limit"
T_BTN_SEND_GIFT = "btn_send_gift"
T_SEND_LIST = "send_list_anchor"
T_SEND_ITEM = "send_gift_item"
T_BTN_SEND = "btn_send"
T_CLOSE = "btn_close_x"
T_BTN_SORT = "btn_sort"
T_SORT_MENU = "sort_menu_anchor"
T_SORT_GIFT = "sort_gift"
T_SORT_CAN_RECEIVE = "sort_can_receive"
T_SORT_DOWN = "sort_arrow_down"
T_SORT_UP = "sort_arrow_up"
T_SORT_CLOSE = "sort_close"

REQUIRED = [T_PROFILE, T_PIN_OFF, T_BTN_OPEN, T_BTN_SEND_GIFT, T_SEND_LIST, T_BTN_SEND, T_CLOSE]


@dataclass
class GiftStats:
    friends: int = 0
    opened: int = 0
    sent: int = 0
    pinned_opens: int = 0
    pinned_sends: int = 0
    errors: list[str] = field(default_factory=list)


class GiftRunner:
    def __init__(self, bot: Bot, cfg: dict):
        self.bot = bot
        c = cfg
        self.do_open = c.get("open", True)
        self.do_send = c.get("send", True)
        self.open_limit = c.get("open_limit", 20)
        self.send_limit = c.get("send_limit", 100)
        self.pin_opens = c.get("pin_opens", True)
        self.pin_first_sends = c.get("pin_first_sends", 3)
        self.pin_hold_s = c.get("pin_hold_s", 1.25)
        # Ya no son esperas fijas: se sigue apenas se ve el perfil. Son el tiempo
        # durante el cual NO se toca ningún botón de cerrar (que la animación termine).
        self.open_wait_s = c.get("open_wait_s", 5.0)
        self.send_wait_s = c.get("send_wait_s", 5.0)
        self.gift_appear_s = c.get("gift_appear_s", 1.2)   # lo que tarda en aparecer la pantalla del regalo
        self.swipe_settle_s = c.get("swipe_settle_s", 3.0)  # cuánto esperar a que cambie de amigo
        self.max_friends = c.get("max_friends", 400)
        self.next_swipe = c.get("next_friend_swipe", [0.74, 0.81, 0.37, 0.81, 150])
        self.name_region = tuple(c.get("friend_name_region", [0.04, 0.055, 0.65, 0.12]))
        self.avatar_point = c.get("avatar_point", [0.12, 0.933])
        self.first_friend_point = c.get("first_friend_point", [0.40, 0.296])
        self.send_item_point = c.get("send_first_item_point", [0.255, 0.317])
        self.dismiss_templates = c.get("dismiss_templates", [T_CLOSE, "btn_ok"])
        self.dismiss_tap = c.get("dismiss_tap")  # None = nunca tocar a ciegas
        self.sort = c.get("sort", True)
        self.open_limit_reached = False
        self.stats = GiftStats()

    # ------------------------------------------------------------- utilidades

    def check_templates(self) -> list[str]:
        return [t for t in REQUIRED if not self.bot.vision.has(t)]

    def _seen(self, name: str, fresh: bool = False) -> bool:
        """¿Está visible un template opcional? (False si no existe el template)."""
        return self.bot.vision.has(name) and self.bot.find(name, fresh=fresh) is not None

    def note_limit(self) -> bool:
        """Mira el frame actual: si está el cartel de límite diario, lo registra.
        Se llama en todos los bucles de espera, porque el cartel dura poco."""
        if self.bot.vision.has(T_OPEN_LIMIT) and self.bot.vision.find(self.bot.frame, T_OPEN_LIMIT):
            if not self.open_limit_reached and self.do_open:
                log.info("Límite diario de apertura alcanzado")
            self.open_limit_reached = True
            return True
        return False

    @property
    def want_open(self) -> bool:
        return self.do_open and not self.open_limit_reached and self.stats.opened < self.open_limit

    @property
    def want_send(self) -> bool:
        return self.do_send and self.stats.sent < self.send_limit

    def back_to_profile(self, timeout: float = 15.0, grace: float = 0.0) -> None:
        """Espera a volver al perfil. Pasados `grace` segundos, si aparece un botón
        de cerrar/OK conocido, lo toca."""
        dismiss = [t for t in self.dismiss_templates if self.bot.vision.has(t)]
        start = control.clock()
        while control.clock() - start < timeout + grace:
            self.bot.look()
            # El cartel de límite diario solo aparece sobre el perfil (y tapa en
            # parte "FRIENDSHIP LEVEL"), así que también cuenta como perfil.
            if self.note_limit() or self.bot.vision.find(self.bot.frame, T_PROFILE):
                return
            if control.clock() - start < grace:
                control.sleep(0.2)
                continue
            m = self.bot.vision.find_any(self.bot.frame, dismiss) if dismiss else None
            if m:
                self.bot.tap_match(m)
            elif self.dismiss_tap:
                self.bot.tap(*self.dismiss_tap)
            self.bot.sleep(0.8)
        self.bot.save_debug("back_to_profile")
        raise NotFound("No pude volver al perfil del amigo")

    def pin_toggle(self) -> bool:
        """Pinea, espera `pin_hold_s` y despinea (mismo botón). True si se pudo."""
        m = self.bot.find(T_PIN_OFF)
        if not m:
            log.warning("No encontré el botón de pin; sigo sin pinear")
            self.bot.save_debug("no_pin")
            return False
        self.bot.tap_match(m)
        control.sleep(self.pin_hold_s)  # sin jitter: es un requisito del juego
        on = self.bot.find(T_PIN_ON) if self.bot.vision.has(T_PIN_ON) else None
        if on:
            self.bot.tap_match(on)
        else:
            if self.bot.vision.has(T_PIN_ON):
                log.warning("El pin no aparece activado; lo toco igual para despinear")
            self.bot.tap(m.x, m.y)
        # El ícono tarda en actualizarse: esperar a que vuelva a "sin fijar".
        if self._wait_pin_off(1.5):
            return True
        if self.bot.vision.has(T_PIN_ON) and self.bot.find(T_PIN_ON, fresh=False):
            log.warning("El pin quedó fijado; lo toco de nuevo para desfijar")
            self.bot.tap(m.x, m.y)
            if self._wait_pin_off(1.5):
                return True
        log.warning("El pin no volvió a 'sin fijar'")
        self.bot.save_debug("pin_still_on")
        return True

    def _wait_pin_off(self, timeout: float) -> bool:
        deadline = control.clock() + timeout
        while control.clock() < deadline:
            if self.bot.find(T_PIN_OFF):
                return True
            control.sleep(0.15)
        return False

    # ------------------------------------------------------------ navegación

    def go_to_first_friend(self) -> None:
        """Desde el mapa, tu perfil o la lista de amigos, entra al primer amigo."""
        for _ in range(5):
            self.bot.look()
            # En orden: la solapa "FRIENDS" también se ve estando en la lista.
            screen = None
            for name in (T_PROFILE, T_BTN_OPEN, T_FRIENDS_LIST, T_FRIENDS_TAB, T_MAP):
                if self.bot.vision.has(name) and self.bot.vision.find(self.bot.frame, name):
                    screen = name
                    break
            if screen in (T_PROFILE, T_BTN_OPEN):
                if self.sort:
                    log.warning("Arrancaste en un perfil: la lista no se ordena (arrancá en el mapa o la lista)")
                return
            if screen == T_FRIENDS_LIST:
                if self.sort:
                    self.ensure_sort(T_SORT_GIFT if self.do_open else T_SORT_CAN_RECEIVE)
                first = self.bot.find(T_FIRST_FRIEND, fresh=False) if self.bot.vision.has(T_FIRST_FRIEND) else None
                self.bot.tap_match(first) if first else self.bot.tap(*self.first_friend_point)
                self.bot.wait_for([T_PROFILE, T_BTN_OPEN], timeout=8)
                return
            if screen == T_FRIENDS_TAB:
                self.bot.tap_match(self.bot.vision.find(self.bot.frame, T_FRIENDS_TAB))
            elif screen == T_MAP:
                self.bot.tap(*self.avatar_point)  # el avatar, abajo a la izquierda
            else:
                break
            self.bot.sleep(1.5)
        self.bot.save_debug("start_screen")
        raise NotFound("No reconozco la pantalla de inicio (esperaba mapa, perfil o lista de amigos)")

    def _sort_arrow(self, option) -> str | None:
        """'down', 'up' o None según la flecha que haya en la fila de la opción."""
        band = (0.88, option.y - 0.02, 1.0, option.y + 0.02)
        for name, state in ((T_SORT_DOWN, "down"), (T_SORT_UP, "up")):
            if self.bot.vision.find(self.bot.frame, name, region=band):
                return state
        return None

    def ensure_sort(self, option_name: str) -> None:
        """Deja la lista ordenada por `option_name` con la flecha hacia abajo."""
        needed = [T_BTN_SORT, T_SORT_MENU, option_name, T_SORT_DOWN, T_SORT_UP, T_SORT_CLOSE]
        if not all(self.bot.vision.has(t) for t in needed):
            log.warning("Faltan templates del menú de orden; no ordeno la lista")
            return
        label = "GIFT" if option_name == T_SORT_GIFT else "CAN RECEIVE A GIFT"
        for _ in range(3):
            self.bot.tap_template(T_BTN_SORT)
            self.bot.wait_for(T_SORT_MENU, timeout=5)
            opt = self.bot.wait_for(option_name, timeout=3)
            state = self._sort_arrow(opt)
            if state == "down":
                log.info("Lista ordenada por %s", label)
                self.bot.tap_template(T_SORT_CLOSE)
                self.bot.wait_for(T_FRIENDS_LIST, timeout=5)
                return
            # Sin flecha: la elige (queda hacia abajo). Flecha arriba: la invierte.
            log.debug("Orden %s: flecha=%s, toco la opción", label, state)
            self.bot.tap_match(opt)
            self.bot.wait_for(T_FRIENDS_LIST, timeout=5)
            control.sleep(0.5)
        self.bot.save_debug("sort")
        raise NotFound(f"No pude ordenar la lista por {label}")

    def arrive(self) -> None:
        """Al llegar a un amigo: espera el perfil o la pantalla del regalo, y
        detecta el cartel de límite diario."""
        m = self.bot.wait_for([T_PROFILE, T_BTN_OPEN, T_OPEN_LIMIT], timeout=8)
        if m.name == T_PROFILE:
            # La pantalla del regalo aparece un instante después que el perfil.
            deadline = control.clock() + self.gift_appear_s
            while control.clock() < deadline:
                m = self.bot.find_any([T_BTN_OPEN, T_OPEN_LIMIT])
                if m:
                    break
                control.sleep(0.1)
        if m and m.name == T_OPEN_LIMIT:
            self.note_limit()

    def next_friend(self) -> bool:
        """Desliza al siguiente amigo. False si no cambió (fin de la lista)."""
        before = crop_signature(self.bot.look(), self.name_region)
        x1, y1, x2, y2, ms = self.next_swipe
        for _ in range(2):  # un reintento solo si el swipe no "agarró"
            self.bot.swipe(x1, y1, x2, y2, int(ms))
            deadline = control.clock() + self.swipe_settle_s
            while control.clock() < deadline:
                self.bot.look()
                if self.bot.vision.find(self.bot.frame, T_BTN_OPEN) or self.note_limit():
                    return True  # apareció el regalo del amigo nuevo (o el cartel de límite)
                if (self.bot.vision.find(self.bot.frame, T_PROFILE) and
                        not same_signature(before, crop_signature(self.bot.frame, self.name_region))):
                    control.sleep(0.3)  # que termine la animación antes de tocar nada
                    return True
                control.sleep(0.15)
        return False

    # ---------------------------------------------------------------- pasos

    def handle_gift_screen(self) -> None:
        """Si está la pantalla del regalo: abrirlo (con pin/despin) o cerrarla."""
        m = self.bot.find(T_BTN_OPEN)
        if not m:
            return
        if not self.want_open:
            self.bot.tap_template(T_CLOSE)
            self.back_to_profile()
            return
        if self.pin_opens and self.pin_toggle():
            self.stats.pinned_opens += 1
        self.bot.tap_template(T_BTN_OPEN)
        self.back_to_profile(grace=self.open_wait_s)
        if self.open_limit_reached:  # el cartel apareció en vez de abrirse
            return
        self.stats.opened += 1
        log.info("Regalo abierto (%d)", self.stats.opened)

    def send_gift(self) -> bool:
        m = self.bot.find(T_BTN_SEND_GIFT)
        if not m:
            return False
        self.bot.tap_match(m)
        try:
            self.bot.wait_for(T_SEND_LIST, timeout=8)
        except NotFound:
            log.info("No se abrió la lista de regalos (¿ya le enviaste hoy?)")
            self.back_to_profile()
            return False

        item = self.bot.find(T_SEND_ITEM, fresh=False) if self.bot.vision.has(T_SEND_ITEM) else None
        self.bot.tap_match(item) if item else self.bot.tap(*self.send_item_point)

        try:
            self.bot.wait_for(T_BTN_SEND, timeout=8)
        except NotFound:
            self.back_to_profile()
            return False

        if self.stats.sent < self.pin_first_sends and self.pin_toggle():
            self.stats.pinned_sends += 1

        self.bot.tap_template(T_BTN_SEND)
        self.back_to_profile(grace=self.send_wait_s)
        self.stats.sent += 1
        log.info("Regalo enviado (%d)", self.stats.sent)
        return True

    # ---------------------------------------------------------------- loop

    def run(self) -> GiftStats:
        missing = self.check_templates()
        if missing:
            raise RuntimeError("Faltan templates: " + ", ".join(missing))

        self.go_to_first_friend()
        log.info("En el primer amigo, arranco")

        while self.stats.friends < self.max_friends:
            self.stats.friends += 1
            try:
                self.arrive()
                self.handle_gift_screen()
                if self.want_send:
                    self.send_gift()
            except NotFound as e:
                log.error("Amigo %d: %s", self.stats.friends, e)
                self.stats.errors.append(str(e))
                try:
                    self.back_to_profile()
                except NotFound:
                    log.error("No pude recuperarme; freno acá (revisá la carpeta debug/)")
                    break

            if not self.want_open and not self.want_send:
                log.info("Límites alcanzados, termino")
                break
            if not self.next_friend():
                log.info("Fin de la lista de amigos")
                break
        return self.stats
