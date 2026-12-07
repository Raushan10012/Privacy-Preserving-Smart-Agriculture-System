// Live Telemetry & Irrigation Actuation Controller

let activeDevice = null;
let telemetryInterval = null;
let chartPoints = [];

document.addEventListener("DOMContentLoaded", () => {
  initTelemetryView();
});

window.addEventListener("agri-auth-ready", () => {
  initTelemetryView();
});

function initTelemetryView() {
  const devices = getDevices();
  const emptyState = document.getElementById("telemetry-empty-state");
  const mainView = document.getElementById("telemetry-main-view");
  const deviceSelect = document.getElementById("telemetry-device-select");

  if (devices.length === 0) {
    if (emptyState) emptyState.classList.remove("hidden");
    if (mainView) mainView.classList.add("hidden");
    return;
  }

  if (emptyState) emptyState.classList.add("hidden");
  if (mainView) mainView.classList.remove("hidden");

  // Populate Device Selector
  const urlParams = new URLSearchParams(window.location.search);
  const requestedId = urlParams.get("device");

  if (requestedId) {
    activeDevice = devices.find(d => d.id === requestedId) || devices[0];
  } else {
    activeDevice = getActiveDevice() || devices[0];
  }

  if (deviceSelect) {
    deviceSelect.innerHTML = devices.map(d => `
      <option value="${d.id}" ${d.id === activeDevice.id ? 'selected' : ''}>
        ${d.name} (${d.zone})
      </option>
    `).join("");

    deviceSelect.addEventListener("change", (e) => {
      const latestDevices = getDevices();
      const selected = latestDevices.find(d => d.id === e.target.value);
      if (selected) {
        activeDevice = selected;
        setActiveDevice(selected.id);
        renderActiveDeviceTelemetry();
        loadHistoricalAnalytics();
      }
    });
  }

  renderActiveDeviceTelemetry();
  startTelemetryStreaming();
}

function updateThresholdVisuals(threshold) {
  const threshLabel = document.getElementById("t-moist-threshold-label");
  if (threshLabel) threshLabel.textContent = `${threshold.toFixed(1)}%`;

  const sliderThresh = document.getElementById("slider-thresh-label");
  if (sliderThresh) sliderThresh.textContent = `${threshold.toFixed(0)}% (Pump Threshold)`;

  const chartLine = document.getElementById("chart-thresh-line");
  const chartText = document.getElementById("chart-thresh-text");
  if (chartLine && chartText) {
    const norm = Math.max(0, Math.min(1, (threshold - 15) / 50));
    const y = 110 - norm * 100;
    chartLine.setAttribute("y1", y.toFixed(1));
    chartLine.setAttribute("y2", y.toFixed(1));
    chartText.setAttribute("y", Math.max(10, y - 4).toFixed(1));
    chartText.textContent = `${threshold.toFixed(0)}% Auto-Pump Threshold`;
  }
}

function syncManualPumpButton() {
  const btn = document.getElementById("btn-manual-toggle");
  if (!btn || !activeDevice) return;

  if (activeDevice.pumpState) {
    btn.textContent = "Stop Pump Manually";
    btn.className = "w-full py-2.5 bg-red-600 hover:bg-red-500 text-white font-semibold text-xs rounded-xl shadow transition";
  } else {
    btn.textContent = "Force Pump ON (Manual Test)";
    btn.className = "w-full py-2.5 bg-emerald-700 hover:bg-emerald-600 text-white font-semibold text-xs rounded-xl shadow transition";
  }
}

