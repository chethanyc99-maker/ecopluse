"""Comprehensive tests for 'Pollution Before You Go' (Travel Risk Checker)."""

import asyncio
import json
from datetime import timedelta
from typing import Any, Dict, List

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.main import app
from app.services.external_apis import clear_firms_cache
from app.services.travel_service import (
    MAX_BATCH_SAMPLE_POINTS,
    analyze_travel_corridor,
    classify_route_us_aqi_tier,
    clear_travel_cache,
    closest_point_on_route,
    decode_encoded_polyline,
    get_travel_routes,
    sample_route_coordinates,
)
from app.utils import to_iso_utc, utc_now


@pytest.fixture(autouse=True)
def _clean_travel_caches(monkeypatch):
    clear_travel_cache()
    clear_firms_cache()
    monkeypatch.setenv("NASA_FIRMS_MAP_KEY", "")
    monkeypatch.setenv("OPENAQ_API_KEY", "")
    monkeypatch.setenv("DATA_GOV_IN_API_KEY", "")
    monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "")
    get_settings.cache_clear()
    yield
    clear_travel_cache()
    clear_firms_cache()
    get_settings.cache_clear()


def test_polyline_decode_sampling_and_route_distance_math() -> None:
    # Standard Google polyline example: (38.5, -120.2) -> (40.7, -120.95) -> (43.252, -126.453)
    decoded = decode_encoded_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert len(decoded) == 3
    assert decoded[0][0] == pytest.approx(38.5, abs=1e-4)
    assert decoded[0][1] == pytest.approx(-120.2, abs=1e-4)
    assert decoded[2][0] == pytest.approx(43.252, abs=1e-4)
    assert decoded[2][1] == pytest.approx(-126.453, abs=1e-4)

    # Same-city ~14 km route sampled every 2.0 km
    city_coords = [[12.9716, 77.5946], [12.9716, 77.7240]]
    samples, total_km, eff_interval = sample_route_coordinates(
        city_coords, interval_km=2.0, total_duration_min=32.0
    )
    assert total_km > 10.0
    assert eff_interval == pytest.approx(2.0, abs=0.05)
    assert samples[0]["distance_km"] == 0.0
    assert samples[-1]["distance_km"] == pytest.approx(total_km, abs=0.05)
    assert len(samples) >= 6

    # Long-distance ~260 km route gracefully caps points within MAX_BATCH_SAMPLE_POINTS
    long_coords = [[12.9716, 77.5946], [12.3052, 76.6552], [11.6643, 76.2690]]
    long_samples, long_km, long_eff = sample_route_coordinates(
        long_coords, interval_km=2.0, total_duration_min=300.0
    )
    assert long_km > 150.0
    assert len(long_samples) <= MAX_BATCH_SAMPLE_POINTS
    assert long_eff > 2.0

    # Closest point projection: station near midpoint ~1.1 km north of east-west segment
    mid_station = closest_point_on_route(12.9815, 77.6600, city_coords)
    assert mid_station["distance_km"] is not None
    assert 0.8 <= mid_station["distance_km"] <= 1.5
    assert mid_station["route_km"] > 4.0


def _encode_polyline(coords: List[List[float]], precision: int = 5) -> str:
    factor = 10**precision
    out: List[str] = []
    prev_lat = 0
    prev_lon = 0
    for lat, lon in coords:
        lat_i = int(round(lat * factor))
        lon_i = int(round(lon * factor))
        for diff in (lat_i - prev_lat, lon_i - prev_lon):
            val = ~(diff << 1) if diff < 0 else (diff << 1)
            while val >= 0x20:
                out.append(chr((0x20 | (val & 0x1F)) + 63))
                val >>= 5
            out.append(chr(val + 63))
        prev_lat = lat_i
        prev_lon = lon_i
    return "".join(out)


