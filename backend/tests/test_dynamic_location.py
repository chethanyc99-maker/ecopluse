"""Automated verification suite for dynamic global location & hyperlocal environmental intelligence."""

import asyncio
import json
from typing import Any, Dict

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.config import get_settings
from app.database import Base, get_db
from app.main import app
from app.ml.risk_engine import evaluate_environmental_risk
from app.services.external_apis import (
    _fetch_nasa_firms_fires,
    clear_firms_cache,
)
from app.services.geo_service import (
    clear_geocoding_cache,
    compute_bounding_box,
    geocode_location,
    is_coordinates_in_india,
    reverse_geocode_location,
    validate_coordinates_and_radius,
)


@pytest.fixture()
def isolated_client():
    """Create a FastAPI TestClient backed by a fresh isolated in-memory SQLite database."""
    engine = create_engine(
        "sqlite://",
        connect_args={"check_same_thread": False},
        poolclass=StaticPool,
        future=True,
    )
    TestingSessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)
    Base.metadata.create_all(bind=engine)

    def _override_get_db():
        db = TestingSessionLocal()
        try:
            yield db
        finally:
            db.close()

    app.dependency_overrides[get_db] = _override_get_db
    with TestClient(app) as client:
        yield client, TestingSessionLocal
    app.dependency_overrides.clear()
    Base.metadata.drop_all(bind=engine)