function renderActiveDeviceTelemetry() {
  if (!activeDevice) return;

  document.getElementById("t-dev-name").textContent = activeDevice.name;
  document.getElementById("t-dev-zone").textContent = activeDevice.zone;
  document.getElementById("t-dev-mac").textContent = activeDevice.mac || activeDevice.id;
  document.getElementById("t-dev-protocol").textContent = activeDevice.protocol;

  const npkEl = document.getElementById("val-npk");
  if (npkEl && activeDevice.npk) {
    npkEl.textContent = `N:${activeDevice.npk.n} • P:${activeDevice.npk.p} • K:${activeDevice.npk.k}`;
  }

  const threshold = activeDevice.moistureThreshold || 30.0;
  updateThresholdVisuals(threshold);

  const slider = document.getElementById("t-moist-slider");
  if (slider) slider.value = Math.round(activeDevice.moisture);
  const sliderReadout = document.getElementById("slider-readout");
  if (sliderReadout) sliderReadout.textContent = Math.round(activeDevice.moisture) + "%";

  const threshInput = document.getElementById("t-thresh-input");
  if (threshInput) threshInput.value = threshold;

  updateGaugeValues(activeDevice.moisture, activeDevice.temp, activeDevice.humidity);
  evaluatePumpStatus(activeDevice.moisture);

  // Initialize initial chart points
  chartPoints = [];
  for (let i = 0; i < 15; i++) {
    const jitter = (Math.random() - 0.5) * 2;
    chartPoints.push(Math.max(15, Math.min(65, activeDevice.moisture + jitter)));
  }
  redrawTelemetryChart();
}

function updateGaugeValues(moist, temp, hum) {
  document.getElementById("val-moist").textContent = moist.toFixed(1) + "%";
  document.getElementById("val-temp").textContent = temp.toFixed(1) + " °C";
  document.getElementById("val-hum").textContent = hum.toFixed(1) + "%";

  const moistStatus = document.getElementById("status-moist-badge");
  if (moistStatus) {
    if (moist < (activeDevice.moistureThreshold || 30)) {
      moistStatus.textContent = "Deficit (Dry Soil)";
      moistStatus.className = "text-[10px] px-2 py-0.5 rounded-full font-semibold bg-amber-100 text-amber-800 border border-amber-300";
    } else if (moist > 55) {
      moistStatus.textContent = "Saturated";
      moistStatus.className = "text-[10px] px-2 py-0.5 rounded-full font-semibold bg-teal-100 text-teal-800 border border-teal-300";
    } else {
      moistStatus.textContent = "Optimal Range";
      moistStatus.className = "text-[10px] px-2 py-0.5 rounded-full font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
    }
  }
}

function evaluatePumpStatus(moist) {
  const threshold = activeDevice.moistureThreshold || 30.0;
  const isAuto = activeDevice.autoIrrigate !== false;

  const pumpBadge = document.getElementById("pump-active-badge");
  const pumpIcon = document.getElementById("pump-status-icon");
  const pumpText = document.getElementById("pump-status-text");

  if (isAuto && moist < threshold) {
    activeDevice.pumpState = true;
  }

  if (activeDevice.pumpState) {
    pumpBadge.textContent = "PUMP ACTIVE (IRRIGATING)";
    pumpBadge.className = "px-3 py-1 rounded-full text-xs font-bold bg-emerald-100 text-emerald-800 border border-emerald-400 animate-pulse";
    pumpIcon.textContent = "🚿";
    if (isAuto && moist < threshold) {
      pumpText.textContent = `Automated irrigation triggered: Moisture (${moist.toFixed(1)}%) < Threshold (${threshold.toFixed(1)}%).`;
    } else {
      pumpText.textContent = `Manual irrigation active (Soil moisture: ${moist.toFixed(1)}%).`;
    }
  } else {
    pumpBadge.textContent = "PUMP STANDBY (OFF)";
    pumpBadge.className = "px-3 py-1 rounded-full text-xs font-bold bg-[#f3f7ef] text-[#526b58] border border-[#d7e3cf]";
    pumpIcon.textContent = "💧";
    if (!isAuto && moist < threshold) {
      pumpText.textContent = `Pump manually stopped (Auto-irrigation paused at ${moist.toFixed(1)}%).`;
    } else {
      pumpText.textContent = `Moisture levels sufficient (${moist.toFixed(1)}%). Relay circuit de-energized.`;
    }
  }

  syncManualPumpButton();
}

function handleSliderMoistureInput(val) {
  if (!activeDevice) return;
  const newMoist = parseFloat(val);
  activeDevice.moisture = newMoist;
  activeDevice.autoIrrigate = true;

  const threshold = activeDevice.moistureThreshold || 30.0;
  activeDevice.pumpState = newMoist < threshold;

  updateDevice(activeDevice.id, {
    moisture: newMoist,
    pumpState: activeDevice.pumpState,
    autoIrrigate: activeDevice.autoIrrigate
  });

  document.getElementById("slider-readout").textContent = Math.round(newMoist) + "%";
  updateGaugeValues(newMoist, activeDevice.temp, activeDevice.humidity);
  evaluatePumpStatus(newMoist);
  refreshFederatedAdvisory(true);
}

