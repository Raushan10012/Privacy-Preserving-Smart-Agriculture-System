// IoT Device Manager: Registration, Pairing, and Hardware Integration

document.addEventListener("DOMContentLoaded", () => {
  renderDeviceGrid();

  const addForm = document.getElementById("add-device-form");
  if (addForm) {
    addForm.addEventListener("submit", handleAddDeviceSubmit);
  }
});

window.addEventListener("agri-auth-ready", () => {
  renderDeviceGrid();
});

function renderDeviceGrid() {
  const container = document.getElementById("device-list-container");
  const countBadge = document.getElementById("device-count-badge");
  if (!container) return;

  const devices = getDevices();
  if (countBadge) countBadge.textContent = `${devices.length} Paired`;

  if (devices.length === 0) {
    container.innerHTML = `
      <div class="col-span-full py-16 text-center border-2 border-dashed border-[#c9d9be] rounded-2xl bg-white">
        <div class="w-16 h-16 rounded-2xl bg-emerald-100 text-emerald-700 mx-auto flex items-center justify-center text-3xl mb-3">
          📡
        </div>
        <h3 class="text-base font-bold text-[#14291b]">No Sensor Devices Connected</h3>
        <p class="text-xs text-[#526b58] mt-1 max-w-sm mx-auto">
          Add an ESP32 soil probe, edge gateway, or weather station to begin live measurement.
        </p>
        <button onclick="openAddDeviceModal()" class="mt-4 px-4 py-2 bg-emerald-700 hover:bg-emerald-600 text-white font-semibold text-xs rounded-xl shadow transition">
          + Add Your First Device
        </button>
      </div>
    `;
    return;
  }

  container.innerHTML = devices.map(d => {
    const safeId = escapeHtml(d.id);
    const safeName = escapeHtml(d.name);
    const safeType = escapeHtml(d.type);
    const safeMac = escapeHtml(d.mac || d.id);
    const safeZone = escapeHtml(d.zone || "Unassigned");
    const safeProtocol = escapeHtml(d.protocol);
    const awaiting = d.lastSeen === "Awaiting sensor data";
    const moistureVal = awaiting ? "Awaiting packet" : `${Number(d.moisture ?? 0).toFixed(1)}% Moisture`;
    const isDemoNode = Boolean(d.isDemo) || String(d.name || "").startsWith("[DEMO]") || d.lastSeen === "Demo seed";

    return `
    <div class="bg-white border border-[#d7e3cf] hover:border-emerald-500/60 shadow-sm transition rounded-2xl p-5 flex flex-col justify-between">
      <div>
        <div class="flex items-start justify-between gap-3 mb-2">
          <div>
            <div class="flex items-center gap-1.5 flex-wrap">
              <span class="text-xs font-bold text-[#14291b]">${safeName}</span>
              ${isDemoNode ? '<span class="px-1.5 py-0.5 rounded bg-amber-100 text-amber-800 border border-amber-300 text-[9px] font-bold uppercase">Demo Seed</span>' : ""}
            </div>
            <span class="text-[11px] text-[#526b58] block mt-0.5">${safeType}</span>
          </div>
          <span class="px-2 py-0.5 rounded-full text-[10px] font-semibold ${
            d.status === 'online' ? 'bg-emerald-100 text-emerald-800 border border-emerald-300' :
            d.status === 'standby' ? 'bg-amber-100 text-amber-800 border border-amber-300' :
            'bg-stone-100 text-stone-600 border border-stone-300'
          }">
            ${d.status === 'online' ? '● Online' : d.status === 'standby' ? '◐ Standby' : '○ Offline'}
          </span>
        </div>

        <div class="space-y-1.5 text-xs text-[#526b58] mt-3 pt-3 border-t border-[#e7efe1]">
          <div class="flex justify-between">
            <span>Hardware ID / MAC:</span>
            <span class="font-mono text-[#14291b]">${safeMac}</span>
          </div>
          <div class="flex justify-between">
            <span>Farm Zone:</span>
            <span class="text-[#14291b] font-medium">${safeZone}</span>
          </div>
          <div class="flex justify-between">
            <span>Protocol:</span>
            <span class="text-[#14291b]">${safeProtocol}</span>
          </div>
          <div class="flex justify-between">
            <span>Last Reading:</span>
            <span class="${awaiting ? 'text-[#526b58] font-medium' : 'text-emerald-700 font-bold'}">${moistureVal}</span>
          </div>
        </div>
      </div>

      <div class="mt-5 pt-3 border-t border-[#e7efe1] flex items-center justify-between gap-2">
        <a href="telemetry.html?device=${encodeURIComponent(d.id)}" class="px-3 py-1.5 rounded-lg bg-emerald-50 hover:bg-emerald-100 text-emerald-800 text-xs font-semibold transition border border-emerald-300">
          📊 View Telemetry
        </a>
        <div class="flex gap-1.5">
          <button onclick="simulateDevicePulse('${safeId}')" title="Send test ping" class="p-1.5 rounded-lg bg-[#f3f7ef] hover:bg-[#e4eedc] text-[#35523d] border border-[#d7e3cf] text-xs transition">
            🔄
          </button>
          <button onclick="confirmRemoveDevice('${safeId}')" title="Delete device" class="p-1.5 rounded-lg bg-red-50 hover:bg-red-100 text-red-700 border border-red-200 text-xs transition">
            🗑️
          </button>
        </div>
      </div>
    </div>
  `;
  }).join("");
}