def _build_corridor_mock_transport(
    *,
    aq_fail: bool = False,
    weather_fail: bool = False,
    missing_pollutants: bool = False,
    alternatives: bool = True,
    with_openaq_station: bool = True,
    empty_firms: bool = False,
    route_timeout: bool = False,
    google_mode: bool = False,
) -> httpx.MockTransport:
    now_iso = to_iso_utc(utc_now().replace(minute=0, second=0, microsecond=0))
    now_str_om = utc_now().strftime("%Y-%m-%dT%H:00")
    hist_times = [
        (utc_now() - timedelta(hours=23 - idx)).strftime("%Y-%m-%dT%H:00")
        for idx in range(25)
    ]

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)

        if "routes.googleapis.com" in url:
            if not google_mode:
                return httpx.Response(403, json={"error": {"message": "Forbidden"}})
            return httpx.Response(
                200,
                json={
                    "routes": [
                        {
                            "distanceMeters": 18500,
                            "duration": "1500s",
                            "description": "Metro + Shuttle",
                            "routeLabels": ["DEFAULT_ROUTE"],
                            "polyline": {"encodedPolyline": "_p~iF~ps|U_ulLnnqC"},
                            "legs": [
                                {
                                    "steps": [
                                        {
                                            "navigationInstruction": {"instructions": "Walk toward Station A", "maneuver": "DEPART"},
                                            "distanceMeters": 450,
                                            "staticDuration": "320s",
                                            "startLocation": {"latLng": {"latitude": 12.9716, "longitude": 77.5946}},
                                        }
                                    ]
                                }
                            ],
                        }
                    ]
                },
            )

        if "project-osrm.org" in url or "openstreetmap.de" in url:
            if route_timeout:
                raise httpx.ReadTimeout("OSRM timeout")
            # Parse /{profile}/{o_lon},{o_lat};{d_lon},{d_lat} so mocked routes fit any city in tests
            seg = request.url.path.rstrip("/").split("/")[-1]
            p1_str, p2_str = seg.split(";")
            o_lon_s, o_lat_s = p1_str.split(",")
            d_lon_s, d_lat_s = p2_str.split(",")
            o_lat_f, o_lon_f = float(o_lat_s), float(o_lon_s)
            d_lat_f, d_lon_f = float(d_lat_s), float(d_lon_s)
            mid_lat = (o_lat_f + d_lat_f) / 2.0
            mid_lon = (o_lon_f + d_lon_f) / 2.0

            primary_geom = _encode_polyline(
                [
                    [o_lat_f, o_lon_f],
                    [mid_lat, mid_lon],
                    [d_lat_f, d_lon_f],
                ]
            )
            routes_payload = [
                {
                    "distance": 16200.0,
                    "duration": 1860.0,
                    "legs": [
                        {
                            "summary": "Primary Corridor",
                            "steps": [
                                {
                                    "maneuver": {"type": "depart", "modifier": "east", "location": [o_lon_f, o_lat_f]},
                                    "name": "MG Road",
                                    "distance": 5200.0,
                                    "duration": 620.0,
                                },
                                {
                                    "maneuver": {"type": "turn", "modifier": "right", "location": [mid_lon, mid_lat]},
                                    "name": "Whitefield Main Rd",
                                    "distance": 11000.0,
                                    "duration": 1240.0,
                                },
                            ],
                        }
                    ],
                    "geometry": primary_geom,
                }
            ]
            if alternatives:
                alt_geom = _encode_polyline(
                    [
                        [o_lat_f, o_lon_f],
                        [mid_lat + 0.025, mid_lon],
                        [d_lat_f, d_lon_f],
                    ]
                )
                routes_payload.append(
                    {
                        "distance": 18900.0,
                        "duration": 2040.0,
                        "legs": [
                            {
                                "summary": "Northern Green Bypass",
                                "steps": [
                                    {
                                        "maneuver": {"type": "depart", "modifier": "northeast", "location": [o_lon_f, o_lat_f]},
                                        "name": "Greenway Bypass",
                                        "distance": 18900.0,
                                        "duration": 2040.0,
                                    }
                                ],
                            }
                        ],
                        "geometry": alt_geom,
                    }
                )
            return httpx.Response(200, json={"code": "Ok", "routes": routes_payload})

        if "air-quality-api.open-meteo.com" in url:
            if aq_fail:
                return httpx.Response(503, json={"error": True, "reason": "AQ service down"})
            lats = str(request.url.params.get("latitude", "")).split(",")
            items: List[Dict[str, Any]] = []
            for idx, _ in enumerate(lats):
                lat_num = float(lats[idx] or 0.0)
                # Northern alternative bypass (~mid_lat + 0.025) gets low green exposure
                is_clean_bypass = abs(lat_num - 12.9716) < 0.2 and lat_num >= 12.982
                is_peak = (not is_clean_bypass) and idx == max(1, len(lats) // 2)
                pm25_val = 9.0 if is_clean_bypass else (84.0 if is_peak else 18.0)
                us_aqi_val = 38.0 if is_clean_bypass else (166.0 if is_peak else 63.0)
                pm10_val = None if missing_pollutants else (18.0 if is_clean_bypass else (130.0 if is_peak else 34.0))
                so2_val = None if missing_pollutants else 14.0
                items.append(
                    {
                        "latitude": float(lats[idx] or 0.0),
                        "longitude": 0.0,
                        "utc_offset_seconds": 0,
                        "hourly": {
                            "time": hist_times,
                            "pm2_5": [pm25_val] * len(hist_times),
                            "pm10": [pm10_val] * len(hist_times),
                            "nitrogen_dioxide": [42.0 if is_peak else 16.0] * len(hist_times),
                            "sulphur_dioxide": [so2_val] * len(hist_times),
                            "carbon_monoxide": [900.0] * len(hist_times),
                            "ozone": [55.0] * len(hist_times),
                            "us_aqi": [us_aqi_val] * len(hist_times),
                            "european_aqi": [72.0 if is_peak else 28.0] * len(hist_times),
                        },
                    }
                )
            return httpx.Response(200, json=items if len(items) > 1 else items[0])

        if "api.open-meteo.com" in url:
            if weather_fail:
                return httpx.Response(504, json={"error": True})
            lats = str(request.url.params.get("latitude", "")).split(",")
            items = [
                {
                    "utc_offset_seconds": 0,
                    "hourly": {
                        "time": [now_str_om],
                        "temperature_2m": [31.5],
                        "relative_humidity_2m": [54.0],
                        "apparent_temperature": [33.0],
                        "precipitation": [0.0],
                        "rain": [0.0],
                        "wind_speed_10m": [11.2],
                        "wind_direction_10m": [110.0],
                        "weather_code": [2],
                    },
                }
                for _ in lats
            ]
            return httpx.Response(200, json=items if len(items) > 1 else items[0])

        if "api.openaq.org" in url:
            if url.endswith("/locations") or "/locations?" in url:
                if not with_openaq_station:
                    return httpx.Response(200, json={"results": []})
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "id": 8801,
                                "name": "Silk Board Corridor Sensor",
                                "coordinates": {"latitude": 12.9780, "longitude": 77.6500},
                                "country": {"code": "IN", "name": "India"},
                                "provider": {"name": "OpenAQ / CPCB"},
                                "sensors": [
                                    {"id": 1, "parameter": {"name": "pm25", "units": "µg/m³"}},
                                    {"id": 2, "parameter": {"name": "pm10", "units": "µg/m³"}},
                                ],
                            }
                        ]
                    },
                )
            if "/locations/8801/latest" in url:
                return httpx.Response(
                    200,
                    json={
                        "results": [
                            {
                                "sensorsId": 1,
                                "value": 64.5,
                                "datetime": {"utc": now_iso},
                            },
                            {
                                "sensorsId": 2,
                                "value": 112.0,
                                "datetime": {"utc": now_iso},
                            },
                        ]
                    },
                )

        if "firms.modaps.eosdis.nasa.gov" in url:
            if empty_firms:
                csv_empty = "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
                return httpx.Response(200, text=csv_empty, headers={"content-type": "text/csv"})
            csv_data = (
                "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,instrument,confidence,version,bright_ti5,frp,daynight\n"
                "12.9750,77.6600,328.4,0.4,0.4,2026-12-12,0815,N20,VIIRS,n,2.0NRT,294.1,16.2,D\n"
                "13.9900,79.9900,340.0,0.4,0.4,2026-12-12,0815,N20,VIIRS,h,2.0NRT,299.0,32.0,D\n"
            )
            return httpx.Response(200, text=csv_data, headers={"content-type": "text/csv"})

        return httpx.Response(404, json={"detail": f"Unhandled mock URL: {url}"})

    return httpx.MockTransport(_handler)


