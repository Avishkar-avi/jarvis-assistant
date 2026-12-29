// Jarvis final: classic ESP32, needs esp32 board package 3.x
#include <WiFi.h>
#include <Wire.h>
#include <ESP_I2S.h>
#include <WebSocketsClient.h>
#include <ArduinoJson.h>
#include <Adafruit_GFX.h>
#include <Adafruit_SSD1306.h>

const char* WIFI_NAME = "YOUR_WIFI";
const char* WIFI_PASS = "YOUR_PASSWORD";
const char* SERVER_IP = "192.168.1.10";   // your computer's IP

const char* names[4] = {"fan", "light", "tv", "plug"};
const int pins[4] = {16, 17, 18, 19};
const int RELAY_ON = LOW, RELAY_OFF = HIGH;

Adafruit_SSD1306 oled(128, 64, &Wire, -1);
I2SClass mic, spk;
WebSocketsClient ws;
bool connected = false, busy = false;

void show(const String& text) {
  Serial.println(text);
  oled.clearDisplay();
  oled.setCursor(0, 0);
  oled.println(text);
  oled.display();
}

void onEvent(WStype_t type, uint8_t* data, size_t len) {
  if (type == WStype_CONNECTED) { connected = true; busy = false; show("Say: Hey Jarvis"); }
  else if (type == WStype_DISCONNECTED) { connected = false; }
  else if (type == WStype_BIN) { spk.write(data, len); }
  else if (type == WStype_TEXT) {
    JsonDocument doc;
    if (deserializeJson(doc, data, len)) return;
    String t = doc["type"] | "";
    if (t == "show") show(doc["text"] | "");
    else if (t == "busy") busy = true;
    else if (t == "idle") { busy = false; show("Say: Hey Jarvis"); }
    else if (t == "relay") {
      for (int i = 0; i < 4; i++)
        if (doc["device"] == names[i])
          digitalWrite(pins[i], doc["state"] == "on" ? RELAY_ON : RELAY_OFF);
    }
  }
}

void setup() {
  Serial.begin(115200);
  for (int i = 0; i < 4; i++) {
    digitalWrite(pins[i], RELAY_OFF);
    pinMode(pins[i], OUTPUT);
  }
  Wire.begin(21, 22);
  oled.begin(SSD1306_SWITCHCAPVCC, 0x3C);
  oled.setTextColor(SSD1306_WHITE);
  show("Connecting WiFi...");

  WiFi.begin(WIFI_NAME, WIFI_PASS);
  while (WiFi.status() != WL_CONNECTED) delay(300);
  WiFi.setSleep(false);

  mic.setPins(14, 33, -1, 32);   // SCK, WS, -, SD
  spk.setPins(27, 26, 25);       // BCLK, LRC, DIN
  bool ok = mic.begin(I2S_MODE_STD, 16000, I2S_DATA_BIT_WIDTH_32BIT,
                      I2S_SLOT_MODE_MONO, I2S_STD_SLOT_LEFT);
  ok = spk.begin(I2S_MODE_STD, 24000, I2S_DATA_BIT_WIDTH_16BIT,
                 I2S_SLOT_MODE_MONO, I2S_STD_SLOT_BOTH) && ok;
  if (!ok) { show("Audio setup failed"); while (true) delay(1000); }

  show("Finding server...");
  ws.begin(SERVER_IP, 8765, "/");
  ws.onEvent(onEvent);
  ws.setReconnectInterval(3000);
}

void loop() {
  ws.loop();
  static int32_t raw[512];
  static int16_t pcm[512];
  int n = mic.readBytes((char*)raw, sizeof(raw)) / 4;
  if (!connected || busy || n <= 0) return;
  for (int i = 0; i < n; i++)
    pcm[i] = constrain(raw[i] >> 14, -32768, 32767);
  ws.sendBIN((uint8_t*)pcm, n * 2);
}