def _mock_live_telemetry(
    *,
    lat: float,
    lon: float,
    location_name: str,
    radius_km: float = 10.0,
    openaq_available: bool = False,
    stale: bool = False,
    unavailable: bool = False,
) -> Dict[str, Any]:
    geo_area = compute_bounding_box(lat, lon, radius_km)
    in_india = is_coordinates_in_india(lat, lon)
    if unavailable:
        return {
            "status": "unavailable",
            "mode": "live",
            "is_simulated": False,
            "location_name": location_name,
            "latitude": lat,
            "longitude": lon,
            "radius_km": radius_km,
            "query_area": geo_area,
            "in_india": in_india,
            "fetched_at": "2026-12-12T00:00:00Z",
            "summary": {},
            "weather": {"status": "timeout", "error": "Open-Meteo request timed out.", "hourly_forecast": []},
            "air_quality": {"status": "unavailable", "error": "Upstream timeout", "hourly_forecast": []},
            "openaq": {"status": "no_stations_nearby", "stations": [], "message": "No OpenAQ stations within radius."},
            "cpcb": {"status": "outside_region" if not in_india else "unconfigured", "stations": []},
            "cpcb_naqi": {
                "official_aqi_available": False,
                "official_aqi": None,
                "preliminary_sub_index_estimate": None,
                "category": "Unavailable",
                "dominant_pollutant": None,
                "valid_pollutant_count": 0,
                "sub_indices": [],
                "calculation_explanation": "No live sensor data available.",
                "insufficiency_reasons": ["Upstream Open-Meteo feed timed out."],
                "is_local_india": in_india,
            },
            "firms": {"status": "available", "detections": [], "fires": [], "bbox": geo_area["bbox"]},
            "quality": {
                "data_quality_score": 15.0,
                "freshness_status": "unavailable",
                "primary_observation_type": "unavailable",
                "missing_fields": ["aqi", "pm25", "pm10", "temperature_c"],
                "warnings": ["Open-Meteo weather timed out; no fabricated measurements inserted."],
            },
        }

    ts = "2026-12-10T01:00:00Z" if stale else "2026-12-12T04:55:00Z"
    return {
        "status": "available",
        "mode": "live",
        "is_simulated": False,
        "location_name": location_name,
        "latitude": lat,
        "longitude": lon,
        "radius_km": radius_km,
        "query_area": geo_area,
        "in_india": in_india,
        "fetched_at": ts,
        "summary": {
            "aqi": 84.0 if lat > 40 else 132.0,
            "pm25": 28.4 if lat > 40 else 58.2,
            "pm10": 44.0 if lat > 40 else 96.0,
            "temperature_c": 14.2 if lat > 40 else 33.8,
            "humidity_pct": 68.0,
            "wind_speed_kmh": 16.5,
            "wind_direction_deg": 240.0,
            "apparent_temp_c": 13.8 if lat > 40 else 36.1,
            "precipitation_mm": 0.4,
            "precip_24h_mm": 1.2,
            "forecast_precip_24h_mm": 4.0,
            "weather_condition": "Partly cloudy",
            "cpcb_aqi": 96 if in_india else None,
            "measured_at": ts,
            "source_label": f"Open-Meteo ({location_name})",
        },
        "weather": {
            "status": "available",
            "provider": "Open-Meteo",
            "observation_type": "modeled_analysis",
            "is_simulated": False,
            "temperature_c": 14.2 if lat > 40 else 33.8,
            "humidity_pct": 68.0,
            "wind_speed_kmh": 16.5,
            "wind_direction_deg": 240.0,
            "precipitation_mm": 0.4,
            "condition": "Partly cloudy",
            "measured_at": ts,
            "hourly_history": [{"timestamp": ts, "temperature_c": 14.2, "humidity_pct": 68.0, "wind_speed_kmh": 16.5, "precipitation_mm": 0.4}],
            "hourly_forecast": [{"timestamp": "2026-12-12T06:00:00Z", "temperature_c": 15.0}],
            "daily_forecast": [],
        },
        "air_quality": {
            "status": "available",
            "provider": "Open-Meteo Air Quality",
            "observation_type": "modeled_analysis",
            "is_simulated": False,
            "us_aqi": 84.0 if lat > 40 else 132.0,
            "pm25": 28.4 if lat > 40 else 58.2,
            "pm10": 44.0 if lat > 40 else 96.0,
            "measured_at": ts,
            "hourly_history": [{"timestamp": ts, "us_aqi": 84.0, "pm25": 28.4, "pm10": 44.0, "no2": 19.0, "o3": 42.0}],
            "hourly_forecast": [{"timestamp": "2026-12-12T06:00:00Z", "us_aqi": 88.0, "pm25": 30.0}],
        },
        "openaq": (
            {
                "status": "available",
                "provider": "OpenAQ v3",
                "stations": [
                    {
                        "external_id": "openaq-999",
                        "name": f"{location_name} Reference Monitor",
                        "latitude": lat + 0.01,
                        "longitude": lon + 0.01,
                        "distance_km": 1.4,
                        "pm25": 27.1,
                        "pm10": 41.0,
                        "measured_at": ts,
                        "provider_name": "OpenAQ v3",
                        "observation_type": "station_observation",
                    }
                ],
                "message": "1 OpenAQ station found.",
            }
            if openaq_available
            else {
                "status": "no_stations_nearby",
                "provider": "OpenAQ v3",
                "stations": [],
                "message": f"No OpenAQ monitoring stations found within {min(25, int(radius_km))} km.",
            }
        ),
        "cpcb": {
            "status": "unconfigured" if in_india else "outside_region",
            "stations": [],
            "message": "Outside India CPCB jurisdiction." if not in_india else "Key not configured.",
        },
        "cpcb_naqi": {
            "official_aqi_available": in_india,
            "official_aqi": 96 if in_india else None,
            "preliminary_sub_index_estimate": 62 if not in_india else 96,
            "category": "Satisfactory" if in_india else "Not Applicable Outside India",
            "dominant_pollutant": "pm25",
            "valid_pollutant_count": 3 if in_india else 0,
            "sub_indices": [],
            "calculation_explanation": (
                "Calculated using CPCB India breakpoints."
                if in_india
                else "Location is outside India — Indian CPCB NAQI is not applicable as a local official AQI."
            ),
            "insufficiency_reasons": (
                []
                if in_india
                else ["Coordinates fall outside India CPCB jurisdiction; Indian AQI withheld."]
            ),
            "is_local_india": in_india,
        },
        "firms": {"status": "available", "detections": [], "fires": [], "bbox": geo_area["bbox"]},
        "quality": {
            "data_quality_score": 45.0 if stale else 86.0,
            "freshness_status": "stale" if stale else "fresh",
            "primary_observation_type": "station_observation" if openaq_available else "modeled_analysis",
            "missing_fields": [],
            "warnings": ["Ground sensor data is stale (> threshold)."] if stale else [],
        },
    }