def test_travel_same_city_journey_with_alternatives_stations_and_firms(monkeypatch) -> None:
    monkeypatch.setenv("NASA_FIRMS_MAP_KEY", "test_secret_firms_key_1234567890")
    monkeypatch.setenv("OPENAQ_API_KEY", "test_openaq_secret_key")
    get_settings.cache_clear()

    async def _run():
        transport = _build_corridor_mock_transport(alternatives=True, with_openaq_station=True, empty_firms=False)
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_travel_corridor(
                origin_lat=12.9716,
                origin_lon=77.5946,
                dest_lat=12.9698,
                dest_lon=77.7500,
                origin_name="Bengaluru Center",
                dest_name="Whitefield",
                travel_mode="driving",
                sample_interval_km=2.0,
                corridor_buffer_km=15.0,
                include_alternatives=True,
                client=client,
            )

    res = asyncio.run(_run())
    assert res["status"] == "available"
    assert res["is_simulated"] is False
    assert res["alternatives_available"] is True
    assert len(res["routes"]) == 2

    primary = res["primary_route"]
    assessment = primary["assessment"]
    avg_aqi = assessment["average_exposure"]["us_aqi"]
    peak_aqi = assessment["peak_section"]["us_aqi"]
    assert avg_aqi is not None and peak_aqi is not None
    # Peak worst section MUST remain cleanly higher than and distinct from route average
    assert peak_aqi > avg_aqi
    assert assessment["peak_section"]["cpcb_applicable"] is True
    assert assessment["peak_section"]["cpcb_aqi_modeled_ref"] is not None

    # Turn-by-turn directions, color-coded segments, and alternative lower-exposure comparison
    assert primary["directions_supported"] is True
    assert len(primary["steps"]) >= 2
    assert len(primary["route_segments"]) >= 2
    assert any(s["color_name"] in ("red", "orange") for s in primary["route_segments"])
    comp = res["route_comparison"]
    assert comp["comparison_available"] is True
    assert comp["lower_exposure_supported"] is True
    # Longer Northern Bypass (route_index 1) has lower exposure than shortest Primary Corridor (route_index 0)
    assert comp["shortest_route_index"] == 0
    assert comp["lower_exposure_route_index"] == 1
    assert "shortest" in comp["comparison_note"].lower()

    # Physical station retains measured distance from route and live station observation label
    assert res["nearby_stations"]["count"] == 1
    st = res["nearby_stations"]["stations"][0]
    assert st["observation_type"] == "station_observation"
    assert st["distance_from_route_km"] < 2.0

    # NASA FIRMS filters out distant detection, keeps corridor detection, and never leaks MAP_KEY
    assert res["firms_anomalies"]["count"] == 1
    det = res["firms_anomalies"]["detections"][0]
    assert det["observation_type"] == "satellite_detection"
    assert "Not a Confirmed Fire" in det["observation_label"]
    dumped = json.dumps(res)
    assert "test_secret_firms_key_1234567890" not in dumped
    assert "test_openaq_secret_key" not in dumped