function updateThresholdSetting(val) {
  if (!activeDevice) return;
  const parsed = parseFloat(val);
  const thresh = Math.max(15, Math.min(50, isNaN(parsed) ? 30.0 : parsed));
  activeDevice.moistureThreshold = thresh;
  activeDevice.autoIrrigate = true;
  if (activeDevice.moisture < thresh) {
    activeDevice.pumpState = true;
  }

  updateDevice(activeDevice.id, {
    moistureThreshold: thresh,
    pumpState: activeDevice.pumpState,
    autoIrrigate: true
  });

  updateThresholdVisuals(thresh);
  updateGaugeValues(activeDevice.moisture, activeDevice.temp, activeDevice.humidity);
  evaluatePumpStatus(activeDevice.moisture);
  logUserActivity(`Threshold updated to ${thresh.toFixed(1)}%`, "irrigation", activeDevice.name);
  showToast(`Irrigation threshold set to ${thresh.toFixed(1)}%`, "info");
}

function togglePumpManual() {
  if (!activeDevice) return;
  const nextState = !activeDevice.pumpState;
  activeDevice.pumpState = nextState;

  if (!nextState) {
    // Pause auto-restart if user explicitly stops pump while below threshold
    activeDevice.autoIrrigate = activeDevice.moisture >= (activeDevice.moistureThreshold || 30.0);
  } else {
    activeDevice.autoIrrigate = true;
  }

  updateDevice(activeDevice.id, {
    pumpState: activeDevice.pumpState,
    autoIrrigate: activeDevice.autoIrrigate
  });

  evaluatePumpStatus(activeDevice.moisture);
  logUserActivity(
    `Pump ${nextState ? "started" : "stopped"} manually`,
    "irrigation",
    `${activeDevice.name} (${activeDevice.moisture.toFixed(1)}% moisture)`
  );
  showToast(`Pump ${nextState ? "STARTED" : "STOPPED"} manually.`, nextState ? "success" : "info");
}

function updateTelemetrySourceBadge(isLiveHardware) {
  const badge = document.getElementById("telemetry-source-badge");
  if (!badge) return;
  if (isLiveHardware) {
    badge.textContent = "Live Hardware Stream (HTTP)";
    badge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
  } else if (activeDevice && (activeDevice.isDemo || String(activeDevice.name || "").startsWith("[DEMO]"))) {
    badge.textContent = "Demo Seed / Simulated Fallback (No Hardware Posting)";
    badge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-800 border border-amber-300";
  } else {
    badge.textContent = "Simulated Fallback (No Hardware Posting)";
    badge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-amber-100 text-amber-800 border border-amber-300";
  }
}

let _lastAdvisoryTs = 0;

let _cachedFlWeights = null;

