// Shared Location Weather, Glossy Day/Night Icons, Hourly Curve & Season/Clock Widget
// Used cleanly on both index.html (public) and dashboard.html (logged-in farm workspace).

const HOME_LOC_STORAGE = "agri_home_location_v1";
const HOME_WEATHER_CACHE = "agri_last_weather_v1";
const HOME_MAX_OFFLINE_AGE_MS = 3 * 60 * 60 * 1000;
let _homeLat = 28.6139;
let _homeWeatherObj = null;
let _homeTempUnit = "C";
let _homeChartMetric = "temp";
let _clockInterval = null;

function fmtTemp(cVal) {
  if (cVal == null || Number.isNaN(Number(cVal))) return "—";
  const c = Number(cVal);
  return _homeTempUnit === "F" ? Math.round((c * 9) / 5 + 32) : Math.round(c);
}

function setHomeTempUnit(unit) {
  _homeTempUnit = unit === "F" ? "F" : "C";
  const cBtn = document.getElementById("unit-c-btn");
  const fBtn = document.getElementById("unit-f-btn");
  if (cBtn) cBtn.className = _homeTempUnit === "C" ? "text-white font-bold" : "text-emerald-200/60 hover:text-white transition";
  if (fBtn) fBtn.className = _homeTempUnit === "F" ? "text-white font-bold" : "text-emerald-200/60 hover:text-white transition";
  if (_homeWeatherObj) applyHomeWeather(_homeWeatherObj);
}

function setHomeChartMetric(metric) {
  _homeChartMetric = ["temp", "precip", "wind"].includes(metric) ? metric : "temp";
  ["temp", "precip", "wind"].forEach((m) => {
    const el = document.getElementById(`wtab-${m}`);
    if (!el) return;
    el.className = m === _homeChartMetric
      ? "pb-1.5 -mb-2.5 border-b-2 border-amber-400 text-amber-300 transition"
      : "pb-1.5 -mb-2.5 border-b-2 border-transparent text-emerald-200/70 hover:text-white transition";
  });
  if (_homeWeatherObj) renderHomeHourlyChart(_homeWeatherObj);
}

function computeSeasonLabel(monthIdx, lat) {
  const isSouth = Number(lat) < 0;
  if (!isSouth) {
    if (monthIdx === 11 || monthIdx <= 1) return "Winter (Rabi)";
    if (monthIdx >= 2 && monthIdx <= 4) return "Spring / Summer";
    if (monthIdx >= 5 && monthIdx <= 8) return "Monsoon (Kharif)";
    return "Autumn / Post-Monsoon";
  }
  if (monthIdx === 11 || monthIdx <= 1) return "Summer";
  if (monthIdx >= 2 && monthIdx <= 4) return "Autumn";
  if (monthIdx >= 5 && monthIdx <= 8) return "Winter";
  return "Spring";
}

function updateHomeClockAndSeason() {
  const now = new Date();
  const timeEl = document.getElementById("home-live-time");
  const dateEl = document.getElementById("home-date-str");
  const monthEl = document.getElementById("home-month");
  const seasonEl = document.getElementById("home-season");

  if (timeEl) {
    const dayStr = now.toLocaleDateString([], { weekday: "long" });
    const clockStr = now.toLocaleTimeString([], { hour: "numeric", minute: "2-digit", second: "2-digit" });
    timeEl.textContent = `${dayStr}, ${clockStr}`;
  }
  if (dateEl) {
    dateEl.textContent = now.toLocaleDateString([], { day: "2-digit", month: "short", year: "numeric" });
  }
  if (monthEl) {
    monthEl.textContent = now.toLocaleDateString([], { month: "long" });
  }
  if (seasonEl) {
    seasonEl.textContent = computeSeasonLabel(now.getMonth(), _homeLat);
  }
}

