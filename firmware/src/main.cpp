// ESP32-S3 como pantalla táctil + teclado Bluetooth (BLE HID) para Android.
//
// El celular la ve como un touchscreen externo: cada toque llega con
// coordenadas ABSOLUTAS, así que no hace falta ADB ni modo desarrollador.
// En el mismo dispositivo hay un teclado (para escribir búsquedas y apodos) y
// un control "consumer" para la tecla Atrás de Android (AC Back).
//
// Si ya estaba emparejada con una versión anterior (solo touchscreen), en el
// celular hay que "Olvidar" PoGo Touch y volver a vincularla: Android guarda el
// descriptor HID del primer emparejamiento.
//
// Protocolo por serial (115200, una orden por línea). Coordenadas en 0..10000
// (0,0 = esquina superior izquierda de la pantalla, 10000,10000 = inferior derecha):
//
//   PING                       -> PONG
//   STATUS                     -> CONNECTED | DISCONNECTED
//   TAP x y [ms]               -> OK      (toque corto, ms = duración, default 60)
//   SWIPE x1 y1 x2 y2 ms       -> OK      (arrastre interpolado)
//   DOWN x y                   -> OK      (apoya el dedo)
//   MOVE x y                   -> OK      (mueve el dedo apoyado)
//   UP                         -> OK      (levanta el dedo)
//   TEXT texto                 -> OK      (escribe el resto de la línea, ASCII, distribución US)
//   KEY nombre                 -> OK      (ENTER, BACKSPACE, DELETE, END, HOME, ESC, TAB,
//                                          LEFT, RIGHT, UP, DOWN, BACK)
//
// Errores: "ERR <motivo>".

#include <Arduino.h>
#include <NimBLEDevice.h>
#include <NimBLEHIDDevice.h>

static const char *DEVICE_NAME = "PoGo Touch";
static const uint8_t REPORT_ID = 1;
static const uint8_t FEATURE_ID = 2;
static const uint8_t KEYBOARD_ID = 3;
static const uint8_t CONSUMER_ID = 4;
static const uint16_t LOGICAL_MAX = 10000;   // escala del protocolo serial
static const uint16_t HID_MAX = 32767;       // escala del descriptor

