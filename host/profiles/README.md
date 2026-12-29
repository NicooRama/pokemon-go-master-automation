# Perfiles de pantalla

Todo lo que depende del celular (templates y coordenadas) vive en un perfil:

```
profiles/<id>/
  profile.yaml   nombre, dispositivo, perfil base, coordenadas, pantallas entrenadas
  templates/     recortes PNG + regions.yaml (+ digits/ para leer PC)
  ref/           captura de referencia de cada pantalla entrenada
  shots/         capturas del entrenamiento (no se versionan)
```

`moto_g85` es el perfil original (moto g85 5G, 1080×2400, juego en inglés):
todos los templates de este proyecto salieron de ese celular. Lo que un perfil
no tiene se toma de su perfil base (`based_on`), y las coordenadas del perfil
pisan las de `config.yaml`.

## Entrenar un celular nuevo

En la interfaz: **Pantalla → Entrenar nueva pantalla…**

1. Elegí el celular nuevo en *Dispositivos* y creá un perfil (nombre + perfil base).
2. Por cada pantalla de la lista: poné el celular en esa pantalla (a la derecha
   está la referencia y cómo llegar), tocá **Capturar del celular**. Los
   templates se buscan solos a varias escalas y las posiciones se trasladan
   desde el perfil base.
3. Revisá contra la referencia y corregí lo que haga falta: elegí el elemento y
   arrastrá un recuadro, hacé clic en un punto o arrastrá un deslizamiento
   del inicio al final. **Guardar pantalla** recorta los templates y pasa a la
   siguiente. **Probar** verifica que los templates se reconozcan.
4. Elegí el perfil en *Pantalla* antes de correr los programas (o `--profile ID`).

Solo hace falta entrenar las pantallas de los programas que vayas a usar
(General + Regalos / Corazones / PvP). Las pantallas están en
`pogo/train_manifest.py`. Las variantes (`nombre__<pantalla>.png`) son
opcionales.

Por línea de comandos (JSON, lo que usa la interfaz):

```
py main.py profiles
py main.py --serial S train new --name "Samsung A54" [--base moto_g85]
py main.py --serial S --profile samsung_a54 train shot --screen map
py main.py --profile samsung_a54 train status | save --screen map | check --screen map | delete
```

## Templates a mano

```
py main.py --profile <id> template <nombre>                       # captura del celular en vivo
py main.py --profile <id> template <nombre> --image captura.png   # desde una captura guardada
```

El comando guarda `<nombre>.png` en el perfil y anota en `regions.yaml` la zona de búsqueda.
Para ajustar el umbral de un template en particular, agregá `threshold: 0.8` en
su entrada de `regions.yaml`.

**Consejos**
- Recortá algo que no cambie entre amigos: íconos o textos fijos. Nada de
  nombres, fotos de postales ni números.
- Mejor un recorte chico y bien distintivo que uno grande.
- Revisá con `py main.py detect --image captura.png` que cada template dé
  "SI" en su pantalla y no en las demás.

## Flujo de regalos

Mismos pasos que `pokemon-go-arduino`: el pin está en el perfil del amigo y
"ABRIR" / "ENVIAR" están en el mismo lugar.

| Nombre             | Obligatorio | Qué recortar |
|--------------------|:-----------:|--------------|
| `map_anchor`       | no | Tu avatar abajo a la izquierda en el mapa (para arrancar desde el mapa; se toca) |
| `friends_tab`      | no | La solapa "AMIGOS" de tu perfil (se toca) |
| `friends_list_anchor` | no | Algo fijo de la lista de amigos que NO esté en "YO" (p. ej. tu código de entrenador / "Agregar amigo") |
| `first_friend`     | no | Algo para tocar el primer amigo (o usá `gifts.first_friend_point`) |
| `profile_anchor`   | sí | Algo fijo del perfil del amigo que se vea siempre (también con un regalo elegido para enviar) |
| `pin_off`          | sí | Botón de fijar SIN activar |
| `pin_on`           | no | Botón de fijar ACTIVADO (si falta, se toca el mismo lugar) |
| `btn_open`         | sí | Botón "ABRIR" del regalo en el perfil |
| `popup_open_limit` | no | Mensaje de límite diario de regalos abiertos |
| `btn_send_gift`    | sí | Botón para abrir la lista de regalos a enviar (solo aparece si se puede enviar) |
| `send_list_anchor` | sí | Algo fijo de la lista de regalos para elegir |
| `send_gift_item`   | *  | El primer regalo de la lista (o usá `gifts.send_first_item_point`) |
| `btn_send`         | sí | Botón "ENVIAR" después de elegir el regalo |
| `btn_close_x`      | no | Botón X para cerrar pantallas inesperadas |
| `btn_ok`           | no | Botón "OK" de pantallas inesperadas |

Recortá `pin_off`/`pin_on` solo del ícono, para que el mismo template sirva al
abrir y al enviar. Si se ven distintos en las dos pantallas, recortá con
`--anywhere` o agrandá el margen.

## Flujo de corazones (`hearts`)

Ya están todos recortados (capturas en `screenshots/hearts/`). Juego en inglés.

| Nombre | Pantalla |
|--------|----------|
| `buddy_play`, `buddy_quick_treat`, `buddy_swap` | Pantalla del compañero: PLAY, Quick Treat, cambiar compañero (abajo de todo) |
| `berry_golden`, `berry_selected` | Elección de baya: texto "GOLDEN RAZZ" y baya ya elegida lista para tirar |
| `play_exit`, `play_camera`, `souvenir_text`, `photo_share`, `photo_exit` | Modo PLAY: salir, cámara, souvenir, foto tomada |
| `swap_title`, `swap_yes` | Confirmación de cambio de compañero (si no aparece, se llegó al límite diario) |
| `search_bar`, `sort_fab_cp`, `sort_fab_recent`, `sort_menu_cp` | Grilla de Pokémon: buscador y orden por PC |
| `round_x`, `round_x__main_menu` | X redonda de la grilla y del menú principal |
| `menu_battle`, `battle_blanche`, `leader_battle`, `league_master` | Menú → BATTLE → Blanche → liga |
| `party_use`, `party_exit`, `exit_battle_title`, `picker_done`, `buddy_badge` | Armado de equipo y elección del compañero |
| `battle_flee`, `surrender_title`, `battle_done` | Rendirse y "GOOD EFFORT!" |

Los PC se leen con `digits/0.png` … `digits/9.png` (`pogo/digits.py`).

## Evaluación PvP (`pvp`)

| Nombre | Pantalla |
|--------|----------|
| `menu_pokemon` | Menú principal: botón POKÉMON |
| `detail_appraise` | Detalle del Pokémon: botón redondo de tasación (abajo a la derecha) |
| `appraise_attack` | Tasación abierta: texto "Attack" (ancla de las 3 barras de IV) |
| `rename_title`, `rename_ok` | Diálogo "Set Nickname" y su botón OK |

Nombre, PC, PS y caramelo se leen con el OCR de Windows (`pogo/ocr.py`); las
barras de IV, por color (relleno vs. gris) en `pogo/flows/pvp.py`.
