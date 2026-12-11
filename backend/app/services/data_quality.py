"""Dedicated Environmental Data Quality Engine (separate from environmental risk).

Evaluates 8 transparent dimensions:
1. Data freshness
2. Source availability
3. Measurement validity
4. Missing values
5. Unit consistency
6. Sensor location coordinates
7. Nearest station distance
8. Historical completeness

Note: Returns a transparent heuristic data-quality indicator, NOT a statistically calibrated
probability or confidence score.
"""

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional

from ..config import get_settings
from ..utils import utc_now


def _parse_iso_utc(raw_time: Optional[str]) -> Optional[datetime]:
    if not raw_time:
        return None
    cleaned = str(raw_time).strip()
    try:
        dt = datetime.fromisoformat(cleaned.replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        for fmt in ("%d-%m-%Y %H:%M:%S", "%Y-%m-%d %H:%M:%S", "%d-%m-%Y %H:%M"):
            try:
                return datetime.strptime(cleaned, fmt) - timedelta(hours=5, minutes=30)
            except ValueError:
                continue
        return None


def compute_freshness_status(
    measured_at_iso: Optional[str],
    threshold_minutes: int = 180,
) -> Dict[str, Any]:
    """Classify freshness into fresh, aging, delayed, stale, or unavailable."""
    dt = _parse_iso_utc(measured_at_iso)
    if dt is None:
        return {
            "status": "unavailable",
            "age_minutes": None,
            "is_stale": True,
            "is_delayed": True,
            "label": "No timestamp",
        }
    age_min = max(0, int((utc_now() - dt).total_seconds() // 60))
    if age_min <= 45:
        status = "fresh"
        label = f"Fresh ({age_min}m ago)"
    elif age_min <= 90:
        status = "delayed"
        label = f"Delayed observation ({age_min}m ago)"
    elif age_min <= threshold_minutes:
        status = "aging"
        label = f"Aging ({age_min}m ago)"
    else:
        status = "stale"
        label = f"Stale ({age_min}m ago > {threshold_minutes}m)"

    return {
        "status": status,
        "age_minutes": age_min,
        "is_stale": age_min > threshold_minutes,
        "is_delayed": age_min > 45,
        "label": label,
    }


def _check_metric_bounds(
    name: str, val: Optional[float], low: float, high: float
) -> Optional[str]:
    if val is None:
        return None
    try:
        num = float(val)
    except (TypeError, ValueError):
        return f"{name} is non-numeric"
    if not math.isfinite(num):
        return f"{name} is NaN or infinite"
    if num < low or num > high:
        return f"{name}={num} out of physical bounds [{low}, {high}]"
    return None


def evaluate_environmental_data_quality(
    weather: Dict[str, Any],
    air_quality: Dict[str, Any],
    openaq: Dict[str, Any],
    cpcb: Dict[str, Any],
    firms: Dict[str, Any],
    requested_lat: Optional[float] = None,
    requested_lon: Optional[float] = None,
) -> Dict[str, Any]:
    """Compute an 8-dimension environmental data-quality assessment."""
    settings = get_settings()
    aq_cur = air_quality.get("current") or {}
    w_cur = weather.get("current") or {}

    tracked_fields: List[tuple[str, Optional[float], float, float]] = [
        ("pm25", aq_cur.get("pm25"), 0.0, 2000.0),
        ("pm10", aq_cur.get("pm10"), 0.0, 3000.0),
        ("no2", aq_cur.get("no2"), 0.0, 2000.0),
        ("so2", aq_cur.get("so2"), 0.0, 2000.0),
        ("co_mg_m3", aq_cur.get("co_mg_m3"), 0.0, 200.0),
        ("o3", aq_cur.get("o3"), 0.0, 1500.0),
        ("temperature_c", w_cur.get("temperature_c"), -60.0, 70.0),
        ("humidity_pct", w_cur.get("humidity_pct"), 0.0, 100.0),
        ("wind_speed_kmh", w_cur.get("wind_speed_kmh"), 0.0, 300.0),
        ("precipitation_mm", w_cur.get("precipitation_mm"), 0.0, 1000.0),
    ]

    missing_fields: List[str] = []
    validity_issues: List[str] = []
    valid_count = 0
    for field_name, value, lo, hi in tracked_fields:
        if value is None:
            missing_fields.append(field_name)
            continue
        err = _check_metric_bounds(field_name, value, lo, hi)
        if err:
            validity_issues.append(err)
        else:
            valid_count += 1

    completeness_ratio = valid_count / len(tracked_fields)

    # Dimension 2: Source availability
    providers_map = {
        "weather": weather.get("status") in ("available", "simulated"),
        "air_quality": air_quality.get("status") in ("available", "simulated"),
        "openaq": openaq.get("status") in ("available", "simulated"),
        "cpcb": cpcb.get("status") in ("available", "simulated"),
        "firms": firms.get("status") in ("available", "simulated"),
    }
    available_sources = sum(1 for ok in providers_map.values() if ok)

    # Dimension 6 & 7: Sensor location & nearest physical station distance
    physical_stations = list(cpcb.get("stations") or []) + list(openaq.get("stations") or [])
    station_obs_available = len(physical_stations) > 0
    distances = [
        float(s["distance_km"])
        for s in physical_stations
        if s.get("distance_km") is not None
    ]
    nearest_station_km = round(min(distances), 2) if distances else None

    valid_coords = (
        requested_lat is None
        or requested_lon is None
        or (-90.0 <= float(requested_lat) <= 90.0 and -180.0 <= float(requested_lon) <= 180.0)
    )
    if station_obs_available:
        valid_coords = valid_coords and all(
            s.get("latitude") is not None and s.get("longitude") is not None
            for s in physical_stations
        )

    # Dimension 5: Unit consistency check
    aq_units = air_quality.get("units") or {}
    w_units = weather.get("units") or {}
    units_consistent = (
        aq_units.get("co", "mg/m³") in ("mg/m³", "mg/m3")
        and w_units.get("temperature", "°C") in ("°C", "C")
    )

    # Dimension 8: Historical series completeness over trailing 24h
    aq_hist = air_quality.get("hourly_history") or []
    hist_points_24h = len(aq_hist[-24:])
    hist_completeness_pct = round(min(100.0, (hist_points_24h / 24.0) * 100.0), 1)

    # Dimension 1: Freshness
    latest_ts = (
        (cpcb.get("stations") or [{}])[0].get("measured_at")
        or (openaq.get("stations") or [{}])[0].get("measured_at")
        or air_quality.get("measured_at")
        or weather.get("measured_at")
    )
    freshness = compute_freshness_status(latest_ts, settings.stale_data_threshold_minutes)

    # Composite Heuristic Quality Score (0-100)
    # Kept intentionally transparent; preserves existing >=95 high-quality & <55 stale bands.
    score = completeness_ratio * 55.0
    if station_obs_available:
        if nearest_station_km is None or nearest_station_km <= 10.0:
            score += 25.0
        elif nearest_station_km <= 25.0:
            score += 20.0
        else:
            score += 14.0
    elif air_quality.get("status") in ("available", "simulated"):
        score += 12.0

    if freshness["status"] in ("fresh", "delayed"):
        score += 20.0 if freshness["status"] == "fresh" else 15.0
    elif freshness["status"] == "aging":
        score += 10.0

    if validity_issues:
        score = max(0.0, score - min(25.0, len(validity_issues) * 8.0))
    if not units_consistent:
        score = max(0.0, score - 5.0)

    quality_score = round(min(100.0, max(0.0, score)), 1)
    if valid_count == 0 or (weather.get("status") not in ("available", "simulated") and air_quality.get("status") not in ("available", "simulated")):
        quality_tier = "insufficient"
    elif quality_score >= 80.0:
        quality_tier = "high"
    elif quality_score >= 55.0:
        quality_tier = "moderate"
    else:
        quality_tier = "low"

    warnings: List[str] = []
    if freshness["is_stale"]:
        warnings.append(f"Telemetry is stale ({freshness['label']}); treat risk readouts cautiously.")
    elif freshness["is_delayed"]:
        warnings.append(f"Observation is delayed ({freshness['label']}).")
    if missing_fields:
        warnings.append(f"Missing fields: {', '.join(missing_fields)}.")
    if validity_issues:
        warnings.append(f"Invalid readings excluded: {'; '.join(validity_issues)}.")
    if not station_obs_available:
        warnings.append(
            "No physical OpenAQ/CPCB station nearby; relies on modeled gridded analysis rather than local fence-line monitors."
        )
    elif nearest_station_km is not None and nearest_station_km > 15.0:
        warnings.append(
            f"Nearest physical ground station is {nearest_station_km} km away; hyperlocal variance may be missed."
        )

    return {
        "data_quality_score": quality_score,
        "quality_tier": quality_tier,
        "is_heuristic_indicator": True,
        "methodology_note": (
            "Heuristic environmental data-quality score based on freshness, field completeness, "
            "source provenance, validity bounds, and station distance (NOT a statistically calibrated "
            "confidence probability)."
        ),
        "completeness_pct": round(completeness_ratio * 100.0, 1),
        "historical_completeness_pct": hist_completeness_pct,
        "missing_fields": missing_fields,
        "validity_issues": validity_issues,
        "warnings": warnings,
        "has_physical_station": station_obs_available,
        "nearest_station_km": nearest_station_km,
        "has_satellite_fire_feed": firms.get("status") in ("available", "simulated"),
        "primary_observation_type": (
            "station_observation"
            if station_obs_available
            else (
                "modeled_analysis"
                if air_quality.get("status") == "available" or weather.get("status") == "available"
                else "unavailable"
            )
        ),
        "freshness": freshness,
        "dimensions": {
            "freshness": freshness["status"],
            "source_availability": f"{available_sources}/5 active",
            "measurement_validity": "valid" if not validity_issues else f"{len(validity_issues)} issue(s)",
            "missing_values": f"{len(missing_fields)} missing",
            "unit_consistency": "normalized" if units_consistent else "check units",
            "sensor_location": "valid WGS84" if valid_coords else "incomplete coordinates",
            "station_distance": (
                f"{nearest_station_km} km" if nearest_station_km is not None else "No physical station"
            ),
            "historical_completeness": f"{hist_points_24h}/24h ({hist_completeness_pct}%)",
        },
    }