function buildGlossyWeatherSvg(conditionText, isDay, sizeClass = "w-16 h-16", uidPrefix = "gw") {
  const c = String(conditionText || "").toLowerCase();
  const idSun = `${uidPrefix}_sun`;
  const idMoon = `${uidPrefix}_moon`;
  const idCloud = `${uidPrefix}_cloud`;

  const defs = `
    <defs>
      <radialGradient id="${idSun}" cx="35%" cy="35%" r="70%">
        <stop offset="0%" stop-color="#fde047"/>
        <stop offset="65%" stop-color="#f59e0b"/>
        <stop offset="100%" stop-color="#d97706"/>
      </radialGradient>
      <linearGradient id="${idMoon}" x1="0" y1="0" x2="1" y2="1">
        <stop offset="0%" stop-color="#60a5fa"/>
        <stop offset="55%" stop-color="#2563eb"/>
        <stop offset="100%" stop-color="#1d4ed8"/>
      </linearGradient>
      <linearGradient id="${idCloud}" x1="0" y1="0" x2="0" y2="1">
        <stop offset="0%" stop-color="#ffffff"/>
        <stop offset="70%" stop-color="#e2e8f0"/>
        <stop offset="100%" stop-color="#94a3b8"/>
      </linearGradient>
    </defs>`;

  const moonShape = `
    <g class="float-slow">
      <path d="M36 12a17 17 0 1 0 18 22 14 14 0 0 1-18-22z" fill="url(#${idMoon})"/>
    </g>`;

  const sunShape = (cx, cy, r) => `
    <g transform="translate(${cx}, ${cy})" class="spin-sun">
      <circle cx="0" cy="0" r="${r + 5}" fill="#f59e0b" opacity="0.22"/>
      <circle cx="0" cy="0" r="${r}" fill="url(#${idSun})"/>
      <line x1="0" y1="${-r - 6}" x2="0" y2="${-r - 2}" stroke="#fde047" stroke-width="2.4" stroke-linecap="round"/>
      <line x1="0" y1="${r + 2}" x2="0" y2="${r + 6}" stroke="#fde047" stroke-width="2.4" stroke-linecap="round"/>
      <line x1="${-r - 6}" y1="0" x2="${-r - 2}" y2="0" stroke="#fde047" stroke-width="2.4" stroke-linecap="round"/>
      <line x1="${r + 2}" y1="0" x2="${r + 6}" y2="0" stroke="#fde047" stroke-width="2.4" stroke-linecap="round"/>
    </g>`;

  const glossyCloud = (yOff = 0) => `
    <g class="float-slow" transform="translate(0, ${yOff})">
      <path d="M16 46h32a10 10 0 0 0 1-20 14 14 0 0 0-27-3A11 11 0 0 0 16 46z" fill="url(#${idCloud})"/>
    </g>`;

  if (c.includes("thunder") || c.includes("storm")) {
    return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}${glossyCloud(-6)}
      <polygon points="33,36 25,48 31,48 28,58 41,44 34,44" fill="#facc15" class="weather-bolt"/>
      <line x1="20" y1="42" x2="18" y2="50" stroke="#38bdf8" stroke-width="2.5" stroke-linecap="round" class="weather-drop-1"/>
      <line x1="44" y1="42" x2="42" y2="50" stroke="#38bdf8" stroke-width="2.5" stroke-linecap="round" class="weather-drop-2"/>
    </svg>`;
  }
  if (c.includes("rain") || c.includes("drizzle") || c.includes("shower")) {
    return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}${glossyCloud(-6)}
      <line x1="21" y1="42" x2="18" y2="52" stroke="#38bdf8" stroke-width="2.8" stroke-linecap="round" class="weather-drop-1"/>
      <line x1="32" y1="42" x2="29" y2="52" stroke="#7dd3fc" stroke-width="2.8" stroke-linecap="round" class="weather-drop-2"/>
      <line x1="43" y1="42" x2="40" y2="52" stroke="#38bdf8" stroke-width="2.8" stroke-linecap="round" class="weather-drop-3"/>
    </svg>`;
  }
  if (c.includes("fog")) {
    return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}${glossyCloud(-8)}
      <line x1="14" y1="44" x2="50" y2="44" stroke="#94a3b8" stroke-width="3" stroke-linecap="round" class="weather-fog"/>
      <line x1="18" y1="51" x2="46" y2="51" stroke="#cbd5e1" stroke-width="3" stroke-linecap="round" class="weather-fog"/>
    </svg>`;
  }
  if (c.includes("partly") || c.includes("mainly") || c.includes("cloud") || c.includes("overcast")) {
    if (!isDay) {
      return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}
        <g transform="translate(-8, -3) scale(0.9)">${moonShape}</g>
        ${glossyCloud(3)}
      </svg>`;
    }
    return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}
      ${sunShape(42, 22, 11)}
      ${glossyCloud(3)}
    </svg>`;
  }
  if (!isDay) {
    return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}
      ${moonShape}
      <circle cx="48" cy="18" r="1.8" fill="#bae6fd" class="animate-pulse"/>
      <circle cx="15" cy="22" r="1.4" fill="#e0f2fe" class="animate-pulse"/>
    </svg>`;
  }
  return `<svg viewBox="0 0 64 64" class="${sizeClass}">${defs}${sunShape(32, 32, 16)}</svg>`;
}

