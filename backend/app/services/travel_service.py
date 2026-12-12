"""Modular "Pollution Before You Go" (Travel Risk Checker) route & corridor intelligence service.

Workflow:
1. Obtain actual route geometry + optional genuine alternatives from Google Routes API v2
   (when GOOGLE_ROUTES_API_KEY is configured) or open OpenStreetMap OSRM where supported.
2. Decode polyline/GeoJSON geometry and sample route points every ~1-3 km (scaled gracefully
   for long-distance corridors to stay within upstream batch rate limits).
3. Batch-query Open-Meteo Air Quality & Weather APIs aligned to projected waypoint ETA
   from optional departure_time.
4. Query nearby physical monitoring stations (OpenAQ v3 and CPCB data.gov.in in India)
   and compute exact great-circle distance from each station to the nearest route segment.
5. Query NASA FIRMS satellite thermal anomalies across the route corridor bounding box
   (labeled strictly as unconfirmed satellite thermal anomalies, never confirmed fires).
6. Summarize average route exposure SEPARATELY from peak worst section, keep US AQI and
   Indian CPCB NAQI cleanly separated, and never fabricate missing data or silent mock fallbacks.
"""

import asyncio
import math
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..config import get_settings
from ..utils import ensure_utc_naive, haversine_km, pm25_to_us_aqi, to_iso_utc, utc_now
from .cpcb_aqi import compute_cpcb_from_hourly_history
from .data_quality import compute_freshness_status
from .external_apis import (
    WMO_WEATHER_LABELS,
    _classify_http_error,
    _fetch_cpcb_stations,
    _fetch_nasa_firms_fires,
    _fetch_openaq_stations,
    _get_with_retry,
    _parse_open_meteo_time,
    _redact_secrets,
    _wind_deg_to_cardinal,
    is_nasa_firms_configured,
)
from .geo_service import is_coordinates_in_india, validate_coordinates_and_radius

SUPPORTED_TRAVEL_MODES = ("driving", "walking", "cycling", "motorcycle", "public_transport")

_ROUTE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_TRAVEL_ANALYSIS_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}

MAX_BATCH_SAMPLE_POINTS = 32

MODE_LABELS: Dict[str, str] = {
    "driving": "Driving (Car / Cab)",
    "walking": "Walking",
    "cycling": "Cycling (Bicycle)",
    "motorcycle": "Motorcycle / Two-Wheeler",
    "public_transport": "Public Transport",
}

US_EPA_ROUTE_AQI_STANDARD: Dict[str, Any] = {
    "standard_name": "US EPA AQI (0-500 Scale)",
    "description": (
        "Route segments and markers use uniform US EPA Air Quality Index breakpoints. "
        "Missing or unavailable readings remain Grey rather than interpolated into a risk color."
    ),
    "tiers": [
        {"color_name": "green", "color_hex": "#22c55e", "label": "Lower Pollution Risk (Good)", "range": "0-50 US AQI"},
        {"color_name": "yellow", "color_hex": "#eab308", "label": "Moderate Pollution Risk (Moderate)", "range": "51-100 US AQI"},
        {"color_name": "orange", "color_hex": "#f97316", "label": "High Pollution Risk (Sensitive)", "range": "101-150 US AQI"},
        {"color_name": "red", "color_hex": "#ef4444", "label": "Very High Pollution Risk (Unhealthy+)", "range": "151+ US AQI"},
        {"color_name": "grey", "color_hex": "#94a3b8", "label": "Unavailable / Insufficient Data", "range": "No valid AQI"},
    ],
}


def classify_route_us_aqi_tier(us_aqi: Optional[float]) -> Dict[str, Any]:
    """Classify numeric US EPA AQI into consistent Green/Yellow/Orange/Red/Grey categories."""
    if us_aqi is None:
        return {
            "color_name": "grey",
            "color_hex": "#94a3b8",
            "risk_label": "Unavailable / Insufficient Data",
            "epa_category": "Unavailable",
            "aqi_range": "No valid AQI",
            "risk_level": "INSUFFICIENT_DATA",
        }
    try:
        val = float(us_aqi)
    except (TypeError, ValueError):
        val = -1.0
    if not math.isfinite(val) or val < 0:
        return {
            "color_name": "grey",
            "color_hex": "#94a3b8",
            "risk_label": "Unavailable / Insufficient Data",
            "epa_category": "Unavailable",
            "aqi_range": "No valid AQI",
            "risk_level": "INSUFFICIENT_DATA",
        }
    if val <= 50.0:
        return {
            "color_name": "green",
            "color_hex": "#22c55e",
            "risk_label": "Lower Pollution Risk",
            "epa_category": "Good",
            "aqi_range": "0-50 US AQI",
            "risk_level": "LOW",
        }
    if val <= 100.0:
        return {
            "color_name": "yellow",
            "color_hex": "#eab308",
            "risk_label": "Moderate Pollution Risk",
            "epa_category": "Moderate",
            "aqi_range": "51-100 US AQI",
            "risk_level": "MODERATE",
        }
    if val <= 150.0:
        return {
            "color_name": "orange",
            "color_hex": "#f97316",
            "risk_label": "High Pollution Risk",
            "epa_category": "Unhealthy for Sensitive Groups",
            "aqi_range": "101-150 US AQI",
            "risk_level": "HIGH",
        }
    return {
        "color_name": "red",
        "color_hex": "#ef4444",
        "risk_label": "Very High Pollution Risk",
        "epa_category": "Unhealthy to Hazardous",
        "aqi_range": "151+ US AQI",
        "risk_level": "CRITICAL" if val >= 200.0 else "HIGH",
    }


def clear_travel_cache() -> None:
    """Clear in-memory route and travel exposure caches (useful in tests or forced refresh)."""
    _ROUTE_CACHE.clear()
    _TRAVEL_ANALYSIS_CACHE.clear()


def normalize_travel_mode(raw_mode: Optional[str]) -> str:
    mode = str(raw_mode or "driving").strip().lower()
    if mode in ("transit", "bus", "train", "metro", "public_transit"):
        return "public_transport"
    if mode in ("cycling", "cycle", "bicycle", "bike", "bicycling"):
        return "cycling"
    if mode in ("two_wheeler", "scooter", "bike_motor"):
        return "motorcycle"
    if mode in ("walk", "foot", "pedestrian"):
        return "walking"
    if mode in ("car", "drive"):
        return "driving"
    if mode not in SUPPORTED_TRAVEL_MODES:
        raise ValueError(
            f"Unsupported travel_mode '{raw_mode}'. Allowed: {', '.join(SUPPORTED_TRAVEL_MODES)}."
        )
    return mode


def decode_encoded_polyline(encoded: str, precision: int = 5) -> List[List[float]]:
    """Decode a Google/OSRM encoded polyline string into [[latitude, longitude], ...] coordinates."""
    if not encoded:
        return []
    coords: List[List[float]] = []
    index = 0
    lat = 0
    lon = 0
    factor = float(10**precision)
    length = len(encoded)

    while index < length:
        for is_lon in (False, True):
            shift = 0
            result = 0
            while index < length:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            delta = ~(result >> 1) if (result & 1) else (result >> 1)
            if is_lon:
                lon += delta
            else:
                lat += delta
        coords.append([round(lat / factor, 6), round(lon / factor, 6)])
    return coords


def compute_cumulative_distances_km(coords: List[List[float]]) -> List[float]:
    """Compute cumulative great-circle distance in km along a polyline."""
    if not coords:
        return []
    cum = [0.0]
    running = 0.0
    for idx in range(1, len(coords)):
        seg = haversine_km(
            coords[idx - 1][0],
            coords[idx - 1][1],
            coords[idx][0],
            coords[idx][1],
        )
        running += seg
        cum.append(round(running, 3))
    return cum


def point_to_segment_distance_km(
    pt_lat: float,
    pt_lon: float,
    a_lat: float,
    a_lon: float,
    b_lat: float,
    b_lon: float,
) -> Tuple[float, float]:
    """Return (perpendicular_distance_km, fraction_t_along_segment_0_to_1) from P to segment AB."""
    if a_lat == b_lat and a_lon == b_lon:
        return haversine_km(pt_lat, pt_lon, a_lat, a_lon), 0.0

    # Local equirectangular projection centered on midpoint for sub-percent planar projection precision
    mean_lat_rad = math.radians((a_lat + b_lat + pt_lat) / 3.0)
    cos_lat = max(0.05, math.cos(mean_lat_rad))
    ax, ay = a_lon * cos_lat, a_lat
    bx, by = b_lon * cos_lat, b_lat
    px, py = pt_lon * cos_lat, pt_lat

    dx, dy = bx - ax, by - ay
    denom = dx * dx + dy * dy
    t = 0.0 if denom <= 1e-16 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / denom))
    proj_lat = a_lat + t * (b_lat - a_lat)
    proj_lon = a_lon + t * (b_lon - a_lon)
    return haversine_km(pt_lat, pt_lon, proj_lat, proj_lon), t


def closest_point_on_route(
    pt_lat: float,
    pt_lon: float,
    coords: List[List[float]],
    cum_distances: Optional[List[float]] = None,
) -> Dict[str, Any]:
    """Find shortest distance from a point to any route segment and its chainage along the route."""
    if not coords:
        return {"distance_km": None, "route_km": 0.0, "segment_index": 0}
    if len(coords) == 1:
        return {
            "distance_km": haversine_km(pt_lat, pt_lon, coords[0][0], coords[0][1]),
            "route_km": 0.0,
            "segment_index": 0,
        }

    cum = cum_distances if cum_distances and len(cum_distances) == len(coords) else compute_cumulative_distances_km(coords)
    best_dist = float("inf")
    best_route_km = 0.0
    best_seg_idx = 0

    for idx in range(len(coords) - 1):
        a_lat, a_lon = coords[idx]
        b_lat, b_lon = coords[idx + 1]
        d_km, t = point_to_segment_distance_km(pt_lat, pt_lon, a_lat, a_lon, b_lat, b_lon)
        if d_km < best_dist:
            best_dist = d_km
            seg_len = max(0.0, cum[idx + 1] - cum[idx])
            best_route_km = round(cum[idx] + t * seg_len, 2)
            best_seg_idx = idx

    return {
        "distance_km": round(best_dist, 2),
        "route_km": best_route_km,
        "segment_index": best_seg_idx,
    }


