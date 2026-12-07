"""Free Open-Meteo REST Weather & ET0 integration (no API key required)."""

import json
import math
import time
import urllib.error
import urllib.parse
import urllib.request

from flask import Blueprint, jsonify, request

from backend.config import DEFAULT_WEATHER_LAT, DEFAULT_WEATHER_LON
from backend.database import get_db

weather_bp = Blueprint("weather", __name__)

CACHE_TTL_SECONDS = 900  # 15 minutes

WMO_WEATHER_LABELS = {
    0: ("Clear Sky", "☀️"),
    1: ("Mainly Clear", "🌤️"),
    2: ("Partly Cloudy", "⛅"),
    3: ("Overcast", "☁️"),
    45: ("Foggy", "🌫️"),
    48: ("Depositing Rime Fog", "🌫️"),
    51: ("Light Drizzle", "🌦️"),
    53: ("Moderate Drizzle", "🌦️"),
    55: ("Dense Drizzle", "🌧️"),
    61: ("Slight Rain", "🌧️"),
    63: ("Moderate Rain", "🌧️"),
    65: ("Heavy Rain", "⛈️"),
    80: ("Rain Showers", "🌦️"),
    81: ("Moderate Showers", "🌧️"),
    82: ("Violent Showers", "⛈️"),
    95: ("Thunderstorm", "⛈️"),
}


def _geocode_city(city: str):
    q = urllib.parse.urlencode({"name": city, "count": 1, "language": "en", "format": "json"})
    url = f"https://geocoding-api.open-meteo.com/v1/search?{q}"
    with urllib.request.urlopen(urllib.request.Request(url), timeout=8) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    results = data.get("results") or []
    if not results:
        raise ValueError(f"Location '{city}' not found")
    first = results[0]
    label_parts = [first.get("name"), first.get("admin1"), first.get("country")]
    label = ", ".join(p for p in label_parts if p)
    return float(first["latitude"]), float(first["longitude"]), label