def test_dynamic_bbox_latitude_scaling_and_radii():
    """Verify latitude-aware longitude degree conversion and all selectable radii (2..50 km)."""
    for radius in (2.0, 5.0, 10.0, 25.0, 50.0):
        eq_box = compute_bounding_box(0.0, 20.0, radius)
        high_lat_box = compute_bounding_box(60.0, 20.0, radius)
        assert eq_box["radius_km"] == radius
        assert eq_box["south"] < 0.0 < eq_box["north"]
        assert eq_box["west"] < 20.0 < eq_box["east"]
        # At 60°N, cos(60°) == 0.5 so longitudinal span in degrees is ~2x the equator
        eq_lon_span = eq_box["east"] - eq_box["west"]
        high_lon_span = high_lat_box["east"] - high_lat_box["west"]
        assert high_lon_span == pytest.approx(eq_lon_span * 2.0, rel=0.05)

    with pytest.raises(ValueError):
        validate_coordinates_and_radius(95.0, 10.0, 10.0)
    with pytest.raises(ValueError):
        validate_coordinates_and_radius(12.0, -190.0, 10.0)
    with pytest.raises(ValueError):
        validate_coordinates_and_radius(12.0, 77.0, 500.0)


def test_india_cpcb_jurisdiction_bounds():
    """Confirm CPCB India jurisdiction gating handles Indian vs international coordinates."""
    assert is_coordinates_in_india(12.9716, 77.5946) is True  # Bengaluru
    assert is_coordinates_in_india(28.6139, 77.2090) is True  # New Delhi
    assert is_coordinates_in_india(51.5074, -0.1278) is False  # London
    assert is_coordinates_in_india(35.6762, 139.6503) is False  # Tokyo
    assert is_coordinates_in_india(-33.8688, 151.2093) is False  # Sydney
    assert is_coordinates_in_india(6.9271, 79.8612) is False  # Colombo (Sri Lanka)
    assert is_coordinates_in_india(23.8103, 90.4125) is False  # Dhaka (Bangladesh)


def test_geocoding_forward_reverse_rate_limit_and_timeout():
    """Test Nominatim forward search, reverse geocode, HTTP 429 rate-limit, and timeout fallback."""
    clear_geocoding_cache()

    async def _run():
        def handler(request: httpx.Request) -> httpx.Response:
            if "/search" in str(request.url):
                q = request.url.params.get("q", "")
                if q == "rate_limit_city":
                    return httpx.Response(429, text="Too many requests")
                if q == "timeout_city":
                    raise httpx.ReadTimeout("timeout", request=request)
                return httpx.Response(
                    200,
                    json=[
                        {
                            "lat": "51.5074",
                            "lon": "-0.1278",
                            "name": "London",
                            "display_name": "London, Greater London, England, United Kingdom",
                            "type": "city",
                            "address": {
                                "city": "London",
                                "state": "England",
                                "country": "United Kingdom",
                                "country_code": "gb",
                            },
                        }
                    ],
                )
            if "/reverse" in str(request.url):
                return httpx.Response(
                    200,
                    json={
                        "lat": "35.6762",
                        "lon": "139.6503",
                        "name": "Shibuya",
                        "display_name": "Shibuya, Tokyo, Japan",
                        "address": {"city": "Tokyo", "state": "Tokyo", "country": "Japan", "country_code": "jp"},
                    },
                )
            return httpx.Response(404)

        client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        london = await geocode_location("London", limit=3, client=client)
        assert london["status"] == "available"
        assert london["results"][0]["name"] == "London"
        assert london["results"][0]["in_india"] is False

        rate_lim = await geocode_location("rate_limit_city", client=client)
        assert rate_lim["status"] == "rate_limited"
        assert rate_lim["results"] == []

        timed_out = await geocode_location("timeout_city", client=client)
        assert timed_out["status"] == "timeout"

        short_err = await geocode_location("a", client=client)
        assert short_err["status"] == "invalid_query"

        rev = await reverse_geocode_location(35.6762, 139.6503, client=client)
        assert rev["status"] == "available"
        assert rev["country"] == "Japan"
        assert rev["in_india"] is False
        await client.aclose()

        # Verify reverse-geocode fallback when network fails
        def failing_handler(request: httpx.Request) -> httpx.Response:
            raise httpx.ConnectError("offline", request=request)

        fail_client = httpx.AsyncClient(transport=httpx.MockTransport(failing_handler))
        fb = await reverse_geocode_location(48.8566, 2.3522, client=fail_client)
        assert fb["status"] == "fallback"
        assert "48.8566" in fb["display_name"]
        await fail_client.aclose()

    asyncio.run(_run())


