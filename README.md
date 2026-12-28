# pogo-master-automation

Automatización de Pokémon GO: la PC mira la pantalla del celular, reconoce en
qué pantalla está el juego y decide qué tocar. Los toques salen por ADB o por
una ESP32-S3 que el celular ve como una pantalla táctil Bluetooth.

```
Celular ──captura (adb / scrcpy / capturadora)──▶ PC (Python + OpenCV)
   ▲                                               │
   └──── toques BLE ◀── ESP32-S3 ◀── serial USB ───┘   (o toques por ADB)
```

```
firmware/   ESP32-S3: touchscreen BLE HID controlado por serial (PlatformIO)
host/       Programa de la PC
  main.py               CLI
  pogo/touch/           backends de toque: esp32, adb (intercambiables)
  pogo/capture/         backends de captura: adb, screen, video, folder
  pogo/vision.py        template matching
  pogo/bot.py           primitivas: wait_for, tap_template, swipe...
  pogo/flows/gifts.py   flujo de abrir/enviar regalos con pin/despin
  pogo/flows/hearts.py  flujo de corazones de compañero (BFU)
  pogo/digits.py        lector de PC (OCR por plantillas de dígitos)
  templates/            recortes de pantalla (ver templates/README.md)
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
4. Poné el puerto COM en `config.yaml` (`touch.esp32.port`) y probá:
   ```powershell
   cd host
   .venv\Scripts\python main.py tap 0.5 0.5        # toca el centro
   .venv\Scripts\python main.py swipe 0.5 0.8 0.5 0.2
   ```
   Para cambiar a ADB: `touch.backend: adb` en la config. El resto no cambia.

## 3. Captura de pantalla

Por defecto `capture.backend: adb`, que necesita depuración USB. Para no usar ADB
para nada: duplicá la pantalla en la PC (scrcpy, una capturadora HDMI, la cámara
virtual de OBS) y usá `screen` o `video` recortando **exactamente** la pantalla
del celular.

## 4. Templates y ejecución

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
- Necesita `touch.backend: adb`: escribe en el buscador y usa la tecla Atrás
  para rendirse. La ESP32 todavía no tiene teclado.
- Con AR desactivado en el juego.
- La captura es de la ventana de scrcpy en la PC: activá "No molestar" en Windows
  para que ninguna notificación la tape. Si un paso se traba igual, vuelve al
  mapa y lo reintenta (`hearts.step_retries`).
- El límite diario son 20 cambios de compañero: cuando "SWAP BUDDIES" aparece en
  gris, termina.

Si algo no se reconoce, la captura del momento queda en `host\debug\`.