def test_travel_outside_india_no_stations_empty_firms(monkeypatch) -> None:
    monkeypatch.setenv("NASA_FIRMS_MAP_KEY", "test_firms_key_outside_in_123456")
    monkeypatch.setenv("OPENAQ_API_KEY", "")
    get_settings.cache_clear()

    async def _run():
        transport = _build_corridor_mock_transport(
            alternatives=False,
            with_openaq_station=False,
            empty_firms=True,
        )
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_travel_corridor(
                origin_lat=51.5072,
                origin_lon=-0.1276,
                dest_lat=51.5500,
                dest_lon=0.0500,
                origin_name="London",
                dest_name="East London",
                travel_mode="motorcycle",
                client=client,
            )

    res = asyncio.run(_run())
    assert res["status"] == "available"
    assert res["alternatives_available"] is False
    peak = res["primary_route"]["assessment"]["peak_section"]
    assert peak["cpcb_applicable"] is False
    assert peak["cpcb_aqi_modeled_ref"] is None
    assert "Outside CPCB" in peak["cpcb_category_ref"]

    assert res["nearby_stations"]["count"] == 0
    assert res["nearby_stations"]["status"] == "insufficient_monitoring"
    assert res["firms_anomalies"]["status"] == "available"
    assert res["firms_anomalies"]["count"] == 0