// Descriptor multitouch estilo Windows 8 (el mismo que funcionó en el proyecto
// pokemon-go-arduino con el Pro Micro). Contact Identifier, Contact Count y el
// feature Contact Count Maximum son los que hacen que Linux/Android lo tome
// como pantalla táctil DIRECTA. Sin ellos lo trata como un puntero y los
// toques caen siempre donde está el cursor.
static const uint8_t REPORT_MAP[] = {
    0x05, 0x0D,             // Usage Page (Digitizers)
    0x09, 0x04,             // Usage (Touch Screen)
    0xA1, 0x01,             // Collection (Application)
    0x85, REPORT_ID,        //   Report ID (1)
    0x09, 0x22,             //   Usage (Finger)
    0xA1, 0x02,             //   Collection (Logical)
    0x09, 0x42,             //     Usage (Tip Switch)
    0x09, 0x32,             //     Usage (In Range)
    0x15, 0x00,             //     Logical Minimum (0)
    0x25, 0x01,             //     Logical Maximum (1)
    0x75, 0x01,             //     Report Size (1)
    0x95, 0x02,             //     Report Count (2)
    0x81, 0x02,             //     Input (Data,Var,Abs)
    0x95, 0x06,             //     Report Count (6)
    0x81, 0x03,             //     Input (Cnst,Var,Abs)  relleno
    0x75, 0x08,             //     Report Size (8)
    0x95, 0x01,             //     Report Count (1)
    0x25, 0x7F,             //     Logical Maximum (127)
    0x09, 0x51,             //     Usage (Contact Identifier)
    0x81, 0x02,             //     Input (Data,Var,Abs)
    0x05, 0x01,             //     Usage Page (Generic Desktop)
    0x26, 0xFF, 0x7F,       //     Logical Maximum (32767)
    0x75, 0x10,             //     Report Size (16)
    0x95, 0x01,             //     Report Count (1)
    0x09, 0x30,             //     Usage (X)
    0x81, 0x02,             //     Input (Data,Var,Abs)
    0x09, 0x31,             //     Usage (Y)
    0x81, 0x02,             //     Input (Data,Var,Abs)
    0xC0,                   //   End Collection
    0x05, 0x0D,             //   Usage Page (Digitizers)
    0x09, 0x54,             //   Usage (Contact Count)
    0x25, 0x7F,             //   Logical Maximum (127)
    0x75, 0x08,             //   Report Size (8)
    0x95, 0x01,             //   Report Count (1)
    0x81, 0x02,             //   Input (Data,Var,Abs)
    0x85, FEATURE_ID,       //   Report ID (2)
    0x09, 0x55,             //   Usage (Contact Count Maximum)
    0x25, 0x01,             //   Logical Maximum (1)
    0xB1, 0x02,             //   Feature (Data,Var,Abs)
    0xC0,                   // End Collection

    // Teclado: [modificadores][reservado][6 teclas]
    0x05, 0x01,             // Usage Page (Generic Desktop)
    0x09, 0x06,             // Usage (Keyboard)
    0xA1, 0x01,             // Collection (Application)
    0x85, KEYBOARD_ID,      //   Report ID (3)
    0x05, 0x07,             //   Usage Page (Keyboard)
    0x19, 0xE0,             //   Usage Minimum (Left Control)
    0x29, 0xE7,             //   Usage Maximum (Right GUI)
    0x15, 0x00,             //   Logical Minimum (0)
    0x25, 0x01,             //   Logical Maximum (1)
    0x75, 0x01,             //   Report Size (1)
    0x95, 0x08,             //   Report Count (8)
    0x81, 0x02,             //   Input (Data,Var,Abs)  modificadores
    0x75, 0x08,             //   Report Size (8)
    0x95, 0x01,             //   Report Count (1)
    0x81, 0x01,             //   Input (Cnst)          reservado
    0x75, 0x08,             //   Report Size (8)
    0x95, 0x06,             //   Report Count (6)
    0x15, 0x00,             //   Logical Minimum (0)
    0x25, 0x65,             //   Logical Maximum (101)
    0x05, 0x07,             //   Usage Page (Keyboard)
    0x19, 0x00,             //   Usage Minimum (0)
    0x29, 0x65,             //   Usage Maximum (101)
    0x81, 0x00,             //   Input (Data,Array)    teclas
    0xC0,                   // End Collection

    // Consumer control: una tecla (AC Back = 0x0224 -> KEYCODE_BACK en Android)
    0x05, 0x0C,             // Usage Page (Consumer)
    0x09, 0x01,             // Usage (Consumer Control)
    0xA1, 0x01,             // Collection (Application)
    0x85, CONSUMER_ID,      //   Report ID (4)
    0x15, 0x00,             //   Logical Minimum (0)
    0x26, 0xFF, 0x03,       //   Logical Maximum (1023)
    0x19, 0x00,             //   Usage Minimum (0)
    0x2A, 0xFF, 0x03,       //   Usage Maximum (1023)
    0x75, 0x10,             //   Report Size (16)
    0x95, 0x01,             //   Report Count (1)
    0x81, 0x00,             //   Input (Data,Array)
    0xC0                    // End Collection
};

static NimBLEServer *server = nullptr;
static NimBLEHIDDevice *hid = nullptr;
static NimBLECharacteristic *inputReport = nullptr;
static NimBLECharacteristic *keyboardReport = nullptr;
static NimBLECharacteristic *consumerReport = nullptr;

static bool fingerDown = false;
static uint16_t lastX = 0, lastY = 0;

class ServerCallbacks : public NimBLEServerCallbacks {
  void onConnect(NimBLEServer *s) override {
    // El celular sigue escuchando otros dispositivos; no hace falta seguir anunciando.
  }
  void onDisconnect(NimBLEServer *s) override {
    fingerDown = false;
    NimBLEDevice::startAdvertising();
  }
};

static bool isConnected() { return server && server->getConnectedCount() > 0; }

static uint16_t clampCoord(long v) {
  if (v < 0) return 0;
  if (v > LOGICAL_MAX) return LOGICAL_MAX;
  return (uint16_t)v;
}

static uint16_t toHid(uint16_t v) { return (uint16_t)((uint32_t)v * HID_MAX / LOGICAL_MAX); }

static void sendReport(bool tip, uint16_t x, uint16_t y) {
  uint16_t hx = toHid(x), hy = toHid(y);
  uint8_t report[7];
  report[0] = tip ? 0x03 : 0x00;  // bit0 tip switch, bit1 in range
  report[1] = 0;                  // contact identifier: un solo dedo
  report[2] = hx & 0xFF;
  report[3] = hx >> 8;
  report[4] = hy & 0xFF;
  report[5] = hy >> 8;
  // Contact count = contactos válidos en ESTE reporte: siempre 1, también al
  // levantar. Con 0 el host ignora la levantada y los toques siguientes fallan.
  report[6] = 1;
  inputReport->setValue(report, sizeof(report));
  inputReport->notify();
  lastX = x;
  lastY = y;
  fingerDown = tip;
}

