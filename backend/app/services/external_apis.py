"""Real-time environmental telemetry clients for Open-Meteo, OpenAQ v3, CPCB (data.gov.in), and NASA FIRMS.

Distinguishes strictly between:
- station_observation: Physical ground station sensors (OpenAQ v3, CPCB data.gov.in)
- modeled_analysis: Gridded modeled atmospheric analysis (Open-Meteo current/past)
- modeled_forecast: Gridded modeled future forecast (Open-Meteo future hours)
- satellite_detection: Satellite thermal fire anomalies (NASA FIRMS)
- simulated_demo: Synthetic demonstration data (handled in demo_service.py)

Never fabricates live measurements when an API is unconfigured, rate-limited, or offline.
"""

import asyncio
import csv
import io
import math
import os
import re
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import EnvironmentalMeasurement, MonitoringStation
from ..utils import haversine_km, pm25_to_us_aqi, to_iso_utc, utc_now
from .cpcb_aqi import compute_cpcb_aqi, compute_cpcb_from_hourly_history
from .data_quality import (
    compute_freshness_status,
    evaluate_environmental_data_quality,
)
from .geo_service import compute_bounding_box, is_coordinates_in_india

_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_FIRMS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

WMO_WEATHER_LABELS: Dict[int, str] = {
    0: "Clear sky",
    1: "Mainly clear",
    2: "Partly cloudy",
    3: "Overcast",
    45: "Fog",
    48: "Depositing rime fog",
    51: "Light drizzle",
    53: "Moderate drizzle",
    55: "Dense drizzle",
    61: "Slight rain",
    63: "Moderate rain",
    65: "Heavy rain",
    71: "Slight snow",
    80: "Rain showers",
    95: "Thunderstorm",
}


def _parse_open_meteo_time(raw_time: Optional[str], utc_offset_seconds: int = 0) -> datetime:
    """Convert Open-Meteo local/UTC ISO string into naive UTC datetime."""
    if not raw_time:
        return utc_now()
    try:
        cleaned = raw_time.replace("Z", "+00:00")
        dt = datetime.fromisoformat(cleaned)
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt - timedelta(seconds=utc_offset_seconds or 0)
    except ValueError:
        return utc_now()


def _parse_iso_utc(raw_time: Optional[str]) -> datetime:
    """Parse ISO-8601 UTC or common CPCB timestamp string safely into naive UTC datetime."""
    if not raw_time:
        return utc_now()
    cleaned = str(raw_time).strip()
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        for fmt in ("%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M"):
            try:
                # CPCB timestamps are typically IST (+05:30)
                dt = datetime.strptime(cleaned, fmt)
                return dt - timedelta(hours=5, minutes=30)
            except ValueError:
                continue
        return utc_now()


def _compute_freshness(measured_at_iso: Optional[str], threshold_minutes: int) -> Dict[str, Any]:
    return compute_freshness_status(measured_at_iso, threshold_minutes)


