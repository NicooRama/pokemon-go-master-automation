"""Qué hay que "enseñarle" al programa de cada pantalla del juego.

Cada pantalla (SCREENS) tiene:
  - id / group / title / how: cómo llegar a esa pantalla en el celular.
  - ref: captura del perfil original (moto g85) de la que salieron los templates
    (relativa a host/screenshots; solo se usa al migrar ese perfil).
  - templates: recortes que se buscan en esa pantalla (opcional=True: variantes).
  - coords: posiciones fijas que se tocan o se leen, con su tipo:
      point  [x, y]                 un toque
      rect   [x0, y0, x1, y1]       una zona (OCR, comparar cambios)
      swipe  [x1, y1, x2, y2, ms]   un deslizamiento (se conserva ms)
      dy     número                 desplazamiento vertical respecto de un template (anchor)
    `keys` son las claves de config donde se guarda (sección.clave[.índice]).

Todo normalizado 0..1 respecto del frame (ancho y alto).
"""

from __future__ import annotations


def T(name: str, optional: bool = False) -> dict:
    return {"name": name, "optional": optional}


def C(kind: str, keys: str | list[str], label: str, anchor: str | None = None) -> dict:
    return {"kind": kind, "keys": [keys] if isinstance(keys, str) else keys, "label": label, "anchor": anchor}


