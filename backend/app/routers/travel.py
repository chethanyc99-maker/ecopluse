"""API routes for 'Pollution Before You Go' (Travel Risk Checker)."""

from datetime import datetime
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from ..schemas import TravelAnalyzeRequest
from ..security import enforce_read_rate_limit
from ..services.travel_service import (
    analyze_travel_corridor,
    fetch_corridor_modeled_telemetry,
    fetch_corridor_nearby_stations,
    get_travel_routes,
    normalize_travel_mode,
    sample_route_coordinates,
)

router = APIRouter(prefix="/travel", tags=["Pollution Before You Go (Travel Risk)"])


def _parse_points_param(raw_points: str) -> List[List[float]]:
    coords: List[List[float]] = []
    for chunk in str(raw_points or "").split(";"):
        piece = chunk.strip()
        if not piece:
            continue
        parts = [p.strip() for p in piece.split(",")]
        if len(parts) != 2:
            raise ValueError(f"Invalid coordinate pair '{piece}'; expected 'lat,lon'.")
        lat = float(parts[0])
        lon = float(parts[1])
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            raise ValueError(f"Coordinates out of WGS84 bounds: '{piece}'.")
        coords.append([round(lat, 5), round(lon, 5)])
    if len(coords) < 1:
        raise ValueError("Provide at least one valid coordinate pair.")
    return coords[:40]


@router.get("/route", dependencies=[Depends(enforce_read_rate_limit)])
async def get_travel_route(
    origin_lat: float = Query(..., ge=-90.0, le=90.0),
    origin_lon: float = Query(..., ge=-180.0, le=180.0),
    dest_lat: float = Query(..., ge=-90.0, le=90.0),
    dest_lon: float = Query(..., ge=-180.0, le=180.0),
    travel_mode: str = Query(default="driving"),
    sample_interval_km: float = Query(default=2.0, ge=1.0, le=5.0),
    alternatives: bool = Query(default=True),
    departure_time: Optional[datetime] = Query(default=None),
    refresh: bool = Query(default=False),
) -> Dict[str, Any]:
    """Fetch primary route & genuine alternatives (when available) with sampled corridor coordinates."""
    try:
        normalized_mode = normalize_travel_mode(travel_mode)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    return await get_travel_routes(
        origin_lat=origin_lat,
        origin_lon=origin_lon,
        dest_lat=dest_lat,
        dest_lon=dest_lon,
        travel_mode=normalized_mode,
        sample_interval_km=sample_interval_km,
        include_alternatives=alternatives,
        departure_time=departure_time,
        force_refresh=refresh,
    )