async function _predictTelemetryLocally(payload) {
  if (!_cachedFlWeights) {
    for (const url of ["federated/results.json", "/api/results"]) {
      try {
        const r = await fetch(url);
        if (r.ok) {
          const j = await r.json();
          _cachedFlWeights = (j.results || j).global_dp_model_weights || null;
          if (_cachedFlWeights) break;
        }
      } catch (e) {}
    }
  }
  if (!_cachedFlWeights || _cachedFlWeights.length !== 451) return null;

  const feats = [
    payload.soil_moisture, payload.moisture_trend_24h, payload.soil_temp, payload.air_temp,
    payload.humidity, payload.forecast_rain, payload.soil_ec, payload.solar_radiation,
    payload.et0, payload.nitrogen_index
  ];
  const means = [0.225, -0.008, 21.5, 26.0, 58.0, 2.7, 1.13, 18.0, 4.4, 50.0];
  const stds  = [0.105,  0.022,  4.4,  4.9, 11.5, 4.6, 0.56,  4.8, 0.9, 14.5];
  const x = feats.map((v, i) => (v - means[i]) / stds[i]);

  let idx = 0;
  const h = new Array(32).fill(0);
  for (let i = 0; i < 10; i++) {
    for (let j = 0; j < 32; j++) h[j] += x[i] * _cachedFlWeights[idx++];
  }
  for (let j = 0; j < 32; j++) h[j] = Math.max(0, h[j] + _cachedFlWeights[idx++]);
  const logits = new Array(3).fill(0);
  for (let j = 0; j < 32; j++) {
    for (let k = 0; k < 3; k++) logits[k] += h[j] * _cachedFlWeights[idx++];
  }
  for (let k = 0; k < 3; k++) logits[k] += _cachedFlWeights[idx++];
  const m = Math.max(...logits);
  const exps = logits.map(v => Math.exp(v - m));
  const sum = exps.reduce((a, b) => a + b, 0);
  const probs = exps.map(v => Math.round((v / sum) * 1000) / 10);
  const labels = ["None", "Light", "Heavy"];
  const best = probs.indexOf(Math.max(...probs));
  return {
    prediction: labels[best],
    probabilities: { None: probs[0], Light: probs[1], Heavy: probs[2] },
    localFallback: true
  };
}

let _liveWeatherAgronomy = null;

const WEATHER_CACHE_KEY = "agri_last_weather_v1";
const WEATHER_MAX_OFFLINE_AGE_MS = 3 * 60 * 60 * 1000; // ignore saved weather older than 3 h

function renderWeather(w, note) {
  const locEl = document.getElementById("weather-location-label");
  const iconEl = document.getElementById("weather-icon");
  const tempEl = document.getElementById("w-temp");
  const rainEl = document.getElementById("w-rain");
  const et0El = document.getElementById("w-et0");
  const hintEl = document.getElementById("w-rain-hint");
  const stripEl = document.getElementById("weather-forecast-strip");

  if (iconEl) iconEl.textContent = w.current.icon || "🌤️";
  if (locEl) locEl.textContent = `${w.location} (${w.latitude}, ${w.longitude}) • ${w.current.condition}${note || ""}`;
  if (tempEl) tempEl.textContent = w.current.temperature_c != null ? `${Number(w.current.temperature_c).toFixed(1)} °C` : "—";
  if (rainEl) rainEl.textContent = `${Number(w.agronomy.forecast_rain_mm || 0).toFixed(1)} mm (${w.agronomy.rain_probability_pct}%)`;
  if (et0El) et0El.textContent = `${Number(w.agronomy.et0_mm || 4.5).toFixed(2)} mm/day`;
  if (hintEl) {
    if (w.agronomy.skip_irrigation_hint) {
      hintEl.textContent = "Rain Expected — Hold Pump";
      hintEl.className = "text-xs font-bold text-teal-700 mt-1 block";
    } else {
      hintEl.textContent = "Dry Window — Safe to Irrigate";
      hintEl.className = "text-xs font-bold text-emerald-700 mt-1 block";
    }
  }
  if (stripEl && Array.isArray(w.forecast)) {
    stripEl.innerHTML = w.forecast.map(d => `
      <div class="p-2.5 rounded-xl bg-[#f7faf4] border border-[#dce8d4] text-center">
        <span class="text-[10px] font-semibold text-[#526b58] block">${escapeHtml(d.date)}</span>
        <span class="text-lg block my-0.5">${escapeHtml(d.icon || "🌤️")}</span>
        <span class="font-bold text-[#14291b] block">${d.temp_max ?? "—"}° / ${d.temp_min ?? "—"}°</span>
        <span class="text-[10px] text-teal-700 block">Rain ${d.rain_mm}mm (${d.rain_prob_pct}%)</span>
      </div>
    `).join("");
  }
}

function renderWeatherUnavailable(message) {
  const ids = {
    "weather-location-label": message,
    "w-temp": "—",
    "w-rain": "—",
    "w-et0": "—",
    "w-rain-hint": "No weather data — using sensor readings only"
  };
  Object.entries(ids).forEach(([id, text]) => {
    const el = document.getElementById(id);
    if (el) el.textContent = text;
  });
  const stripEl = document.getElementById("weather-forecast-strip");
  if (stripEl) stripEl.innerHTML = "";
}