SCREENS: list[dict] = [
    # ------------------------------------------------------------------ general
    dict(id="map", group="General", title="Mapa",
         how="El mapa normal, sin menús abiertos.",
         ref="src_map_anchor.png", templates=[T("map_anchor")],
         coords=[C("point", "gifts.avatar_point", "Tu avatar (abajo a la izquierda)"),
                 C("point", "hearts.buddy_point", "Ícono del compañero (al lado del avatar)"),
                 C("point", ["hearts.menu_point", "pvp.menu_point"], "Pokébola del menú principal")]),
    dict(id="main_menu", group="General", title="Menú principal",
         how="Tocá la Pokébola del mapa.",
         ref="hearts/40_main_menu.png", templates=[T("menu_battle"), T("menu_pokemon"), T("round_x", True)],
         coords=[]),
    # ----------------------------------------------------------------- regalos
    dict(id="friends_tab", group="Regalos", title="Perfil: pestaña FRIENDS",
         how="Tocá tu avatar: tu perfil, con la pestaña FRIENDS visible arriba.",
         ref="src_friends_tab.png", templates=[T("friends_tab")], coords=[]),
    dict(id="friends_list", group="Regalos", title="Lista de amigos",
         how="Pestaña FRIENDS abierta, con la lista de amigos.",
         ref="src_friends_list_anchor.png", templates=[T("friends_list_anchor"), T("btn_sort")],
         coords=[C("point", "gifts.first_friend_point", "Nombre del primer amigo de la lista")]),
    dict(id="friends_list_sorted", group="Regalos", title="Lista de amigos (otro orden)",
         how="Lista de amigos después de cambiar el orden (el botón de orden cambia de ícono).",
         ref="list_after_close.png", templates=[T("btn_sort", True)], coords=[]),
    dict(id="friends_list_sorted2", group="Regalos", title="Lista de amigos (orden invertido)",
         how="Lista de amigos ordenada por GIFT en sentido inverso.",
         ref="list_by_gift_again.png", templates=[T("btn_sort", True)], coords=[]),
    dict(id="sort_menu", group="Regalos", title="Menú de orden de amigos",
         how="En la lista de amigos, tocá el botón de orden (abajo a la derecha).",
         ref="sort_menu.png",
         templates=[T("sort_menu_anchor"), T("sort_gift"), T("sort_can_receive"), T("sort_close"),
                    T("sort_arrow_down")], coords=[]),
    dict(id="sort_menu_up", group="Regalos", title="Menú de orden (flecha hacia arriba)",
         how="Menú de orden con el criterio elegido en sentido ascendente (flecha hacia arriba).",
         ref="sort_menu_gift_again.png", templates=[T("sort_arrow_up")], coords=[]),
    dict(id="gift_open", group="Regalos", title="Regalo recibido",
         how="Perfil de un amigo que te mandó un regalo: el regalo con el botón OPEN (sin fijar).",
         ref="src_pin_off.png", templates=[T("pin_off"), T("btn_open"), T("btn_close_x")], coords=[]),
    dict(id="gift_pinned", group="Regalos", title="Regalo fijado",
         how="La misma pantalla, después de tocar el pin (queda amarillo).",
         ref="src_pin_on.png", templates=[T("pin_on")], coords=[]),
    dict(id="open_limit", group="Regalos", title="Límite de regalos abiertos",
         how="El cartel que sale al llegar al límite diario de regalos abiertos.",
         ref="src_popup_open_limit.png", templates=[T("popup_open_limit")], coords=[]),
    dict(id="friend_profile", group="Regalos", title="Perfil de un amigo",
         how="Perfil de un amigo sin regalo para abrir, con el botón SEND GIFT.",
         ref="src_profile_anchor.png", templates=[T("profile_anchor"), T("btn_send_gift")],
         coords=[C("rect", "gifts.friend_name_region", "Zona del nombre del amigo"),
                 C("swipe", "gifts.next_friend_swipe", "Deslizar al amigo siguiente (de derecha a izquierda)")]),
    dict(id="friend_profile_remote", group="Regalos", title="Perfil de amigo (con REMOTE TRADE)",
         how="Perfil de un amigo con el botón de intercambio remoto (SEND GIFT cambia de lugar).",
         ref="src_profile_remote_trade.png", templates=[T("btn_send_gift", True)], coords=[]),
    dict(id="send_list", group="Regalos", title="Elegir regalo para enviar",
         how="Tocá SEND GIFT: la lista \"Which Gift do you want to send?\".",
         ref="src_send_gift_item.png", templates=[T("send_list_anchor")],
         coords=[C("point", "gifts.send_first_item_point", "Primer regalo de la lista")]),
    dict(id="send_confirm", group="Regalos", title="Confirmar envío",
         how="Elegí un regalo: la pantalla con el botón SEND.",
         ref="src_btn_send.png", templates=[T("btn_send")], coords=[]),
    # --------------------------------------------------------------- corazones
    dict(id="buddy", group="Corazones", title="Pantalla del compañero",
         how="Tocá el ícono del compañero en el mapa.",
         ref="hearts/34_buddy.png", templates=[T("buddy_play"), T("buddy_quick_treat")],
         coords=[C("swipe", "hearts.bottom_swipe", "Deslizar hacia abajo de todo (de abajo hacia arriba)")]),
    dict(id="buddy_bottom", group="Corazones", title="Compañero, abajo de todo",
         how="En la pantalla del compañero, deslizá hasta el final (botón SWAP BUDDIES).",
         ref="hearts/60_buddy_bottom.png", templates=[T("buddy_swap")], coords=[]),
    dict(id="buddy_popup", group="Corazones", title="Cartel con X redonda",
         how="Cualquier cartel del compañero que se cierra con la X redonda de abajo (p. ej. \"acts...\").",
         ref="hearts/94_zama_acts.png", templates=[T("round_x")], coords=[]),
    dict(id="swap_confirm", group="Corazones", title="Confirmar cambio de compañero",
         how="Tocá SWAP BUDDIES: el cartel de confirmación.",
         ref="hearts/61_swap_confirm.png", templates=[T("swap_title"), T("swap_yes")], coords=[]),
    dict(id="swap_grid", group="Corazones", title="Grilla de Pokémon (orden reciente)",
         how="La grilla para elegir compañero (o el almacenamiento) ordenada por RECENT.",
         ref="hearts/62_swap_grid.png", templates=[T("search_bar"), T("sort_fab_recent")],
         coords=[C("point", "hearts.sort_fab_point", "Botón de orden (abajo a la derecha)")]),
    dict(id="grid_cp", group="Corazones", title="Grilla de Pokémon (orden por PC)",
         how="La misma grilla ordenada por CP, con al menos 2 Pokémon.",
         ref="hearts/65_grid_cp.png", templates=[T("sort_fab_cp")],
         coords=[C("point", ["hearts.grid_first_cell", "pvp.first_cell_point"], "Primera celda de la grilla"),
                 C("rect", "hearts.grid_cp_regions.0", "PC de la primera celda"),
                 C("rect", "hearts.grid_cp_regions.1", "PC de la segunda celda"),
                 C("rect", "hearts.grid_cell_region", "Primera celda entera")]),
    dict(id="sort_menu_cp", group="Corazones", title="Menú de orden de la grilla",
         how="En la grilla, tocá el botón de orden: el menú con CP, RECENT, etc.",
         ref="hearts/64_sort_menu.png", templates=[T("sort_menu_cp")], coords=[]),
    dict(id="berries", group="Corazones", title="Bayas (QUICK TREAT)",
         how="En la pantalla del compañero tocá QUICK TREAT: la lista de bayas con la Frambu dorada.",
         ref="hearts/09_berries.png", templates=[T("berry_golden")],
         coords=[C("dy", "hearts.golden_icon_dy", "La Frambu dorada (el dibujo, no el nombre)",
                   anchor="berry_golden")]),
    dict(id="berry_selected", group="Corazones", title="Baya elegida",
         how="Tocá la Frambu dorada: queda lista para tirar.",
         ref="hearts/70_qt_selected.png", templates=[T("berry_selected")],
         coords=[C("swipe", "hearts.throw_swipe", "Tirar la baya (de abajo hacia arriba)")]),
    dict(id="play", group="Corazones", title="PLAY!",
         how="En la pantalla del compañero tocá PLAY!",
         ref="hearts/76_play_kyurem.png", templates=[T("play_exit"), T("play_camera")],
         coords=[C("point", "hearts.souvenir_point", "Donde cae el souvenir (delante del Pokémon)")]),
    dict(id="play_shadow", group="Corazones", title="PLAY! (cámara sobre fondo oscuro)",
         how="PLAY! con un compañero oscuro o de noche (el ícono de la cámara se ve distinto).",
         ref="hearts/95_play_shadow.png", templates=[T("play_camera", True)], coords=[]),
    dict(id="souvenir", group="Corazones", title="Souvenir",
         how="En PLAY!, tocá el souvenir: el cartel \"Your buddy gave you a Souvenir\".",
         ref="hearts/06_souvenir.png", templates=[T("souvenir_text")],
         coords=[C("point", "hearts.dismiss_point", "Toque para cerrar el cartel (zona vacía)")]),
    dict(id="photo", group="Corazones", title="Foto sacada",
         how="En PLAY! tocá la cámara: la foto con SHARE y la X.",
         ref="hearts/14_after_exit.png", templates=[T("photo_share"), T("photo_exit")], coords=[]),
    dict(id="battle_menu", group="Corazones", title="Menú de batalla",
         how="Menú principal → BATTLE, desplazado hasta los líderes (Blanche).",
         ref="hearts/42_battle_scrolled.png", templates=[T("battle_blanche")],
         coords=[C("swipe", "hearts.battle_scroll", "Desplazar el menú hacia abajo (de abajo hacia arriba)")]),
    dict(id="leader", group="Corazones", title="Blanche",
         how="Tocá a Blanche: el botón BATTLE.",
         ref="hearts/43_blanche.png", templates=[T("leader_battle")], coords=[]),
    dict(id="league", group="Corazones", title="Elegir liga",
         how="Tocá BATTLE: la lista de ligas (MASTER LEAGUE).",
         ref="hearts/44_after_battle_btn.png", templates=[T("league_master")], coords=[]),
    dict(id="party", group="Corazones", title="Equipo",
         how="Elegí MASTER LEAGUE: la pantalla del equipo con USE THIS PARTY.",
         ref="hearts/45_team_select.png", templates=[T("party_exit"), T("party_use")],
         coords=[C("point", "hearts.party_slot_point", "Primer lugar del equipo")]),
    dict(id="picker", group="Corazones", title="Selector de equipo",
         how="Tocá el primer lugar del equipo y buscá al compañero (que se vea su ícono de compañero).",
         ref="hearts/83_picker_exact.png", templates=[T("picker_done"), T("buddy_badge")],
         coords=[C("point", "hearts.picker_first_cell", "Primera celda del selector"),
                 C("point", "hearts.picker_cancel_point", "Botón para cancelar el selector")]),
    dict(id="battle", group="Corazones", title="Huir de la batalla",
         how="Ya en la batalla, apretá Atrás: el botón para huir.",
         ref="hearts/85_battle_flee_btn.png", templates=[T("battle_flee")], coords=[]),
    dict(id="surrender", group="Corazones", title="Rendirse",
         how="Tocá huir: el cartel \"Surrender and exit?\".",
         ref="hearts/55_after_flee.png", templates=[T("surrender_title")],
         coords=[C("point", "hearts.surrender_ok_point", "Botón OK / YES")]),
    dict(id="exit_battle", group="Corazones", title="Salir de la batalla",
         how="El cartel de salir del menú de batalla (Atrás en la pantalla del equipo).",
         ref="hearts/92_exit_battle.png", templates=[T("exit_battle_title")],
         coords=[C("point", "hearts.exit_battle_yes_point", "Botón YES")]),
    dict(id="battle_done", group="Corazones", title="Fin de la batalla",
         how="La pantalla de resultado después de rendirse.",
         ref="hearts/86_end.png", templates=[T("battle_done")], coords=[]),
    # --------------------------------------------------------------------- pvp
    dict(id="detail", group="PvP", title="Detalle de un Pokémon",
         how="Almacenamiento → tocá un Pokémon: su pantalla de detalle (sin desplazar).",
         ref="pvp/02_detail.png", templates=[T("detail_appraise")],
         coords=[C("point", "pvp.name_point", "El nombre (para renombrar)"),
                 C("rect", "pvp.cp_region", "Zona del PC (arriba)"),
                 C("rect", "pvp.name_region", "Zona del nombre"),
                 C("rect", "pvp.body_region", "Zona de datos (PS, peso, altura, caramelos)"),
                 C("swipe", "pvp.next_swipe", "Pasar al Pokémon siguiente (de derecha a izquierda)")]),
    dict(id="appraise", group="PvP", title="Tasación",
         how="En el detalle: menú → APPRAISE, con las 3 barras visibles.",
         ref="pvp/05_appraise.png", templates=[T("appraise_attack")],
         coords=[C("point", "pvp.appraise_dismiss_point", "Toque para cerrar la tasación (zona vacía)")]),
    dict(id="rename", group="PvP", title="Renombrar",
         how="En el detalle, tocá el nombre: el cuadro \"Set Nickname\" con el botón OK.",
         ref="pvp/13_after_enter.png", templates=[T("rename_title"), T("rename_ok")], coords=[]),
]

BY_ID = {s["id"]: s for s in SCREENS}


def template_file(screen: dict, t: dict) -> str:
    """Nombre de archivo (sin .png) del template `t` en esta pantalla: las pantallas
    marcadas como variantes guardan nombre__<id de pantalla> para no pisar el principal."""
    return f"{t['name']}__{screen['id']}" if t["optional"] else t["name"]
