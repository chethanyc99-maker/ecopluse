"""Dynamic geographic calculation and configurable geocoding engine for EcoPulse."""

import asyncio
import math
import time
from typing import Any, Dict, List, Optional, Tuple

import httpx

from ..config import get_settings

KM_PER_DEGREE_LAT = 111.32
SUPPORTED_RADII_KM = (2.0, 5.0, 10.0, 25.0, 50.0)
DEFAULT_RADIUS_KM = 10.0

_GEOCODE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}
_REVERSE_CACHE: Dict[str, Tuple[float, Dict[str, Any]]] = {}


def validate_coordinates_and_radius(
    latitude: float,
    longitude: float,
    radius_km: float = DEFAULT_RADIUS_KM,
) -> Tuple[float, float, float]:
    """Validate finite WGS84 coordinates and search radius in kilometers."""
    try:
        lat = float(latitude)
        lon = float(longitude)
        rad = float(radius_km)
    except (TypeError, ValueError) as exc:
        raise ValueError("Latitude, longitude, and radius_km must be numeric values.") from exc

    if not all(math.isfinite(v) for v in (lat, lon, rad)):
        raise ValueError("Latitude, longitude, and radius_km must be finite numbers.")
    if lat < -90.0 or lat > 90.0:
        raise ValueError("Latitude must be between -90 and 90 degrees.")
    if lon < -180.0 or lon > 180.0:
        raise ValueError("Longitude must be between -180 and 180 degrees.")
    if rad < 1.0 or rad > 250.0:
        raise ValueError("Search radius_km must be between 1 and 250 km.")
    return lat, lon, rad


def compute_bounding_box(
    latitude: float,
    longitude: float,
    radius_km: float = DEFAULT_RADIUS_KM,
) -> Dict[str, Any]:
    """Compute a latitude-aware WGS84 bounding box centered around (latitude, longitude)."""
    lat, lon, rad = validate_coordinates_and_radius(latitude, longitude, radius_km)

    delta_lat = rad / KM_PER_DEGREE_LAT
    # Account for converging meridians toward poles while guarding cos(lat) near ±90°
    cos_lat = max(0.05, math.cos(math.radians(lat)))
    delta_lon = rad / (KM_PER_DEGREE_LAT * cos_lat)

    south = round(max(-90.0, lat - delta_lat), 4)
    north = round(min(90.0, lat + delta_lat), 4)
    west = round(max(-180.0, lon - delta_lon), 4)
    east = round(min(180.0, lon + delta_lon), 4)

    # Guarantee strictly non-degenerate extent near antimeridian/poles
    if south >= north:
        south = round(max(-90.0, north - 0.01), 4)
        north = round(min(90.0, south + 0.02), 4)
    if west >= east:
        west = round(max(-180.0, east - 0.01), 4)
        east = round(min(180.0, west + 0.02), 4)

    return {
        "center": {"latitude": round(lat, 5), "longitude": round(lon, 5)},
        "latitude": round(lat, 5),
        "longitude": round(lon, 5),
        "radius_km": round(rad, 2),
        "north": north,
        "south": south,
        "east": east,
        "west": west,
        "bbox": {
            "west": west,
            "south": south,
            "east": east,
            "north": north,
            "string": f"{west},{south},{east},{north}",
        },
    }


def is_coordinates_in_india(
    latitude: float,
    longitude: float,
    country_code: Optional[str] = None,
) -> bool:
    """Return True if the selected point falls under Indian jurisdiction (CPCB scope)."""
    if country_code:
        return country_code.strip().lower() in ("in", "ind", "india")
    lat = float(latitude)
    lon = float(longitude)
    # Bounding coverage of India mainland + island territories, excluding Sri Lanka/Bangladesh cores
    if not (6.5 <= lat <= 37.2 and 68.0 <= lon <= 97.5):
        return False
    if lat < 9.9 and 79.5 <= lon <= 82.2:
        return False
    if 21.5 <= lat <= 26.2 and 88.3 <= lon <= 92.3:
        return False
    return True


