# pogo-master-automation

Automatización de Pokémon GO: la PC mira la pantalla del celular, reconoce en
qué pantalla está el juego y decide qué tocar. Los toques salen por ADB o por
una ESP32-S3 que el celular ve como una pantalla táctil + teclado Bluetooth.

```
Celular ──captura (adb / scrcpy / capturadora)──▶ PC (Python + OpenCV)
   ▲                                               │
   └──── toques BLE ◀── ESP32-S3 ◀── serial USB ───┘   (o toques por ADB)
```

```
firmware/   ESP32-S3: touchscreen + teclado BLE HID controlado por serial (PlatformIO)
host/       Programa de la PC
  main.py               CLI
  pogo/touch/           backends de toque: esp32, adb (intercambiables)
  pogo/capture/         backends de captura: adb, screen, video, folder
  pogo/vision.py        template matching
  pogo/bot.py           primitivas: wait_for, tap_template, swipe...
  pogo/flows/gifts.py   flujo de abrir/enviar regalos con pin/despin
  pogo/flows/hearts.py  flujo de corazones de compañero (BFU)
  pogo/flows/pvp.py     evalúa IV para PvP y renombra los aptos
  pogo/pvp.py           rankings PvP (stats de pokemon-go-api)
  pogo/ocr.py           OCR de Windows (nombre, PC, PS, caramelo)
  pogo/digits.py        lector de PC (OCR por plantillas de dígitos)
  pogo/profiles.py      perfiles de pantalla (un celular = un perfil)
  pogo/trainer.py       entrenar un perfil nuevo (lo usa la interfaz)
  pogo/train_manifest.py  qué templates y posiciones tiene cada pantalla del juego
  profiles/<id>/        templates + coordenadas de cada celular (ver profiles/README.md)
```

## 1. Programa de la PC

```powershell
cd host
py -3.12 -m venv .venv
.venv\Scripts\pip install -r requirements.txt
copy config.example.yaml config.yaml
```

## 2. Firmware ESP32-S3

1. Conectá la placa por el puerto **USB** (el nativo, no el "UART"/"COM").
   Si solo tenés el UART, borrá `-DARDUINO_USB_CDC_ON_BOOT=1` de `platformio.ini`.
2. Flasheá:
   ```powershell
   cd firmware
   ..\host\.venv\Scripts\pip install platformio
   ..\host\.venv\Scripts\pio run -t upload
   ```
   Si no entra en modo de flasheo: mantené **BOOT**, apretá **RESET** y soltá BOOT.
3. En el celular: Ajustes > Bluetooth > vincular **"PoGo Touch"**.
   Si ya estaba vinculada con un firmware anterior (sin teclado), primero
   **Olvidala** y volvé a vincularla: Android guarda el descriptor del primer emparejamiento.
4. El teclado escribe con distribución **US**: en Ajustes > Sistema > Idioma >
   Teclado físico > PoGo Touch elegí *English (US)* (si no, `&`, `-` o `%` salen cambiados).
5. Poné el puerto COM en `config.yaml` (`touch.esp32.port`) y probá:
   ```powershell
   cd host
   .venv\Scripts\python main.py tap 0.5 0.5        # toca el centro
   .venv\Scripts\python main.py swipe 0.5 0.8 0.5 0.2
   .venv\Scripts\python main.py type "BFU&cp-100"  # escribe (con un campo de texto abierto)
   .venv\Scripts\python main.py key back           # tecla Atrás (también enter, del, move_end)
   ```
   Para cambiar a ADB: `touch.backend: adb` en la config. El resto no cambia.

## 3. Captura de pantalla

