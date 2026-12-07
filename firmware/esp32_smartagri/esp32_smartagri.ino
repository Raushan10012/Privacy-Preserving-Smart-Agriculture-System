/*
 * SmartAgri ESP32 Sensor Node & Physical Relay Irrigation Controller
 * Hardware:
 *   - ESP32 DevKit v1
 *   - Capacitive Soil Moisture Sensor v1.2 -> GPIO 34 (ADC1)
 *   - DHT22 Air Temp / Humidity Sensor     -> GPIO 4
 *   - 5V Optocoupler Relay Module (Pump)   -> GPIO 18
 *
 * 100% Free Open-Source Arduino Firmware for SmartAgricultureWebsite
 */

#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>

// -------- USER CONFIGURATION --------
const char* WIFI_SSID     = "YOUR_WIFI_SSID";
const char* WIFI_PASSWORD = "YOUR_WIFI_PASSWORD";
const char* SERVER_BASE   = "http://192.168.1.100:5000";
const char* DEVICE_ID     = "DEV-ESP32-01";
const char* API_KEY       = "smartagri-dev-key-change-me";

// -------- PIN & RELAY CONFIG --------
#define DHT_PIN        4
#define DHT_TYPE       DHT22
#define SOIL_ADC_PIN   34
#define RELAY_PIN      18

// Most 5V opto-relay boards are ACTIVE LOW (LOW = ON, HIGH = OFF).
// Set RELAY_ACTIVE_LOW to false if your relay switches ON with HIGH.
const bool RELAY_ACTIVE_LOW = true;

// Soil ADC dry/wet calibration (measure in dry air vs submerged in water)
const int SOIL_ADC_DRY = 3100;
const int SOIL_ADC_WET = 1250;

// Hardware failsafe: never keep pump energized continuously beyond 15 minutes
const unsigned long MAX_PUMP_RUNTIME_MS = 15UL * 60UL * 1000UL;
const unsigned long SAMPLE_INTERVAL_MS  = 10000UL;

DHT dht(DHT_PIN, DHT_TYPE);
bool currentPumpOn = false;
unsigned long pumpStartedAtMs = 0;

void applyRelay(bool turnOn) {
  if (turnOn == currentPumpOn) return;
  currentPumpOn = turnOn;
  if (turnOn) {
    pumpStartedAtMs = millis();
  }
  int pinLevel = RELAY_ACTIVE_LOW ? (turnOn ? LOW : HIGH) : (turnOn ? HIGH : LOW);
  digitalWrite(RELAY_PIN, pinLevel);
  Serial.printf("[RELAY] GPIO %d -> PUMP %s\n", RELAY_PIN, turnOn ? "ON" : "OFF");
}

bool jsonExtractBool(const String& body, const char* key, bool fallback) {
  String pattern = String("\"") + key + "\":";
  int idx = body.indexOf(pattern);
  if (idx < 0) return fallback;
  String rest = body.substring(idx + pattern.length());
  rest.trim();
  if (rest.startsWith("true")) return true;
  if (rest.startsWith("false")) return false;
  return fallback;
}

long jsonExtractLong(const String& body, const char* key) {
  String pattern = String("\"") + key + "\":";
  int idx = body.indexOf(pattern);
  if (idx < 0) return -1;
  String rest = body.substring(idx + pattern.length());
  rest.trim();
  if (rest.startsWith("null")) return -1;
  return rest.toInt();
}

void sendPumpAck(bool state, long eventId, unsigned long durationSec) {
  HTTPClient http;
  String url = String(SERVER_BASE) + "/api/devices/" + DEVICE_ID + "/pump-ack";
  http.begin(url);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);

  String body = "{\"pumpState\":" + String(state ? "true" : "false") +
                ",\"duration_sec\":" + String(durationSec);
  if (eventId > 0) body += ",\"event_id\":" + String(eventId);
  body += "}";

  int code = http.POST(body);
  Serial.printf("[ACK] HTTP %d\n", code);
  http.end();
}