def _reverse_geocode(lat: float, lon: float) -> str | None:
    """Resolve GPS coordinates to a readable city/region name via free keyless BigDataCloud API."""
    try:
        q = urllib.parse.urlencode({"latitude": f"{lat:.4f}", "longitude": f"{lon:.4f}", "localityLanguage": "en"})
        url = f"https://api.bigdatacloud.net/data/reverse-geocode-client?{q}"
        with urllib.request.urlopen(urllib.request.Request(url), timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        parts = [data.get("city") or data.get("locality"), data.get("principalSubdivision"), data.get("countryName")]
        label = ", ".join(p for p in parts if p)
        return label or None
    except Exception:
        return None


def _ip_geolocate() -> tuple[float, float, str] | None:
    """Approximate city/coords fallback via free keyless ipwho.is when browser GPS fails on desktop."""
    try:
        with urllib.request.urlopen(urllib.request.Request("https://ipwho.is/"), timeout=4) as resp:
            data = json.loads(resp.read().decode("utf-8"))
        if not data.get("success", True):
            return None
        lat = float(data["latitude"])
        lon = float(data["longitude"])
        parts = [data.get("city"), data.get("region"), data.get("country")]
        label = ", ".join(p for p in parts if p) or "Detected Region"
        return lat, lon, label
    except Exception:
        return None


def _fetch_open_meteo(lat: float, lon: float) -> dict:
    params = urllib.parse.urlencode({
        "latitude": f"{lat:.4f}",
        "longitude": f"{lon:.4f}",
        "current": "temperature_2m,relative_humidity_2m,is_day,precipitation,rain,weather_code,wind_speed_10m,shortwave_radiation",
        "hourly": "temperature_2m,precipitation_probability,wind_speed_10m",
        "daily": "weather_code,temperature_2m_max,temperature_2m_min,precipitation_sum,precipitation_probability_max,et0_fao_evapotranspiration",
        "forecast_days": 7,
        "timezone": "auto",
    })
    url = f"https://api.open-meteo.com/v1/forecast?{params}"
    with urllib.request.urlopen(urllib.request.Request(url), timeout=10) as resp:
        return json.loads(resp.read().decode("utf-8"))


def _format_weather_payload(raw: dict, lat: float, lon: float, location_label: str) -> dict:
    curr = raw.get("current") or {}
    daily = raw.get("daily") or {}
    dates = daily.get("time") or []
    codes = daily.get("weather_code") or []
    tmax = daily.get("temperature_2m_max") or []
    tmin = daily.get("temperature_2m_min") or []
    rain_sum = daily.get("precipitation_sum") or []
    rain_prob = daily.get("precipitation_probability_max") or []
    et0_list = daily.get("et0_fao_evapotranspiration") or []

    wmo_code = int(curr.get("weather_code") or 0)
    cond_label, cond_icon = WMO_WEATHER_LABELS.get(wmo_code, ("Fair Conditions", "🌤️"))
    is_day = bool(curr.get("is_day", 1))

    # Extract up to 8 upcoming 3-hour slots for the Google Weather style curve
    hourly = raw.get("hourly") or {}
    h_times = hourly.get("time") or []
    h_temps = hourly.get("temperature_2m") or []
    h_probs = hourly.get("precipitation_probability") or []
    h_winds = hourly.get("wind_speed_10m") or []
    curr_time_str = str(curr.get("time") or "")
    start_idx = 0
    if curr_time_str and h_times:
        for i, ht in enumerate(h_times):
            if ht >= curr_time_str[:13]:
                start_idx = i
                break
    hourly_points = []
    for idx in range(start_idx, min(len(h_times), start_idx + 24), 3):
        hourly_points.append({
            "time": h_times[idx],
            "temp_c": round(float(h_temps[idx]), 1) if idx < len(h_temps) and h_temps[idx] is not None else None,
            "rain_prob_pct": int(h_probs[idx] or 0) if idx < len(h_probs) and h_probs[idx] is not None else 0,
            "wind_kmh": round(float(h_winds[idx] or 0.0), 1) if idx < len(h_winds) and h_winds[idx] is not None else 0.0,
        })

    forecast_days = []
    for idx, dt in enumerate(dates[:7]):
        c = int(codes[idx]) if idx < len(codes) and codes[idx] is not None else 0
        dl, di = WMO_WEATHER_LABELS.get(c, ("Fair", "🌤️"))
        forecast_days.append({
            "date": dt,
            "condition": dl,
            "icon": di,
            "temp_max": tmax[idx] if idx < len(tmax) else None,
            "temp_min": tmin[idx] if idx < len(tmin) else None,
            "rain_mm": round(float(rain_sum[idx] or 0.0), 1) if idx < len(rain_sum) else 0.0,
            "rain_prob_pct": int(rain_prob[idx] or 0) if idx < len(rain_prob) else 0,
            "et0_mm": round(float(et0_list[idx] or 0.0), 2) if idx < len(et0_list) else 4.5,
        })

    today_rain = forecast_days[0]["rain_mm"] if forecast_days else float(curr.get("precipitation") or 0.0)
    today_et0 = forecast_days[0]["et0_mm"] if forecast_days else 4.5
    solar_wm2 = float(curr.get("shortwave_radiation") or 400.0)
    solar_mj = round(max(4.0, min(32.0, solar_wm2 * 0.045)), 1)

    return {
        "provider": "Open-Meteo (Free Open API)",
        "location": location_label,
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "current": {
            "temperature_c": curr.get("temperature_2m"),
            "humidity_pct": curr.get("relative_humidity_2m"),
            "is_day": is_day,
            "precipitation_mm": curr.get("precipitation", 0.0),
            "wind_kmh": curr.get("wind_speed_10m"),
            "shortwave_wm2": solar_wm2,
            "solar_radiation_mj": solar_mj,
            "condition": cond_label,
            "icon": cond_icon,
        },
        "agronomy": {
            "forecast_rain_mm": today_rain,
            "et0_mm": today_et0,
            "rain_probability_pct": forecast_days[0]["rain_prob_pct"] if forecast_days else 0,
            "skip_irrigation_hint": today_rain >= 5.0 or (forecast_days[0]["rain_prob_pct"] >= 70 if forecast_days else False),
        },
        "hourly": hourly_points,
        "forecast": forecast_days,
    }


@weather_bp.route("", methods=["GET"])
@weather_bp.route("/", methods=["GET"])
def get_weather():
    city = (request.args.get("city") or "").strip()
    has_explicit_coords = "lat" in request.args and "lon" in request.args
    auto_ip = request.args.get("auto", "").lower() in ("1", "true")
    location_label = city or ("Your GPS Location" if has_explicit_coords else "Default Farm Location")

    try:
        if city:
            lat, lon, location_label = _geocode_city(city)
        elif has_explicit_coords:
            lat = float(request.args["lat"])
            lon = float(request.args["lon"])
            if not (math.isfinite(lat) and math.isfinite(lon) and -90 <= lat <= 90 and -180 <= lon <= 180):
                return jsonify({"status": "error", "message": "Invalid latitude/longitude"}), 400
        elif auto_ip:
            ip_loc = _ip_geolocate()
            if ip_loc:
                lat, lon, location_label = ip_loc
            else:
                lat, lon = DEFAULT_WEATHER_LAT, DEFAULT_WEATHER_LON
        else:
            lat, lon = DEFAULT_WEATHER_LAT, DEFAULT_WEATHER_LON
    except ValueError as exc:
        return jsonify({"status": "error", "message": str(exc)}), 404
    except (urllib.error.URLError, TimeoutError) as exc:
        return jsonify({
            "status": "error",
            "offline": True,
            "message": f"City lookup failed (no internet?): {exc}",
        }), 503

    cache_key = f"{lat:.2f},{lon:.2f}"
    now_ts = int(time.time())
    with get_db() as conn:
        cached = conn.execute(
            "SELECT payload_json, fetched_at FROM weather_cache WHERE cache_key = ?",
            (cache_key,),
        ).fetchone()
        if cached and (now_ts - int(cached["fetched_at"])) < CACHE_TTL_SECONDS:
            payload = json.loads(cached["payload_json"])
            if city:
                payload["location"] = location_label
            payload["cached"] = True
            return jsonify({"status": "ok", "weather": payload})

    try:
        raw = _fetch_open_meteo(lat, lon)
        if has_explicit_coords and not city:
            rev = _reverse_geocode(lat, lon)
            if rev:
                location_label = rev
        weather_data = _format_weather_payload(raw, lat, lon, location_label)
        with get_db() as conn:
            conn.execute(
                """
                INSERT INTO weather_cache (cache_key, lat, lon, payload_json, fetched_at)
                VALUES (?, ?, ?, ?, ?)
                ON CONFLICT(cache_key) DO UPDATE SET
                    lat = excluded.lat,
                    lon = excluded.lon,
                    payload_json = excluded.payload_json,
                    fetched_at = excluded.fetched_at
                """,
                (cache_key, lat, lon, json.dumps(weather_data), now_ts),
            )
        weather_data["cached"] = False
        return jsonify({"status": "ok", "weather": weather_data})
    except (urllib.error.URLError, TimeoutError, ValueError) as exc:
        if cached:
            payload = json.loads(cached["payload_json"])
            payload["cached"] = True
            payload["stale"] = True
            return jsonify({"status": "ok", "weather": payload})
        return jsonify({
            "status": "error",
            "offline": True,
            "message": "Weather service unreachable (no internet or Open-Meteo is down). "
                       f"Details: {exc}",
        }), 503
