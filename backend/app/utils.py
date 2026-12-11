"""Shared utility helpers for UTC timestamps, geospatial math, and EPA AQI conversion."""

import math
from datetime import datetime, timezone
from typing import Optional


def utc_now() -> datetime:
    """Return current UTC datetime normalized as naive UTC for consistent SQLite storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def ensure_utc_naive(dt: Optional[datetime]) -> Optional[datetime]:
    """Normalize any datetime to naive UTC."""
    if dt is None:
        return None
    if dt.tzinfo is not None:
        return dt.astimezone(timezone.utc).replace(tzinfo=None)
    return dt


def to_iso_utc(dt: Optional[datetime]) -> Optional[str]:
    """Serialize a naive UTC datetime to ISO-8601 UTC string with Z suffix."""
    if dt is None:
        return None
    normalized = ensure_utc_naive(dt)
    return normalized.isoformat(timespec="seconds") + "Z"


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Calculate great-circle distance in kilometers between two WGS84 coordinates."""
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lon2 - lon1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(r * c, 2)


def pm25_to_us_aqi(pm25: Optional[float]) -> Optional[float]:
    """Convert PM2.5 (µg/m³) to approximate US EPA AQI using 2024 breakpoints."""
    if pm25 is None or pm25 < 0:
        return None
    c = math.floor(pm25 * 10.0) / 10.0
    breakpoints = [
        (0.0, 9.0, 0, 50),
        (9.1, 35.4, 51, 100),
        (35.5, 55.4, 101, 150),
        (55.5, 125.4, 151, 200),
        (125.5, 225.4, 201, 300),
        (225.5, 500.4, 301, 500),
    ]
    for c_low, c_high, i_low, i_high in breakpoints:
        if c_low <= c <= c_high:
            aqi = ((i_high - i_low) / (c_high - c_low)) * (c - c_low) + i_low
            return round(aqi, 1)
    return 500.0 if c > 500.4 else 0.0