function renderHomeHourlyChart(w) {
  const svg = document.getElementById("home-hourly-svg");
  if (!svg) return;
  const pts = Array.isArray(w.hourly) ? w.hourly : [];
  if (pts.length < 2) {
    svg.innerHTML = `<text x="320" y="55" text-anchor="middle" fill="#a7f3d0" font-size="12">Hourly trend available on live forecast update</text>`;
    return;
  }

  const vals = pts.map((p) => {
    if (_homeChartMetric === "precip") return Number(p.rain_prob_pct ?? 0);
    if (_homeChartMetric === "wind") return Number(p.wind_kmh ?? 0);
    return Number(fmtTemp(p.temp_c ?? 20));
  });
  const minV = Math.min(...vals);
  const maxV = Math.max(...vals);
  const span = Math.max(1, maxV - minV);
  const stroke = _homeChartMetric === "precip" ? "#38bdf8" : (_homeChartMetric === "wind" ? "#34d399" : "#facc15");
  const fillCol = _homeChartMetric === "precip" ? "rgba(56,189,248,0.18)" : (_homeChartMetric === "wind" ? "rgba(52,211,153,0.18)" : "rgba(250,204,21,0.18)");
  const unitSuffix = _homeChartMetric === "precip" ? "%" : (_homeChartMetric === "wind" ? "" : "°");

  const coords = vals.map((v, idx) => {
    const x = 42 + (idx * (640 - 84)) / Math.max(1, vals.length - 1);
    const y = 66 - ((v - minV) / span) * 34;
    return { x, y, v, time: pts[idx].time };
  });

  const linePath = coords.map((c, i) => `${i === 0 ? "M" : "L"}${c.x.toFixed(1)},${c.y.toFixed(1)}`).join(" ");
  const areaPath = `${linePath} L${coords[coords.length - 1].x.toFixed(1)},78 L${coords[0].x.toFixed(1)},78 Z`;

  const labelsSvg = coords.map((c) => {
    const hrNum = parseInt(String(c.time || "").slice(11, 13), 10);
    const hrLabel = Number.isNaN(hrNum) ? "" : `${hrNum % 12 || 12} ${hrNum >= 12 ? "PM" : "AM"}`;
    return `
      <text x="${c.x.toFixed(1)}" y="${(c.y - 9).toFixed(1)}" text-anchor="middle" fill="#e2e8f0" font-size="11" font-weight="600">${Math.round(c.v)}${unitSuffix}</text>
      <text x="${c.x.toFixed(1)}" y="97" text-anchor="middle" fill="#94a3b8" font-size="10">${hrLabel}</text>
    `;
  }).join("");

  svg.innerHTML = `
    <path d="${areaPath}" fill="${fillCol}"/>
    <path d="${linePath}" fill="none" stroke="${stroke}" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round"/>
    ${labelsSvg}
  `;
}