def test_nasa_firms_dynamic_bbox_all_sources_zero_detections_and_no_key_leak(monkeypatch):
    """Test FIRMS dynamic radius bbox, VIIRS+MODIS sources, empty CSV response, and key redaction."""
    clear_firms_cache()
    secret_key = "test_secret_firms_key_1234567890"
    settings = get_settings()
    monkeypatch.setattr(settings, "nasa_firms_map_key", secret_key)

    captured_urls = []
    expected_box = compute_bounding_box(35.6762, 139.6503, 25.0)

    async def _run():
        def firms_handler(request: httpx.Request) -> httpx.Response:
            captured_urls.append(str(request.url))
            return httpx.Response(
                200,
                text="latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n",
                headers={"content-type": "text/csv"},
            )

        client = httpx.AsyncClient(transport=httpx.MockTransport(firms_handler))
        for src in ("VIIRS_NOAA20_NRT", "VIIRS_NOAA21_NRT", "VIIRS_SNPP_NRT", "MODIS_NRT"):
            res = await _fetch_nasa_firms_fires(
                client=client,
                lat=35.6762,
                lon=139.6503,
                radius_km=25.0,
                day_range=3,
                source=src,
                force_refresh=True,
            )
            assert res["status"] == "available"
            assert res["detections"] == []
            assert res["records_count"] == 0
            assert res["source"] == src
            assert res["query_bbox"] == expected_box["bbox"]["string"]
            assert secret_key not in json.dumps(res)

        await client.aclose()
        assert len(captured_urls) == 4
        assert all(expected_box["bbox"]["string"] in u for u in captured_urls)

        # Verify key redaction even if upstream echoes the key inside an auth error body
        def auth_fail_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(403, text=f"Invalid MAP_KEY: {secret_key}")

        bad_client = httpx.AsyncClient(transport=httpx.MockTransport(auth_fail_handler))
        err_res = await _fetch_nasa_firms_fires(
            client=bad_client,
            lat=35.6762,
            lon=139.6503,
            radius_km=10.0,
            day_range=2,
            force_refresh=True,
        )
        assert err_res["status"] == "auth_error"
        assert secret_key not in json.dumps(err_res)
        await bad_client.aclose()

    asyncio.run(_run())