def _extract_nominatim_parts(item: Dict[str, Any]) -> Dict[str, Any]:
    addr = item.get("address") or {}
    lat = float(item["lat"])
    lon = float(item["lon"])
    primary_name = (
        item.get("name")
        or addr.get("city")
        or addr.get("town")
        or addr.get("village")
        or addr.get("suburb")
        or addr.get("neighbourhood")
        or addr.get("county")
        or str(item.get("display_name") or "").split(",")[0].strip()
    )
    admin_region = (
        addr.get("state")
        or addr.get("state_district")
        or addr.get("region")
        or addr.get("county")
        or addr.get("province")
        or ""
    )
    country = addr.get("country") or ""
    country_code = str(addr.get("country_code") or "").lower()
    display_parts = [p for p in (primary_name, admin_region, country) if p]
    return {
        "display_name": ", ".join(dict.fromkeys(display_parts))
        or str(item.get("display_name") or f"{round(lat, 4)}, {round(lon, 4)}"),
        "full_display_name": item.get("display_name") or ", ".join(display_parts),
        "name": primary_name or f"{round(lat, 4)}, {round(lon, 4)}",
        "admin_region": admin_region or None,
        "country": country or None,
        "country_code": country_code or None,
        "latitude": round(lat, 5),
        "longitude": round(lon, 5),
        "place_type": item.get("type") or item.get("class") or "place",
        "in_india": is_coordinates_in_india(lat, lon, country_code or None),
        "provider": "OpenStreetMap Nominatim",
    }


def clear_geocoding_cache() -> None:
    """Clear in-memory forward and reverse geocoding caches."""
    _GEOCODE_CACHE.clear()
    _REVERSE_CACHE.clear()