function applyHomeWeather(w, badgeText, noteText) {
  _homeWeatherObj = w;
  _homeLat = Number(w.latitude ?? 28.6139);
  updateHomeClockAndSeason();

  const hr = new Date().getHours();
  const isDay = (w.current && w.current.is_day !== undefined) ? Boolean(w.current.is_day) : (hr >= 6 && hr < 18);
  const cond = (w.current && w.current.condition) || "Fair Conditions";

  const animBox = document.getElementById("home-weather-anim");
  if (animBox) animBox.innerHTML = buildGlossyWeatherSvg(cond, isDay, "w-20 h-20", "hero");

  const tempEl = document.getElementById("home-weather-temp");
  const condEl = document.getElementById("home-weather-cond");
  const locEl = document.getElementById("home-weather-loc");
  const badgeEl = document.getElementById("home-weather-badge");
  const pEl = document.getElementById("home-w-precip");
  const hEl = document.getElementById("home-w-hum");
  const windEl = document.getElementById("home-w-wind");
  const et0El = document.getElementById("home-w-et0");

  if (tempEl) tempEl.textContent = fmtTemp(w.current?.temperature_c);
  if (condEl) condEl.textContent = noteText ? `${cond} (${noteText})` : cond;
  if (locEl) locEl.textContent = `${w.location} (${Number(w.latitude).toFixed(2)}, ${Number(w.longitude).toFixed(2)})`;
  if (badgeEl && badgeText) badgeEl.textContent = badgeText;
  if (pEl) pEl.textContent = `${w.agronomy?.rain_probability_pct ?? 0}%`;
  if (hEl) hEl.textContent = `${w.current?.humidity_pct ?? "—"}%`;
  if (windEl) windEl.textContent = w.current?.wind_kmh != null ? `${Math.round(w.current.wind_kmh)} km/h` : "—";
  if (et0El) et0El.textContent = `${Number(w.agronomy?.et0_mm || 4.5).toFixed(1)} mm/d`;

  renderHomeHourlyChart(w);

  const strip = document.getElementById("home-forecast-strip");
  if (strip && Array.isArray(w.forecast)) {
    strip.innerHTML = w.forecast.slice(0, 7).map((d, idx) => {
      const dayDate = new Date(`${d.date}T12:00:00`);
      const dayName = Number.isNaN(dayDate.getTime()) ? d.date : dayDate.toLocaleDateString([], { weekday: "short" });
      const iconSvg = buildGlossyWeatherSvg(d.condition, idx === 0 ? isDay : true, "w-9 h-9 mx-auto", `day${idx}`);
      return `
        <div class="p-2.5 rounded-2xl ${idx === 0 ? "bg-white/15 border border-emerald-400/40" : "bg-white/5 border border-white/10"}">
          <span class="text-xs font-semibold text-emerald-100 block">${dayName}</span>
          <div class="my-1">${iconSvg}</div>
          <div class="text-xs font-bold text-white">
            <span>${fmtTemp(d.temp_max)}°</span>
            <span class="text-emerald-200/60 ml-1">${fmtTemp(d.temp_min)}°</span>
          </div>
        </div>`;
    }).join("");
  }
}

const BROWSER_WMO_LABELS = {
  0: ["Clear Sky", "☀️"], 1: ["Mainly Clear", "🌤️"], 2: ["Partly Cloudy", "⛅"], 3: ["Overcast", "☁️"],
  45: ["Foggy", "🌫️"], 48: ["Depositing Rime Fog", "🌫️"], 51: ["Light Drizzle", "🌦️"], 53: ["Moderate Drizzle", "🌦️"],
  55: ["Dense Drizzle", "🌧️"], 61: ["Slight Rain", "🌧️"], 63: ["Moderate Rain", "🌧️"], 65: ["Heavy Rain", "⛈️"],
  80: ["Rain Showers", "🌦️"], 81: ["Moderate Showers", "🌧️"], 82: ["Violent Showers", "⛈️"], 95: ["Thunderstorm", "⛈️"]
};