def _wind_deg_to_cardinal(deg: Optional[float]) -> Optional[str]:
    if deg is None:
        return None
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    idx = int((float(deg) + 22.5) // 45.0) % 8
    return dirs[idx]


async def _get_with_retry(
    client: httpx.AsyncClient,
    url: str,
    params: Optional[Dict[str, Any]] = None,
    headers: Optional[Dict[str, str]] = None,
) -> httpx.Response:
    """Execute HTTP GET with bounded backoff on transient network or 5xx errors (never retries 429/401/403)."""
    settings = get_settings()
    max_retries = max(0, settings.external_api_max_retries)
    backoff = max(0.05, settings.external_api_retry_backoff_seconds)
    last_exc: Optional[Exception] = None
    for attempt in range(max_retries + 1):
        try:
            resp = await client.get(url, params=params, headers=headers)
            if resp.status_code >= 500 and attempt < max_retries:
                await asyncio.sleep(backoff * (attempt + 1))
                continue
            return resp
        except httpx.RequestError as exc:
            last_exc = exc
            if attempt < max_retries:
                await asyncio.sleep(backoff * (attempt + 1))
                continue
            raise
    assert last_exc is not None
    raise last_exc


_FIRMS_PLACEHOLDER_VALUES = {
    "",
    "your_key_here",
    "your_map_key_here",
    "your_nasa_firms_map_key_here",
    "changeme",
    "replace_me",
}

_FIRMS_LIMITATIONS_NOTE = (
    "Satellite infrared hotspots indicate thermal anomalies (~375 m-1 km footprint) "
    "and do not independently confirm open waste burning or structural fire; cloud cover "
    "and satellite overpass windows affect detection."
)


def _resolve_firms_map_key(raw_value: Optional[str]) -> str:
    """Normalize NASA_FIRMS_MAP_KEY and ignore template placeholder strings."""
    cleaned = (raw_value or "").strip().strip('"').strip("'").strip()
    if cleaned.upper().startswith("NASA_FIRMS_MAP_KEY="):
        cleaned = cleaned.split("=", 1)[1].strip().strip('"').strip("'").strip()
    if cleaned.lower() in _FIRMS_PLACEHOLDER_VALUES:
        return ""
    return cleaned


def is_nasa_firms_configured() -> bool:
    """Return True when a non-placeholder NASA_FIRMS_MAP_KEY is available to the backend."""
    settings = get_settings()
    raw = settings.nasa_firms_map_key or os.getenv("NASA_FIRMS_MAP_KEY", "")
    return bool(_resolve_firms_map_key(raw))


def _redact_secrets(text: str) -> str:
    """Scrub API keys and FIRMS URL credentials from error strings before returning or logging."""
    if not text:
        return ""
    settings = get_settings()
    cleaned = text
    for secret in (
        settings.nasa_firms_map_key,
        os.getenv("NASA_FIRMS_MAP_KEY", ""),
        settings.openaq_api_key,
        settings.data_gov_in_api_key,
        settings.google_routes_api_key,
        os.getenv("GOOGLE_ROUTES_API_KEY", ""),
        settings.gemini_api_key,
        settings.openai_api_key,
    ):
        token = _resolve_firms_map_key(secret) if secret == settings.nasa_firms_map_key else (secret or "").strip()
        if len(token) >= 6:
            cleaned = cleaned.replace(token, "[REDACTED]")
        raw_tok = (secret or "").strip()
        if len(raw_tok) >= 6:
            cleaned = cleaned.replace(raw_tok, "[REDACTED]")
    cleaned = re.sub(
        r"(firms\.modaps\.eosdis\.nasa\.gov/api/(?:area|country)/(?:csv|json)/)[^/\s'\"?]+",
        r"\1[REDACTED]",
        cleaned,
        flags=re.IGNORECASE,
    )
    cleaned = re.sub(
        r"(MAP_KEY=)[^&\s'\"]+",
        r"\1[REDACTED]",
        cleaned,
        flags=re.IGNORECASE,
    )
    return cleaned


def _classify_http_error(provider: str, exc: Exception) -> Tuple[str, str]:
    if isinstance(exc, httpx.HTTPStatusError):
        code = exc.response.status_code
        if code == 429:
            return "rate_limited", f"{provider} rate limit reached (HTTP 429). Retry shortly."
        if code in (401, 403):
            return "auth_error", f"{provider} rejected credentials (HTTP {code}). Verify API key."
        return "unavailable", f"{provider} returned HTTP {code}."
    safe_detail = _redact_secrets(f"{type(exc).__name__}: {str(exc)}")
    return "unavailable", f"{provider} request failed: {safe_detail[:160]}"


async def _fetch_open_meteo_weather(
    client: httpx.AsyncClient, lat: float, lon: float
) -> Dict[str, Any]:
    settings = get_settings()
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "current": (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "precipitation,rain,wind_speed_10m,wind_direction_10m,weather_code"
        ),
        "hourly": (
            "temperature_2m,relative_humidity_2m,precipitation,rain,"
            "precipitation_probability,wind_speed_10m,wind_direction_10m"
        ),
        "daily": (
            "temperature_2m_max,temperature_2m_min,precipitation_sum,"
            "rain_sum,wind_speed_10m_max,weather_code"
        ),
        "past_days": 2,
        "forecast_days": 5,
        "timezone": "auto",
    }
    try:
        resp = await _get_with_retry(client, settings.open_meteo_weather_url, params=params)
        resp.raise_for_status()
        payload = resp.json()
        current = payload.get("current") or {}
        units = payload.get("current_units") or {}
        utc_offset = int(payload.get("utc_offset_seconds") or 0)
        measured_at = _parse_open_meteo_time(current.get("time"), utc_offset)
        weather_code = current.get("weather_code")

        hourly_raw = payload.get("hourly") or {}
        hourly_times = hourly_raw.get("time") or []
        temps = hourly_raw.get("temperature_2m") or []
        hums = hourly_raw.get("relative_humidity_2m") or []
        precips = hourly_raw.get("precipitation") or []
        rains = hourly_raw.get("rain") or []
        precip_probs = hourly_raw.get("precipitation_probability") or []
        winds = hourly_raw.get("wind_speed_10m") or []
        wind_dirs = hourly_raw.get("wind_direction_10m") or []

        hourly_history: List[Dict[str, Any]] = []
        hourly_forecast: List[Dict[str, Any]] = []
        now_utc = utc_now()

        for idx, t_str in enumerate(hourly_times):
            dt_utc = _parse_open_meteo_time(t_str, utc_offset)
            point = {
                "timestamp": to_iso_utc(dt_utc),
                "temperature_c": temps[idx] if idx < len(temps) else None,
                "humidity_pct": hums[idx] if idx < len(hums) else None,
                "precipitation_mm": precips[idx] if idx < len(precips) else None,
                "rain_mm": rains[idx] if idx < len(rains) else None,
                "precipitation_probability_pct": (
                    precip_probs[idx] if idx < len(precip_probs) else None
                ),
                "wind_speed_kmh": winds[idx] if idx < len(winds) else None,
                "wind_direction_deg": wind_dirs[idx] if idx < len(wind_dirs) else None,
            }
            if dt_utc <= now_utc + timedelta(minutes=30):
                hourly_history.append({**point, "observation_type": "modeled_analysis"})
            elif dt_utc <= now_utc + timedelta(hours=24):
                hourly_forecast.append({**point, "observation_type": "modeled_forecast"})

        daily_raw = payload.get("daily") or {}
        daily_dates = daily_raw.get("time") or []
        d_tmax = daily_raw.get("temperature_2m_max") or []
        d_tmin = daily_raw.get("temperature_2m_min") or []
        d_psum = daily_raw.get("precipitation_sum") or []
        d_wmax = daily_raw.get("wind_speed_10m_max") or []
        d_codes = daily_raw.get("weather_code") or []
        daily_forecast: List[Dict[str, Any]] = []
        for idx, day_str in enumerate(daily_dates[:5]):
            dc = d_codes[idx] if idx < len(d_codes) else None
            daily_forecast.append(
                {
                    "date": day_str,
                    "temp_max_c": d_tmax[idx] if idx < len(d_tmax) else None,
                    "temp_min_c": d_tmin[idx] if idx < len(d_tmin) else None,
                    "precipitation_sum_mm": d_psum[idx] if idx < len(d_psum) else None,
                    "wind_speed_max_kmh": d_wmax[idx] if idx < len(d_wmax) else None,
                    "weather_condition": WMO_WEATHER_LABELS.get(
                        int(dc) if dc is not None else -1, "Forecast"
                    ),
                    "observation_type": "modeled_forecast",
                }
            )

        precip_24h = round(
            sum(float(p["precipitation_mm"] or 0.0) for p in hourly_history[-24:]), 2
        )
        forecast_precip_24h = round(
            sum(float(p["precipitation_mm"] or 0.0) for p in hourly_forecast[:24]), 2
        )
        wdir = current.get("wind_direction_10m")

        return {
            "status": "available",
            "provider": "Open-Meteo Weather API",
            "observation_type": "modeled_analysis_and_forecast",
            "endpoint": settings.open_meteo_weather_url,
            "is_simulated": False,
            "measured_at": to_iso_utc(measured_at),
            "timezone": payload.get("timezone", "UTC"),
            "elevation_m": payload.get("elevation"),
            "current": {
                "temperature_c": current.get("temperature_2m"),
                "humidity_pct": current.get("relative_humidity_2m"),
                "apparent_temp_c": current.get("apparent_temperature"),
                "precipitation_mm": current.get("precipitation"),
                "rain_mm": current.get("rain"),
                "precip_24h_mm": precip_24h,
                "forecast_precip_24h_mm": forecast_precip_24h,
                "wind_speed_kmh": current.get("wind_speed_10m"),
                "wind_direction_deg": wdir,
                "wind_direction_cardinal": _wind_deg_to_cardinal(wdir),
                "weather_code": weather_code,
                "weather_condition": WMO_WEATHER_LABELS.get(
                    int(weather_code) if weather_code is not None else -1, "Observed"
                ),
            },
            "units": {
                "temperature": units.get("temperature_2m", "°C"),
                "humidity": units.get("relative_humidity_2m", "%"),
                "precipitation": units.get("precipitation", "mm"),
                "wind_speed": units.get("wind_speed_10m", "km/h"),
                "wind_direction": units.get("wind_direction_10m", "°"),
            },
            "hourly_history": hourly_history[-48:],
            "hourly_forecast": hourly_forecast[:24],
            "daily_forecast": daily_forecast,
            "error": None,
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("Open-Meteo Weather", exc)
        return {
            "status": st_code,
            "provider": "Open-Meteo Weather API",
            "observation_type": "modeled_analysis_and_forecast",
            "endpoint": settings.open_meteo_weather_url,
            "is_simulated": False,
            "measured_at": None,
            "current": None,
            "units": {
                "temperature": "°C",
                "humidity": "%",
                "precipitation": "mm",
                "wind_speed": "km/h",
                "wind_direction": "°",
            },
            "hourly_history": [],
            "hourly_forecast": [],
            "daily_forecast": [],
            "error": err_msg,
        }


async def _fetch_open_meteo_air_quality(
    client: httpx.AsyncClient, lat: float, lon: float
) -> Dict[str, Any]:
    settings = get_settings()
    params = {
        "latitude": round(lat, 4),
        "longitude": round(lon, 4),
        "current": (
            "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,"
            "carbon_monoxide,ozone,us_aqi,european_aqi"
        ),
        "hourly": (
            "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,"
            "carbon_monoxide,ozone,us_aqi,european_aqi"
        ),
        "past_days": 2,
        "forecast_days": 2,
        "timezone": "auto",
    }
    try:
        resp = await _get_with_retry(client, settings.open_meteo_air_quality_url, params=params)
        resp.raise_for_status()
        payload = resp.json()
        current = payload.get("current") or {}
        units = payload.get("current_units") or {}
        utc_offset = int(payload.get("utc_offset_seconds") or 0)
        measured_at = _parse_open_meteo_time(current.get("time"), utc_offset)

        hourly_raw = payload.get("hourly") or {}
        hourly_times = hourly_raw.get("time") or []
        pm25_list = hourly_raw.get("pm2_5") or []
        pm10_list = hourly_raw.get("pm10") or []
        no2_list = hourly_raw.get("nitrogen_dioxide") or []
        so2_list = hourly_raw.get("sulphur_dioxide") or []
        co_list = hourly_raw.get("carbon_monoxide") or []
        o3_list = hourly_raw.get("ozone") or []
        us_aqi_list = hourly_raw.get("us_aqi") or []
        eu_aqi_list = hourly_raw.get("european_aqi") or []

        hourly_history: List[Dict[str, Any]] = []
        hourly_forecast: List[Dict[str, Any]] = []
        now_utc = utc_now()

        for idx, t_str in enumerate(hourly_times):
            dt_utc = _parse_open_meteo_time(t_str, utc_offset)
            co_ug = co_list[idx] if idx < len(co_list) else None
            point = {
                "timestamp": to_iso_utc(dt_utc),
                "pm25": pm25_list[idx] if idx < len(pm25_list) else None,
                "pm10": pm10_list[idx] if idx < len(pm10_list) else None,
                "no2": no2_list[idx] if idx < len(no2_list) else None,
                "so2": so2_list[idx] if idx < len(so2_list) else None,
                "co_ug_m3": co_ug,
                "co_mg_m3": round(float(co_ug) / 1000.0, 3) if co_ug is not None else None,
                "o3": o3_list[idx] if idx < len(o3_list) else None,
                "us_aqi": us_aqi_list[idx] if idx < len(us_aqi_list) else None,
                "european_aqi": eu_aqi_list[idx] if idx < len(eu_aqi_list) else None,
            }
            if dt_utc <= now_utc + timedelta(minutes=30):
                hourly_history.append({**point, "observation_type": "modeled_analysis"})
            elif dt_utc <= now_utc + timedelta(hours=24):
                hourly_forecast.append({**point, "observation_type": "modeled_forecast"})

        pm25_val = current.get("pm2_5")
        us_aqi_val = current.get("us_aqi")
        if us_aqi_val is None and pm25_val is not None:
            us_aqi_val = pm25_to_us_aqi(float(pm25_val))

        co_cur_ug = current.get("carbon_monoxide")
        co_cur_mg = round(float(co_cur_ug) / 1000.0, 3) if co_cur_ug is not None else None

        cpcb_modeled = compute_cpcb_from_hourly_history(hourly_history)

        return {
            "status": "available",
            "provider": "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
            "observation_type": "modeled_analysis_and_forecast",
            "endpoint": settings.open_meteo_air_quality_url,
            "is_simulated": False,
            "measured_at": to_iso_utc(measured_at),
            "timezone": payload.get("timezone", "UTC"),
            "current": {
                "pm25": pm25_val,
                "pm10": current.get("pm10"),
                "no2": current.get("nitrogen_dioxide"),
                "so2": current.get("sulphur_dioxide"),
                "co_ug_m3": co_cur_ug,
                "co_mg_m3": co_cur_mg,
                "o3": current.get("ozone"),
                "us_aqi": us_aqi_val,
                "european_aqi": current.get("european_aqi"),
                "cpcb_aqi": cpcb_modeled.get("official_aqi"),
            },
            "cpcb_naqi": cpcb_modeled,
            "units": {
                "pm25": units.get("pm2_5", "µg/m³"),
                "pm10": units.get("pm10", "µg/m³"),
                "no2": units.get("nitrogen_dioxide", "µg/m³"),
                "so2": units.get("sulphur_dioxide", "µg/m³"),
                "co": "mg/m³",
                "o3": units.get("ozone", "µg/m³"),
                "us_aqi": "US AQI",
                "european_aqi": "EAQI",
            },
            "hourly_history": hourly_history[-48:],
            "hourly_forecast": hourly_forecast[:24],
            "error": None,
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("Open-Meteo Air Quality", exc)
        return {
            "status": st_code,
            "provider": "Open-Meteo Air Quality API",
            "observation_type": "modeled_analysis_and_forecast",
            "endpoint": settings.open_meteo_air_quality_url,
            "is_simulated": False,
            "measured_at": None,
            "current": None,
            "cpcb_naqi": compute_cpcb_aqi({}, sample_counts={}),
            "units": {"pm25": "µg/m³", "pm10": "µg/m³", "us_aqi": "US AQI"},
            "hourly_history": [],
            "hourly_forecast": [],
            "error": err_msg,
        }


async def _fetch_openaq_stations(
    client: httpx.AsyncClient, lat: float, lon: float, radius_km: float = 10.0
) -> Dict[str, Any]:
    settings = get_settings()
    openaq_radius_km = min(25.0, max(2.0, float(radius_km or 10.0)))
    radius_m = int(openaq_radius_km * 1000)
    if not settings.openaq_api_key:
        return {
            "status": "unconfigured",
            "provider": "OpenAQ v3 API",
            "observation_type": "station_observation",
            "is_simulated": False,
            "query_radius_km": openaq_radius_km,
            "stations": [],
            "message": (
                "OPENAQ_API_KEY is not configured. Add a free OpenAQ v3 key to .env "
                "to enable ground-level OpenAQ station feeds (including Indian CPCB stations). "
                "Open-Meteo modeled feeds remain active."
            ),
            "error": None,
        }

    headers = {"X-API-Key": settings.openaq_api_key}
    loc_url = f"{settings.openaq_base_url.rstrip('/')}/locations"
    params = {
        "coordinates": f"{round(lat, 4)},{round(lon, 4)}",
        "radius": radius_m,
        "limit": 6,
    }
    try:
        resp = await _get_with_retry(client, loc_url, params=params, headers=headers)
        resp.raise_for_status()
        loc_payload = resp.json()
        raw_locations = loc_payload.get("results") or []
        if not raw_locations:
            return {
                "status": "no_stations_nearby",
                "provider": "OpenAQ v3 API",
                "observation_type": "station_observation",
                "is_simulated": False,
                "query_radius_km": openaq_radius_km,
                "stations": [],
                "message": f"No OpenAQ monitoring stations found within {openaq_radius_km:.0f} km of the selected coordinates.",
                "error": None,
            }

        async def _fetch_latest_for_loc(loc: Dict[str, Any]) -> Dict[str, Any]:
            loc_id = loc.get("id")
            coords = loc.get("coordinates") or {}
            st_lat = float(coords.get("latitude", lat))
            st_lon = float(coords.get("longitude", lon))
            sensor_map: Dict[int, Dict[str, str]] = {}
            for sensor in loc.get("sensors") or []:
                s_id = sensor.get("id")
                param = sensor.get("parameter") or {}
                if s_id is not None:
                    sensor_map[int(s_id)] = {
                        "name": str(param.get("name", "")).lower(),
                        "units": str(param.get("units", "µg/m³")),
                    }

            latest_url = f"{settings.openaq_base_url.rstrip('/')}/locations/{loc_id}/latest"
            readings: Dict[str, Dict[str, Any]] = {}
            latest_ts: Optional[str] = None
            try:
                latest_resp = await client.get(latest_url, params={"limit": 50}, headers=headers)
                if latest_resp.status_code == 200:
                    for item in latest_resp.json().get("results") or []:
                        param_obj = item.get("parameter") or {}
                        param_name = str(param_obj.get("name", "")).lower()
                        units_val = param_obj.get("units")
                        if not param_name and item.get("sensorsId") is not None:
                            mapped = sensor_map.get(int(item["sensorsId"]), {})
                            param_name = mapped.get("name", "")
                            units_val = units_val or mapped.get("units", "µg/m³")
                        if param_name:
                            dt_obj = item.get("datetime") or {}
                            ts = dt_obj.get("utc") or dt_obj.get("local")
                            if ts and (latest_ts is None or str(ts) > latest_ts):
                                latest_ts = str(ts)
                            readings[param_name] = {
                                "value": item.get("value"),
                                "units": units_val or "µg/m³",
                                "datetime": ts,
                            }
            except Exception:
                pass

            pm25_val = readings.get("pm25", {}).get("value")
            pm10_val = readings.get("pm10", {}).get("value")
            no2_val = readings.get("no2", {}).get("value")
            so2_val = readings.get("so2", {}).get("value")
            o3_val = readings.get("o3", {}).get("value")
            co_raw = readings.get("co", {}).get("value")
            co_unit = str(readings.get("co", {}).get("units", "")).lower()
            co_mg = (
                round(float(co_raw) / 1000.0, 3)
                if co_raw is not None and "µg" in co_unit
                else (float(co_raw) if co_raw is not None else None)
            )
            freshness = _compute_freshness(latest_ts, settings.stale_data_threshold_minutes)
            country_obj = loc.get("country") or {}
            provider_obj = loc.get("provider") or {}
            return {
                "external_id": f"openaq-{loc_id}",
                "openaq_id": loc_id,
                "name": loc.get("name") or f"OpenAQ Station #{loc_id}",
                "source": "openaq-v3",
                "observation_type": "station_observation",
                "provider_name": provider_obj.get("name", "OpenAQ"),
                "country": country_obj.get("name") or country_obj.get("code"),
                "latitude": st_lat,
                "longitude": st_lon,
                "distance_km": haversine_km(lat, lon, st_lat, st_lon),
                "is_monitor": bool(loc.get("isMonitor", True)),
                "is_simulated": False,
                "pm25": pm25_val,
                "pm10": pm10_val,
                "no2": no2_val,
                "so2": so2_val,
                "o3": o3_val,
                "co_mg_m3": co_mg,
                "us_aqi": pm25_to_us_aqi(pm25_val) if pm25_val is not None else None,
                "freshness": freshness,
                "measurements": readings,
                "measured_at": latest_ts,
            }

        stations = await asyncio.gather(*[_fetch_latest_for_loc(loc) for loc in raw_locations[:5]])
        return {
            "status": "available",
            "provider": "OpenAQ v3 API",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": stations,
            "message": f"Retrieved {len(stations)} nearby OpenAQ station(s).",
            "error": None,
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("OpenAQ v3", exc)
        return {
            "status": st_code,
            "provider": "OpenAQ v3 API",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": [],
            "message": "OpenAQ v3 API unavailable at this moment.",
            "error": err_msg,
        }


async def _fetch_cpcb_stations(
    client: httpx.AsyncClient, lat: float, lon: float, location_name: str, radius_km: float = 10.0
) -> Dict[str, Any]:
    """Fetch official CPCB India station observations via data.gov.in OGD API when in India & configured."""
    settings = get_settings()
    if not is_coordinates_in_india(lat, lon):
        return {
            "status": "outside_region",
            "provider": "CPCB CAAQMS via data.gov.in",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": [],
            "message": "Selected location is outside India; CPCB national stations cover India only.",
            "error": None,
        }
    if not settings.data_gov_in_api_key:
        return {
            "status": "unconfigured",
            "provider": "CPCB CAAQMS via data.gov.in",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": [],
            "message": (
                "DATA_GOV_IN_API_KEY not configured. Direct CPCB CAAQMS feeds require a free "
                "data.gov.in key (resource 3b01bcb8-0b14-4abf-b6f2-c1bfd384ba69). OpenAQ v3 also "
                "mirrors Indian CPCB stations when OPENAQ_API_KEY is set."
            ),
            "error": None,
        }

    url = f"https://api.data.gov.in/resource/{settings.data_gov_in_cpcb_resource_id}"
    params = {
        "api-key": settings.data_gov_in_api_key,
        "format": "json",
        "limit": 100,
    }
    if location_name:
        # Clean city filter for common Indian cities
        city_token = location_name.replace("New ", "").strip()
        if city_token:
            params["filters[city]"] = city_token

    try:
        resp = await _get_with_retry(client, url, params=params)
        resp.raise_for_status()
        payload = resp.json()
        records = payload.get("records") or []
        if not records and "filters[city]" in params:
            # Retry without strict city filter so nearby stations within 60km can match
            params.pop("filters[city]", None)
            resp = await _get_with_retry(client, url, params=params)
            resp.raise_for_status()
            records = resp.json().get("records") or []

        grouped: Dict[str, Dict[str, Any]] = {}
        pollutant_map = {
            "PM2.5": "pm25",
            "PM10": "pm10",
            "NO2": "no2",
            "SO2": "so2",
            "CO": "co",
            "OZONE": "o3",
            "O3": "o3",
            "NH3": "nh3",
        }
        for rec in records:
            try:
                st_lat = float(rec.get("latitude"))
                st_lon = float(rec.get("longitude"))
            except (TypeError, ValueError):
                continue
            dist = haversine_km(lat, lon, st_lat, st_lon)
            if dist > max(30.0, float(radius_km or 10.0)):
                continue

            st_name = str(rec.get("station") or "CPCB Station").strip()
            slot = grouped.setdefault(
                st_name,
                {
                    "external_id": f"cpcb-{st_name.lower().replace(' ', '-')[:40]}",
                    "name": st_name,
                    "source": "cpcb-data-gov-in",
                    "observation_type": "station_observation",
                    "provider_name": "CPCB India (data.gov.in)",
                    "city": rec.get("city"),
                    "state": rec.get("state"),
                    "country": rec.get("country") or "India",
                    "latitude": st_lat,
                    "longitude": st_lon,
                    "distance_km": dist,
                    "is_monitor": True,
                    "is_simulated": False,
                    "pollutants": {},
                    "measured_at": None,
                },
            )
            p_id = str(rec.get("pollutant_id") or "").upper().strip()
            p_key = pollutant_map.get(p_id)
            avg_raw = rec.get("avg_value") if rec.get("avg_value") is not None else rec.get("pollutant_avg")
            if p_key and avg_raw not in (None, "NA", ""):
                try:
                    slot["pollutants"][p_key] = float(avg_raw)
                except (TypeError, ValueError):
                    pass
            ts_raw = rec.get("last_update")
            if ts_raw:
                slot["measured_at"] = to_iso_utc(_parse_iso_utc(str(ts_raw)))

        stations = sorted(grouped.values(), key=lambda s: s["distance_km"])[:5]
        for st in stations:
            pols = st["pollutants"]
            cpcb_res = compute_cpcb_aqi(pols, require_averaging_completeness=False)
            st["pm25"] = pols.get("pm25")
            st["pm10"] = pols.get("pm10")
            st["no2"] = pols.get("no2")
            st["so2"] = pols.get("so2")
            st["co_mg_m3"] = pols.get("co")
            st["o3"] = pols.get("o3")
            st["nh3"] = pols.get("nh3")
            st["cpcb_aqi"] = cpcb_res.get("official_aqi")
            st["cpcb_naqi"] = cpcb_res
            st["freshness"] = _compute_freshness(
                st.get("measured_at"), settings.stale_data_threshold_minutes
            )

        return {
            "status": "available" if stations else "no_stations_nearby",
            "provider": "CPCB CAAQMS via data.gov.in",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": stations,
            "message": (
                f"Retrieved {len(stations)} CPCB station(s) within 60 km."
                if stations
                else "No CPCB stations matched within 60 km of the selected coordinates."
            ),
            "error": None,
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("CPCB (data.gov.in)", exc)
        return {
            "status": st_code,
            "provider": "CPCB CAAQMS via data.gov.in",
            "observation_type": "station_observation",
            "is_simulated": False,
            "stations": [],
            "message": "Official CPCB data.gov.in feed unavailable.",
            "error": err_msg,
        }


def clear_firms_cache() -> None:
    """Clear cached NASA FIRMS area query results."""
    _FIRMS_CACHE.clear()


def parse_bbox_string(bbox_str: str) -> Tuple[float, float, float, float]:
    """Parse 'west,south,east,north' bounding box string and validate finite geographic bounds."""
    parts = [p.strip() for p in str(bbox_str or "").split(",") if p.strip()]
    if len(parts) != 4:
        raise ValueError("Bounding box must contain 4 comma-separated numbers: west,south,east,north.")
    west, south, east, north = (float(p) for p in parts)
    if not all(math.isfinite(v) for v in (west, south, east, north)):
        raise ValueError("Bounding box coordinates must be finite numbers.")
    if west < -180.0 or east > 180.0 or south < -90.0 or north > 90.0:
        raise ValueError("Bounding box coordinates exceed valid WGS84 latitude/longitude bounds.")
    if west >= east or south >= north:
        raise ValueError("Invalid bounding box: ensure west < east and south < north.")
    return round(west, 4), round(south, 4), round(east, 4), round(north, 4)


async def check_nasa_firms_mapkey_status(
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Verify NASA_FIRMS_MAP_KEY using official NASA FIRMS mapkey_status endpoint (never returns key)."""
    settings = get_settings()
    api_key = _resolve_firms_map_key(
        settings.nasa_firms_map_key or os.getenv("NASA_FIRMS_MAP_KEY", "")
    )
    if not api_key:
        return {
            "status": "unconfigured",
            "configured": False,
            "valid": False,
            "provider": "NASA FIRMS mapkey_status",
            "transaction_limit": None,
            "current_transactions": None,
            "transaction_interval": None,
            "message": "NASA_FIRMS_MAP_KEY is not configured in backend/.env.",
            "error": None,
        }

    url = "https://firms.modaps.eosdis.nasa.gov/mapserver/mapkey_status/"
    params = {"MAP_KEY": api_key}
    own_client = client is None
    active_client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(10.0, connect=5.0),
        headers={"User-Agent": "EcoPulse-Environmental-Monitor/1.0"},
    )
    try:
        resp = await _get_with_retry(active_client, url, params=params)
        resp.raise_for_status()
        text = resp.text.strip()
        lower_text = text.lower()
        if any(tok in lower_text for tok in ("exceeded", "rate limit", "too many")):
            return {
                "status": "rate_limited",
                "configured": True,
                "valid": False,
                "provider": "NASA FIRMS mapkey_status",
                "transaction_limit": None,
                "current_transactions": None,
                "transaction_interval": None,
                "message": "NASA FIRMS transaction limit exceeded.",
                "error": _redact_secrets(text[:160]),
            }
        try:
            payload = resp.json()
        except ValueError:
            payload = None

        if isinstance(payload, dict) and payload.get("transaction_limit") is not None:
            return {
                "status": "valid",
                "configured": True,
                "valid": True,
                "provider": "NASA FIRMS mapkey_status",
                "transaction_limit": payload.get("transaction_limit"),
                "current_transactions": payload.get("current_transactions"),
                "transaction_interval": payload.get("transaction_interval"),
                "message": "NASA FIRMS MAP_KEY verified via official mapkey_status endpoint.",
                "error": None,
            }

        err_msg = (
            payload.get("error") or payload.get("message")
            if isinstance(payload, dict)
            else text
        ) or "Invalid MAP_KEY"
        is_auth = "invalid" in str(err_msg).lower() or "map_key" in str(err_msg).lower() or "key" in str(err_msg).lower()
        return {
            "status": "auth_error" if is_auth else "unavailable",
            "configured": True,
            "valid": False,
            "provider": "NASA FIRMS mapkey_status",
            "transaction_limit": None,
            "current_transactions": None,
            "transaction_interval": None,
            "message": (
                "NASA FIRMS rejected NASA_FIRMS_MAP_KEY."
                if is_auth
                else "Unable to validate MAP_KEY via NASA FIRMS."
            ),
            "error": _redact_secrets(str(err_msg)[:160]),
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("NASA FIRMS mapkey_status", exc)
        return {
            "status": st_code,
            "configured": True,
            "valid": False,
            "provider": "NASA FIRMS mapkey_status",
            "transaction_limit": None,
            "current_transactions": None,
            "transaction_interval": None,
            "message": "NASA FIRMS key status endpoint request failed.",
            "error": err_msg,
        }
    finally:
        if own_client:
            await active_client.aclose()


async def fetch_nasa_firms_fires(
    lat: Optional[float] = None,
    lon: Optional[float] = None,
    west: Optional[float] = None,
    south: Optional[float] = None,
    east: Optional[float] = None,
    north: Optional[float] = None,
    day_range: int = 2,
    source: Optional[str] = None,
    radius_km: Optional[float] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Standalone helper for querying NASA FIRMS active fire hotspots for a point, radius, or bbox."""
    settings = get_settings()
    target_lat = lat if lat is not None else settings.default_latitude
    target_lon = lon if lon is not None else settings.default_longitude
    async with httpx.AsyncClient(
        timeout=httpx.Timeout(12.0, connect=6.0),
        headers={"User-Agent": "EcoPulse-Environmental-Monitor/1.0"},
    ) as client:
        return await _fetch_nasa_firms_fires(
            client=client,
            lat=target_lat,
            lon=target_lon,
            west=west,
            south=south,
            east=east,
            north=north,
            day_range=day_range,
            source=source,
            radius_km=radius_km,
            force_refresh=force_refresh,
        )


def _format_confidence_label(raw_conf: str) -> str:
    norm = raw_conf.strip().lower()
    if norm == "h":
        return "high"
    if norm == "n":
        return "nominal"
    if norm == "l":
        return "low"
    if norm.isdigit():
        return f"{norm}%"
    return norm or "nominal"


def _parse_optional_finite_float(raw: Any) -> Optional[float]:
    if raw is None:
        return None
    cleaned = str(raw).strip()
    if not cleaned:
        return None
    try:
        val = float(cleaned)
    except (TypeError, ValueError):
        return None
    return val if math.isfinite(val) else None


def _firms_diagnostic_defaults(
    *,
    status: str,
    configured: bool,
    chosen_source: str,
    bbox_payload: Optional[Dict[str, Any]],
    clamped_days: int,
    fetched_at: str,
    message: str,
    error: Optional[str] = None,
    http_status: Optional[int] = None,
    content_type: Optional[str] = None,
    response_size_bytes: int = 0,
    csv_header: Optional[str] = None,
    available_columns: Optional[List[str]] = None,
) -> Dict[str, Any]:
    return {
        "status": status,
        "configured": configured,
        "cached": False,
        "provider": f"NASA FIRMS ({chosen_source})" if chosen_source else "NASA FIRMS",
        "source": chosen_source,
        "observation_type": "satellite_detection",
        "observation_label": "NASA Satellite Thermal Anomaly Observation (Not a Confirmed Fire)",
        "is_simulated": False,
        "bbox": bbox_payload,
        "query_bbox": bbox_payload["string"] if bbox_payload else None,
        "day_range": clamped_days,
        "requested_days": clamped_days,
        "fetched_at": fetched_at,
        "data_timestamp": None,
        "http_status": http_status,
        "content_type": content_type,
        "response_size_bytes": response_size_bytes,
        "csv_header": csv_header,
        "available_columns": available_columns or [],
        "parsed_records_count": 0,
        "filtered_out_count": 0,
        "limitations": _FIRMS_LIMITATIONS_NOTE,
        "fires": [],
        "detections": [],
        "count": 0,
        "records_count": 0,
        "message": message,
        "error": error,
    }


async def _fetch_nasa_firms_fires(
    client: httpx.AsyncClient,
    lat: float,
    lon: float,
    west: Optional[float] = None,
    south: Optional[float] = None,
    east: Optional[float] = None,
    north: Optional[float] = None,
    day_range: int = 2,
    source: Optional[str] = None,
    radius_km: Optional[float] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Fetch NASA FIRMS active fire hotspots via official area CSV endpoint when configured."""
    settings = get_settings()
    fetched_iso = to_iso_utc(utc_now()) or ""
    chosen_source = (source or settings.nasa_firms_source or "VIIRS_NOAA20_NRT").strip()
    clamped_days = max(1, min(5, int(day_range or 2)))
    if not re.match(r"^[A-Za-z0-9_]{3,40}$", chosen_source):
        return _firms_diagnostic_defaults(
            status="unavailable",
            configured=is_nasa_firms_configured(),
            chosen_source=chosen_source,
            bbox_payload=None,
            clamped_days=clamped_days,
            fetched_at=fetched_iso,
            message="Invalid FIRMS dataset source identifier.",
            error="Unsupported FIRMS source parameter.",
        )

    explicit_bbox = all(v is not None for v in (west, south, east, north))
    if explicit_bbox:
        box_west = round(max(-180.0, float(west)), 4)
        box_south = round(max(-90.0, float(south)), 4)
        box_east = round(min(180.0, float(east)), 4)
        box_north = round(min(90.0, float(north)), 4)
        eff_radius_km = radius_km
    elif radius_km is not None:
        geo_area = compute_bounding_box(lat, lon, float(radius_km))
        box_west = geo_area["west"]
        box_south = geo_area["south"]
        box_east = geo_area["east"]
        box_north = geo_area["north"]
        eff_radius_km = float(radius_km)
    else:
        box_west = round(max(-180.0, lon - 0.45), 4)
        box_south = round(max(-90.0, lat - 0.45), 4)
        box_east = round(min(180.0, lon + 0.45), 4)
        box_north = round(min(90.0, lat + 0.45), 4)
        eff_radius_km = None

    bbox_payload = {
        "west": box_west,
        "south": box_south,
        "east": box_east,
        "north": box_north,
        "string": f"{box_west},{box_south},{box_east},{box_north}",
    }
    if (
        not all(math.isfinite(v) for v in (box_west, box_south, box_east, box_north))
        or box_west >= box_east
        or box_south >= box_north
    ):
        return _firms_diagnostic_defaults(
            status="unavailable",
            configured=is_nasa_firms_configured(),
            chosen_source=chosen_source,
            bbox_payload=bbox_payload,
            clamped_days=clamped_days,
            fetched_at=fetched_iso,
            message="Invalid bounding box coordinates (require west < east and south < north).",
            error="Invalid geographic bounding box.",
        )

    api_key = _resolve_firms_map_key(
        settings.nasa_firms_map_key or os.getenv("NASA_FIRMS_MAP_KEY", "")
    )
    if not api_key:
        return _firms_diagnostic_defaults(
            status="unconfigured",
            configured=False,
            chosen_source=chosen_source,
            bbox_payload=bbox_payload,
            clamped_days=clamped_days,
            fetched_at=fetched_iso,
            message=(
                "NASA_FIRMS_MAP_KEY is not configured. Add your FIRMS MAP_KEY to "
                "backend/.env (kept out of version control and frontend code) and restart the backend."
            ),
            error=None,
        )

    cache_key = f"{chosen_source}:{box_west},{box_south},{box_east},{box_north}:{clamped_days}"
    is_mock_transport = isinstance(getattr(client, "_transport", None), httpx.MockTransport)
    now_mono = time.monotonic()
    if not force_refresh and not is_mock_transport and cache_key in _FIRMS_CACHE:
        cached_at, cached_payload = _FIRMS_CACHE[cache_key]
        if (cached_payload.get("count") or 0) > 0 and (
            now_mono - cached_at < max(15, settings.firms_cache_ttl_seconds)
        ):
            return {**cached_payload, "cached": True}

    center_lat = (box_south + box_north) / 2.0 if explicit_bbox else lat
    center_lon = (box_west + box_east) / 2.0 if explicit_bbox else lon
    url = (
        f"https://firms.modaps.eosdis.nasa.gov/api/area/csv/"
        f"{api_key}/{chosen_source}/{box_west},{box_south},{box_east},{box_north}/{clamped_days}"
    )
    try:
        resp = await _get_with_retry(client, url)
        http_status = resp.status_code
        content_type = resp.headers.get("content-type")
        raw_body = resp.text or ""
        resp_size = len(raw_body.encode("utf-8", errors="ignore"))

        text = raw_body.lstrip("\ufeff").strip()
        lower_text = text.lower()
        if any(
            token in lower_text
            for token in ("exceeded", "rate limit", "too many requests", "transaction limit")
        ) or http_status == 429:
            return _firms_diagnostic_defaults(
                status="rate_limited",
                configured=True,
                chosen_source=chosen_source,
                bbox_payload=bbox_payload,
                clamped_days=clamped_days,
                fetched_at=fetched_iso,
                message="NASA FIRMS transaction or rate limit reached. Retry in a few minutes.",
                error=_redact_secrets(text[:160]) or f"HTTP {http_status}",
                http_status=http_status,
                content_type=content_type,
                response_size_bytes=resp_size,
            )

        if http_status in (401, 403) or (
            lower_text.startswith("invalid")
            or "invalid map_key" in lower_text
            or "invalid api" in lower_text
            or "not authorized" in lower_text
        ):
            is_key_err = http_status in (401, 403) or any(
                k in lower_text for k in ("map_key", "key", "auth", "api")
            )
            return _firms_diagnostic_defaults(
                status="auth_error" if is_key_err else "unavailable",
                configured=True,
                chosen_source=chosen_source,
                bbox_payload=bbox_payload,
                clamped_days=clamped_days,
                fetched_at=fetched_iso,
                message=(
                    "NASA FIRMS rejected NASA_FIRMS_MAP_KEY. Verify your 32-character MAP_KEY in backend/.env."
                    if is_key_err
                    else "NASA FIRMS rejected the area query parameters."
                ),
                error=_redact_secrets(text[:160]) or f"HTTP {http_status}",
                http_status=http_status,
                content_type=content_type,
                response_size_bytes=resp_size,
            )

        resp.raise_for_status()

        if not text:
            return _firms_diagnostic_defaults(
                status="unavailable",
                configured=True,
                chosen_source=chosen_source,
                bbox_payload=bbox_payload,
                clamped_days=clamped_days,
                fetched_at=fetched_iso,
                message="NASA FIRMS returned an empty response.",
                error="Empty FIRMS response",
                http_status=http_status,
                content_type=content_type,
                response_size_bytes=resp_size,
            )

        lines = text.splitlines()
        header_raw = lines[0].lstrip("\ufeff").strip() if lines else ""
        header_lower = header_raw.lower()
        if "latitude" not in header_lower or "longitude" not in header_lower:
            return _firms_diagnostic_defaults(
                status="unavailable",
                configured=True,
                chosen_source=chosen_source,
                bbox_payload=bbox_payload,
                clamped_days=clamped_days,
                fetched_at=fetched_iso,
                message="NASA FIRMS returned a non-CSV payload.",
                error=_redact_secrets(text[:160]),
                http_status=http_status,
                content_type=content_type,
                response_size_bytes=resp_size,
                csv_header=header_raw[:180],
            )

        reader = csv.DictReader(io.StringIO(text))
        if reader.fieldnames:
            reader.fieldnames = [
                str(col).lstrip("\ufeff").strip().lower() for col in reader.fieldnames
            ]
        available_cols = [c for c in (reader.fieldnames or []) if c]

        fires: List[Dict[str, Any]] = []
        parsed_rows = 0
        filtered_out = 0
        latest_ts: Optional[str] = None
        for idx, row in enumerate(reader):
            parsed_rows += 1
            f_lat = _parse_optional_finite_float(row.get("latitude"))
            f_lon = _parse_optional_finite_float(row.get("longitude"))
            if (
                f_lat is None
                or f_lon is None
                or f_lat < -90.0
                or f_lat > 90.0
                or f_lon < -180.0
                or f_lon > 180.0
            ):
                filtered_out += 1
                continue
            # Strictly filter detections to the requested bounding box
            if not (box_south <= f_lat <= box_north and box_west <= f_lon <= box_east):
                filtered_out += 1
                continue
            dist = haversine_km(center_lat, center_lon, f_lat, f_lon)
            if not explicit_bbox and eff_radius_km is None and dist > 55.0:
                filtered_out += 1
                continue

            acq_date = str(row.get("acq_date") or "").strip()
            acq_time_raw = str(row.get("acq_time") or "").strip()
            acq_time_clean = acq_time_raw.zfill(4) if acq_time_raw.isdigit() else (acq_time_raw or None)
            ts_str = (
                f"{acq_date}T{acq_time_clean[:2]}:{acq_time_clean[2:4]}:00Z"
                if acq_date and acq_time_clean and acq_time_clean.isdigit() and len(acq_time_clean) >= 4
                else (f"{acq_date}T00:00:00Z" if acq_date else None)
            )
            if ts_str and (latest_ts is None or ts_str > latest_ts):
                latest_ts = ts_str

            frp_val = _parse_optional_finite_float(row.get("frp"))
            bright_ti4_val = _parse_optional_finite_float(row.get("bright_ti4"))
            bright_ti5_val = _parse_optional_finite_float(row.get("bright_ti5"))
            scan_val = _parse_optional_finite_float(row.get("scan"))
            track_val = _parse_optional_finite_float(row.get("track"))

            conf_raw = str(row.get("confidence") or "").strip().lower()
            conf = conf_raw or "n"
            ver_raw = str(row.get("version") or "").strip()
            dn_raw = str(row.get("daynight") or "").strip()
            sat_raw = str(row.get("satellite") or "").strip()
            inst_raw = str(row.get("instrument") or "").strip()

            default_inst = "MODIS" if "MODIS" in chosen_source.upper() else "VIIRS"
            default_sat = (
                "Terra/Aqua"
                if "MODIS" in chosen_source.upper()
                else chosen_source.replace("_NRT", "").replace("VIIRS_", "")
            )

            fires.append(
                {
                    "id": f"firms-{chosen_source}-{idx}-{round(f_lat, 4)}-{round(f_lon, 4)}",
                    "latitude": f_lat,
                    "longitude": f_lon,
                    "distance_km": dist,
                    "bright_ti4": bright_ti4_val,
                    "bright_ti4_k": bright_ti4_val,
                    "bright_ti5": bright_ti5_val,
                    "scan": scan_val,
                    "track": track_val,
                    "frp": frp_val,
                    "frp_mw": frp_val,
                    "confidence": conf,
                    "confidence_label": _format_confidence_label(conf),
                    "satellite": sat_raw or default_sat,
                    "instrument": inst_raw or default_inst,
                    "version": ver_raw or None,
                    "daynight": dn_raw or None,
                    "acq_date": acq_date or None,
                    "acq_time": acq_time_clean,
                    "acq_time_utc": (
                        f"{acq_time_clean[:2]}:{acq_time_clean[2:4]}"
                        if acq_time_clean and acq_time_clean.isdigit() and len(acq_time_clean) >= 4
                        else None
                    ),
                    "detected_at": ts_str,
                    "acquired_at": ts_str,
                    "observation_type": "satellite_detection",
                    "observation_label": "NASA Satellite Thermal Anomaly Observation (Not a Confirmed Fire)",
                    "is_simulated": False,
                }
            )
        fires.sort(key=lambda f: f["distance_km"])
        window_hours = clamped_days * 24
        sliced = fires[:150]
        result = {
            "status": "available",
            "configured": True,
            "cached": False,
            "provider": f"NASA FIRMS ({chosen_source})",
            "source": chosen_source,
            "observation_type": "satellite_detection",
            "observation_label": "NASA Satellite Thermal Anomaly Observation (Not a Confirmed Fire)",
            "is_simulated": False,
            "bbox": bbox_payload,
            "query_bbox": bbox_payload["string"],
            "radius_km": eff_radius_km,
            "day_range": clamped_days,
            "requested_days": clamped_days,
            "fetched_at": fetched_iso,
            "data_timestamp": latest_ts,
            "http_status": http_status,
            "content_type": content_type,
            "response_size_bytes": resp_size,
            "csv_header": header_raw[:180],
            "available_columns": available_cols,
            "parsed_records_count": parsed_rows,
            "filtered_out_count": filtered_out,
            "limitations": _FIRMS_LIMITATIONS_NOTE,
            "fires": sliced,
            "detections": sliced,
            "count": len(fires),
            "records_count": len(fires),
            "message": (
                f"Detected {len(fires)} NASA satellite thermal anomaly hotspot(s) in bounding box over last {window_hours}h."
                if fires
                else "No satellite thermal anomalies were returned for this area and time period."
            ),
            "error": None,
        }
        # Only cache non-empty detections so empty responses do not block fresh re-checks.
        if not is_mock_transport and len(fires) > 0:
            _FIRMS_CACHE[cache_key] = (now_mono, result)
        return result
    except Exception as exc:
        st_code, err_msg = _classify_http_error("NASA FIRMS", exc)
        return _firms_diagnostic_defaults(
            status=st_code,
            configured=True,
            chosen_source=chosen_source,
            bbox_payload=bbox_payload,
            clamped_days=clamped_days,
            fetched_at=fetched_iso,
            message=(
                "NASA FIRMS rate limit reached."
                if st_code == "rate_limited"
                else (
                    "NASA FIRMS rejected NASA_FIRMS_MAP_KEY."
                    if st_code == "auth_error"
                    else "NASA FIRMS fire detection service unavailable."
                )
            ),
            error=err_msg,
        )


def assess_data_quality_and_freshness(
    weather: Dict[str, Any],
    air_quality: Dict[str, Any],
    openaq: Dict[str, Any],
    cpcb: Dict[str, Any],
    firms: Dict[str, Any],
    requested_lat: Optional[float] = None,
    requested_lon: Optional[float] = None,
) -> Dict[str, Any]:
    """Delegate to dedicated 8-dimension environmental data quality engine."""
    return evaluate_environmental_data_quality(
        weather=weather,
        air_quality=air_quality,
        openaq=openaq,
        cpcb=cpcb,
        firms=firms,
        requested_lat=requested_lat,
        requested_lon=requested_lon,
    )


def persist_live_telemetry(
    db: Session,
    location_name: str,
    lat: float,
    lon: float,
    telemetry: Dict[str, Any],
) -> Optional[EnvironmentalMeasurement]:
    """Persist verified API observations to SQLite without duplicating timestamps."""
    weather = telemetry.get("weather") or {}
    air = telemetry.get("air_quality") or {}
    openaq = telemetry.get("openaq") or {}
    cpcb = telemetry.get("cpcb") or {}

    if weather.get("status") != "available" and air.get("status") != "available":
        return None

    w_cur = weather.get("current") or {}
    a_cur = air.get("current") or {}
    ext_station_id = f"open-meteo-{round(lat, 2)}-{round(lon, 2)}"
    station = (
        db.query(MonitoringStation)
        .filter(MonitoringStation.external_id == ext_station_id)
        .first()
    )
    now = utc_now()
    if not station:
        station = MonitoringStation(
            external_id=ext_station_id,
            name=f"{location_name} Modeled Atmospheric Grid",
            source="open-meteo",
            latitude=lat,
            longitude=lon,
            city=location_name,
            elevation_m=weather.get("elevation_m"),
            is_active=True,
            is_simulated=False,
            metadata_json={
                "timezone": weather.get("timezone", "UTC"),
                "observation_type": "modeled_analysis",
            },
            last_seen_at=now,
        )
        db.add(station)
        db.flush()
    else:
        station.last_seen_at = now
        station.name = f"{location_name} Modeled Atmospheric Grid"

    # Persist OpenAQ & CPCB physical ground stations cleanly
    for st in (openaq.get("stations") or []) + (cpcb.get("stations") or []):
        oq_ext_id = st["external_id"]
        oq_station = (
            db.query(MonitoringStation)
            .filter(MonitoringStation.external_id == oq_ext_id)
            .first()
        )
        st_time = _parse_iso_utc(st.get("measured_at"))
        if not oq_station:
            oq_station = MonitoringStation(
                external_id=oq_ext_id,
                name=st["name"],
                source=st.get("source", "openaq-v3"),
                latitude=st["latitude"],
                longitude=st["longitude"],
                city=st.get("city"),
                country=st.get("country"),
                is_active=True,
                is_simulated=False,
                metadata_json={
                    "provider": st.get("provider_name"),
                    "observation_type": "station_observation",
                },
                last_seen_at=st_time,
            )
            db.add(oq_station)
            db.flush()
        else:
            oq_station.last_seen_at = st_time

        if st.get("pm25") is not None or st.get("pm10") is not None:
            existing_oq_m = (
                db.query(EnvironmentalMeasurement)
                .filter(
                    EnvironmentalMeasurement.station_id == oq_station.id,
                    EnvironmentalMeasurement.measured_at == st_time,
                    EnvironmentalMeasurement.is_simulated.is_(False),
                )
                .first()
            )
            if not existing_oq_m:
                db.add(
                    EnvironmentalMeasurement(
                        station_id=oq_station.id,
                        location_name=st["name"],
                        latitude=st["latitude"],
                        longitude=st["longitude"],
                        aqi=st.get("us_aqi"),
                        cpcb_aqi=st.get("cpcb_aqi"),
                        aqi_scale="CPCB NAQI" if st.get("cpcb_aqi") is not None else "US AQI (EPA)",
                        pm25=st.get("pm25"),
                        pm10=st.get("pm10"),
                        no2=st.get("no2"),
                        so2=st.get("so2"),
                        co_mg_m3=st.get("co_mg_m3"),
                        o3=st.get("o3"),
                        nh3=st.get("nh3"),
                        temperature_c=w_cur.get("temperature_c"),
                        humidity_pct=w_cur.get("humidity_pct"),
                        wind_speed_kmh=w_cur.get("wind_speed_kmh"),
                        precipitation_mm=w_cur.get("precipitation_mm"),
                        source=st.get("source", "openaq-v3"),
                        observation_type="station_observation",
                        is_simulated=False,
                        data_quality="station_sensor",
                        measured_at=st_time,
                    )
                )

    raw_ts = air.get("measured_at") or weather.get("measured_at")
    measured_at = _parse_iso_utc(raw_ts)

    w_by_ts = {row["timestamp"]: row for row in weather.get("hourly_history") or []}
    seen_row_dts = set()
    for aq_row in air.get("hourly_history") or []:
        ts_str = aq_row.get("timestamp")
        if not ts_str:
            continue
        row_dt = _parse_iso_utc(ts_str)
        if row_dt in seen_row_dts:
            continue
        seen_row_dts.add(row_dt)
        exists = (
            db.query(EnvironmentalMeasurement.id)
            .filter(
                EnvironmentalMeasurement.station_id == station.id,
                EnvironmentalMeasurement.measured_at == row_dt,
                EnvironmentalMeasurement.is_simulated.is_(False),
            )
            .first()
        )
        if not exists:
            w_match = w_by_ts.get(ts_str, {})
            db.add(
                EnvironmentalMeasurement(
                    station_id=station.id,
                    location_name=location_name,
                    latitude=lat,
                    longitude=lon,
                    aqi=aq_row.get("us_aqi"),
                    aqi_scale="US AQI",
                    pm25=aq_row.get("pm25"),
                    pm10=aq_row.get("pm10"),
                    no2=aq_row.get("no2"),
                    so2=aq_row.get("so2"),
                    co_mg_m3=aq_row.get("co_mg_m3"),
                    o3=aq_row.get("o3"),
                    temperature_c=w_match.get("temperature_c"),
                    humidity_pct=w_match.get("humidity_pct"),
                    wind_speed_kmh=w_match.get("wind_speed_kmh"),
                    wind_direction_deg=w_match.get("wind_direction_deg"),
                    precipitation_mm=w_match.get("precipitation_mm"),
                    source="open-meteo",
                    observation_type="modeled_analysis",
                    is_simulated=False,
                    data_quality="modeled_api",
                    measured_at=row_dt,
                )
            )

    current_row = (
        db.query(EnvironmentalMeasurement)
        .filter(
            EnvironmentalMeasurement.station_id == station.id,
            EnvironmentalMeasurement.measured_at == measured_at,
            EnvironmentalMeasurement.is_simulated.is_(False),
        )
        .first()
    )
    if current_row is None:
        current_row = EnvironmentalMeasurement(
            station_id=station.id,
            location_name=location_name,
            latitude=lat,
            longitude=lon,
            aqi=a_cur.get("us_aqi"),
            cpcb_aqi=a_cur.get("cpcb_aqi"),
            aqi_scale="US AQI",
            pm25=a_cur.get("pm25"),
            pm10=a_cur.get("pm10"),
            no2=a_cur.get("no2"),
            so2=a_cur.get("so2"),
            co_mg_m3=a_cur.get("co_mg_m3"),
            o3=a_cur.get("o3"),
            temperature_c=w_cur.get("temperature_c"),
            humidity_pct=w_cur.get("humidity_pct"),
            wind_speed_kmh=w_cur.get("wind_speed_kmh"),
            wind_direction_deg=w_cur.get("wind_direction_deg"),
            apparent_temp_c=w_cur.get("apparent_temp_c"),
            precipitation_mm=w_cur.get("precipitation_mm"),
            source="open-meteo",
            observation_type="modeled_analysis",
            is_simulated=False,
            data_quality="modeled_api",
            measured_at=measured_at,
        )
        db.add(current_row)
    else:
        current_row.aqi = a_cur.get("us_aqi") if a_cur.get("us_aqi") is not None else current_row.aqi
        current_row.cpcb_aqi = a_cur.get("cpcb_aqi")
        current_row.pm25 = a_cur.get("pm25") if a_cur.get("pm25") is not None else current_row.pm25
        current_row.pm10 = a_cur.get("pm10") if a_cur.get("pm10") is not None else current_row.pm10
        current_row.no2 = a_cur.get("no2")
        current_row.so2 = a_cur.get("so2")
        current_row.co_mg_m3 = a_cur.get("co_mg_m3")
        current_row.o3 = a_cur.get("o3")
        current_row.temperature_c = (
            w_cur.get("temperature_c")
            if w_cur.get("temperature_c") is not None
            else current_row.temperature_c
        )
        current_row.humidity_pct = (
            w_cur.get("humidity_pct")
            if w_cur.get("humidity_pct") is not None
            else current_row.humidity_pct
        )
        current_row.wind_speed_kmh = (
            w_cur.get("wind_speed_kmh")
            if w_cur.get("wind_speed_kmh") is not None
            else current_row.wind_speed_kmh
        )
        current_row.apparent_temp_c = (
            w_cur.get("apparent_temp_c")
            if w_cur.get("apparent_temp_c") is not None
            else current_row.apparent_temp_c
        )
        current_row.precipitation_mm = w_cur.get("precipitation_mm")

    db.commit()
    db.refresh(current_row)
    return current_row


async def fetch_live_environmental_data(
    lat: float,
    lon: float,
    location_name: str,
    force_refresh: bool = False,
    radius_km: float = 10.0,
) -> Dict[str, Any]:
    """Fetch live weather, air quality, OpenAQ v3, CPCB (data.gov.in), and NASA FIRMS feeds."""
    settings = get_settings()
    eff_radius = max(1.0, min(250.0, float(radius_km or 10.0)))
    geo_area = compute_bounding_box(lat, lon, eff_radius)
    in_india = is_coordinates_in_india(lat, lon)
    cache_key = f"{round(lat, 3)}:{round(lon, 3)}:{round(eff_radius, 1)}:{location_name.lower().strip()}"
    now_mono = time.monotonic()

    if not force_refresh and cache_key in _CACHE:
        cached_at, cached_payload = _CACHE[cache_key]
        if now_mono - cached_at < settings.external_cache_ttl_seconds:
            return {**cached_payload, "cached": True}

    timeout = httpx.Timeout(settings.external_api_timeout_seconds)
    async with httpx.AsyncClient(timeout=timeout) as client:
        weather, air_quality, openaq, cpcb, firms = await asyncio.gather(
            _fetch_open_meteo_weather(client, lat, lon),
            _fetch_open_meteo_air_quality(client, lat, lon),
            _fetch_openaq_stations(client, lat, lon, radius_km=eff_radius),
            _fetch_cpcb_stations(client, lat, lon, location_name, radius_km=eff_radius),
            _fetch_nasa_firms_fires(client, lat, lon, radius_km=eff_radius),
        )

    w_cur = weather.get("current") or {}
    a_cur = air_quality.get("current") or {}
    any_available = (
        weather.get("status") == "available"
        or air_quality.get("status") == "available"
        or bool(openaq.get("stations"))
        or bool(cpcb.get("stations"))
    )

    quality_info = assess_data_quality_and_freshness(
        weather,
        air_quality,
        openaq,
        cpcb,
        firms,
        requested_lat=lat,
        requested_lon=lon,
    )

    # Prefer physical station CPCB NAQI only for Indian coordinates; outside India mark reference-only.
    cpcb_stations = cpcb.get("stations") or []
    cpcb_naqi = (
        cpcb_stations[0]["cpcb_naqi"]
        if in_india and cpcb_stations and cpcb_stations[0].get("cpcb_naqi")
        else air_quality.get("cpcb_naqi")
    )
    if cpcb_naqi:
        if in_india:
            cpcb_naqi = {
                **cpcb_naqi,
                "applicable_region": "India",
                "is_local_india": True,
                "source_label": (
                    f"CPCB Station ({cpcb_stations[0]['name']})"
                    if cpcb_stations
                    else "Open-Meteo 24h/8h Modeled Series (NOT a physical CPCB station)"
                ),
                "observation_type": (
                    "station_observation" if cpcb_stations else "modeled_analysis"
                ),
            }
        else:
            cpcb_naqi = {
                **cpcb_naqi,
                "applicable_region": "India",
                "is_local_india": False,
                "official_aqi": None,
                "official_aqi_available": False,
                "category": "Outside CPCB Jurisdiction",
                "calculation_explanation": (
                    "Selected location is outside India. Indian CPCB NAQI is NOT published as the local "
                    "official AQI outside India; reference pollutant sub-indices and US EPA AQI apply locally."
                ),
                "source_label": "Reference Only (Location Outside India CPCB Jurisdiction)",
                "observation_type": "modeled_analysis",
            }

    payload = {
        "mode": "live",
        "is_simulated": False,
        "cached": False,
        "location_name": location_name,
        "latitude": lat,
        "longitude": lon,
        "radius_km": eff_radius,
        "query_area": geo_area,
        "in_india": in_india,
        "fetched_at": to_iso_utc(utc_now()),
        "status": "available" if any_available else "unavailable",
        "quality": quality_info,
        "cpcb_naqi": cpcb_naqi,
        "summary": {
            "aqi": a_cur.get("us_aqi"),
            "aqi_scale": "US AQI",
            "cpcb_aqi": (cpcb_naqi or {}).get("official_aqi"),
            "cpcb_category": (cpcb_naqi or {}).get("category"),
            "european_aqi": a_cur.get("european_aqi"),
            "pm25": a_cur.get("pm25"),
            "pm10": a_cur.get("pm10"),
            "no2": a_cur.get("no2"),
            "so2": a_cur.get("so2"),
            "co_mg_m3": a_cur.get("co_mg_m3"),
            "o3": a_cur.get("o3"),
            "temperature_c": w_cur.get("temperature_c"),
            "humidity_pct": w_cur.get("humidity_pct"),
            "wind_speed_kmh": w_cur.get("wind_speed_kmh"),
            "wind_direction_deg": w_cur.get("wind_direction_deg"),
            "wind_direction_cardinal": w_cur.get("wind_direction_cardinal"),
            "apparent_temp_c": w_cur.get("apparent_temp_c"),
            "precipitation_mm": w_cur.get("precipitation_mm"),
            "precip_24h_mm": w_cur.get("precip_24h_mm"),
            "forecast_precip_24h_mm": w_cur.get("forecast_precip_24h_mm"),
            "weather_condition": w_cur.get("weather_condition"),
            "measured_at": air_quality.get("measured_at") or weather.get("measured_at"),
            "observation_type": quality_info["primary_observation_type"],
        },
        "weather": weather,
        "air_quality": air_quality,
        "openaq": openaq,
        "cpcb": cpcb,
        "firms": firms,
    }

    if any_available:
        _CACHE[cache_key] = (now_mono, payload)

    return payload