def sample_route_coordinates(
    coords: List[List[float]],
    interval_km: float = 2.0,
    total_duration_min: Optional[float] = None,
    max_samples: int = MAX_BATCH_SAMPLE_POINTS,
) -> Tuple[List[Dict[str, Any]], float, float]:
    """Resample decoded route polyline every `interval_km` km while capping batch API points cleanly."""
    if not coords:
        return [], 0.0, float(interval_km)

    req_interval = max(1.0, min(10.0, float(interval_km or 2.0)))
    cum = compute_cumulative_distances_km(coords)
    total_km = cum[-1] if cum else 0.0
    duration_val = float(total_duration_min or 0.0)

    if total_km < 0.05 or len(coords) == 1:
        origin_pt = coords[0]
        dest_pt = coords[-1]
        samples = [
            {
                "sample_index": 0,
                "label": "Origin",
                "latitude": round(origin_pt[0], 5),
                "longitude": round(origin_pt[1], 5),
                "distance_km": 0.0,
                "eta_minutes": 0.0,
            }
        ]
        if len(coords) > 1 and haversine_km(origin_pt[0], origin_pt[1], dest_pt[0], dest_pt[1]) > 0.01:
            samples.append(
                {
                    "sample_index": 1,
                    "label": "Destination",
                    "latitude": round(dest_pt[0], 5),
                    "longitude": round(dest_pt[1], 5),
                    "distance_km": round(total_km, 2),
                    "eta_minutes": round(duration_val, 1),
                }
            )
        return samples, round(total_km, 2), req_interval

    # Scale spacing dynamically only if route exceeds batch budget to protect upstream rate limits
    eff_interval = req_interval
    if total_km / eff_interval > max(2, max_samples - 1):
        eff_interval = round(total_km / float(max(2, max_samples - 1)), 2)

    target_distances: List[float] = [0.0]
    next_d = eff_interval
    while next_d < total_km - 0.15:
        target_distances.append(round(next_d, 3))
        next_d += eff_interval
    target_distances.append(round(total_km, 3))

    sampled: List[Dict[str, Any]] = []
    seg_idx = 0
    for s_idx, td in enumerate(target_distances):
        if td <= 0.0:
            lat, lon = coords[0]
        elif td >= total_km:
            lat, lon = coords[-1]
        else:
            while seg_idx < len(cum) - 2 and cum[seg_idx + 1] < td:
                seg_idx += 1
            d0 = cum[seg_idx]
            d1 = cum[seg_idx + 1]
            span = max(1e-6, d1 - d0)
            ratio = max(0.0, min(1.0, (td - d0) / span))
            lat = coords[seg_idx][0] + ratio * (coords[seg_idx + 1][0] - coords[seg_idx][0])
            lon = coords[seg_idx][1] + ratio * (coords[seg_idx + 1][1] - coords[seg_idx][1])

        eta_min = round((td / max(0.05, total_km)) * duration_val, 1) if duration_val > 0 else 0.0
        if s_idx == 0:
            lbl = "Origin"
        elif s_idx == len(target_distances) - 1:
            lbl = "Destination"
        else:
            lbl = f"Segment {s_idx} ({round(td, 1)} km)"

        sampled.append(
            {
                "sample_index": s_idx,
                "label": lbl,
                "latitude": round(float(lat), 5),
                "longitude": round(float(lon), 5),
                "distance_km": round(float(td), 2),
                "eta_minutes": eta_min,
            }
        )

    return sampled, round(total_km, 2), eff_interval


def _compute_route_corridor_bbox(coords: List[List[float]], buffer_km: float = 15.0) -> Dict[str, Any]:
    lats = [c[0] for c in coords]
    lons = [c[1] for c in coords]
    min_lat, max_lat = min(lats), max(lats)
    min_lon, max_lon = min(lons), max(lons)
    mid_lat = (min_lat + max_lat) / 2.0
    buf = max(2.0, min(50.0, float(buffer_km or 15.0)))
    d_lat = buf / 111.32
    cos_lat = max(0.1, math.cos(math.radians(mid_lat)))
    d_lon = buf / (111.32 * cos_lat)
    south = round(max(-90.0, min_lat - d_lat), 4)
    north = round(min(90.0, max_lat + d_lat), 4)
    west = round(max(-180.0, min_lon - d_lon), 4)
    east = round(min(180.0, max_lon + d_lon), 4)
    return {
        "west": west,
        "south": south,
        "east": east,
        "north": north,
        "string": f"{west},{south},{east},{north}",
    }