async function fetchBrowserOpenMeteoWeather(queryObj = null) {
  let lat = 28.6139;
  let lon = 77.2090;
  let locationLabel = "Default Farm Location";

  if (queryObj && queryObj.city) {
    const gRes = await fetch(`https://geocoding-api.open-meteo.com/v1/search?name=${encodeURIComponent(queryObj.city)}&count=1&language=en&format=json`);
    const gData = await gRes.json();
    const first = (gData.results || [])[0];
    if (!first) throw new Error(`City '${queryObj.city}' not found`);
    lat = Number(first.latitude);
    lon = Number(first.longitude);
    locationLabel = [first.name, first.admin1, first.country].filter(Boolean).join(", ");
  } else if (queryObj && queryObj.lat != null && queryObj.lon != null) {
    lat = Number(queryObj.lat);
    lon = Number(queryObj.lon);
    locationLabel = "Your GPS Location";
    try {
      const rRes = await fetch(`https://api.bigdatacloud.net/data/reverse-geocode-client?latitude=${lat.toFixed(4)}&longitude=${lon.toFixed(4)}&localityLanguage=en`);
      if (rRes.ok) {
        const rData = await rRes.json();
        const label = [rData.city || rData.locality, rData.principalSubdivision, rData.countryName].filter(Boolean).join(", ");
        if (label) locationLabel = label;
      }
    } catch (_) {}
  } else {
    try {
      const ipRes = await fetch("https://ipwho.is/");
      if (ipRes.ok) {
        const ipData = await ipRes.json();
        if (ipData && ipData.success !== false && ipData.latitude != null) {
          lat = Number(ipData.latitude);
          lon = Number(ipData.longitude);
          locationLabel = [ipData.city, ipData.region, ipData.country].filter(Boolean).join(", ") || "Detected Region";
        }
      }
    } catch (_) {}
  }

  const omParams = new URLSearchParams({
    latitude: lat.toFixed(4),
    longitude: lon.toFixed(4),
    current: "temperature_2m,relative_humidity_2m,is_day,precipitation,rain,weather_code,wind_speed_10m,shortwave_radiation",
    hourly: "temperature_2m,precipitation_probability,wind_speed_10m",
    daily: "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,et0_fao_evapotranspiration",
    forecast_days: "7",
    timezone: "auto"
  });
  const omRes = await fetch(`https://api.open-meteo.com/v1/forecast?${omParams.toString()}`);
  if (!omRes.ok) throw new Error("Open-Meteo unavailable");
  const raw = await omRes.json();

  const curr = raw.current || {};
  const daily = raw.daily || {};
  const hourly = raw.hourly || {};
  const dates = daily.time || [];
  const codes = daily.weather_code || [];
  const tmax = daily.temperature_2m_max || [];
  const tmin = daily.temperature_2m_min || [];
  const rainSum = daily.precipitation_sum || [];
  const rainProb = daily.precipitation_probability_max || [];
  const et0List = daily.et0_fao_evapotranspiration || [];

  const wmoCode = Number(curr.weather_code || 0);
  const [condLabel, condIcon] = BROWSER_WMO_LABELS[wmoCode] || ["Fair Conditions", "🌤️"];
  const hTimes = hourly.time || [];
  const hTemps = hourly.temperature_2m || [];
  const hProbs = hourly.precipitation_probability || [];
  const hWinds = hourly.wind_speed_10m || [];
  const currPrefix = String(curr.time || "").slice(0, 13);
  let startIdx = currPrefix ? hTimes.findIndex((t) => t >= currPrefix) : 0;
  if (startIdx < 0) startIdx = 0;

  const hourlyPoints = [];
  for (let i = startIdx; i < Math.min(hTimes.length, startIdx + 24); i += 3) {
    hourlyPoints.push({
      time: hTimes[i],
      temp_c: hTemps[i] != null ? Math.round(Number(hTemps[i]) * 10) / 10 : null,
      rain_prob_pct: Number(hProbs[i] || 0),
      wind_kmh: Math.round(Number(hWinds[i] || 0) * 10) / 10
    });
  }

  const forecastDays = dates.slice(0, 7).map((dt, idx) => {
    const [dl, di] = BROWSER_WMO_LABELS[Number(codes[idx] || 0)] || ["Fair", "🌤️"];
    return {
      date: dt,
      condition: dl,
      icon: di,
      temp_max: tmax[idx],
      temp_min: tmin[idx],
      rain_mm: Math.round(Number(rainSum[idx] || 0) * 10) / 10,
      rain_prob_pct: Number(rainProb[idx] || 0),
      et0_mm: Math.round(Number(et0List[idx] || 4.5) * 100) / 100
    };
  });

  const todayRain = forecastDays[0]?.rain_mm ?? Number(curr.precipitation || 0);
  const todayEt0 = forecastDays[0]?.et0_mm ?? 4.5;
  const solarWm2 = Number(curr.shortwave_radiation || 400);
  return {
    provider: "Open-Meteo Direct (Zero-Dependency)",
    location: locationLabel,
    latitude: Math.round(lat * 10000) / 10000,
    longitude: Math.round(lon * 10000) / 10000,
    current: {
      temperature_c: curr.temperature_2m,
      humidity_pct: curr.relative_humidity_2m,
      is_day: Boolean(curr.is_day ?? 1),
      precipitation_mm: curr.precipitation ?? 0,
      wind_kmh: curr.wind_speed_10m,
      shortwave_wm2: solarWm2,
      solar_radiation_mj: Math.round(Math.max(4, Math.min(32, solarWm2 * 0.045)) * 10) / 10,
      condition: condLabel,
      icon: condIcon
    },
    agronomy: {
      forecast_rain_mm: todayRain,
      et0_mm: todayEt0,
      rain_probability_pct: forecastDays[0]?.rain_prob_pct ?? 0,
      skip_irrigation_hint: todayRain >= 5.0 || (forecastDays[0]?.rain_prob_pct ?? 0) >= 70
    },
    hourly: hourlyPoints,
    forecast: forecastDays
  };
}