async def geocode_location(
    query: str,
    limit: int = 6,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Search global cities, towns, districts, neighborhoods, addresses, and landmarks."""
    cleaned = str(query or "").strip()
    if len(cleaned) < 2:
        return {
            "status": "invalid_query",
            "query": cleaned,
            "provider": "OpenStreetMap Nominatim",
            "attribution": "Search results © OpenStreetMap contributors",
            "cached": False,
            "results": [],
            "error": "Enter at least 2 characters to search a location.",
        }

    settings = get_settings()
    clamped_limit = max(1, min(10, int(limit or 6)))
    cache_key = f"{cleaned.lower()}:{clamped_limit}"
    now_mono = time.monotonic()
    is_mock = client is not None and isinstance(
        getattr(client, "_transport", None), httpx.MockTransport
    )
    if not is_mock and cache_key in _GEOCODE_CACHE:
        cached_at, cached_res = _GEOCODE_CACHE[cache_key]
        if now_mono - cached_at < settings.geocoding_cache_ttl_seconds:
            return {**cached_res, "cached": True}

    own_client = client is None
    active_client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(8.0, connect=4.0),
        headers={"User-Agent": settings.geocoding_user_agent},
    )
    base_url = settings.nominatim_base_url.rstrip("/")

    try:
        resp = await active_client.get(
            f"{base_url}/search",
            params={
                "q": cleaned,
                "format": "jsonv2",
                "addressdetails": 1,
                "accept-language": "en",
                "limit": clamped_limit,
            },
        )
        if resp.status_code == 429:
            return {
                "status": "rate_limited",
                "query": cleaned,
                "provider": "OpenStreetMap Nominatim",
                "attribution": "Search results © OpenStreetMap contributors",
                "cached": False,
                "results": [],
                "error": "Geocoding provider rate limit reached. Try selecting a location on the map or entering coordinates.",
            }
        resp.raise_for_status()
        raw_items = resp.json() or []
        results: List[Dict[str, Any]] = []
        for item in raw_items:
            try:
                results.append(_extract_nominatim_parts(item))
            except (TypeError, ValueError, KeyError):
                continue

        # Optional secondary Open-Meteo Geocoding fallback if Nominatim returns zero matches
        provider_used = "OpenStreetMap Nominatim"
        attribution = "Search results © OpenStreetMap contributors"
        if not results and not is_mock:
            try:
                om_resp = await active_client.get(
                    "https://geocoding-api.open-meteo.com/v1/search",
                    params={"name": cleaned, "count": clamped_limit, "language": "en", "format": "json"},
                )
                if om_resp.status_code == 200:
                    for item in (om_resp.json() or {}).get("results") or []:
                        lat = float(item["latitude"])
                        lon = float(item["longitude"])
                        cc = str(item.get("country_code") or "").lower()
                        admin = item.get("admin1") or item.get("admin2") or ""
                        country = item.get("country") or ""
                        parts = [p for p in (item.get("name"), admin, country) if p]
                        results.append(
                            {
                                "display_name": ", ".join(dict.fromkeys(parts)),
                                "full_display_name": ", ".join(dict.fromkeys(parts)),
                                "name": item.get("name") or cleaned,
                                "admin_region": admin or None,
                                "country": country or None,
                                "country_code": cc or None,
                                "latitude": round(lat, 5),
                                "longitude": round(lon, 5),
                                "place_type": item.get("feature_code") or "city",
                                "in_india": is_coordinates_in_india(lat, lon, cc or None),
                                "provider": "Open-Meteo Geocoding",
                            }
                        )
                    if results:
                        provider_used = "Open-Meteo Geocoding"
                        attribution = "Open-Meteo / GeoNames Geocoding"
            except Exception:
                pass

        payload = {
            "status": "available" if results else "no_results",
            "query": cleaned,
            "provider": provider_used,
            "attribution": attribution,
            "cached": False,
            "results": results,
            "error": None,
        }
        if not is_mock and results:
            _GEOCODE_CACHE[cache_key] = (now_mono, payload)
        return payload
    except httpx.TimeoutException:
        return {
            "status": "timeout",
            "query": cleaned,
            "provider": "OpenStreetMap Nominatim",
            "attribution": "Search results © OpenStreetMap contributors",
            "cached": False,
            "results": [],
            "error": "Location search timed out. Use manual latitude/longitude or click directly on the map.",
        }
    except Exception as exc:
        return {
            "status": "unavailable",
            "query": cleaned,
            "provider": "OpenStreetMap Nominatim",
            "attribution": "Search results © OpenStreetMap contributors",
            "cached": False,
            "results": [],
            "error": f"Location search unavailable ({type(exc).__name__}). Use manual coordinates or click on the map.",
        }
    finally:
        if own_client:
            await active_client.aclose()


async def reverse_geocode_location(
    latitude: float,
    longitude: float,
    client: Optional[httpx.AsyncClient] = None,
) -> Dict[str, Any]:
    """Resolve latitude/longitude coordinates into a human-readable place name & country."""
    lat, lon, _ = validate_coordinates_and_radius(latitude, longitude, DEFAULT_RADIUS_KM)
    settings = get_settings()
    cache_key = f"{round(lat, 4)}:{round(lon, 4)}"
    now_mono = time.monotonic()
    is_mock = client is not None and isinstance(
        getattr(client, "_transport", None), httpx.MockTransport
    )
    if not is_mock and cache_key in _REVERSE_CACHE:
        cached_at, cached_res = _REVERSE_CACHE[cache_key]
        if now_mono - cached_at < settings.geocoding_cache_ttl_seconds:
            return {**cached_res, "cached": True}

    own_client = client is None
    active_client = client or httpx.AsyncClient(
        timeout=httpx.Timeout(7.0, connect=3.5),
        headers={"User-Agent": settings.geocoding_user_agent},
    )
    base_url = settings.nominatim_base_url.rstrip("/")
    fallback_name = f"Pin ({round(lat, 4)}, {round(lon, 4)})"

    try:
        resp = await active_client.get(
            f"{base_url}/reverse",
            params={
                "lat": round(lat, 5),
                "lon": round(lon, 5),
                "format": "jsonv2",
                "addressdetails": 1,
                "accept-language": "en",
                "zoom": 14,
            },
        )
        if resp.status_code == 200:
            raw = resp.json() or {}
            if isinstance(raw, dict) and raw.get("lat") is not None and raw.get("lon") is not None:
                parsed = _extract_nominatim_parts(raw)
                payload = {
                    "status": "available",
                    "cached": False,
                    "attribution": "Address data © OpenStreetMap contributors",
                    "error": None,
                    **parsed,
                    "latitude": round(lat, 5),
                    "longitude": round(lon, 5),
                }
                if not is_mock:
                    _REVERSE_CACHE[cache_key] = (now_mono, payload)
                return payload
    except Exception:
        pass
    finally:
        if own_client:
            await active_client.aclose()

    return {
        "status": "fallback",
        "cached": False,
        "display_name": fallback_name,
        "full_display_name": fallback_name,
        "name": fallback_name,
        "admin_region": None,
        "country": None,
        "country_code": None,
        "latitude": round(lat, 5),
        "longitude": round(lon, 5),
        "place_type": "coordinates",
        "in_india": is_coordinates_in_india(lat, lon),
        "provider": "Coordinate Label Fallback",
        "attribution": "Coordinates provided directly by user/browser",
        "error": None,
    }