static void touchDown(uint16_t x, uint16_t y) { sendReport(true, x, y); }
static void touchMove(uint16_t x, uint16_t y) { sendReport(true, x, y); }
static void touchUp() { sendReport(false, lastX, lastY); }

static void doTap(uint16_t x, uint16_t y, uint32_t ms) {
  touchDown(x, y);
  delay(ms);
  touchUp();
}

static void doSwipe(uint16_t x1, uint16_t y1, uint16_t x2, uint16_t y2, uint32_t ms) {
  const uint32_t stepMs = 12;  // ~ un intervalo de conexión BLE típico en Android
  uint32_t steps = ms / stepMs;
  if (steps < 2) steps = 2;
  touchDown(x1, y1);
  for (uint32_t i = 1; i <= steps; i++) {
    delay(stepMs);
    long x = x1 + ((long)x2 - x1) * (long)i / (long)steps;
    long y = y1 + ((long)y2 - y1) * (long)i / (long)steps;
    touchMove(clampCoord(x), clampCoord(y));
  }
  touchUp();  // se levanta sin pausa: mantiene la inercia (como en pokemon-go-arduino)
}

// ----------------------------------------------------------------- teclado

static const uint8_t MOD_SHIFT = 0x02;
static const uint32_t KEY_MS = 12;   // tecla apretada / entre teclas

static void sendKey(uint8_t mod, uint8_t usage) {
  uint8_t report[8] = {mod, 0, usage, 0, 0, 0, 0, 0};
  keyboardReport->setValue(report, sizeof(report));
  keyboardReport->notify();
  delay(KEY_MS);
  uint8_t up[8] = {0};
  keyboardReport->setValue(up, sizeof(up));
  keyboardReport->notify();
  delay(KEY_MS);
}

static void sendConsumer(uint16_t usage) {
  uint8_t report[2] = {(uint8_t)(usage & 0xFF), (uint8_t)(usage >> 8)};
  consumerReport->setValue(report, sizeof(report));
  consumerReport->notify();
  delay(40);
  uint8_t up[2] = {0, 0};
  consumerReport->setValue(up, sizeof(up));
  consumerReport->notify();
  delay(KEY_MS);
}

// ASCII -> (modificador, usage) en distribución US. false si no se puede escribir.
static bool asciiToHid(char ch, uint8_t &mod, uint8_t &usage) {
  static const char *SHIFT_DIGITS = ")!@#$%^&*(";   // shift + 0..9
  // Usages 0x2D..0x38 (0x32 es "#" de teclados no US: sin uso).
  static const char PLAIN[12] = {'-', '=', '[', ']', '\\', 0, ';', '\'', '`', ',', '.', '/'};
  static const char SHIFTED[12] = {'_', '+', '{', '}', '|', 0, ':', '"', '~', '<', '>', '?'};
  mod = 0;
  if (ch >= 'a' && ch <= 'z') { usage = 0x04 + (ch - 'a'); return true; }
  if (ch >= 'A' && ch <= 'Z') { mod = MOD_SHIFT; usage = 0x04 + (ch - 'A'); return true; }
  if (ch >= '1' && ch <= '9') { usage = 0x1E + (ch - '1'); return true; }
  if (ch == '0') { usage = 0x27; return true; }
  if (ch == ' ') { usage = 0x2C; return true; }
  for (int d = 0; d < 10; d++) {
    if (SHIFT_DIGITS[d] == ch) { mod = MOD_SHIFT; usage = d == 0 ? 0x27 : 0x1E + d - 1; return true; }
  }
  for (int i = 0; i < 12; i++) {
    if (!PLAIN[i]) continue;
    if (PLAIN[i] == ch) { usage = 0x2D + i; return true; }
    if (SHIFTED[i] == ch) { mod = MOD_SHIFT; usage = 0x2D + i; return true; }
  }
  return false;
}

static bool typeText(const String &text) {
  for (unsigned i = 0; i < text.length(); i++) {
    uint8_t mod, usage;
    if (!asciiToHid(text[i], mod, usage)) return false;
  }
  for (unsigned i = 0; i < text.length(); i++) {
    uint8_t mod, usage;
    asciiToHid(text[i], mod, usage);
    sendKey(mod, usage);
  }
  return true;
}