@router.get("/air-quality", dependencies=[Depends(enforce_read_rate_limit)])
async def get_travel_corridor_air_quality(
    points: Optional[str] = Query(
        default=None,
        description="Optional semicolon-separated 'lat,lon;lat,lon' corridor points",
    ),
    origin_lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    origin_lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    dest_lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    dest_lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    travel_mode: str = Query(default="driving"),
    sample_interval_km: float = Query(default=2.0, ge=1.0, le=5.0),
    departure_time: Optional[datetime] = Query(default=None),
) -> Dict[str, Any]:
    """Retrieve modeled air quality and weather telemetry along route coordinates or corridor endpoints."""
    sample_points: List[Dict[str, Any]] = []
    route_provider: Optional[str] = None
    if points:
        try:
            raw_coords = _parse_points_param(points)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        sample_points, _, _ = sample_route_coordinates(raw_coords, interval_km=sample_interval_km)
        if len(sample_points) < len(raw_coords) and len(raw_coords) <= 32:
            # Preserve exact user-supplied points when short explicit list is provided
            sample_points = [
                {
                    "sample_index": idx,
                    "label": f"Point {idx + 1}",
                    "latitude": c[0],
                    "longitude": c[1],
                    "distance_km": 0.0 if idx == 0 else None,
                    "eta_minutes": 0.0,
                }
                for idx, c in enumerate(raw_coords)
            ]
    elif None not in (origin_lat, origin_lon, dest_lat, dest_lon):
        try:
            mode = normalize_travel_mode(travel_mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        route_res = await get_travel_routes(
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            travel_mode=mode,
            sample_interval_km=sample_interval_km,
            include_alternatives=False,
            departure_time=departure_time,
        )
        if route_res.get("status") != "available" or not route_res.get("routes"):
            return {
                "status": route_res.get("status", "unavailable"),
                "route_provider": route_res.get("provider"),
                "aq_status": "unavailable",
                "weather_status": "unavailable",
                "points": [],
                "error": route_res.get("error") or "Route geometry unavailable.",
            }
        sample_points = route_res["routes"][0]["sample_points"]
        route_provider = route_res.get("provider")
    elif latitude is not None and longitude is not None:
        sample_points = [
            {
                "sample_index": 0,
                "label": "Location",
                "latitude": round(float(latitude), 5),
                "longitude": round(float(longitude), 5),
                "distance_km": 0.0,
                "eta_minutes": 0.0,
            }
        ]
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide `points`, or `(origin_lat, origin_lon, dest_lat, dest_lon)`, or `(latitude, longitude)`.",
        )

    tel = await fetch_corridor_modeled_telemetry(sample_points, departure_dt_utc=departure_time)
    return {
        "status": "available" if tel["aq_status"] == "available" or tel["weather_status"] == "available" else "unavailable",
        "route_provider": route_provider,
        **tel,
    }


@router.get("/nearby-stations", dependencies=[Depends(enforce_read_rate_limit)])
async def get_travel_nearby_stations(
    points: Optional[str] = Query(
        default=None,
        description="Optional semicolon-separated 'lat,lon;lat,lon' polyline points",
    ),
    origin_lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    origin_lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    dest_lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    dest_lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    travel_mode: str = Query(default="driving"),
    buffer_km: float = Query(default=15.0, ge=2.0, le=50.0),
) -> Dict[str, Any]:
    """Retrieve OpenAQ v3 & CPCB stations near a travel route and compute distance from the route."""
    if points:
        try:
            coords = _parse_points_param(points)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    elif None not in (origin_lat, origin_lon, dest_lat, dest_lon):
        try:
            mode = normalize_travel_mode(travel_mode)
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        route_res = await get_travel_routes(
            origin_lat=origin_lat,
            origin_lon=origin_lon,
            dest_lat=dest_lat,
            dest_lon=dest_lon,
            travel_mode=mode,
            include_alternatives=False,
        )
        if route_res.get("status") == "available" and route_res.get("routes"):
            coords = route_res["routes"][0]["geometry"]
        else:
            coords = [[float(origin_lat), float(origin_lon)], [float(dest_lat), float(dest_lon)]]
    else:
        raise HTTPException(
            status_code=400,
            detail="Provide either `points` or `(origin_lat, origin_lon, dest_lat, dest_lon)`.",
        )

    return await fetch_corridor_nearby_stations(coords, buffer_km=buffer_km)


@router.post("/analyze", dependencies=[Depends(enforce_read_rate_limit)])
async def post_analyze_travel_corridor(payload: TravelAnalyzeRequest) -> Dict[str, Any]:
    """Analyze route pollution, weather, monitoring stations, and NASA FIRMS anomalies before travel."""
    return await analyze_travel_corridor(
        origin_lat=payload.origin_lat,
        origin_lon=payload.origin_lon,
        dest_lat=payload.dest_lat,
        dest_lon=payload.dest_lon,
        origin_name=payload.origin_name,
        dest_name=payload.dest_name,
        travel_mode=payload.travel_mode,
        departure_time=payload.departure_time,
        sample_interval_km=payload.sample_interval_km,
        corridor_buffer_km=payload.corridor_buffer_km,
        include_alternatives=payload.include_alternatives,
        firms_days=payload.firms_days,
        force_refresh=payload.force_refresh,
    )