window.fetchBrowserOpenMeteoWeather = fetchBrowserOpenMeteoWeather;

async function fetchHomeWeather(queryObj = null) {
  let params = "";
  let isDefaultQuery = true;
  if (queryObj && queryObj.city) {
    params = `?city=${encodeURIComponent(queryObj.city)}`;
    isDefaultQuery = false;
  } else if (queryObj && queryObj.lat != null && queryObj.lon != null) {
    params = `?lat=${encodeURIComponent(queryObj.lat)}&lon=${encodeURIComponent(queryObj.lon)}`;
    isDefaultQuery = false;
  } else if (queryObj && queryObj.auto) {
    params = "?auto=1";
  }

  let w = null;
  if (window.location.protocol.startsWith("http")) {
    try {
      const res = await fetch(`/api/weather${params}`);
      if (res.ok) {
        const data = await res.json();
        if (data && data.status === "ok" && data.weather) w = data.weather;
      }
    } catch (_) {}
  }

  try {
    if (!w) {
      w = await fetchBrowserOpenMeteoWeather(queryObj);
    }
    try { localStorage.setItem(HOME_WEATHER_CACHE, JSON.stringify({ w, savedAt: Date.now() })); } catch (_) {}
    applyHomeWeather(w, w.stale ? "Offline" : (w.cached ? "Cached" : "Live"), w.stale ? "saved copy" : "");
  } catch (err) {
    let saved = null;
    try { saved = JSON.parse(localStorage.getItem(HOME_WEATHER_CACHE) || "null"); } catch (_) {}
    const age = saved ? Date.now() - saved.savedAt : Infinity;
    if (saved && saved.w && (isDefaultQuery || queryObj?.lat != null) && age <= HOME_MAX_OFFLINE_AGE_MS) {
      applyHomeWeather(saved.w, "Offline", `saved ${Math.max(1, Math.round(age / 60000))} min ago`);
    } else {
      const animBox = document.getElementById("home-weather-anim");
      if (animBox) animBox.innerHTML = buildGlossyWeatherSvg("Cloudy", new Date().getHours() >= 6 && new Date().getHours() < 18, "w-20 h-20", "hero");
      const tempEl = document.getElementById("home-weather-temp");
      const condEl = document.getElementById("home-weather-cond");
      const locEl = document.getElementById("home-weather-loc");
      const badgeEl = document.getElementById("home-weather-badge");
      if (tempEl) tempEl.textContent = "—";
      if (condEl) condEl.textContent = "Weather Offline — local clock & season active";
      if (locEl) locEl.textContent = queryObj?.city ? `City '${queryObj.city}' unavailable` : "Internet required for live weather";
      if (badgeEl) badgeEl.textContent = "Offline";
    }
  }
}