def test_travel_api_failures_missing_pollutants_and_timeouts() -> None:
    async def _run_aq_fail():
        transport = _build_corridor_mock_transport(aq_fail=True, weather_fail=False)
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_travel_corridor(
                origin_lat=12.9716,
                origin_lon=77.5946,
                dest_lat=12.9698,
                dest_lon=77.7500,
                client=client,
            )

    res_fail = asyncio.run(_run_aq_fail())
    assert res_fail["status"] == "available"
    # Even when weather works, zero AQ readings must yield INSUFFICIENT_DATA, NEVER fake LOW risk
    assert res_fail["primary_route"]["assessment"]["exposure_score"] is None
    assert res_fail["primary_route"]["assessment"]["exposure_category"] == "INSUFFICIENT_DATA"
    # Every segment MUST remain grey (#94a3b8) when air quality data is unavailable
    segs = res_fail["primary_route"]["route_segments"]
    assert len(segs) >= 1
    assert all(s["color_name"] == "grey" and s["color_hex"] == "#94a3b8" and s["us_aqi"] is None for s in segs)

    async def _run_missing_pols():
        transport = _build_corridor_mock_transport(missing_pollutants=True)
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_travel_corridor(
                origin_lat=12.9716,
                origin_lon=77.5946,
                dest_lat=12.9698,
                dest_lon=77.7500,
                client=client,
            )

    res_partial = asyncio.run(_run_missing_pols())
    avg = res_partial["primary_route"]["assessment"]["average_exposure"]
    assert avg["pm25"] is not None
    assert avg["pm10"] is None
    assert avg["so2"] is None

    async def _run_route_timeout():
        transport = _build_corridor_mock_transport(route_timeout=True)
        async with httpx.AsyncClient(transport=transport) as client:
            return await analyze_travel_corridor(
                origin_lat=12.9716,
                origin_lon=77.5946,
                dest_lat=12.9698,
                dest_lon=77.7500,
                client=client,
            )

    res_timeout = asyncio.run(_run_route_timeout())
    assert res_timeout["status"] == "unavailable"
    assert res_timeout["primary_route"] is None