// Modal open & close
function openAddDeviceModal() {
  const modal = document.getElementById("add-device-modal");
  if (modal) modal.classList.remove("hidden");
  generateRandomMac();
}

function closeAddDeviceModal() {
  const modal = document.getElementById("add-device-modal");
  if (modal) modal.classList.add("hidden");
}

function generateRandomMac() {
  const hex = "0123456789ABCDEF";
  let mac = "";
  for (let i = 0; i < 6; i++) {
    mac += hex[Math.floor(Math.random() * 16)] + hex[Math.floor(Math.random() * 16)];
    if (i < 5) mac += ":";
  }
  const macInput = document.getElementById("device-mac");
  if (macInput) macInput.value = mac;
}

// Add Device Submission
function handleAddDeviceSubmit(e) {
  e.preventDefault();

  const name = document.getElementById("device-name").value.trim();
  const type = document.getElementById("device-type").value;
  const protocol = document.getElementById("device-protocol").value;
  const zone = document.getElementById("device-zone").value.trim() || "Field Zone 1";
  const mac = document.getElementById("device-mac").value.trim();
  const threshold = parseFloat(document.getElementById("device-threshold").value) || 30.0;

  if (!name) {
    showToast("Please provide a device name.", "warn");
    return;
  }

  const newId = "DEV-" + Math.random().toString(36).substring(2, 8).toUpperCase();
  const isDemo = typeof isLocalDemoMode === "function" && isLocalDemoMode();
  const initialMoisture = isDemo ? parseFloat((28 + Math.random() * 15).toFixed(1)) : 0.0;

  const newDevice = {
    id: newId,
    name: name,
    type: type,
    protocol: protocol,
    zone: zone,
    mac: mac,
    status: isDemo ? "online" : "standby",
    moisture: initialMoisture,
    temp: isDemo ? parseFloat((22 + Math.random() * 6).toFixed(1)) : 0.0,
    humidity: isDemo ? parseFloat((55 + Math.random() * 18).toFixed(1)) : 0.0,
    npk: { n: 0, p: 0, k: 0 },
    pumpState: isDemo ? (initialMoisture < threshold) : false,
    autoIrrigate: true,
    moistureThreshold: threshold,
    battery: 100,
    lastSeen: isDemo ? "Just now" : "Awaiting sensor data"
  };

  addDevice(newDevice);
  setActiveDevice(newId);
  e.target.reset();
  closeAddDeviceModal();
  renderDeviceGrid();

  // Show Pairing Token Modal
  showPairingCredentials(newDevice);
}