function detectHomeLocation() {
  const locEl = document.getElementById("home-weather-loc");
  if (!navigator.geolocation) {
    if (locEl) locEl.textContent = "Browser GPS unsupported — detecting region via network...";
    fetchHomeWeather({ auto: true });
    return;
  }
  if (!window.isSecureContext) {
    if (locEl) locEl.textContent = "GPS needs localhost/HTTPS — detecting region via network...";
    fetchHomeWeather({ auto: true });
    return;
  }
  if (locEl) locEl.textContent = "Getting GPS location...";
  navigator.geolocation.getCurrentPosition(
    (pos) => {
      const coords = {
        lat: Number(pos.coords.latitude.toFixed(4)),
        lon: Number(pos.coords.longitude.toFixed(4))
      };
      try { localStorage.setItem(HOME_LOC_STORAGE, JSON.stringify(coords)); } catch (_) {}
      fetchHomeWeather(coords);
    },
    (err) => {
      const reason = err && err.code === 1
        ? "GPS blocked by browser — falling back to network location"
        : "OS GPS unavailable — falling back to network location";
      if (locEl) locEl.textContent = reason;
      fetchHomeWeather({ auto: true });
    },
    { enableHighAccuracy: false, timeout: 15000, maximumAge: 600000 }
  );
}

function handleHomeWeatherSearch(event) {
  event.preventDefault();
  const inp = document.getElementById("home-weather-city-input");
  const city = inp ? inp.value.trim() : "";
  if (!city) {
    try { localStorage.removeItem(HOME_LOC_STORAGE); } catch (_) {}
    fetchHomeWeather({ auto: true });
    return;
  }
  try { localStorage.setItem(HOME_LOC_STORAGE, JSON.stringify({ city })); } catch (_) {}
  fetchHomeWeather({ city });
}

function initWeatherWidget() {
  if (!document.getElementById("home-weather-section")) return;
  const hr = new Date().getHours();
  const animBox = document.getElementById("home-weather-anim");
  if (animBox) animBox.innerHTML = buildGlossyWeatherSvg("Partly Cloudy", hr >= 6 && hr < 18, "w-20 h-20", "hero");

  let savedLoc = null;
  try { savedLoc = JSON.parse(localStorage.getItem(HOME_LOC_STORAGE) || "null"); } catch (_) {}
  if (savedLoc && savedLoc.lat != null) _homeLat = Number(savedLoc.lat);

  updateHomeClockAndSeason();
  if (_clockInterval) clearInterval(_clockInterval);
  _clockInterval = setInterval(updateHomeClockAndSeason, 1000);

  if (savedLoc) {
    fetchHomeWeather(savedLoc);
  } else {
    fetchHomeWeather({ auto: true });
    if (window.isSecureContext && navigator.permissions && navigator.geolocation) {
      navigator.permissions.query({ name: "geolocation" }).then((perm) => {
        if (perm.state === "granted") detectHomeLocation();
      }).catch(() => {});
    }
  }
}

document.addEventListener("DOMContentLoaded", initWeatherWidget);