async function loadWeatherForecast(cityQuery = "") {
  try {
    let w = null;
    if (window.location.protocol.startsWith("http")) {
      try {
        const qs = cityQuery ? `?city=${encodeURIComponent(cityQuery)}` : "?auto=1";
        const res = await fetch(`/api/weather${qs}`);
        if (res.ok) {
          const data = await res.json();
          if (data && data.status === "ok" && data.weather) w = data.weather;
        }
      } catch (_) {}
    }
    if (!w && typeof window.fetchBrowserOpenMeteoWeather === "function") {
      w = await window.fetchBrowserOpenMeteoWeather(cityQuery ? { city: cityQuery } : { auto: true });
    }
    if (!w) {
      throw new Error("Weather service unavailable");
    }
    _liveWeatherAgronomy = w;
    try { localStorage.setItem(WEATHER_CACHE_KEY, JSON.stringify({ w, savedAt: Date.now() })); } catch (_) {}
    renderWeather(w, w.stale ? " • stale (offline)" : (w.cached ? " • cached" : ""));
    refreshFederatedAdvisory(true);
  } catch (err) {
    // Offline fallback: reuse the last good forecast for the default location (max 3 h old).
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(WEATHER_CACHE_KEY) || "null"); } catch (_) {}
    const age = saved ? Date.now() - saved.savedAt : Infinity;
    if (saved && saved.w && !cityQuery && age <= WEATHER_MAX_OFFLINE_AGE_MS) {
      _liveWeatherAgronomy = saved.w;
      renderWeather(saved.w, ` • offline, saved ${Math.max(1, Math.round(age / 60000))} min ago`);
    } else {
      _liveWeatherAgronomy = null;
      renderWeatherUnavailable(cityQuery
        ? "City weather unavailable (no internet or city not found)."
        : "Weather offline — irrigation advice uses your sensor readings only.");
    }
    refreshFederatedAdvisory(true);
  }
}

function handleWeatherSearch(event) {
  event.preventDefault();
  const inp = document.getElementById("weather-city-input");
  const city = inp ? inp.value.trim() : "";
  loadWeatherForecast(city);
}

function renderLocalBrowserAnalytics() {
  if (!activeDevice) return;
  const pts = chartPoints.length ? chartPoints : [Number(activeDevice.moisture || 30)];
  const avgM = pts.reduce((a, b) => a + b, 0) / pts.length;
  const t = Number(activeDevice.temp || 25.0);
  const avgEl = document.getElementById("ana-avg-moist");
  const tempEl = document.getElementById("ana-temp-range");
  const pumpEl = document.getElementById("ana-pump-count");
  const cntEl = document.getElementById("ana-reading-count");

  if (avgEl) avgEl.textContent = `${avgM.toFixed(1)}%`;
  if (tempEl) tempEl.textContent = `${(t - 1.5).toFixed(1)}–${(t + 1.8).toFixed(1)} °C`;
  if (pumpEl) pumpEl.textContent = activeDevice.pumpState ? "1" : "0";
  if (cntEl) cntEl.textContent = `${pts.length} (live)`;

  const barsEl = document.getElementById("analytics-daily-bars");
  if (barsEl) {
    barsEl.innerHTML = `
      <div>
        <div class="flex justify-between text-[11px] mb-0.5">
          <span class="font-mono text-[#14291b]">Today (Browser Buffer)</span>
          <span class="font-semibold text-emerald-700">${avgM.toFixed(1)}% (${pts.length} pts)</span>
        </div>
        <div class="w-full h-1.5 bg-[#dce7d5] rounded-full overflow-hidden">
          <div class="h-1.5 bg-emerald-600 rounded-full" style="width:${Math.max(0, Math.min(100, avgM)).toFixed(1)}%"></div>
        </div>
      </div>
    `;
  }
}