void setup() {
  Serial.begin(115200);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, RELAY_ACTIVE_LOW ? HIGH : LOW); // Start OFF safely
  dht.begin();

  WiFi.begin(WIFI_SSID, WIFI_PASSWORD);
  Serial.print("[WiFi] Connecting");
  while (WiFi.status() != WL_CONNECTED) {
    delay(500);
    Serial.print(".");
  }
  Serial.printf("\n[WiFi] Connected, IP: %s\n", WiFi.localIP().toString().c_str());
}

void loop() {
  // 1. Hardware failsafe cutoff
  if (currentPumpOn && (millis() - pumpStartedAtMs >= MAX_PUMP_RUNTIME_MS)) {
    unsigned long ranSec = (millis() - pumpStartedAtMs) / 1000UL;
    Serial.println("[FAILSAFE] 15-minute max cycle reached -> forcing relay OFF");
    applyRelay(false);
    if (WiFi.status() == WL_CONNECTED) sendPumpAck(false, -1, ranSec);
  }

  if (WiFi.status() != WL_CONNECTED) {
    WiFi.reconnect();
    delay(3000);
    return;
  }

  // 2. Read real physical sensors (never send fake defaults if sensor is disconnected)
  float tempC = dht.readTemperature();
  float humPct = dht.readHumidity();
  if (isnan(tempC) || isnan(humPct)) {
    Serial.println("[SENSOR] DHT22 read failed; check wiring on GPIO 4");
    delay(5000);
    return;
  }

  // Average 8 ADC readings for stable moisture measurement
  long adcSum = 0;
  for (int i = 0; i < 8; i++) {
    adcSum += analogRead(SOIL_ADC_PIN);
    delay(20);
  }
  int avgAdc = (int)(adcSum / 8);
  float moisturePct = constrain(map(avgAdc, SOIL_ADC_DRY, SOIL_ADC_WET, 0, 100), 0, 100);

  // 3. Post live telemetry to Flask backend & receive relay state
  HTTPClient http;
  String ingestUrl = String(SERVER_BASE) + "/api/sensors/ingest";
  http.begin(ingestUrl);
  http.addHeader("Content-Type", "application/json");
  http.addHeader("X-API-Key", API_KEY);

  String payload = "{\"device_id\":\"" + String(DEVICE_ID) + "\"" +
                   ",\"moisture\":" + String(moisturePct, 1) +
                   ",\"temperature\":" + String(tempC, 1) +
                   ",\"humidity\":" + String(humPct, 1) + "}";

  int code = http.POST(payload);
  String resp = http.getString();
  http.end();
  Serial.printf("[INGEST] HTTP %d | Moist=%.1f%% Temp=%.1fC Hum=%.1f%%\n",
                code, moisturePct, tempC, humPct);

  if (code == 201) {
    bool desiredPump = jsonExtractBool(resp, "pumpState", currentPumpOn);
    long eventId = jsonExtractLong(resp, "pendingEventId");
    if (desiredPump != currentPumpOn) {
      unsigned long ranSec = currentPumpOn ? ((millis() - pumpStartedAtMs) / 1000UL) : 0;
      applyRelay(desiredPump);
      sendPumpAck(desiredPump, eventId, ranSec);
    }
  }

  // 4. Also check manual pump-command overrides from the dashboard
  HTTPClient cmdHttp;
  String cmdUrl = String(SERVER_BASE) + "/api/devices/" + DEVICE_ID + "/pump-command";
  cmdHttp.begin(cmdUrl);
  cmdHttp.addHeader("X-API-Key", API_KEY);
  int cmdCode = cmdHttp.GET();
  if (cmdCode == 200) {
    String cmdResp = cmdHttp.getString();
    bool cmdPump = jsonExtractBool(cmdResp, "pumpState", currentPumpOn);
    long pendingId = jsonExtractLong(cmdResp, "pendingEventId");
    if (cmdPump != currentPumpOn || pendingId > 0) {
      unsigned long ranSec = (!cmdPump && currentPumpOn) ? ((millis() - pumpStartedAtMs) / 1000UL) : 0;
      applyRelay(cmdPump);
      sendPumpAck(cmdPump, pendingId, ranSec);
    }
  }
  cmdHttp.end();

  delay(SAMPLE_INTERVAL_MS);
}