def test_location_api_endpoints_switching_and_radius_changes(isolated_client, monkeypatch):
    """Test location switching, radius updates, OpenAQ missing-station state, timeouts, and stale data."""
    client, _ = isolated_client

    async def fake_fetch_live(
        *,
        lat: float,
        lon: float,
        location_name: str,
        force_refresh: bool = False,
        radius_km: float = 10.0,
    ):
        if "timeout" in location_name.lower():
            return _mock_live_telemetry(lat=lat, lon=lon, location_name=location_name, radius_km=radius_km, unavailable=True)
        if "stale" in location_name.lower():
            return _mock_live_telemetry(lat=lat, lon=lon, location_name=location_name, radius_km=radius_km, stale=True)
        return _mock_live_telemetry(
            lat=lat,
            lon=lon,
            location_name=location_name,
            radius_km=radius_km,
            openaq_available=(lat > 40),
        )

    async def fake_geocode(q: str, limit: int = 6):
        return {
            "status": "available",
            "query": q,
            "provider": "OpenStreetMap Nominatim",
            "attribution": "Search results © OpenStreetMap contributors",
            "cached": False,
            "results": [{"display_name": f"{q}, Test", "name": q, "latitude": 51.5074, "longitude": -0.1278, "in_india": False}],
            "error": None,
        }

    async def fake_reverse(lat: float, lon: float):
        return {
            "status": "available",
            "display_name": "London, UK",
            "name": "London",
            "latitude": lat,
            "longitude": lon,
            "in_india": False,
        }

    monkeypatch.setattr("app.routers.monitoring.fetch_live_environmental_data", fake_fetch_live)
    monkeypatch.setattr("app.routers.monitoring.geocode_location", fake_geocode)
    monkeypatch.setattr("app.routers.monitoring.reverse_geocode_location", fake_reverse)

    # 1. Geocode & reverse-geocode endpoints
    geo_res = client.get("/api/location/geocode", params={"q": "London", "limit": 3})
    assert geo_res.status_code == 200
    assert geo_res.json()["results"][0]["name"] == "London"

    rev_res = client.get("/api/location/reverse-geocode", params={"latitude": 51.5074, "longitude": -0.1278})
    assert rev_res.status_code == 200
    assert rev_res.json()["name"] == "London"

    # 2. Switch to London (non-India) with 25 km radius -> CPCB NAQI must NOT claim local official India AQI
    london_overview = client.get(
        "/api/environmental/overview",
        params={"latitude": 51.5074, "longitude": -0.1278, "radius_km": 25, "location": "London"},
    )
    assert london_overview.status_code == 200
    lon_data = london_overview.json()
    assert lon_data["location"]["latitude"] == pytest.approx(51.5074)
    assert lon_data["radius_km"] == 25.0
    assert lon_data["cpcb_naqi"]["is_local_india"] is False
    assert lon_data["cpcb_naqi"]["official_aqi_available"] is False
    assert lon_data["cpcb_naqi"]["official_aqi"] is None
    assert "air_pollution" in lon_data["risk_assessment"]["domain_assessments"]
    assert "extreme_heat" in lon_data["risk_assessment"]["domain_assessments"]

    # 3. Switch to Tokyo (no OpenAQ stations within radius) + check weather, AQ & risk endpoints
    tokyo_aq = client.get(
        "/api/environmental/air-quality",
        params={"latitude": 35.6762, "longitude": 139.6503, "radius_km": 5, "location": "Tokyo"},
    )
    assert tokyo_aq.status_code == 200
    assert tokyo_aq.json()["openaq"]["status"] == "no_stations_nearby"
    assert tokyo_aq.json()["radius_km"] == 5.0

    tokyo_weather = client.get(
        "/api/environmental/weather",
        params={"latitude": 35.6762, "longitude": 139.6503, "radius_km": 50, "location": "Tokyo"},
    )
    assert tokyo_weather.status_code == 200
    assert tokyo_weather.json()["query_area"]["radius_km"] == 50.0
    assert tokyo_weather.json()["weather"]["temperature_c"] == 33.8

    tokyo_risk = client.get(
        "/api/environmental/risk",
        params={"latitude": 35.6762, "longitude": 139.6503, "radius_km": 10, "location": "Tokyo"},
    )
    assert tokyo_risk.status_code == 200
    assert len(tokyo_risk.json()["risk_assessment"]["domain_assessments"]) == 5

    # 4. Upstream timeout must NOT fabricate live readings
    timeout_res = client.get(
        "/api/environmental/overview",
        params={"latitude": 40.7128, "longitude": -74.006, "radius_km": 10, "location": "TimeoutTest"},
    )
    assert timeout_res.status_code == 200
    assert timeout_res.json()["current_metrics"] is None
    assert timeout_res.json()["quality"]["freshness_status"] == "unavailable"

    # 5. Stale data retains warning state cleanly
    stale_res = client.get(
        "/api/environmental/overview",
        params={"latitude": 48.8566, "longitude": 2.3522, "radius_km": 10, "location": "StaleTest"},
    )
    assert stale_res.status_code == 200
    assert stale_res.json()["quality"]["freshness_status"] == "stale"