async function loadHistoricalAnalytics() {
  if (!activeDevice) return;
  const daysSel = document.getElementById("analytics-days-select");
  const days = daysSel ? daysSel.value : "7";

  try {
    const res = await fetch(`/api/analytics/summary?device_id=${encodeURIComponent(activeDevice.id)}&days=${encodeURIComponent(days)}`);
    if (!res.ok) {
      renderLocalBrowserAnalytics();
      return;
    }
    const data = await res.json();
    const kpi = data.sensor_kpis || {};
    const pump = data.pump_summary || {};

    const avgEl = document.getElementById("ana-avg-moist");
    const tempEl = document.getElementById("ana-temp-range");
    const pumpEl = document.getElementById("ana-pump-count");
    const cntEl = document.getElementById("ana-reading-count");

    if (avgEl) avgEl.textContent = kpi.avg_moisture != null ? `${Number(kpi.avg_moisture).toFixed(1)}%` : "—";
    if (tempEl) tempEl.textContent = (kpi.min_temperature != null && kpi.max_temperature != null)
      ? `${Number(kpi.min_temperature).toFixed(1)}–${Number(kpi.max_temperature).toFixed(1)} °C` : "—";
    if (pumpEl) pumpEl.textContent = String(pump.pump_on_events ?? 0);
    if (cntEl) cntEl.textContent = String(kpi.reading_count ?? 0);

    const barsEl = document.getElementById("analytics-daily-bars");
    if (barsEl) {
      const series = data.daily_series || [];
      if (series.length === 0) {
        barsEl.textContent = "No SQL sensor readings stored yet for this device (ESP32 posts or backend updates populate this).";
      } else {
        barsEl.innerHTML = series.map(row => {
          const m = Math.max(0, Math.min(100, Number(row.avg_moisture || 0)));
          return `
            <div>
              <div class="flex justify-between text-[11px] mb-0.5">
                <span class="font-mono text-[#14291b]">${escapeHtml(row.day)}</span>
                <span class="font-semibold text-emerald-700">${m.toFixed(1)}% (${row.readings} pts)</span>
              </div>
              <div class="w-full h-1.5 bg-[#dce7d5] rounded-full overflow-hidden">
                <div class="h-1.5 bg-emerald-600 rounded-full" style="width:${m.toFixed(1)}%"></div>
              </div>
            </div>
          `;
        }).join("");
      }
    }

    const eventsEl = document.getElementById("pump-events-list");
    if (eventsEl) {
      const evts = data.recent_pump_events || [];
      if (evts.length === 0) {
        eventsEl.textContent = "No pump relay commands logged yet.";
      } else {
        eventsEl.innerHTML = evts.map(ev => `
          <div class="flex items-center justify-between px-2.5 py-1.5 rounded-lg bg-white border border-[#dce8d4]">
            <div>
              <span class="font-bold ${ev.action === "ON" ? "text-emerald-700" : "text-[#35523d]"}">Pump ${escapeHtml(ev.action)}</span>
              <span class="text-[10px] text-[#526b58] ml-1.5">${escapeHtml(ev.trigger_source)}</span>
            </div>
            <div class="text-right">
              <span class="px-1.5 py-0.5 rounded text-[10px] font-semibold ${ev.ack_status === "acked" ? "bg-emerald-100 text-emerald-800" : "bg-amber-100 text-amber-800"}">${escapeHtml(ev.ack_status)}</span>
              <span class="text-[10px] text-[#526b58] block font-mono">${escapeHtml(ev.created_at)}</span>
            </div>
          </div>
        `).join("");
      }
    }
  } catch (err) {
    renderLocalBrowserAnalytics();
  }
}