def test_travel_modes_and_all_fastapi_endpoints(monkeypatch) -> None:
    transport = _build_corridor_mock_transport(alternatives=True, with_openaq_station=True, empty_firms=True, google_mode=True)

    class _MockAsyncClientFactory(httpx.AsyncClient):
        def __init__(self, *args, **kwargs):
            kwargs["transport"] = transport
            super().__init__(*args, **kwargs)

    monkeypatch.setattr("app.services.travel_service.httpx.AsyncClient", _MockAsyncClientFactory)

    with TestClient(app) as client:
        # 1. Public transport without GOOGLE_ROUTES_API_KEY gracefully reports unsupported mode
        pt_unconf = client.get(
            "/api/travel/route",
            params={
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
                "travel_mode": "public_transport",
            },
        )
        assert pt_unconf.status_code == 200
        assert pt_unconf.json()["status"] == "mode_unsupported"
        assert pt_unconf.json()["mode_supported"] is False

        # 2. Driving route endpoint
        rt_ok = client.get(
            "/api/travel/route",
            params={
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
                "travel_mode": "driving",
            },
        )
        assert rt_ok.status_code == 200
        assert rt_ok.json()["status"] == "available"
        assert len(rt_ok.json()["routes"]) == 2

        # 3. Corridor AQ endpoint
        aq_ok = client.get(
            "/api/travel/air-quality",
            params={"points": "12.9716,77.5946;12.9698,77.7500"},
        )
        assert aq_ok.status_code == 200
        assert aq_ok.json()["aq_status"] == "available"
        assert len(aq_ok.json()["points"]) >= 2

        # 4. Nearby stations endpoint (with OpenAQ key set)
        monkeypatch.setenv("OPENAQ_API_KEY", "test_key_station")
        get_settings.cache_clear()
        st_ok = client.get(
            "/api/travel/nearby-stations",
            params={
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
            },
        )
        assert st_ok.status_code == 200
        assert st_ok.json()["count"] == 1

        # 5. Full POST /api/travel/analyze with Google Routes transit mode enabled
        monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "test_google_routes_secret")
        get_settings.cache_clear()
        clear_travel_cache()
        an_ok = client.post(
            "/api/travel/analyze",
            json={
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
                "travel_mode": "public_transport",
                "sample_interval_km": 2.0,
            },
        )
        assert an_ok.status_code == 200
        data = an_ok.json()
        assert data["status"] == "available"
        assert data["routing_provider"] == "Google Routes API v2"
        assert "test_google_routes_secret" not in json.dumps(data)

        # 6. Coordinate bounds validation
        bad_req = client.post(
            "/api/travel/analyze",
            json={
                "origin_lat": 120.0,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
            },
        )
        assert bad_req.status_code == 422

        # 7. Cycling mode route check
        monkeypatch.setenv("GOOGLE_ROUTES_API_KEY", "")
        get_settings.cache_clear()
        clear_travel_cache()
        cyc_ok = client.get(
            "/api/travel/route",
            params={
                "origin_lat": 12.9716,
                "origin_lon": 77.5946,
                "dest_lat": 12.9698,
                "dest_lon": 77.7500,
                "travel_mode": "cycling",
            },
        )
        assert cyc_ok.status_code == 200
        assert cyc_ok.json()["status"] == "available"
        assert "Cycling" in (cyc_ok.json()["provider"] or "")


def test_epa_route_color_classification_consistency() -> None:
    assert classify_route_us_aqi_tier(28.0)["color_name"] == "green"
    assert classify_route_us_aqi_tier(50.0)["color_name"] == "green"
    assert classify_route_us_aqi_tier(51.0)["color_name"] == "yellow"
    assert classify_route_us_aqi_tier(100.0)["color_name"] == "yellow"
    assert classify_route_us_aqi_tier(101.0)["color_name"] == "orange"
    assert classify_route_us_aqi_tier(150.0)["color_name"] == "orange"
    assert classify_route_us_aqi_tier(151.0)["color_name"] == "red"
    assert classify_route_us_aqi_tier(None)["color_name"] == "grey"
    assert classify_route_us_aqi_tier(-5.0)["color_name"] == "grey"