Por defecto `capture.backend: scrcpy_stream`: sin ventana. Arranca en el celular
el server de scrcpy (hace falta tener [scrcpy](https://github.com/Genymobile/scrcpy)
instalado) y decodifica el video en Python con PyAV. Es rápido, anda por ADB
inalámbrico y ninguna notificación ni ventana lo puede tapar.

Otras opciones: `scrcpy` (abre la ventana de scrcpy y la fotografía; tiene que
quedar visible), `adb` (`screencap`, lento: ~2 s por captura) y, para no usar
ADB para nada, duplicar la pantalla en la PC (capturadora HDMI, cámara virtual
de OBS) con `screen` o `video` recortando **exactamente** la pantalla del celular.

La pantalla del celular tiene que estar encendida y desbloqueada: con la
pantalla bloqueada el video llega negro.

## 4. Templates y ejecución

Los templates y las posiciones de cada celular están en un **perfil de pantalla**
(`host/profiles/<id>/`). El que viene armado es `moto_g85` (moto g85 5G, 1080×2400).
Para otro celular, entrenalo desde la interfaz (**Pantalla → Entrenar nueva
pantalla…**, ver [host/profiles/README.md](host/profiles/README.md)) y elegilo en
*Pantalla* o con `--profile ID` (default: `profile` de `config.yaml`).

```powershell
.venv\Scripts\python main.py screenshot                 # o guardá tus capturas en host\screenshots\
.venv\Scripts\python main.py template profile_anchor --image screenshots\perfil.png
.venv\Scripts\python main.py detect --image screenshots\perfil.png
```

Dejá el juego en el mapa o en la lista de amigos (ordenada con los que tienen
regalo primero) y corré uno de estos:

```powershell
.venv\Scripts\python main.py open-gifts    # solo abrir (pin/despin en cada uno, frena en el límite diario)
.venv\Scripts\python main.py send-gifts    # solo enviar (pin/despin en los primeros 3)
.venv\Scripts\python main.py gifts         # las dos cosas en la misma pasada
```

Agregá `-v` para ver cada toque.

### Corazones de compañero

Etiquetá con **BFU** los Pokémon que querés usar de compañero. Dejá el juego en
el mapa y corré:

```powershell
.venv\Scripts\python main.py hearts                  # recorre todos los BFU, de mayor a menor PC
.venv\Scripts\python main.py hearts --below-cp 4717  # retomar: solo los de PC menor a 4717
.venv\Scripts\python main.py hearts --max 2          # probar con 2 compañeros
```

Por cada compañero: lo pone de compañero (buscando `BFU&cp-N`, ordenado por PC),
le da una Frambu dorada con "Quick Treat" (si no hay, la salta), le saca una
foto desde PLAY (y junta el souvenir si hay) y hace 3 combates contra Blanche
con el compañero en el equipo, rindiéndose apenas empieza (perder también da el
corazón). Frena cuando no quedan BFU o cuando el juego no deja cambiar más de
compañero en el día. Al cortar, el log muestra el `--below-cp` para retomar.

Opciones: `--tag` (otra etiqueta), `--battles N`, y en `config.yaml` la sección
`hearts:` (puntos de toque, tiempos).

Limitaciones:
- No acaricia ("Jugar juntos"): las caricias simuladas no dan el corazón.
- Escribe en el buscador y usa la tecla Atrás para rendirse: anda con ADB o con
  la ESP32 (firmware con teclado).
- Con AR desactivado en el juego.
- Si un paso se traba (un cartel que llega tarde, un toque perdido), vuelve al
  mapa y lo reintenta (`hearts.step_retries`). Con `capture.backend: scrcpy`
  activá "No molestar" en Windows para que ninguna notificación tape la ventana.
- El límite diario son 20 cambios de compañero: cuando "SWAP BUDDIES" aparece en
  gris, termina.

Si algo no se reconoce, la captura del momento queda en `host\debug\`.

### Evaluar para PvP

```powershell
.venv\Scripts\python main.py pvp                     # recorre la búsqueda de config (age0 = capturados hoy)
.venv\Scripts\python main.py pvp --search "age0-7"   # otra búsqueda del juego
.venv\Scripts\python main.py pvp --dry-run           # evalúa y muestra, sin renombrar
.venv\Scripts\python main.py pvp --capture           # no renombra: guarda una captura de cada apto
```

Con `--capture` (en la interfaz: "Capturar en vez de renombrar") cada apto queda
como `host\captures\pvp\AAAAMMDD-HHMMSS_Especie.jpg` (la tasación, con PC y
barras de IV) más un `.json` con especie, nivel, IV y rankings. Se ven en la
pestaña **Capturas** de la interfaz, agrupadas por día y con la hora.

Dejá el juego en el mapa, en la lista de Pokémon o con un Pokémon abierto (arranca
desde ese). Por cada uno lee nombre, PC, PS y caramelo con el OCR de Windows, abre
la tasación y lee las 3 barras de IV, identifica especie y nivel (la que da
exactamente ese PC y esos PS) y calcula el ranking en Little (L, 500), Super
(S, 1500) y Ultra (U, 2500) para la especie y todas sus evoluciones. Si alguna
llega al 99 % del mejor stat product, lo renombra con la de mejor ranking:
`S2-99.5%` = Super Liga, puesto 2 de 4096, 99,5 %.

Reglas (sección `pvp:` de `config.yaml`):
- `min_percent: 99`, `max_level: 50`, `leagues: [L, S, U]`.
- `respect_current_level`: no cuenta una liga si a su nivel actual ya supera el
  tope (no se puede bajar de nivel).
- `require_cap`: no cuenta una liga si la especie ni con 15/15/15 llega al tope
  (ahí el "ranking" sería el de IV perfectos, no uno de PvP).
- `skip_named`: saltea los que ya tienen un nombre con ese formato.

Los stats salen de [pokemon-go-api](https://pokemon-go-api.github.io/pokemon-go-api/)
y quedan en caché en `host\data\pokedex.json` (se actualizan cada 14 días).
Escribe el nombre por ADB o con el teclado de la ESP32, y necesita el idioma inglés del OCR de Windows
(viene instalado si Windows está en inglés o se agrega en Idioma).

## 5. Interfaz gráfica (Electron)

```powershell
cd gui
npm install
npm start
```

Para abrirla con doble clic: `powershell -ExecutionPolicy Bypass -File gui\create-shortcut.ps1`
crea el acceso directo **PoGo Automation** en el Escritorio y en el menú Inicio.

- **Dispositivos**: lista `adb devices` (se refresca sola); clic para elegir en cuál correr.
  **Emparejar / conectar** hace `adb pair` + `adb connect` para depuración inalámbrica
  (con búsqueda mDNS para no tipear la IP).
- **Programas a correr**: marcá uno o más; se corren uno detrás del otro en el orden
  de la lista. `hearts` muestra sus opciones al marcarlo (`--below-cp`, `--battles`, ...).
- **RUN / PAUSE / STOP**: la pausa es cooperativa: el programa se frena antes del
  próximo toque o captura y los timeouts no corren mientras está en pausa. STOP corta
  la cola; si en 8 s no terminó solo, se mata el proceso (y su scrcpy).
- **Pantalla**: el perfil de pantalla con el que se corre (`--profile`).
  **Entrenar nueva pantalla…** abre el asistente para un celular nuevo: por cada
  pantalla del juego captura el celular, sugiere templates y posiciones a partir del
  perfil base y deja corregirlos con el mouse.
- **Logs**: la salida de `main.py` en vivo, coloreada por nivel.

Por dentro corre `host\.venv\Scripts\python.exe main.py --control-stdin --serial <dispositivo> <programa>`
(`POGO_PYTHON` y `ADB` cambian los ejecutables). `--serial`, `--touch`, `--profile` y
`--control-stdin` también sirven desde la consola.