async function downloadAnalyticsCsv() {
  if (!activeDevice) return;
  const daysSel = document.getElementById("analytics-days-select");
  const days = daysSel ? daysSel.value : "30";
  const url = `/api/analytics/export.csv?device_id=${encodeURIComponent(activeDevice.id)}&days=${encodeURIComponent(days)}`;

  try {
    const res = await fetch(url);
    if (res.ok && (res.headers.get("content-type") || "").includes("csv")) {
      const blob = await res.blob();
      const dlUrl = URL.createObjectURL(blob);
      const a = document.createElement("a");
      a.href = dlUrl;
      a.download = `smartagri_${activeDevice.id}_${days}d.csv`;
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(dlUrl);
      return;
    }
  } catch (_) {}

  const now = Date.now();
  const rows = ["timestamp,device_id,moisture_pct,temperature_c,humidity_pct,pump_state"];
  (chartPoints.length ? chartPoints : [Number(activeDevice.moisture || 30)]).forEach((m, idx) => {
    const ts = new Date(now - (chartPoints.length - idx) * 2500).toISOString();
    rows.push(`${ts},${activeDevice.id},${Number(m).toFixed(2)},${Number(activeDevice.temp || 25).toFixed(1)},${Number(activeDevice.humidity || 60).toFixed(1)},${activeDevice.pumpState ? 1 : 0}`);
  });
  const blob = new Blob([rows.join("\n")], { type: "text/csv;charset=utf-8" });
  const dlUrl = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = dlUrl;
  a.download = `smartagri_${activeDevice.id}_live.csv`;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(dlUrl);
  if (typeof showToast === "function") showToast("Exported browser telemetry CSV.", "success");
}

async function refreshFederatedAdvisory(force = false) {
  if (!activeDevice) return;
  const now = Date.now();
  if (!force && now - _lastAdvisoryTs < 6000) return;
  _lastAdvisoryTs = now;

  const moisturePct = Number(activeDevice.moisture ?? 32.0);
  const vwc = Math.max(0.03, Math.min(0.65, moisturePct / 100.0));
  const convEl = document.getElementById("fl-vwc-conversion");
  if (convEl) convEl.textContent = `${moisturePct.toFixed(1)}% -> ${vwc.toFixed(3)} VWC`;

  const wAgro = _liveWeatherAgronomy?.agronomy || {};
  const wCurr = _liveWeatherAgronomy?.current || {};

  const payload = {
    soil_moisture: vwc,
    moisture_trend_24h: -0.008,
    soil_temp: Number(activeDevice.temp ?? 24.0) - 2.0,
    air_temp: Number(wCurr.temperature_c ?? activeDevice.temp ?? 26.0),
    humidity: Number(wCurr.humidity_pct ?? activeDevice.humidity ?? 58.0),
    forecast_rain: Number(wAgro.forecast_rain_mm ?? 0.4),
    soil_ec: Number(activeDevice.soilEc ?? 1.1),
    solar_radiation: Number(wCurr.solar_radiation_mj ?? 18.5),
    et0: Number(wAgro.et0_mm ?? 4.5),
    nitrogen_index: Number(activeDevice.npk?.n ?? 45.0)
  };

  const srcBadge = document.getElementById("fl-adv-source");
  const labelEl = document.getElementById("fl-adv-label");

  try {
    let data = null;
    if (typeof apiFetch === "function") {
      const res = await apiFetch("/api/federated/predict", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(payload)
      });
      if (res.ok) data = await res.json();
    }
    if (!data) {
      data = await _predictTelemetryLocally(payload);
    }
    if (!data || !data.probabilities) return;

    const pNone = Number(data.probabilities.None ?? 0);
    const pLight = Number(data.probabilities.Light ?? 0);
    const pHeavy = Number(data.probabilities.Heavy ?? 0);

    if (labelEl) {
      labelEl.textContent = data.prediction || "—";
      labelEl.className = data.prediction === "Heavy"
        ? "text-xl font-extrabold text-amber-700 mt-1 block"
        : data.prediction === "Light"
          ? "text-xl font-extrabold text-teal-700 mt-1 block"
          : "text-xl font-extrabold text-emerald-700 mt-1 block";
    }
    const p0 = document.getElementById("fl-adv-p0");
    const p1 = document.getElementById("fl-adv-p1");
    const p2 = document.getElementById("fl-adv-p2");
    if (p0) p0.textContent = `${pNone.toFixed(1)}%`;
    if (p1) p1.textContent = `${pLight.toFixed(1)}%`;
    if (p2) p2.textContent = `${pHeavy.toFixed(1)}%`;
    const b0 = document.getElementById("fl-adv-b0");
    const b1 = document.getElementById("fl-adv-b1");
    const b2 = document.getElementById("fl-adv-b2");
    if (b0) b0.style.width = `${pNone}%`;
    if (b1) b1.style.width = `${pLight}%`;
    if (b2) b2.style.width = `${pHeavy}%`;
    if (srcBadge) {
      srcBadge.textContent = data.localFallback
        ? "10-32-3 DP-FedProx MLP (Trained Weights)"
        : "Flask 10-32-3 DP-FedProx MLP (/api/federated/predict)";
      srcBadge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-emerald-100 text-emerald-800 border border-emerald-300";
    }
  } catch (err) {
    if (srcBadge) {
      srcBadge.textContent = "FL advisory offline";
      srcBadge.className = "px-2.5 py-0.5 rounded-full text-[10px] font-semibold bg-stone-100 text-stone-700 border border-stone-300";
    }
  }
}