static bool pressNamedKey(String name) {
  name.toUpperCase();
  struct { const char *name; uint8_t usage; } keys[] = {
      {"ENTER", 0x28}, {"ESC", 0x29}, {"BACKSPACE", 0x2A}, {"TAB", 0x2B}, {"HOME", 0x4A},
      {"DELETE", 0x4C}, {"END", 0x4D}, {"RIGHT", 0x4F}, {"LEFT", 0x50}, {"DOWN", 0x51}, {"UP", 0x52},
  };
  if (name == "BACK") { sendConsumer(0x0224); return true; }
  for (auto &k : keys) {
    if (name == k.name) { sendKey(0, k.usage); return true; }
  }
  return false;
}

// ---------------------------------------------------------------- comandos

static void handleLine(String line) {
  line.trim();
  if (line.isEmpty()) return;

  char cmd[12] = {0};
  long a[5] = {0};
  int n = sscanf(line.c_str(), "%11s %ld %ld %ld %ld %ld", cmd, &a[0], &a[1], &a[2], &a[3], &a[4]);
  int args = n - 1;
  String c(cmd);
  c.toUpperCase();

  if (c == "PING") { Serial.println("PONG"); return; }
  if (c == "STATUS") { Serial.println(isConnected() ? "CONNECTED" : "DISCONNECTED"); return; }

  if (!isConnected()) { Serial.println("ERR not_connected"); return; }

  // TEXT lleva el resto de la línea tal cual (mayúsculas, símbolos y espacios internos).
  if (c == "TEXT") {
    int sp = line.indexOf(' ');
    String text = sp < 0 ? String("") : line.substring(sp + 1);
    Serial.println(typeText(text) ? "OK" : "ERR bad_char");
    return;
  }
  if (c == "KEY") {
    int sp = line.indexOf(' ');
    String name = sp < 0 ? String("") : line.substring(sp + 1);
    name.trim();
    Serial.println(pressNamedKey(name) ? "OK" : "ERR bad_key");
    return;
  }

  if (c == "TAP" && args >= 2) {
    doTap(clampCoord(a[0]), clampCoord(a[1]), args >= 3 ? (uint32_t)a[2] : 60);
  } else if (c == "SWIPE" && args >= 5) {
    doSwipe(clampCoord(a[0]), clampCoord(a[1]), clampCoord(a[2]), clampCoord(a[3]), (uint32_t)a[4]);
  } else if (c == "DOWN" && args >= 2) {
    touchDown(clampCoord(a[0]), clampCoord(a[1]));
  } else if (c == "MOVE" && args >= 2) {
    if (!fingerDown) { Serial.println("ERR finger_up"); return; }
    touchMove(clampCoord(a[0]), clampCoord(a[1]));
  } else if (c == "UP") {
    touchUp();
  } else {
    Serial.println("ERR bad_command");
    return;
  }
  Serial.println("OK");
}

void setup() {
  Serial.begin(115200);

  NimBLEDevice::init(DEVICE_NAME);
  NimBLEDevice::setPower(ESP_PWR_LVL_P9);
  // Bonding sin PIN: Android lo empareja con un "Vincular" y lo recuerda.
  NimBLEDevice::setSecurityAuth(true, false, true);
  NimBLEDevice::setSecurityIOCap(BLE_HS_IO_NO_INPUT_OUTPUT);

  server = NimBLEDevice::createServer();
  server->setCallbacks(new ServerCallbacks());

  hid = new NimBLEHIDDevice(server);
  inputReport = hid->inputReport(REPORT_ID);
  keyboardReport = hid->inputReport(KEYBOARD_ID);
  consumerReport = hid->inputReport(CONSUMER_ID);
  // Contact Count Maximum = 1. Android lo lee al conectar (GET_REPORT).
  static uint8_t contactCountMax = 1;
  hid->featureReport(FEATURE_ID)->setValue(&contactCountMax, 1);
  hid->manufacturer()->setValue("DIY");
  hid->pnp(0x02, 0x303A, 0x8001, 0x0100);
  hid->hidInfo(0x00, 0x02);
  hid->reportMap((uint8_t *)REPORT_MAP, sizeof(REPORT_MAP));
  hid->startServices();
  hid->setBatteryLevel(100);

  NimBLEAdvertising *adv = NimBLEDevice::getAdvertising();
  adv->setAppearance(0x03C1);  // HID Keyboard (igual se usa también como touchscreen)
  adv->addServiceUUID(hid->hidService()->getUUID());
  adv->setScanResponse(true);
  adv->start();

  Serial.println("READY");
}

void loop() {
  static String buffer;
  while (Serial.available()) {
    char ch = (char)Serial.read();
    if (ch == '\n' || ch == '\r') {
      if (buffer.length()) handleLine(buffer);
      buffer = "";
    } else if (buffer.length() < 200) {
      buffer += ch;
    }
  }
  delay(1);
}