def _select_corridor_anchors(coords: List[List[float]], total_km: float, max_anchors: int = 3) -> List[List[float]]:
    if not coords:
        return []
    if len(coords) == 1 or total_km < 12.0:
        mid = coords[len(coords) // 2]
        return [mid] if total_km < 6.0 else [coords[0], coords[-1]]
    anchors = [coords[0]]
    if max_anchors >= 3:
        anchors.append(coords[len(coords) // 2])
    if max_anchors >= 4 and total_km >= 120.0:
        anchors.insert(1, coords[len(coords) // 3])
        anchors.insert(-1, coords[(2 * len(coords)) // 3])
    anchors.append(coords[-1])
    # Deduplicate close anchors (< 3 km)
    unique: List[List[float]] = []
    for pt in anchors:
        if all(haversine_km(pt[0], pt[1], u[0], u[1]) >= 3.0 for u in unique):
            unique.append(pt)
    return unique[:max_anchors]


def _parse_google_duration_seconds(raw_dur: Any) -> float:
    if raw_dur is None:
        return 0.0
    text = str(raw_dur).strip()
    if text.endswith("s"):
        text = text[:-1]
    try:
        return max(0.0, float(text))
    except (TypeError, ValueError):
        return 0.0


def _format_osrm_step_instruction(step: Dict[str, Any]) -> str:
    man = step.get("maneuver") or {}
    m_type = str(man.get("type") or "continue").replace("_", " ").strip()
    m_mod = str(man.get("modifier") or "").replace("_", " ").strip()
    name = str(step.get("name") or "").strip()
    if m_type == "depart":
        action = f"Head{' ' + m_mod if m_mod else ''}"
    elif m_type == "arrive":
        action = "Arrive at destination"
    else:
        action = f"{m_type.title()}{' ' + m_mod if m_mod else ''}"
    return f"{action} onto {name}" if name and m_type != "arrive" else action


async def _query_google_routes(
    client: httpx.AsyncClient,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    travel_mode: str,
    include_alternatives: bool,
    departure_dt_utc: Optional[datetime],
) -> Dict[str, Any]:
    settings = get_settings()
    google_mode_map = {
        "driving": "DRIVE",
        "walking": "WALK",
        "cycling": "BICYCLE",
        "motorcycle": "TWO_WHEELER",
        "public_transport": "TRANSIT",
    }
    google_mode = google_mode_map[travel_mode]
    body: Dict[str, Any] = {
        "origin": {"location": {"latLng": {"latitude": origin_lat, "longitude": origin_lon}}},
        "destination": {"location": {"latLng": {"latitude": dest_lat, "longitude": dest_lon}}},
        "travelMode": google_mode,
        "computeAlternativeRoutes": bool(include_alternatives and google_mode in ("DRIVE", "TWO_WHEELER", "WALK", "BICYCLE")),
        "polylineQuality": "HIGH_QUALITY",
        "polylineEncoding": "ENCODED_POLYLINE",
        "units": "METRIC",
    }
    if google_mode in ("DRIVE", "TWO_WHEELER"):
        body["routingPreference"] = "TRAFFIC_AWARE"
    if departure_dt_utc is not None and departure_dt_utc > utc_now() + timedelta(minutes=2):
        if google_mode in ("DRIVE", "TWO_WHEELER", "TRANSIT"):
            body["departureTime"] = to_iso_utc(departure_dt_utc)

    headers = {
        "Content-Type": "application/json",
        "X-Goog-Api-Key": settings.google_routes_api_key,
        "X-Goog-FieldMask": (
            "routes.duration,routes.distanceMeters,routes.polyline.encodedPolyline,"
            "routes.routeLabels,routes.description,"
            "routes.legs.steps.navigationInstruction,routes.legs.steps.distanceMeters,"
            "routes.legs.steps.staticDuration,routes.legs.steps.startLocation"
        ),
    }
    try:
        resp = await client.post(settings.google_routes_url, json=body, headers=headers)
        if resp.status_code in (401, 403):
            return {
                "status": "auth_error",
                "provider": "Google Routes API v2",
                "mode_supported": True,
                "routes": [],
                "error": "Google Routes API rejected GOOGLE_ROUTES_API_KEY. Verify key & Routes API billing/activation.",
            }
        if resp.status_code == 429:
            return {
                "status": "rate_limited",
                "provider": "Google Routes API v2",
                "mode_supported": True,
                "routes": [],
                "error": "Google Routes API quota/rate limit reached.",
            }
        resp.raise_for_status()
        data = resp.json() or {}
        raw_routes = data.get("routes") or []
        if not raw_routes:
            return {
                "status": "no_route_found",
                "provider": "Google Routes API v2",
                "mode_supported": travel_mode != "public_transport",
                "routes": [],
                "error": f"No {MODE_LABELS[travel_mode]} route found between selected origin and destination.",
            }

        routes_out: List[Dict[str, Any]] = []
        for idx, rt in enumerate(raw_routes[:3]):
            poly_obj = rt.get("polyline") or {}
            encoded = poly_obj.get("encodedPolyline") or ""
            coords = decode_encoded_polyline(encoded) if encoded else []
            if not coords:
                gj = poly_obj.get("geoJsonLinestring") or {}
                gj_coords = gj.get("coordinates") or []
                coords = [[float(c[1]), float(c[0])] for c in gj_coords if len(c) >= 2]
            if len(coords) < 2:
                continue
            dist_km = round(float(rt.get("distanceMeters") or 0.0) / 1000.0, 2)
            dur_min = round(_parse_google_duration_seconds(rt.get("duration")) / 60.0, 1)
            desc = (rt.get("description") or "").strip()

            steps_out: List[Dict[str, Any]] = []
            for leg in rt.get("legs") or []:
                for st in leg.get("steps") or []:
                    nav = st.get("navigationInstruction") or {}
                    instr = str(nav.get("instructions") or "").strip()
                    if not instr:
                        continue
                    loc = (st.get("startLocation") or {}).get("latLng") or {}
                    steps_out.append(
                        {
                            "step_index": len(steps_out) + 1,
                            "instruction": instr,
                            "maneuver": nav.get("maneuver"),
                            "distance_m": round(float(st.get("distanceMeters") or 0.0), 1),
                            "distance_km": round(float(st.get("distanceMeters") or 0.0) / 1000.0, 2),
                            "duration_min": round(_parse_google_duration_seconds(st.get("staticDuration")) / 60.0, 1),
                            "latitude": loc.get("latitude"),
                            "longitude": loc.get("longitude"),
                        }
                    )

            routes_out.append(
                {
                    "route_index": idx,
                    "label": f"Primary Route{f' ({desc})' if desc else ''}"
                    if idx == 0
                    else f"Alternative {idx}{f' ({desc})' if desc else ''}",
                    "is_primary": idx == 0,
                    "distance_km": dist_km if dist_km > 0 else compute_cumulative_distances_km(coords)[-1],
                    "duration_min": dur_min,
                    "geometry": coords,
                    "route_labels": rt.get("routeLabels") or [],
                    "steps": steps_out,
                    "directions_supported": len(steps_out) > 0,
                }
            )
        return {
            "status": "available" if routes_out else "no_route_found",
            "provider": "Google Routes API v2",
            "mode_supported": True,
            "mode_note": None,
            "routes": routes_out,
            "error": None if routes_out else "Routing response did not contain valid polyline coordinates.",
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error("Google Routes API", exc)
        return {
            "status": st_code,
            "provider": "Google Routes API v2",
            "mode_supported": True,
            "routes": [],
            "error": err_msg,
        }


async def _query_osrm_routes(
    client: httpx.AsyncClient,
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    travel_mode: str,
    include_alternatives: bool,
) -> Dict[str, Any]:
    settings = get_settings()
    if travel_mode == "public_transport":
        return {
            "status": "mode_unsupported",
            "provider": "OpenStreetMap OSRM",
            "mode_supported": False,
            "mode_note": (
                "Public transport timetable routing requires GOOGLE_ROUTES_API_KEY in backend/.env. "
                "OpenStreetMap OSRM supports driving, cycling, walking, and motorcycle road corridors."
            ),
            "routes": [],
            "error": "Public transport routing is not available without GOOGLE_ROUTES_API_KEY.",
        }

    if travel_mode == "walking":
        base = settings.osrm_foot_base_url.rstrip("/")
        provider_label = "OpenStreetMap OSRM (Foot Profile)"
        mode_note = "Pedestrian network routing via open OSM foot corridor."
    elif travel_mode == "cycling":
        base = settings.osrm_bike_base_url.rstrip("/")
        provider_label = "OpenStreetMap OSRM (Cycling Profile)"
        mode_note = "Bicycle network routing via OpenStreetMap cycling profile."
    elif travel_mode == "motorcycle":
        base = settings.osrm_base_url.rstrip("/")
        provider_label = "OpenStreetMap OSRM (Road Network)"
        mode_note = (
            "Routed via OSM road network (car/road profile proxy); two-wheeler shortcuts or "
            "restrictions require GOOGLE_ROUTES_API_KEY."
        )
    else:
        base = settings.osrm_base_url.rstrip("/")
        provider_label = "OpenStreetMap OSRM (Driving)"
        mode_note = None

    url = f"{base}/route/v1/driving/{round(origin_lon, 5)},{round(origin_lat, 5)};{round(dest_lon, 5)},{round(dest_lat, 5)}"
    params = {
        "overview": "full",
        "geometries": "polyline",
        "alternatives": "true" if include_alternatives else "false",
        "steps": "true",
    }

    try:
        resp = await _get_with_retry(client, url, params=params)
        if resp.status_code == 429:
            return {
                "status": "rate_limited",
                "provider": provider_label,
                "mode_supported": True,
                "mode_note": mode_note,
                "routes": [],
                "error": "OSRM routing service rate limit reached. Please retry briefly.",
            }
        resp.raise_for_status()
        payload = resp.json() or {}
        if payload.get("code") != "Ok":
            return {
                "status": "no_route_found",
                "provider": provider_label,
                "mode_supported": True,
                "mode_note": mode_note,
                "routes": [],
                "error": str(payload.get("message") or "No route found between the specified coordinates."),
            }

        raw_routes = payload.get("routes") or []
        routes_out: List[Dict[str, Any]] = []
        for idx, rt in enumerate(raw_routes[:3]):
            geom = rt.get("geometry")
            coords: List[List[float]] = []
            if isinstance(geom, str):
                coords = decode_encoded_polyline(geom)
            elif isinstance(geom, dict) and isinstance(geom.get("coordinates"), list):
                coords = [[float(c[1]), float(c[0])] for c in geom["coordinates"] if len(c) >= 2]
            if len(coords) < 2:
                continue
            dist_km = round(float(rt.get("distance") or 0.0) / 1000.0, 2)
            dur_min = round(float(rt.get("duration") or 0.0) / 60.0, 1)
            legs = rt.get("legs") or []
            summary_txt = str((legs[0] or {}).get("summary") or "").strip() if legs else ""

            steps_out: List[Dict[str, Any]] = []
            for leg in legs:
                for st in leg.get("steps") or []:
                    man = st.get("maneuver") or {}
                    loc = man.get("location") or []
                    instr = _format_osrm_step_instruction(st)
                    d_m = float(st.get("distance") or 0.0)
                    dur_s = float(st.get("duration") or 0.0)
                    steps_out.append(
                        {
                            "step_index": len(steps_out) + 1,
                            "instruction": instr,
                            "maneuver": man.get("type"),
                            "distance_m": round(d_m, 1),
                            "distance_km": round(d_m / 1000.0, 2),
                            "duration_min": round(dur_s / 60.0, 1),
                            "latitude": round(float(loc[1]), 5) if len(loc) >= 2 else None,
                            "longitude": round(float(loc[0]), 5) if len(loc) >= 2 else None,
                        }
                    )

            routes_out.append(
                {
                    "route_index": idx,
                    "label": (
                        f"Primary Route{f' via {summary_txt}' if summary_txt else ''}"
                        if idx == 0
                        else f"Alternative {idx}{f' via {summary_txt}' if summary_txt else ''}"
                    ),
                    "is_primary": idx == 0,
                    "distance_km": dist_km if dist_km > 0 else compute_cumulative_distances_km(coords)[-1],
                    "duration_min": dur_min,
                    "geometry": coords,
                    "route_labels": ["DEFAULT_ROUTE"] if idx == 0 else ["ALTERNATIVE_ROUTE"],
                    "steps": steps_out,
                    "directions_supported": len(steps_out) > 0,
                }
            )

        return {
            "status": "available" if routes_out else "no_route_found",
            "provider": provider_label,
            "mode_supported": True,
            "mode_note": mode_note,
            "routes": routes_out,
            "error": None if routes_out else "Routing service returned empty path geometry.",
        }
    except Exception as exc:
        st_code, err_msg = _classify_http_error(provider_label, exc)
        return {
            "status": st_code,
            "provider": provider_label,
            "mode_supported": True,
            "mode_note": mode_note,
            "routes": [],
            "error": err_msg,
        }


async def get_travel_routes(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    travel_mode: str = "driving",
    sample_interval_km: float = 2.0,
    include_alternatives: bool = True,
    departure_time: Optional[datetime] = None,
    force_refresh: bool = False,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Fetch route geometry, alternatives (if provided), and distance-spaced sample points."""
    o_lat, o_lon, _ = validate_coordinates_and_radius(origin_lat, origin_lon, 10.0)
    d_lat, d_lon, _ = validate_coordinates_and_radius(dest_lat, dest_lon, 10.0)
    mode = normalize_travel_mode(travel_mode)
    interval = max(1.0, min(5.0, float(sample_interval_km or 2.0)))
    settings = get_settings()

    # Handle same-point or ultra-short (< 50 m) origin/destination cleanly without failing OSRM
    straight_km = haversine_km(o_lat, o_lon, d_lat, d_lon)
    if straight_km < 0.05 and mode != "public_transport":
        tiny_coords = [[round(o_lat, 5), round(o_lon, 5)], [round(d_lat, 5), round(d_lon, 5)]]
        samples, dist_km, eff_int = sample_route_coordinates(tiny_coords, interval_km=interval, total_duration_min=1.0)
        return {
            "status": "available",
            "provider": "Direct Same-Area Corridor",
            "mode_supported": True,
            "mode_note": "Origin and destination are within 50 meters; evaluating hyperlocal conditions directly.",
            "travel_mode": mode,
            "alternatives_available": False,
            "routes": [
                {
                    "route_index": 0,
                    "label": "Local Immediate Vicinity",
                    "is_primary": True,
                    "distance_km": dist_km,
                    "duration_min": 1.0,
                    "geometry": tiny_coords,
                    "sample_points": samples,
                    "requested_sample_interval_km": interval,
                    "effective_sample_interval_km": eff_int,
                    "steps": [],
                    "directions_supported": False,
                }
            ],
            "cached": False,
            "error": None,
        }

    dep_utc = ensure_utc_naive(departure_time) if departure_time is not None else None
    dep_bucket = dep_utc.strftime("%Y%m%d%H") if dep_utc else "now"
    cache_key = (
        f"{round(o_lat,4)},{round(o_lon,4)}->{round(d_lat,4)},{round(d_lon,4)}:"
        f"{mode}:{round(interval,1)}:{int(include_alternatives)}:{dep_bucket}"
    )
    now_mono = time.monotonic()
    is_mock = client is not None and isinstance(getattr(client, "_transport", None), httpx.MockTransport)
    if not force_refresh and not is_mock and cache_key in _ROUTE_CACHE:
        cached_at, cached_res = _ROUTE_CACHE[cache_key]
        if now_mono - cached_at < settings.travel_cache_ttl_seconds:
            return {**cached_res, "cached": True}

    own_client = client is None
    active_client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(settings.external_api_timeout_seconds),
        headers={"User-Agent": settings.geocoding_user_agent},
    )
    try:
        if settings.google_routes_api_key:
            res = await _query_google_routes(
                active_client,
                o_lat,
                o_lon,
                d_lat,
                d_lon,
                mode,
                include_alternatives,
                dep_utc,
            )
        else:
            res = await _query_osrm_routes(
                active_client,
                o_lat,
                o_lon,
                d_lat,
                d_lon,
                mode,
                include_alternatives,
            )
    finally:
        if own_client:
            await active_client.aclose()

    enriched_routes: List[Dict[str, Any]] = []
    for rt in res.get("routes") or []:
        samples, computed_km, eff_int = sample_route_coordinates(
            rt["geometry"],
            interval_km=interval,
            total_duration_min=rt.get("duration_min"),
        )
        enriched_routes.append(
            {
                **rt,
                "distance_km": rt.get("distance_km") or computed_km,
                "sample_points": samples,
                "requested_sample_interval_km": interval,
                "effective_sample_interval_km": eff_int,
            }
        )

    payload = {
        "status": res.get("status", "unavailable"),
        "provider": res.get("provider"),
        "mode_supported": bool(res.get("mode_supported", True)),
        "mode_note": res.get("mode_note"),
        "travel_mode": mode,
        "alternatives_available": len(enriched_routes) > 1,
        "routes": enriched_routes,
        "cached": False,
        "error": _redact_secrets(str(res.get("error"))) if res.get("error") else None,
    }
    if not is_mock and payload["status"] == "available" and enriched_routes:
        _ROUTE_CACHE[cache_key] = (now_mono, payload)
    return payload


def _pick_closest_hour_idx(hourly_times: List[str], utc_offset_seconds: int, target_utc: datetime) -> int:
    if not hourly_times:
        return -1
    best_idx = 0
    best_diff = float("inf")
    for idx, t_str in enumerate(hourly_times):
        dt = _parse_open_meteo_time(t_str, utc_offset_seconds)
        diff = abs((dt - target_utc).total_seconds())
        if diff < best_diff:
            best_diff = diff
            best_idx = idx
    return best_idx


async def fetch_corridor_modeled_telemetry(
    sample_points: List[Dict[str, Any]],
    departure_dt_utc: Optional[datetime] = None,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Batch-fetch Open-Meteo Air Quality & Weather across sampled route coordinates."""
    settings = get_settings()
    if not sample_points:
        return {
            "aq_status": "unavailable",
            "weather_status": "unavailable",
            "aq_provider": "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
            "weather_provider": "Open-Meteo Weather API",
            "aq_error": "No sampled route points supplied.",
            "weather_error": "No sampled route points supplied.",
            "points": [],
        }

    lats_csv = ",".join(str(round(p["latitude"], 4)) for p in sample_points)
    lons_csv = ",".join(str(round(p["longitude"], 4)) for p in sample_points)

    aq_params = {
        "latitude": lats_csv,
        "longitude": lons_csv,
        "hourly": (
            "pm2_5,pm10,nitrogen_dioxide,sulphur_dioxide,"
            "carbon_monoxide,ozone,us_aqi,european_aqi"
        ),
        "past_days": 1,
        "forecast_days": 5,
        "timezone": "UTC",
    }
    w_params = {
        "latitude": lats_csv,
        "longitude": lons_csv,
        "hourly": (
            "temperature_2m,relative_humidity_2m,apparent_temperature,"
            "precipitation,rain,wind_speed_10m,wind_direction_10m,weather_code"
        ),
        "past_days": 1,
        "forecast_days": 5,
        "timezone": "UTC",
    }

    own_client = client is None
    active_client = client or httpx.AsyncClient(timeout=httpx.Timeout(settings.external_api_timeout_seconds))

    async def _get_aq() -> Tuple[str, Optional[List[Dict[str, Any]]], Optional[str]]:
        try:
            resp = await _get_with_retry(active_client, settings.open_meteo_air_quality_url, params=aq_params)
            if resp.status_code == 429:
                return "rate_limited", None, "Open-Meteo Air Quality rate limit reached (HTTP 429)."
            resp.raise_for_status()
            raw = resp.json()
            items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
            return ("available" if items else "unavailable"), items, (None if items else "Empty AQ response")
        except Exception as exc:
            st, err = _classify_http_error("Open-Meteo Air Quality", exc)
            return st, None, err

    async def _get_weather() -> Tuple[str, Optional[List[Dict[str, Any]]], Optional[str]]:
        try:
            resp = await _get_with_retry(active_client, settings.open_meteo_weather_url, params=w_params)
            if resp.status_code == 429:
                return "rate_limited", None, "Open-Meteo Weather rate limit reached (HTTP 429)."
            resp.raise_for_status()
            raw = resp.json()
            items = raw if isinstance(raw, list) else ([raw] if isinstance(raw, dict) else [])
            return ("available" if items else "unavailable"), items, (None if items else "Empty weather response")
        except Exception as exc:
            st, err = _classify_http_error("Open-Meteo Weather", exc)
            return st, None, err

    try:
        (aq_status, aq_items, aq_err), (w_status, w_items, w_err) = await asyncio.gather(
            _get_aq(), _get_weather()
        )
    finally:
        if own_client:
            await active_client.aclose()

    now_utc = utc_now()
    base_dep_utc = ensure_utc_naive(departure_dt_utc) or now_utc
    combined_points: List[Dict[str, Any]] = []

    for idx, pt in enumerate(sample_points):
        eta_min = float(pt.get("eta_minutes") or 0.0)
        target_utc = base_dep_utc + timedelta(minutes=eta_min)
        is_future_forecast = target_utc > now_utc + timedelta(minutes=45)
        obs_type = "modeled_forecast" if is_future_forecast else "modeled_analysis"

        aq_block = aq_items[idx] if aq_items and idx < len(aq_items) else None
        w_block = w_items[idx] if w_items and idx < len(w_items) else None

        pm25 = pm10 = no2 = so2 = co_mg = o3 = us_aqi = eu_aqi = None
        aq_ts: Optional[str] = None
        aq_freshness = compute_freshness_status(None, settings.stale_data_threshold_minutes)
        cpcb_ref: Optional[Dict[str, Any]] = None
        in_india = is_coordinates_in_india(pt["latitude"], pt["longitude"])

        if isinstance(aq_block, dict) and isinstance(aq_block.get("hourly"), dict):
            h = aq_block["hourly"]
            times = h.get("time") or []
            utc_off = int(aq_block.get("utc_offset_seconds") or 0)
            h_idx = _pick_closest_hour_idx(times, utc_off, target_utc)
            if 0 <= h_idx < len(times):
                dt_matched = _parse_open_meteo_time(times[h_idx], utc_off)
                aq_ts = to_iso_utc(dt_matched)
                aq_freshness = (
                    {
                        "status": "forecast",
                        "age_minutes": 0,
                        "is_stale": False,
                        "is_delayed": False,
                        "label": "Modeled Forecast",
                    }
                    if dt_matched > now_utc + timedelta(minutes=45)
                    else compute_freshness_status(aq_ts, settings.stale_data_threshold_minutes)
                )

                def _at(key: str) -> Optional[float]:
                    arr = h.get(key) or []
                    v = arr[h_idx] if h_idx < len(arr) else None
                    if v is None:
                        return None
                    try:
                        num = float(v)
                        return num if math.isfinite(num) and num >= 0 else None
                    except (TypeError, ValueError):
                        return None

                pm25 = _at("pm2_5")
                pm10 = _at("pm10")
                no2 = _at("nitrogen_dioxide")
                so2 = _at("sulphur_dioxide")
                co_ug = _at("carbon_monoxide")
                co_mg = round(co_ug / 1000.0, 3) if co_ug is not None else None
                o3 = _at("ozone")
                us_aqi = _at("us_aqi")
                if us_aqi is None and pm25 is not None:
                    us_aqi = pm25_to_us_aqi(pm25)
                eu_aqi = _at("european_aqi")

                if in_india:
                    start_hist = max(0, h_idx - 23)
                    hist_rows = []
                    for j in range(start_hist, h_idx + 1):
                        dt_j = _parse_open_meteo_time(times[j], utc_off)
                        hist_rows.append(
                            {
                                "timestamp": to_iso_utc(dt_j),
                                "pm25": (h.get("pm2_5") or [None])[j] if j < len(h.get("pm2_5") or []) else None,
                                "pm10": (h.get("pm10") or [None])[j] if j < len(h.get("pm10") or []) else None,
                                "no2": (h.get("nitrogen_dioxide") or [None])[j] if j < len(h.get("nitrogen_dioxide") or []) else None,
                                "so2": (h.get("sulphur_dioxide") or [None])[j] if j < len(h.get("sulphur_dioxide") or []) else None,
                                "co_ug_m3": (h.get("carbon_monoxide") or [None])[j] if j < len(h.get("carbon_monoxide") or []) else None,
                                "o3": (h.get("ozone") or [None])[j] if j < len(h.get("ozone") or []) else None,
                            }
                        )
                    cpcb_ref = compute_cpcb_from_hourly_history(hist_rows)

        temp_c = app_temp_c = hum_pct = precip_mm = rain_mm = wind_kmh = wind_deg = None
        weather_cond = None
        w_ts: Optional[str] = None
        if isinstance(w_block, dict) and isinstance(w_block.get("hourly"), dict):
            wh = w_block["hourly"]
            w_times = wh.get("time") or []
            w_off = int(w_block.get("utc_offset_seconds") or 0)
            w_idx = _pick_closest_hour_idx(w_times, w_off, target_utc)
            if 0 <= w_idx < len(w_times):
                dt_w = _parse_open_meteo_time(w_times[w_idx], w_off)
                w_ts = to_iso_utc(dt_w)

                def _wat(key: str) -> Optional[float]:
                    arr = wh.get(key) or []
                    v = arr[w_idx] if w_idx < len(arr) else None
                    if v is None:
                        return None
                    try:
                        num = float(v)
                        return num if math.isfinite(num) else None
                    except (TypeError, ValueError):
                        return None

                temp_c = _wat("temperature_2m")
                app_temp_c = _wat("apparent_temperature")
                hum_pct = _wat("relative_humidity_2m")
                precip_mm = _wat("precipitation")
                rain_mm = _wat("rain")
                wind_kmh = _wat("wind_speed_10m")
                wind_deg = _wat("wind_direction_10m")
                wc_num = _wat("weather_code")
                weather_cond = (
                    WMO_WEATHER_LABELS.get(int(wc_num), "Observed")
                    if wc_num is not None
                    else None
                )

        has_aq_vals = any(v is not None for v in (pm25, pm10, no2, so2, o3, us_aqi))
        tier = classify_route_us_aqi_tier(us_aqi)
        combined_points.append(
            {
                **pt,
                "in_india": in_india,
                "observation_type": obs_type if has_aq_vals or temp_c is not None else "unavailable",
                "aqi_scale": "US AQI" if us_aqi is not None else None,
                "us_aqi": round(us_aqi, 1) if us_aqi is not None else None,
                "color_name": tier["color_name"],
                "color_hex": tier["color_hex"],
                "risk_label": tier["risk_label"],
                "epa_category": tier["epa_category"],
                "aqi_range": tier["aqi_range"],
                "european_aqi": round(eu_aqi, 1) if eu_aqi is not None else None,
                "cpcb_applicable": in_india,
                "cpcb_aqi_modeled_ref": (
                    cpcb_ref.get("official_aqi")
                    if in_india and isinstance(cpcb_ref, dict) and cpcb_ref.get("official_aqi_available")
                    else None
                ),
                "cpcb_category_ref": (
                    cpcb_ref.get("category")
                    if in_india and isinstance(cpcb_ref, dict) and cpcb_ref.get("official_aqi_available")
                    else ("Outside CPCB Jurisdiction" if not in_india else "Insufficient 24h Modeled Completeness")
                ),
                "pm25": round(pm25, 1) if pm25 is not None else None,
                "pm10": round(pm10, 1) if pm10 is not None else None,
                "no2": round(no2, 1) if no2 is not None else None,
                "so2": round(so2, 1) if so2 is not None else None,
                "o3": round(o3, 1) if o3 is not None else None,
                "co_mg_m3": co_mg,
                "temperature_c": round(temp_c, 1) if temp_c is not None else None,
                "apparent_temp_c": round(app_temp_c, 1) if app_temp_c is not None else None,
                "humidity_pct": round(hum_pct, 1) if hum_pct is not None else None,
                "precipitation_mm": round(precip_mm, 2) if precip_mm is not None else None,
                "rain_mm": round(rain_mm, 2) if rain_mm is not None else None,
                "wind_speed_kmh": round(wind_kmh, 1) if wind_kmh is not None else None,
                "wind_direction_deg": round(wind_deg, 0) if wind_deg is not None else None,
                "wind_direction_cardinal": _wind_deg_to_cardinal(wind_deg),
                "weather_condition": weather_cond,
                "aq_source": "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
                "aq_timestamp": aq_ts,
                "weather_source": "Open-Meteo Weather API",
                "weather_timestamp": w_ts,
                "freshness": aq_freshness,
                "units": {
                    "pm25": "µg/m³",
                    "pm10": "µg/m³",
                    "no2": "µg/m³",
                    "so2": "µg/m³",
                    "o3": "µg/m³",
                    "co_mg_m3": "mg/m³",
                    "us_aqi": "US AQI",
                    "temperature_c": "°C",
                    "humidity_pct": "%",
                    "wind_speed_kmh": "km/h",
                    "precipitation_mm": "mm",
                },
            }
        )

    return {
        "aq_status": aq_status,
        "weather_status": w_status,
        "aq_provider": "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
        "weather_provider": "Open-Meteo Weather API",
        "aq_error": aq_err,
        "weather_error": w_err,
        "points": combined_points,
    }


async def fetch_corridor_nearby_stations(
    route_coords: List[List[float]],
    buffer_km: float = 15.0,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Retrieve OpenAQ v3 & CPCB physical stations along route anchors and compute route distance."""
    settings = get_settings()
    if not route_coords:
        return {
            "status": "unavailable",
            "stations": [],
            "count": 0,
            "openaq_status": "unavailable",
            "cpcb_status": "unavailable",
            "message": "No route coordinates supplied.",
        }

    cum = compute_cumulative_distances_km(route_coords)
    total_km = cum[-1] if cum else 0.0
    anchors = _select_corridor_anchors(route_coords, total_km, max_anchors=3)
    buf = max(2.0, min(50.0, float(buffer_km or 15.0)))
    query_radius = min(25.0, buf)

    own_client = client is None
    active_client = client or httpx.AsyncClient(timeout=httpx.Timeout(settings.external_api_timeout_seconds))
    try:
        tasks = []
        task_meta = []
        for anc_lat, anc_lon in anchors:
            tasks.append(_fetch_openaq_stations(active_client, anc_lat, anc_lon, radius_km=query_radius))
            task_meta.append("openaq")
            if is_coordinates_in_india(anc_lat, anc_lon):
                tasks.append(_fetch_cpcb_stations(active_client, anc_lat, anc_lon, "", radius_km=query_radius))
                task_meta.append("cpcb")
        responses = await asyncio.gather(*tasks, return_exceptions=True)
    finally:
        if own_client:
            await active_client.aclose()

    dedup: Dict[str, Dict[str, Any]] = {}
    openaq_statuses: List[str] = []
    cpcb_statuses: List[str] = []
    any_in_india = any(is_coordinates_in_india(a[0], a[1]) for a in anchors)

    for kind, resp in zip(task_meta, responses):
        if isinstance(resp, Exception):
            if kind == "openaq":
                openaq_statuses.append("unavailable")
            else:
                cpcb_statuses.append("unavailable")
            continue
        st_status = resp.get("status", "unavailable")
        if kind == "openaq":
            openaq_statuses.append(st_status)
        else:
            cpcb_statuses.append(st_status)

        for st in resp.get("stations") or []:
            ext_id = str(st.get("external_id") or st.get("name") or "")
            if not ext_id:
                continue
            try:
                st_lat = float(st["latitude"])
                st_lon = float(st["longitude"])
            except (TypeError, ValueError, KeyError):
                continue
            route_rel = closest_point_on_route(st_lat, st_lon, route_coords, cum)
            dist_route = route_rel["distance_km"]
            if dist_route is None or dist_route > buf:
                continue

            enriched = {
                **st,
                "latitude": round(st_lat, 5),
                "longitude": round(st_lon, 5),
                "distance_from_route_km": dist_route,
                "closest_route_km": route_rel["route_km"],
                "closest_segment_index": route_rel["segment_index"],
                "aqi_scale": "CPCB NAQI" if st.get("cpcb_aqi") is not None else ("US AQI (PM2.5 derived)" if st.get("us_aqi") is not None else None),
                "units": {
                    "pm25": "µg/m³",
                    "pm10": "µg/m³",
                    "no2": "µg/m³",
                    "so2": "µg/m³",
                    "o3": "µg/m³",
                    "co_mg_m3": "mg/m³",
                },
            }
            existing = dedup.get(ext_id)
            if existing is None or dist_route < existing["distance_from_route_km"]:
                dedup[ext_id] = enriched

    stations_sorted = sorted(dedup.values(), key=lambda s: s["distance_from_route_km"])

    def _agg_status(statuses: List[str], default_if_empty: str) -> str:
        if not statuses:
            return default_if_empty
        if "available" in statuses:
            return "available"
        if "no_stations_nearby" in statuses:
            return "no_stations_nearby"
        if "rate_limited" in statuses:
            return "rate_limited"
        if "auth_error" in statuses:
            return "auth_error"
        if "unconfigured" in statuses:
            return "unconfigured"
        return statuses[0]

    oaq_state = _agg_status(openaq_statuses, "unconfigured" if not settings.openaq_api_key else "unavailable")
    cpcb_state = _agg_status(
        cpcb_statuses,
        "outside_region" if not any_in_india else ("unconfigured" if not settings.data_gov_in_api_key else "unavailable"),
    )

    if stations_sorted:
        overall_status = "available"
        msg = f"Found {len(stations_sorted)} ground monitoring station(s) within {buf:.0f} km of the route."
    elif oaq_state == "unconfigured" and cpcb_state in ("unconfigured", "outside_region"):
        overall_status = "insufficient_monitoring"
        msg = (
            "Insufficient local monitoring: ground station API keys (OPENAQ_API_KEY / DATA_GOV_IN_API_KEY) "
            "are not configured; corridor relies on Open-Meteo gridded models."
        )
    elif oaq_state in ("rate_limited", "auth_error", "unavailable") and not cpcb_statuses:
        overall_status = oaq_state
        msg = "Ground monitoring station lookup unavailable or rate-limited."
    else:
        overall_status = "no_stations_nearby"
        msg = f"No physical monitoring stations detected within {buf:.0f} km of the route corridor."

    return {
        "status": overall_status,
        "openaq_status": oaq_state,
        "cpcb_status": cpcb_state,
        "buffer_km": buf,
        "count": len(stations_sorted),
        "stations": stations_sorted,
        "message": msg,
    }


async def fetch_corridor_firms_anomalies(
    route_coords: List[List[float]],
    buffer_km: float = 15.0,
    days: int = 2,
    force_refresh: bool = False,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Query NASA FIRMS satellite thermal anomalies along the route corridor bounding box."""
    if not route_coords:
        return {
            "status": "unavailable",
            "configured": is_nasa_firms_configured(),
            "count": 0,
            "detections": [],
            "message": "No route geometry provided for FIRMS scan.",
        }
    if not is_nasa_firms_configured():
        return {
            "status": "unconfigured",
            "configured": False,
            "count": 0,
            "detections": [],
            "limitations": (
                "Satellite hotspots indicate thermal anomalies (~375 m-1 km pixels), NOT confirmed fires."
            ),
            "message": "NASA_FIRMS_MAP_KEY is not configured in backend/.env.",
            "error": None,
        }

    settings = get_settings()
    bbox = _compute_route_corridor_bbox(route_coords, buffer_km=buffer_km)
    cum = compute_cumulative_distances_km(route_coords)
    mid_pt = route_coords[len(route_coords) // 2]

    own_client = client is None
    active_client = client or httpx.AsyncClient(timeout=httpx.Timeout(12.0, connect=6.0))
    try:
        # Check span; if corridor bbox spans > 8 deg, query up to 2 sub-boxes (origin half + dest half)
        lat_span = abs(bbox["north"] - bbox["south"])
        lon_span = abs(bbox["east"] - bbox["west"])
        if (lat_span > 8.0 or lon_span > 8.0) and len(route_coords) >= 4:
            half = len(route_coords) // 2
            sub_boxes = [
                _compute_route_corridor_bbox(route_coords[: half + 1], buffer_km=buffer_km),
                _compute_route_corridor_bbox(route_coords[half:], buffer_km=buffer_km),
            ]
        else:
            sub_boxes = [bbox]

        results = await asyncio.gather(
            *[
                _fetch_nasa_firms_fires(
                    client=active_client,
                    lat=mid_pt[0],
                    lon=mid_pt[1],
                    west=sb["west"],
                    south=sb["south"],
                    east=sb["east"],
                    north=sb["north"],
                    day_range=max(1, min(5, int(days))),
                    source=settings.nasa_firms_source,
                    force_refresh=force_refresh,
                )
                for sb in sub_boxes
            ]
        )
    finally:
        if own_client:
            await active_client.aclose()

    dedup: Dict[str, Dict[str, Any]] = {}
    first_res = results[0]
    for res in results:
        if res.get("status") != "available":
            continue
        for det in res.get("detections") or res.get("fires") or []:
            d_lat = float(det["latitude"])
            d_lon = float(det["longitude"])
            rel = closest_point_on_route(d_lat, d_lon, route_coords, cum)
            if rel["distance_km"] is None or rel["distance_km"] > max(2.0, buffer_km):
                continue
            key = f"{round(d_lat,4)}:{round(d_lon,4)}:{det.get('acq_date')}:{det.get('acq_time')}:{det.get('satellite')}"
            if key not in dedup:
                dedup[key] = {
                    **det,
                    "distance_from_route_km": rel["distance_km"],
                    "closest_route_km": rel["route_km"],
                    "closest_segment_index": rel["segment_index"],
                }

    detections_sorted = sorted(dedup.values(), key=lambda x: x["distance_from_route_km"])
    statuses = [r.get("status", "unavailable") for r in results]
    final_status = "available" if "available" in statuses else statuses[0]

    return {
        "status": final_status,
        "configured": True,
        "source": first_res.get("source") or settings.nasa_firms_source,
        "bbox": bbox,
        "requested_days": max(1, min(5, int(days))),
        "count": len(detections_sorted),
        "detections": detections_sorted,
        "fetched_at": first_res.get("fetched_at") or to_iso_utc(utc_now()),
        "limitations": (
            "NASA FIRMS thermal anomalies are satellite infrared detections (~375 m-1 km pixels). "
            "They do NOT automatically confirm active roadside fires or waste burning."
        ),
        "message": (
            f"{len(detections_sorted)} NASA satellite thermal anomaly observation(s) detected within {buffer_km:.0f} km of the route corridor (not confirmed fires)."
            if detections_sorted
            else (
                first_res.get("message")
                if final_status != "available"
                else "No satellite thermal anomalies were returned along this route corridor for the requested time window."
            )
        ),
        "error": first_res.get("error") if final_status != "available" else None,
    }


def _mean_or_none(vals: List[Optional[float]], digits: int = 1) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if not clean:
        return None
    return round(sum(clean) / len(clean), digits)


def _max_or_none(vals: List[Optional[float]], digits: int = 1) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if not clean:
        return None
    return round(max(clean), digits)


def _min_or_none(vals: List[Optional[float]], digits: int = 1) -> Optional[float]:
    clean = [float(v) for v in vals if v is not None and math.isfinite(float(v))]
    if not clean:
        return None
    return round(min(clean), digits)


def _aqi_to_risk_points(us_aqi: Optional[float]) -> Optional[float]:
    if us_aqi is None:
        return None
    if us_aqi <= 50:
        return (us_aqi / 50.0) * 25.0
    if us_aqi <= 100:
        return 25.0 + ((us_aqi - 50.0) / 50.0) * 25.0
    if us_aqi <= 150:
        return 50.0 + ((us_aqi - 100.0) / 50.0) * 20.0
    if us_aqi <= 200:
        return 70.0 + ((us_aqi - 150.0) / 50.0) * 15.0
    return min(100.0, 85.0 + ((us_aqi - 200.0) / 100.0) * 15.0)


def _categorize_exposure_score(score: Optional[float]) -> str:
    if score is None:
        return "INSUFFICIENT_DATA"
    if score >= 75:
        return "CRITICAL"
    if score >= 52:
        return "HIGH"
    if score >= 28:
        return "MODERATE"
    return "LOW"


def _build_route_exposure_assessment(
    route_meta: Dict[str, Any],
    corridor_points: List[Dict[str, Any]],
    aq_status: str,
    weather_status: str,
    aq_error: Optional[str],
    weather_error: Optional[str],
    stations_info: Dict[str, Any],
    firms_info: Dict[str, Any],
    travel_mode: str,
    buffer_km: float,
) -> Dict[str, Any]:
    """Compute transparent route-average vs worst-section summary, hotspots, confidence, and precautions."""
    aq_valid_pts = [p for p in corridor_points if p.get("us_aqi") is not None or p.get("pm25") is not None]
    w_valid_pts = [p for p in corridor_points if p.get("temperature_c") is not None]
    stations = stations_info.get("stations") or []
    firms_dets = firms_info.get("detections") or []

    # Average route exposure across sampled segments (distinct from peak!)
    avg_us_aqi = _mean_or_none([p.get("us_aqi") for p in corridor_points], 1)
    avg_pm25 = _mean_or_none([p.get("pm25") for p in corridor_points], 1)
    avg_pm10 = _mean_or_none([p.get("pm10") for p in corridor_points], 1)
    avg_no2 = _mean_or_none([p.get("no2") for p in corridor_points], 1)
    avg_so2 = _mean_or_none([p.get("so2") for p in corridor_points], 1)
    avg_o3 = _mean_or_none([p.get("o3") for p in corridor_points], 1)
    avg_co = _mean_or_none([p.get("co_mg_m3") for p in corridor_points], 3)

    avg_temp = _mean_or_none([p.get("temperature_c") for p in corridor_points], 1)
    min_temp = _min_or_none([p.get("temperature_c") for p in corridor_points], 1)
    max_temp = _max_or_none([p.get("temperature_c") for p in corridor_points], 1)
    max_app_temp = _max_or_none([p.get("apparent_temp_c") for p in corridor_points], 1)
    avg_hum = _mean_or_none([p.get("humidity_pct") for p in corridor_points], 1)
    avg_wind = _mean_or_none([p.get("wind_speed_kmh") for p in corridor_points], 1)
    max_precip = _max_or_none([p.get("precipitation_mm") for p in corridor_points], 2)

    # Identify worst observed/modeled route section strictly by highest US AQI -> PM2.5 -> PM10
    peak_pt = None
    if aq_valid_pts:
        peak_pt = max(
            aq_valid_pts,
            key=lambda p: (
                float(p["us_aqi"]) if p.get("us_aqi") is not None else -1.0,
                float(p["pm25"]) if p.get("pm25") is not None else -1.0,
                float(p["pm10"]) if p.get("pm10") is not None else -1.0,
            ),
        )

    peak_us_aqi = peak_pt.get("us_aqi") if peak_pt else None
    peak_pm25 = _max_or_none([p.get("pm25") for p in corridor_points], 1)
    peak_pm10 = _max_or_none([p.get("pm10") for p in corridor_points], 1)
    peak_no2 = _max_or_none([p.get("no2") for p in corridor_points], 1)
    peak_so2 = _max_or_none([p.get("so2") for p in corridor_points], 1)
    peak_o3 = _max_or_none([p.get("o3") for p in corridor_points], 1)

    has_any_aq = bool(aq_valid_pts) or bool(stations)
    has_any_weather = bool(w_valid_pts)

    if not has_any_aq and not has_any_weather:
        exposure_score = None
        exposure_category = "INSUFFICIENT_DATA"
        contributing_factors = [
            {
                "factor": "Environmental Data Unavailable",
                "impact_points": 0.0,
                "detail": (
                    f"Neither modeled air/weather feeds ({aq_error or weather_error or 'offline'}) "
                    "nor physical stations returned usable readings along this corridor."
                ),
            }
        ]
    else:
        contributing_factors: List[Dict[str, Any]] = []
        base_avg_pts = _aqi_to_risk_points(avg_us_aqi)
        base_peak_pts = _aqi_to_risk_points(peak_us_aqi)

        # Fallback if only physical station US AQI exists and modeled AQ timed out
        if base_avg_pts is None and stations:
            st_aqis = [float(s["us_aqi"]) for s in stations if s.get("us_aqi") is not None]
            if st_aqis:
                base_avg_pts = _aqi_to_risk_points(sum(st_aqis) / len(st_aqis))
                base_peak_pts = _aqi_to_risk_points(max(st_aqis))

        if base_avg_pts is not None and base_peak_pts is not None:
            air_core = 0.45 * base_avg_pts + 0.55 * base_peak_pts
            contributing_factors.append(
                {
                    "factor": "Corridor Air Quality (Average vs Peak Section)",
                    "impact_points": round(air_core, 1),
                    "detail": (
                        f"Route avg US AQI {avg_us_aqi if avg_us_aqi is not None else 'N/A'} vs "
                        f"worst section US AQI {peak_us_aqi if peak_us_aqi is not None else 'N/A'} "
                        f"(PM2.5 peak {peak_pm25 if peak_pm25 is not None else 'N/A'} µg/m³)."
                    ),
                }
            )
        else:
            air_core = 0.0
            contributing_factors.append(
                {
                    "factor": "Air Quality Feed Unavailable",
                    "impact_points": 0.0,
                    "detail": aq_error or "Modeled air-quality telemetry was unavailable along the route.",
                }
            )

        # Mode inhalation context
        mode_bonus = 0.0
        if air_core > 10.0:
            if travel_mode in ("walking", "cycling", "motorcycle"):
                mode_bonus = 9.0 if air_core >= 40.0 else 5.0
                contributing_factors.append(
                    {
                        "factor": f"Open-Air Travel Mode ({MODE_LABELS[travel_mode]})",
                        "impact_points": mode_bonus,
                        "detail": (
                            "Unfiltered open-air exposure increases inhaled particulate dose per km compared "
                            "to closed vehicles with cabin filtration."
                        ),
                    }
                )
            elif travel_mode == "public_transport":
                mode_bonus = 2.0
                contributing_factors.append(
                    {
                        "factor": "Public Transport Wait & Boarding Exposure",
                        "impact_points": mode_bonus,
                        "detail": "Waiting outdoors at stops/stations exposes riders to ambient corridor particulates.",
                    }
                )

        # Weather thermal / precipitation modifier
        weather_bonus = 0.0
        eff_heat = max_app_temp if max_app_temp is not None else max_temp
        if eff_heat is not None and eff_heat >= 38.0:
            weather_bonus += 8.0 if eff_heat >= 41.0 else 5.0
            contributing_factors.append(
                {
                    "factor": "Corridor Heat Stress",
                    "impact_points": round(weather_bonus, 1),
                    "detail": f"Peak heat index / temperature reaches {eff_heat:.1f}°C along the route.",
                }
            )
        if max_precip is not None and max_precip >= 5.0:
            rain_pts = 6.0 if max_precip >= 15.0 else 3.0
            weather_bonus += rain_pts
            contributing_factors.append(
                {
                    "factor": "Corridor Rainfall / Road Runoff",
                    "impact_points": rain_pts,
                    "detail": f"Hourly precipitation up to {max_precip:.1f} mm/h forecasts slippery corridors or localized pooling.",
                }
            )

        # Nearby unconfirmed NASA FIRMS corridor proximity context (modest capped modifier)
        close_firms = [d for d in firms_dets if d.get("distance_from_route_km", 99) <= 5.0]
        firms_bonus = 0.0
        if close_firms:
            firms_bonus = min(8.0, 4.0 + len(close_firms) * 1.5)
            contributing_factors.append(
                {
                    "factor": "Nearby Satellite Thermal Anomalies (Unconfirmed Fires)",
                    "impact_points": round(firms_bonus, 1),
                    "detail": (
                        f"{len(close_firms)} NASA FIRMS pixel(s) observed within 5 km of the route corridor. "
                        "Thermal pixels are unconfirmed heat anomalies, not verified fires."
                    ),
                }
            )

        # Nearby elevated ground station divergence notice
        close_high_stations = [
            s for s in stations
            if s.get("distance_from_route_km", 99) <= 5.0
            and ((s.get("us_aqi") is not None and s["us_aqi"] >= 120) or (s.get("pm25") is not None and s["pm25"] >= 50))
        ]
        station_bonus = 0.0
        if close_high_stations:
            station_bonus = 6.0
            top_st = close_high_stations[0]
            contributing_factors.append(
                {
                    "factor": f"Elevated Ground Station Near Route ({top_st['name']})",
                    "impact_points": station_bonus,
                    "detail": (
                        f"Ground station {top_st['distance_from_route_km']} km from route measured "
                        f"PM2.5 {top_st.get('pm25')} µg/m³."
                    ),
                }
            )

        if base_avg_pts is None:
            exposure_score = None
        else:
            raw_score = air_core + mode_bonus + weather_bonus + firms_bonus + station_bonus
            exposure_score = round(min(100.0, max(0.0, raw_score)), 1)
        exposure_category = _categorize_exposure_score(exposure_score)

    # Identify pollution hotspots along the route for map display using unified EPA AQI colors
    hotspots: List[Dict[str, Any]] = []
    for p in corridor_points:
        us = p.get("us_aqi")
        pm25_v = p.get("pm25")
        is_peak = peak_pt is not None and p["sample_index"] == peak_pt["sample_index"]
        if (us is not None and us >= 51) or (pm25_v is not None and pm25_v >= 25.0) or is_peak:
            if us is None and pm25_v is None:
                continue
            tier = classify_route_us_aqi_tier(us)
            if tier["color_name"] != "green" or is_peak:
                hotspots.append(
                    {
                        "id": f"route-hotspot-{route_meta['route_index']}-{p['sample_index']}",
                        "sample_index": p["sample_index"],
                        "label": f"Peak Corridor Section — {p['label']}" if is_peak else f"Elevated Section — {p['label']}",
                        "is_peak_section": is_peak,
                        "latitude": p["latitude"],
                        "longitude": p["longitude"],
                        "distance_km": p["distance_km"],
                        "risk_level": tier["risk_level"],
                        "color_name": tier["color_name"],
                        "color_hex": tier["color_hex"],
                        "epa_category": tier["epa_category"],
                        "risk_label": tier["risk_label"],
                        "us_aqi": us,
                        "pm25": pm25_v,
                        "pm10": p.get("pm10"),
                        "no2": p.get("no2"),
                        "observation_type": p.get("observation_type"),
                        "aq_timestamp": p.get("aq_timestamp"),
                        "source": p.get("aq_source"),
                    }
                )

    # Practical precautions proportionate to actual retrieved values
    precautions: List[Dict[str, str]] = []
    if exposure_category == "INSUFFICIENT_DATA":
        precautions.append(
            {
                "priority": "info",
                "title": "Insufficient Corridor Data",
                "detail": "Environmental feeds were unavailable along this corridor. Check official local air-quality bulletins before departure.",
            }
        )
    else:
        if (peak_us_aqi is not None and peak_us_aqi >= 150) or (peak_pm25 is not None and peak_pm25 >= 55.5):
            precautions.append(
                {
                    "priority": "high",
                    "title": "High-Pollution Corridor Section Detected",
                    "detail": (
                        f"Worst modeled section reaches US AQI {peak_us_aqi} (PM2.5 {peak_pm25} µg/m³ around "
                        f"{peak_pt['distance_km'] if peak_pt else 0} km). "
                        + (
                            "Consider an N95/KN95 mask or postponing open-air walking/cycling/motorcycle travel."
                            if travel_mode in ("walking", "cycling", "motorcycle")
                            else "Keep windows closed and switch vehicle HVAC to cabin recirculation near peak zones."
                        )
                    ),
                }
            )
        elif (peak_us_aqi is not None and peak_us_aqi >= 100) or (peak_pm25 is not None and peak_pm25 >= 35.5):
            precautions.append(
                {
                    "priority": "moderate",
                    "title": "Sensitive-Group Particulate Advisory",
                    "detail": (
                        f"Moderate-to-elevated particulate levels (peak PM2.5 {peak_pm25} µg/m³). "
                        "Sensitive travelers should reduce strenuous open-air exertion along busy intersections."
                    ),
                }
            )
        if (max_app_temp or max_temp or 0.0) >= 36.0:
            precautions.append(
                {
                    "priority": "high" if (max_app_temp or max_temp or 0.0) >= 40.0 else "moderate",
                    "title": "Thermal Stress Precaution",
                    "detail": (
                        f"Projected corridor heat reaches {(max_app_temp or max_temp):.1f}°C. "
                        "Carry water, schedule departures earlier/later where flexible, and wear breathable protection."
                    ),
                }
            )
        if max_precip is not None and max_precip >= 5.0:
            precautions.append(
                {
                    "priority": "moderate",
                    "title": "Wet-Weather Corridor Caution",
                    "detail": (
                        f"Forecast rain up to {max_precip:.1f} mm/h along the route may reduce visibility and cause "
                        "localized road waterlogging."
                    ),
                }
            )
        if any(d.get("distance_from_route_km", 99) <= 8.0 for d in firms_dets):
            precautions.append(
                {
                    "priority": "info",
                    "title": "Satellite Thermal Anomaly Proximity Note",
                    "detail": (
                        "NASA FIRMS detected thermal anomaly pixel(s) near the corridor. Remain alert for localized haze "
                        "or smoke, though satellite heat detections are not independently confirmed fires."
                    ),
                }
            )
        if not precautions:
            precautions.append(
                {
                    "priority": "low",
                    "title": "Favorable Modeled Travel Conditions",
                    "detail": (
                        "Retrieved route air quality and weather metrics are within lower-risk thresholds. "
                        "Keep standard hydration and check local station updates for hyperlocal curb-side traffic variations."
                    ),
                }
            )

    limitations: List[str] = [
        "Open-Meteo Air Quality & Weather represent gridded modeled cells (~11 km resolution) and do not resolve isolated roadside tailpipe spikes.",
        "US AQI and Indian CPCB National AQI use separate pollutant breakpoints and averaging rules and are never blended onto a single scale.",
    ]
    if not stations:
        limitations.append(
            f"No ground-level physical air monitoring stations returned readings within {buffer_km:.0f} km of the route corridor ({stations_info.get('message')})."
        )
    if firms_info.get("status") != "available":
        limitations.append(f"NASA FIRMS satellite scan status: {firms_info.get('message')}.")

    valid_sample_ratio = (
        round(len(aq_valid_pts) / len(corridor_points), 2) if corridor_points else 0.0
    )
    if stations and valid_sample_ratio >= 0.8:
        confidence_label = "Moderate-High (Modeled Corridor + Ground Stations)"
    elif valid_sample_ratio >= 0.8:
        confidence_label = "Moderate (Gridded Model Coverage Only; No Ground Stations)"
    elif valid_sample_ratio > 0 or stations:
        confidence_label = "Limited (Partial Coverage)"
    else:
        confidence_label = "Insufficient Data"

    return {
        "exposure_score": exposure_score,
        "exposure_category": exposure_category,
        "data_available": has_any_aq or has_any_weather,
        "average_exposure": {
            "label": "Route Average Exposure Estimate (Gridded Modeled)",
            "observation_type": "modeled_analysis" if aq_valid_pts else "unavailable",
            "us_aqi": avg_us_aqi,
            "aqi_scale": "US AQI" if avg_us_aqi is not None else None,
            "pm25": avg_pm25,
            "pm10": avg_pm10,
            "no2": avg_no2,
            "so2": avg_so2,
            "o3": avg_o3,
            "co_mg_m3": avg_co,
            "valid_samples": len(aq_valid_pts),
            "total_samples": len(corridor_points),
        },
        "peak_section": (
            {
                "label": "Worst Observed / Modeled Route Section",
                "segment_label": peak_pt["label"],
                "distance_km": peak_pt["distance_km"],
                "latitude": peak_pt["latitude"],
                "longitude": peak_pt["longitude"],
                "us_aqi": peak_pt.get("us_aqi"),
                "aqi_scale": peak_pt.get("aqi_scale"),
                "cpcb_applicable": peak_pt.get("cpcb_applicable"),
                "cpcb_aqi_modeled_ref": peak_pt.get("cpcb_aqi_modeled_ref"),
                "cpcb_category_ref": peak_pt.get("cpcb_category_ref"),
                "pm25": peak_pt.get("pm25"),
                "pm10": peak_pt.get("pm10"),
                "no2": peak_pt.get("no2"),
                "so2": peak_pt.get("so2"),
                "o3": peak_pt.get("o3"),
                "co_mg_m3": peak_pt.get("co_mg_m3"),
                "observation_type": peak_pt.get("observation_type"),
                "aq_timestamp": peak_pt.get("aq_timestamp"),
                "aq_source": peak_pt.get("aq_source"),
            }
            if peak_pt
            else None
        ),
        "pollutant_peaks": {
            "pm25": peak_pm25,
            "pm10": peak_pm10,
            "no2": peak_no2,
            "so2": peak_so2,
            "o3": peak_o3,
        },
        "weather_summary": {
            "available": has_any_weather,
            "provider": "Open-Meteo Weather API",
            "observation_type": "modeled_forecast" if any(p.get("observation_type") == "modeled_forecast" for p in corridor_points) else "modeled_analysis",
            "temp_avg_c": avg_temp,
            "temp_min_c": min_temp,
            "temp_max_c": max_temp,
            "apparent_temp_max_c": max_app_temp,
            "humidity_avg_pct": avg_hum,
            "wind_speed_avg_kmh": avg_wind,
            "precipitation_max_mm": max_precip,
            "conditions": list(dict.fromkeys(p["weather_condition"] for p in corridor_points if p.get("weather_condition")))[:4],
        },
        "contributing_factors": contributing_factors,
        "hotspots": hotspots,
        "precautions": precautions,
        "advisory_disclaimer": (
            "Travel exposure assessments are informational guidance based on retrieved models and stations; "
            "they do not replace official public-health, traffic, or meteorological warnings."
        ),
        "data_confidence": {
            "label": confidence_label,
            "valid_sample_ratio": valid_sample_ratio,
            "aq_status": aq_status,
            "weather_status": weather_status,
            "stations_status": stations_info.get("status"),
            "station_count": len(stations),
            "nearest_station_km": stations[0]["distance_from_route_km"] if stations else None,
            "firms_status": firms_info.get("status"),
            "firms_count": len(firms_dets),
            "limitations": limitations,
        },
    }


def _build_colored_route_segments(
    coords: List[List[float]],
    corridor_points: List[Dict[str, Any]],
    aq_status: str,
) -> List[Dict[str, Any]]:
    """Slice decoded route geometry between adjacent sample points and assign documented EPA AQI colors."""
    if len(coords) < 2:
        return []

    cum = compute_cumulative_distances_km(coords)
    segments: List[Dict[str, Any]] = []

    if len(corridor_points) < 2:
        p0 = corridor_points[0] if corridor_points else {}
        seg_aqi = p0.get("us_aqi") if aq_status == "available" else None
        tier = classify_route_us_aqi_tier(seg_aqi)
        segments.append(
            {
                "segment_index": 0,
                "label": p0.get("label") or "Corridor Section 1",
                "distance_start_km": 0.0,
                "distance_end_km": round(cum[-1], 2) if cum else 0.0,
                "coords": coords,
                "mid_latitude": round(coords[len(coords) // 2][0], 5),
                "mid_longitude": round(coords[len(coords) // 2][1], 5),
                "us_aqi": seg_aqi,
                "aqi_scale": "US AQI" if seg_aqi is not None else None,
                "pm25": p0.get("pm25") if seg_aqi is not None else None,
                "pm10": p0.get("pm10") if seg_aqi is not None else None,
                "no2": p0.get("no2") if seg_aqi is not None else None,
                "so2": p0.get("so2") if seg_aqi is not None else None,
                "o3": p0.get("o3") if seg_aqi is not None else None,
                "observation_type": p0.get("observation_type") or ("unavailable" if seg_aqi is None else "modeled_analysis"),
                "aq_source": p0.get("aq_source") or "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
                "aq_timestamp": p0.get("aq_timestamp"),
                **tier,
            }
        )
        return segments

    for idx in range(len(corridor_points) - 1):
        p_a = corridor_points[idx]
        p_b = corridor_points[idx + 1]
        d_a = float(p_a.get("distance_km") or 0.0)
        d_b = float(p_b.get("distance_km") or d_a)

        seg_coords: List[List[float]] = [[p_a["latitude"], p_a["longitude"]]]
        for v_idx, v_coord in enumerate(coords):
            d_v = cum[v_idx]
            if d_a + 1e-4 < d_v < d_b - 1e-4:
                seg_coords.append(v_coord)
        seg_coords.append([p_b["latitude"], p_b["longitude"]])

        a_aqi = p_a.get("us_aqi") if aq_status == "available" else None
        b_aqi = p_b.get("us_aqi") if aq_status == "available" else None
        # Do not color-code missing data: require valid readings when classifying segment AQI
        if a_aqi is None or b_aqi is None:
            seg_aqi = None
            obs_type = "unavailable"
        else:
            seg_aqi = round((float(a_aqi) + float(b_aqi)) / 2.0, 1)
            obs_type = (
                "modeled_forecast"
                if "modeled_forecast" in (p_a.get("observation_type"), p_b.get("observation_type"))
                else "modeled_analysis"
            )

        tier = classify_route_us_aqi_tier(seg_aqi)
        mid_coord = seg_coords[len(seg_coords) // 2]
        segments.append(
            {
                "segment_index": idx,
                "label": f"Section {idx + 1} ({round(d_a, 1)}–{round(d_b, 1)} km)",
                "distance_start_km": round(d_a, 2),
                "distance_end_km": round(d_b, 2),
                "coords": seg_coords,
                "mid_latitude": round(float(mid_coord[0]), 5),
                "mid_longitude": round(float(mid_coord[1]), 5),
                "us_aqi": seg_aqi,
                "aqi_scale": "US AQI" if seg_aqi is not None else None,
                "pm25": _mean_or_none([p_a.get("pm25"), p_b.get("pm25")], 1) if seg_aqi is not None else None,
                "pm10": _mean_or_none([p_a.get("pm10"), p_b.get("pm10")], 1) if seg_aqi is not None else None,
                "no2": _mean_or_none([p_a.get("no2"), p_b.get("no2")], 1) if seg_aqi is not None else None,
                "so2": _mean_or_none([p_a.get("so2"), p_b.get("so2")], 1) if seg_aqi is not None else None,
                "o3": _mean_or_none([p_a.get("o3"), p_b.get("o3")], 1) if seg_aqi is not None else None,
                "temperature_c": _mean_or_none([p_a.get("temperature_c"), p_b.get("temperature_c")], 1),
                "wind_speed_kmh": _mean_or_none([p_a.get("wind_speed_kmh"), p_b.get("wind_speed_kmh")], 1),
                "observation_type": obs_type,
                "aq_source": p_a.get("aq_source") or "Open-Meteo Air Quality API (CAMS/ECMWF Modeled)",
                "aq_timestamp": p_b.get("aq_timestamp") or p_a.get("aq_timestamp"),
                **tier,
            }
        )

    return segments


def _build_route_comparison(analyzed_routes: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Compare distance, duration, and modeled pollution exposure across available route alternatives."""
    if not analyzed_routes:
        return {
            "alternatives_count": 0,
            "comparison_available": False,
            "lower_exposure_supported": False,
            "lower_exposure_route_index": None,
            "shortest_route_index": None,
            "fastest_route_index": None,
            "comparison_note": "No routes evaluated.",
            "shortest_vs_exposure_principle": (
                "The shortest distance route can traverse heavier arterial emissions and does not automatically "
                "have the lowest pollution exposure."
            ),
            "routes_summary": [],
        }

    shortest_rt = min(analyzed_routes, key=lambda r: float(r.get("distance_km") or 0.0))
    fastest_rt = min(analyzed_routes, key=lambda r: float(r.get("duration_min") or 0.0))

    eligible = [
        r
        for r in analyzed_routes
        if (r.get("assessment") or {}).get("exposure_score") is not None
        and ((r.get("assessment") or {}).get("data_confidence") or {}).get("valid_sample_ratio", 0.0) >= 0.5
    ]

    lower_exposure_supported = False
    lower_exposure_idx: Optional[int] = None
    comparison_note = (
        f"No alternative routes returned for this corridor and mode; displaying primary route ({analyzed_routes[0]['label']})."
    )

    if len(analyzed_routes) >= 2:
        if len(eligible) >= 2:
            cleanest_rt = min(eligible, key=lambda r: float(r["assessment"]["exposure_score"]))
            highest_rt = max(eligible, key=lambda r: float(r["assessment"]["exposure_score"]))
            score_diff = round(
                float(highest_rt["assessment"]["exposure_score"]) - float(cleanest_rt["assessment"]["exposure_score"]),
                1,
            )
            avg_aqis = [
                float(r["assessment"]["average_exposure"]["us_aqi"])
                for r in eligible
                if r["assessment"]["average_exposure"].get("us_aqi") is not None
            ]
            aqi_diff = round(max(avg_aqis) - min(avg_aqis), 1) if len(avg_aqis) >= 2 else 0.0

            if score_diff >= 2.5 or aqi_diff >= 4.0:
                lower_exposure_supported = True
                lower_exposure_idx = cleanest_rt["route_index"]
                if cleanest_rt["route_index"] != shortest_rt["route_index"]:
                    comparison_note = (
                        f"{cleanest_rt['label']} ({cleanest_rt['distance_km']} km, exposure score "
                        f"{cleanest_rt['assessment']['exposure_score']}/100) shows lower estimated pollution exposure than "
                        f"the shortest route {shortest_rt['label']} ({shortest_rt['distance_km']} km, exposure score "
                        f"{shortest_rt['assessment']['exposure_score']}/100) — demonstrating that shortest is not always cleanest."
                    )
                else:
                    comparison_note = (
                        f"{cleanest_rt['label']} shows lower estimated exposure ({score_diff:.1f} pts lower index, "
                        f"{aqi_diff:.1f} lower avg US AQI) among returned routes. Note: shortest routes can still cross "
                        "higher-emission roads in other conditions and do not guarantee cleaner air."
                    )
            else:
                comparison_note = (
                    f"Evaluated {len(analyzed_routes)} routes; modeled exposure differences ({score_diff:.1f} pts index, "
                    f"{aqi_diff:.1f} US AQI) fall within model uncertainty, so no route is highlighted as decisively lower-exposure."
                )
        else:
            comparison_note = (
                f"Evaluated {len(analyzed_routes)} routes, but insufficient valid air-quality data prevents reliable "
                "lower-exposure comparison."
            )

    summary_rows: List[Dict[str, Any]] = []
    for rt in analyzed_routes:
        ass = rt.get("assessment") or {}
        avg_e = ass.get("average_exposure") or {}
        peak_s = ass.get("peak_section") or {}
        idx = rt["route_index"]
        summary_rows.append(
            {
                "route_index": idx,
                "label": rt["label"],
                "distance_km": rt.get("distance_km"),
                "duration_min": rt.get("duration_min"),
                "exposure_score": ass.get("exposure_score"),
                "exposure_category": ass.get("exposure_category"),
                "avg_us_aqi": avg_e.get("us_aqi"),
                "peak_us_aqi": peak_s.get("us_aqi"),
                "avg_pm25": avg_e.get("pm25"),
                "is_shortest": idx == shortest_rt["route_index"],
                "is_fastest": idx == fastest_rt["route_index"],
                "is_lower_exposure": lower_exposure_supported and idx == lower_exposure_idx,
            }
        )

    return {
        "alternatives_count": max(0, len(analyzed_routes) - 1),
        "comparison_available": len(analyzed_routes) >= 2,
        "lower_exposure_supported": lower_exposure_supported,
        "lower_exposure_route_index": lower_exposure_idx,
        "shortest_route_index": shortest_rt["route_index"],
        "fastest_route_index": fastest_rt["route_index"],
        "comparison_note": comparison_note,
        "shortest_vs_exposure_principle": (
            "The shortest route often follows high-volume urban arterials and may carry higher particulate/NO2 "
            "exposure than a slightly longer alternative."
        ),
        "routes_summary": summary_rows,
    }


async def analyze_travel_corridor(
    origin_lat: float,
    origin_lon: float,
    dest_lat: float,
    dest_lon: float,
    origin_name: Optional[str] = None,
    dest_name: Optional[str] = None,
    travel_mode: str = "driving",
    departure_time: Optional[datetime] = None,
    sample_interval_km: float = 2.0,
    corridor_buffer_km: float = 15.0,
    include_alternatives: bool = True,
    firms_days: int = 2,
    force_refresh: bool = False,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """End-to-end 'Pollution Before You Go' journey analysis across route, AQ, weather, stations & FIRMS."""
    o_lat, o_lon, _ = validate_coordinates_and_radius(origin_lat, origin_lon, 10.0)
    d_lat, d_lon, buf_km = validate_coordinates_and_radius(dest_lat, dest_lon, corridor_buffer_km)
    mode = normalize_travel_mode(travel_mode)
    interval = max(1.0, min(5.0, float(sample_interval_km or 2.0)))
    dep_utc = ensure_utc_naive(departure_time)
    settings = get_settings()

    dep_key = dep_utc.strftime("%Y%m%d%H") if dep_utc else "now"
    cache_key = (
        f"analyze:{round(o_lat,4)},{round(o_lon,4)}->{round(d_lat,4)},{round(d_lon,4)}:"
        f"{mode}:{round(interval,1)}:{round(buf_km,1)}:{int(include_alternatives)}:{int(firms_days)}:{dep_key}"
    )
    now_mono = time.monotonic()
    is_mock = client is not None and isinstance(getattr(client, "_transport", None), httpx.MockTransport)
    if not force_refresh and not is_mock and cache_key in _TRAVEL_ANALYSIS_CACHE:
        cached_at, cached_res = _TRAVEL_ANALYSIS_CACHE[cache_key]
        if now_mono - cached_at < settings.travel_cache_ttl_seconds:
            return {**cached_res, "cached": True}

    own_client = client is None
    active_client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(settings.external_api_timeout_seconds),
        headers={"User-Agent": settings.geocoding_user_agent},
    )

    try:
        route_bundle = await get_travel_routes(
            origin_lat=o_lat,
            origin_lon=o_lon,
            dest_lat=d_lat,
            dest_lon=d_lon,
            travel_mode=mode,
            sample_interval_km=interval,
            include_alternatives=include_alternatives,
            departure_time=dep_utc,
            force_refresh=force_refresh,
            client=active_client,
        )

        routes = route_bundle.get("routes") or []
        if route_bundle.get("status") != "available" or not routes:
            return {
                "status": route_bundle.get("status", "unavailable"),
                "is_simulated": False,
                "cached": False,
                "analyzed_at": to_iso_utc(utc_now()),
                "origin": {
                    "name": (origin_name or f"{o_lat:.4f}, {o_lon:.4f}").strip(),
                    "latitude": round(o_lat, 5),
                    "longitude": round(o_lon, 5),
                },
                "destination": {
                    "name": (dest_name or f"{d_lat:.4f}, {d_lon:.4f}").strip(),
                    "latitude": round(d_lat, 5),
                    "longitude": round(d_lon, 5),
                },
                "travel_mode": mode,
                "travel_mode_label": MODE_LABELS[mode],
                "mode_supported": route_bundle.get("mode_supported", True),
                "mode_note": route_bundle.get("mode_note"),
                "routing_provider": route_bundle.get("provider"),
                "departure_time": to_iso_utc(dep_utc) if dep_utc else None,
                "alternatives_available": False,
                "routes": [],
                "primary_route": None,
                "error": route_bundle.get("error") or "Unable to obtain route geometry.",
            }

        # Analyze primary route + up to 2 genuine alternative routes (3 total max)
        routes_to_evaluate = routes[:3] if include_alternatives else routes[:1]
        primary_geom = routes[0]["geometry"]

        # Fetch modeled corridor AQ/weather for evaluated routes + shared corridor stations & FIRMS concurrently
        corridor_tasks = [
            fetch_corridor_modeled_telemetry(
                rt["sample_points"], departure_dt_utc=dep_utc, client=active_client
            )
            for rt in routes_to_evaluate
        ]
        stations_task = fetch_corridor_nearby_stations(
            primary_geom, buffer_km=buf_km, client=active_client
        )
        firms_task = fetch_corridor_firms_anomalies(
            primary_geom,
            buffer_km=buf_km,
            days=firms_days,
            force_refresh=force_refresh,
            client=active_client,
        )

        gathered = await asyncio.gather(*corridor_tasks, stations_task, firms_task)
        telemetry_per_route = gathered[: len(routes_to_evaluate)]
        stations_info = gathered[len(routes_to_evaluate)]
        firms_info = gathered[len(routes_to_evaluate) + 1]
    finally:
        if own_client:
            await active_client.aclose()

    analyzed_routes: List[Dict[str, Any]] = []
    for rt_idx, rt in enumerate(routes_to_evaluate):
        tel = telemetry_per_route[rt_idx]
        corridor_pts = tel.get("points") or []
        assessment = _build_route_exposure_assessment(
            route_meta=rt,
            corridor_points=corridor_pts,
            aq_status=tel["aq_status"],
            weather_status=tel["weather_status"],
            aq_error=tel.get("aq_error"),
            weather_error=tel.get("weather_error"),
            stations_info=stations_info,
            firms_info=firms_info,
            travel_mode=mode,
            buffer_km=buf_km,
        )
        route_segments = _build_colored_route_segments(
            rt.get("geometry") or [],
            corridor_pts,
            aq_status=tel["aq_status"],
        )
        analyzed_routes.append(
            {
                **rt,
                "corridor_points": corridor_pts,
                "route_segments": route_segments,
                "aq_status": tel["aq_status"],
                "weather_status": tel["weather_status"],
                "aq_error": tel.get("aq_error"),
                "weather_error": tel.get("weather_error"),
                "assessment": assessment,
            }
        )

    route_comparison = _build_route_comparison(analyzed_routes)
    primary = analyzed_routes[0]
    alternatives = analyzed_routes[1:]

    result_payload = {
        "status": "available",
        "is_simulated": False,
        "cached": False,
        "analyzed_at": to_iso_utc(utc_now()),
        "origin": {
            "name": (origin_name or f"{o_lat:.4f}, {o_lon:.4f}").strip(),
            "latitude": round(o_lat, 5),
            "longitude": round(o_lon, 5),
        },
        "destination": {
            "name": (dest_name or f"{d_lat:.4f}, {d_lon:.4f}").strip(),
            "latitude": round(d_lat, 5),
            "longitude": round(d_lon, 5),
        },
        "travel_mode": mode,
        "travel_mode_label": MODE_LABELS[mode],
        "mode_supported": route_bundle.get("mode_supported", True),
        "mode_note": route_bundle.get("mode_note"),
        "routing_provider": route_bundle.get("provider"),
        "departure_time": to_iso_utc(dep_utc) if dep_utc else None,
        "corridor_buffer_km": buf_km,
        "aqi_color_standard": US_EPA_ROUTE_AQI_STANDARD,
        "alternatives_available": len(alternatives) > 0,
        "alternatives_note": route_comparison["comparison_note"],
        "route_comparison": route_comparison,
        "primary_route": primary,
        "alternatives": alternatives,
        "routes": analyzed_routes,
        "nearby_stations": stations_info,
        "firms_anomalies": firms_info,
        "error": None,
    }
    if not is_mock and primary["assessment"]["data_available"]:
        _TRAVEL_ANALYSIS_CACHE[cache_key] = (now_mono, result_payload)
    return result_payload