function showPairingCredentials(device) {
  const credModal = document.getElementById("credentials-modal");
  if (!credModal) return;

  credModal.classList.remove("hidden");
  document.getElementById("cred-device-name").textContent = device.name;
  document.getElementById("cred-device-id").textContent = device.id;
  document.getElementById("cred-mqtt-topic").textContent = `farm/${device.id}/telemetry (optional MQTT bridge only; active ingestion is HTTP POST)`;

  // ESP32 HTTP Sensor Ingestion Sketch (port 5000 + real DHT22 readings + X-API-Key)
  const gatewayBase = window.location.origin.startsWith("http")
    ? window.location.origin
    : "http://192.168.1.100:5000";
  const arduinoCode = `// ESP32 Capacitive Soil + DHT22 + 5V Pump Relay -> Flask Gateway
// Full firmware also available in: firmware/esp32_smartagri/esp32_smartagri.ino
#include <WiFi.h>
#include <HTTPClient.h>
#include <DHT.h>

#define DHTPIN 4
#define DHTTYPE DHT22
#define SOIL_PIN 34
#define RELAY_PIN 18  // Active-LOW 5V pump relay

const char* ssid = "YOUR_WIFI_SSID";
const char* password = "YOUR_WIFI_PASSWORD";
const char* serverBase = "${gatewayBase}";
const char* deviceId = "${device.id}";
const char* apiKey = "YOUR_SMART_AGRI_API_KEY";

DHT dht(DHTPIN, DHTTYPE);
bool pumpOn = false;

void setup() {
  Serial.begin(115200);
  pinMode(RELAY_PIN, OUTPUT);
  digitalWrite(RELAY_PIN, HIGH); // Relay OFF initially
  dht.begin();
  WiFi.begin(ssid, password);
  while (WiFi.status() != WL_CONNECTED) delay(500);
}

void loop() {
  if (WiFi.status() == WL_CONNECTED) {
    float temperature = dht.readTemperature();
    float humidity = dht.readHumidity();
    if (isnan(temperature) || isnan(humidity)) { delay(5000); return; }

    float moisture = constrain(map(analogRead(SOIL_PIN), 3100, 1250, 0, 100), 0, 100);
    HTTPClient http;
    http.begin(String(serverBase) + "/api/sensors/ingest");
    http.addHeader("Content-Type", "application/json");
    http.addHeader("X-API-Key", apiKey);

    String payload = "{\\"device_id\\":\\"" + String(deviceId) + "\\",\\"moisture\\":" + String(moisture, 1) +
                     ",\\"temperature\\":" + String(temperature, 1) + ",\\"humidity\\":" + String(humidity, 1) + "}";
    int code = http.POST(payload);
    String resp = http.getString();
    http.end();
    if (code == 201 && resp.indexOf("\\"pumpState\\":true") >= 0) pumpOn = true;
    else if (code == 201 && resp.indexOf("\\"pumpState\\":false") >= 0) pumpOn = false;
    digitalWrite(RELAY_PIN, pumpOn ? LOW : HIGH);
    Serial.printf("Ingest %d | Pump: %s\\n", code, pumpOn ? "ON" : "OFF");
  }
  delay(10000);
}`;

  const codeBox = document.getElementById("cred-code-snippet");
  if (codeBox) codeBox.textContent = arduinoCode;
}

function closeCredentialsModal() {
  const credModal = document.getElementById("credentials-modal");
  if (credModal) credModal.classList.add("hidden");
}

function simulateDevicePulse(id) {
  const devices = getDevices();
  const d = devices.find(x => x.id === id);
  if (!d) return;

  const newMoist = Math.max(18, Math.min(65, d.moisture + (Math.random() * 4 - 2)));
  const newTemp = Math.max(18, Math.min(38, d.temp + (Math.random() * 1.5 - 0.7)));

  updateDevice(id, {
    moisture: parseFloat(newMoist.toFixed(1)),
    temp: parseFloat(newTemp.toFixed(1)),
    status: "online",
    lastSeen: "Just now"
  });

  renderDeviceGrid();
  logUserActivity(`Test ping: ${d.name}`, "device", `Moisture ${newMoist.toFixed(1)}% • Temp ${newTemp.toFixed(1)} °C`);
  showToast(`Received packet from ${d.name}: ${newMoist.toFixed(1)}% moisture`, "success");
}

function confirmRemoveDevice(id) {
  if (confirm("Are you sure you want to delete this device?")) {
    removeDevice(id);
    renderDeviceGrid();
  }
}
