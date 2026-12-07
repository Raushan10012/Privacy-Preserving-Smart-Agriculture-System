# ESP32 Sensor & Physical Relay Wiring Guide

## Components (Low-Cost Open Hardware)
- ESP32 DevKit v1
- Capacitive Soil Moisture Sensor v1.2 (analog output)
- DHT22 Temperature & Humidity Sensor (with 10k pull-up resistor if bare sensor)
- 5V Single-Channel Optocoupler Relay Module + 12V DC Irrigation Pump / Solenoid Valve

## Wiring Table
| Component | ESP32 Pin | Notes |
|---|---|---|
| Soil Moisture `VCC` | `3.3V` | Never use 5V on ESP32 ADC pins |
| Soil Moisture `GND` | `GND` | Common ground |
| Soil Moisture `AOUT` | `GPIO 34` | Input-only ADC1 pin (safe alongside Wi-Fi) |
| DHT22 `VCC` | `3.3V` | |
| DHT22 `GND` | `GND` | |
| DHT22 `DATA` | `GPIO 4` | |
| 5V Relay `IN` | `GPIO 18` | Set `RELAY_ACTIVE_LOW = true` in `.ino` if active-LOW |
| 5V Relay `VCC / GND` | `5V / GND` | Common ground with ESP32 |

## Flashing Steps
1. Open `firmware/esp32_smartagri/esp32_smartagri.ino` in Arduino IDE.
2. Install **DHT sensor library** (Adafruit) via Arduino Library Manager.
3. Update `WIFI_SSID`, `WIFI_PASSWORD`, `SERVER_BASE` (your Flask PC IP, e.g. `http://192.168.1.100:5000`), `DEVICE_ID` (from Device Manager), and `API_KEY` (`SMART_AGRI_API_KEY` from `.env`).
4. Upload to ESP32 and open Serial Monitor at `115200` baud.