// Continuous Live Telemetry Streaming
function startTelemetryStreaming() {
  if (telemetryInterval) clearInterval(telemetryInterval);
  loadWeatherForecast();
  loadHistoricalAnalytics();
  refreshFederatedAdvisory(true);

  telemetryInterval = setInterval(async () => {
    if (!activeDevice) return;

    let gotHardwareReading = false;
    try {
      const res = await fetch(`/api/sensors/latest?device_id=${encodeURIComponent(activeDevice.id)}`);
      if (res.ok) {
        const data = await res.json();
        const hw = data && (data.reading || (data.device && data.device.lastSeen === "Just now" ? data.device : null));
        if (hw && hw.moisture !== undefined) {
          activeDevice.moisture = Number(hw.moisture);
          activeDevice.temp = Number(hw.temp);
          activeDevice.humidity = Number(hw.humidity);
          activeDevice.lastSeen = hw.lastSeen || "Just now";
          gotHardwareReading = true;
        }
      }
    } catch (err) {}

    updateTelemetrySourceBadge(gotHardwareReading);

    if (!gotHardwareReading && typeof isLocalDemoMode === "function" && isLocalDemoMode()) {
      // Simulated fallback ONLY in Local Demo Mode when no physical gateway is posting
      let delta = (Math.random() - 0.5) * 0.4;
      if (activeDevice.pumpState) {
        delta = 0.5;
        if (activeDevice.moisture >= 48) {
          activeDevice.pumpState = false;
          activeDevice.autoIrrigate = true;
        }
      } else {
        delta -= 0.1;
      }

      activeDevice.moisture = Math.max(15, Math.min(65, activeDevice.moisture + delta));
      activeDevice.temp = Math.max(18, Math.min(35, activeDevice.temp + (Math.random() - 0.5) * 0.15));
    }

    const slider = document.getElementById("t-moist-slider");
    if (slider) slider.value = Math.round(activeDevice.moisture || 0);
    const sliderReadout = document.getElementById("slider-readout");
    if (sliderReadout) sliderReadout.textContent = Math.round(activeDevice.moisture || 0) + "%";

    updateGaugeValues(activeDevice.moisture || 0, activeDevice.temp || 0, activeDevice.humidity || 0);
    evaluatePumpStatus(activeDevice.moisture || 0);
    refreshFederatedAdvisory(false);

    if (gotHardwareReading || (typeof isLocalDemoMode === "function" && isLocalDemoMode())) {
      updateDevice(activeDevice.id, {
        moisture: activeDevice.moisture,
        temp: activeDevice.temp,
        humidity: activeDevice.humidity,
        pumpState: activeDevice.pumpState,
        autoIrrigate: activeDevice.autoIrrigate,
        lastSeen: gotHardwareReading ? "Just now" : (activeDevice.lastSeen || "Demo seed")
      });

      // Append to live chart
      chartPoints.push(activeDevice.moisture);
      if (chartPoints.length > 25) chartPoints.shift();
      redrawTelemetryChart();
    }

  }, 3000);
}

function redrawTelemetryChart() {
  const poly = document.getElementById("live-chart-poly");
  if (!poly) return;

  // ViewBox: 0 0 320 120
  // Y: 15% (110) to 65% (10)
  const xStep = 320 / Math.max(1, chartPoints.length - 1);
  const coords = chartPoints.map((val, idx) => {
    const x = idx * xStep;
    const norm = (val - 15) / 50; // 0 to 1
    const y = 110 - norm * 100;
    return `${x.toFixed(1)},${y.toFixed(1)}`;
  });

  poly.setAttribute("points", coords.join(" "));
}