def test_location_scoped_alerts_dedup_and_nearby_reports(isolated_client):
    """Verify spatial duplicate-alert scoping, cross-city independence, and /api/reports/nearby."""
    client, SessionFactory = isolated_client

    # 1. Create an excessive_heat report in New Delhi and a smoke report 30 km away in Gurugram
    r1 = client.post(
        "/api/reports",
        json={
            "reporter_name": "Resident A",
            "category": "excessive_heat",
            "title": "Extreme urban pavement heat",
            "description": "Severe localized heat island condition around transit plaza.",
            "location_name": "New Delhi Central",
            "latitude": 28.6139,
            "longitude": 77.2090,
            "severity": "high",
        },
    )
    assert r1.status_code == 201
    assert r1.json()["verification_status"] == "pending"

    r2 = client.post(
        "/api/reports",
        json={
            "reporter_name": "Resident B",
            "category": "smoke",
            "title": "Smoke plume 30km away",
            "description": "Visible smoke dispersion along outer highway corridor.",
            "location_name": "Gurugram Edge",
            "latitude": 28.4595,
            "longitude": 77.0266,
            "severity": "moderate",
        },
    )
    assert r2.status_code == 201

    # Query nearby with 10 km -> should include Delhi report only, sorted by distance
    near_10 = client.get(
        "/api/reports/nearby",
        params={"latitude": 28.6139, "longitude": 77.2090, "radius_km": 10},
    )
    assert near_10.status_code == 200
    assert near_10.json()["count"] == 1
    assert near_10.json()["reports"][0]["category"] == "excessive_heat"
    assert near_10.json()["reports"][0]["is_confirmed"] is False

    # Expand radius to 50 km -> includes both reports nearest-first
    near_50 = client.get(
        "/api/reports/nearby",
        params={"latitude": 28.6139, "longitude": 77.2090, "radius_km": 50},
    )
    assert near_50.status_code == 200
    assert near_50.json()["count"] == 2
    assert near_50.json()["reports"][0]["distance_km"] < near_50.json()["reports"][1]["distance_km"]

    # 2. Verify duplicate alert suppression locally vs independent generation in another city
    db = SessionFactory()
    try:
        first_delhi = evaluate_environmental_risk(
            db,
            location_name="New Delhi",
            latitude=28.6139,
            longitude=77.2090,
            aqi=215.0,
            pm25=125.0,
            pm10=195.0,
            temperature_c=42.8,
            humidity_pct=48.0,
            wind_speed_kmh=2.5,
            radius_km=10.0,
            persist=True,
            auto_alert=True,
        )
        assert first_delhi["generated_alert"] is not None

        repeat_delhi = evaluate_environmental_risk(
            db,
            location_name="New Delhi Repeat",
            latitude=28.6150,
            longitude=77.2100,
            aqi=220.0,
            pm25=128.0,
            pm10=200.0,
            temperature_c=43.1,
            humidity_pct=46.0,
            wind_speed_kmh=2.2,
            radius_km=10.0,
            persist=True,
            auto_alert=True,
        )
        # Same area & same active alert -> suppressed duplicate alert
        assert repeat_delhi["generated_alert"] is None

        london_eval = evaluate_environmental_risk(
            db,
            location_name="London Spike",
            latitude=51.5074,
            longitude=-0.1278,
            aqi=192.0,
            pm25=108.0,
            pm10=165.0,
            temperature_c=24.0,
            humidity_pct=65.0,
            wind_speed_kmh=3.0,
            radius_km=10.0,
            persist=True,
            auto_alert=True,
        )
        # Different city (>15 km away) MUST NOT be suppressed by New Delhi's active alert
        assert london_eval["generated_alert"] is not None
    finally:
        db.close()

    # Check location-scoped alert endpoints return only that city's alerts
    delhi_alerts = client.get(
        "/api/environmental/alerts",
        params={"latitude": 28.6139, "longitude": 77.2090, "radius_km": 15},
    )
    assert delhi_alerts.status_code == 200
    assert len(delhi_alerts.json()) == 1
    assert "New Delhi" in delhi_alerts.json()[0]["location_name"]

    london_alerts = client.get(
        "/api/environmental/alerts",
        params={"latitude": 51.5074, "longitude": -0.1278, "radius_km": 15},
    )
    assert london_alerts.status_code == 200
    assert len(london_alerts.json()) == 1
    assert "London" in london_alerts.json()[0]["location_name"]
