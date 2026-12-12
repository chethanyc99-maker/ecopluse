"""Comprehensive tests for EcoPulse accuracy, CPCB AQI, ML persistence, map layers, and alerts."""

import asyncio
from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import get_settings
from app.database import SessionLocal
from app.main import app
from app.ml.pipeline import (
    check_anomaly_persistence,
    filter_clean_historical_records,
    get_or_train_bundle,
)
from app.ml.risk_engine import evaluate_environmental_risk
from app.models import EnvironmentalAlert, EnvironmentalMeasurement, HazardReport
from app.services.cpcb_aqi import (
    compute_cpcb_aqi,
    compute_cpcb_from_hourly_history,
    compute_pollutant_sub_index,
)
from app.services.external_apis import (
    _FIRMS_CACHE,
    _fetch_nasa_firms_fires,
    _fetch_open_meteo_weather,
    assess_data_quality_and_freshness,
    check_nasa_firms_mapkey_status,
    clear_firms_cache,
    fetch_nasa_firms_fires,
    is_nasa_firms_configured,
)
from app.utils import to_iso_utc, utc_now
from conftest import reset_test_state


def setup_module(_module) -> None:
    reset_test_state()


def test_cpcb_naqi_breakpoint_interpolation_and_validation() -> None:
    # PM2.5 = 45.0 -> 51 + ((100-51)/(60-30))*(45-30) = 75.5
    pm25_sub = compute_pollutant_sub_index("pm25", 45.0)
    assert pm25_sub is not None
    assert pm25_sub["sub_index"] == pytest.approx(75.5, abs=0.1)

    # PM10 = 175.0 -> 101 + ((200-101)/(250-100))*(175-100) = 150.5
    pm10_sub = compute_pollutant_sub_index("pm10", 175.0)
    assert pm10_sub is not None
    assert pm10_sub["sub_index"] == pytest.approx(150.5, abs=0.1)

    # Valid official CPCB (>= 3 pollutants including PM10/PM2.5, >= 16h/6h completeness)
    valid_res = compute_cpcb_aqi(
        pollutant_averages={
            "pm25": 45.0,
            "pm10": 175.0,
            "no2": 40.0,
            "so2": 20.0,
            "co": 1.5,
        },
        sample_counts={"pm25": 20, "pm10": 22, "no2": 24, "so2": 24, "co": 8},
        require_averaging_completeness=True,
    )
    assert valid_res["official_aqi_available"] is True
    assert valid_res["dominant_pollutant"] == "PM10"
    assert valid_res["official_aqi"] in (150, 151)
    assert valid_res["category"] == "Moderate"

    # Must refuse when < 3 valid pollutants
    too_few = compute_cpcb_aqi(
        pollutant_averages={"pm25": 60.0, "pm10": 100.0},
        sample_counts={"pm25": 24, "pm10": 24},
    )
    assert too_few["official_aqi_available"] is False
    assert too_few["official_aqi"] is None

    # Must refuse when >= 3 gaseous pollutants exist WITHOUT PM2.5 or PM10
    no_pm = compute_cpcb_aqi(
        pollutant_averages={"no2": 60.0, "so2": 40.0, "co": 2.0, "o3": 80.0},
        sample_counts={"no2": 20, "so2": 20, "co": 8, "o3": 8},
    )
    assert no_pm["official_aqi_available"] is False
    assert no_pm["pm_requirement_met"] is False
    assert no_pm["official_aqi"] is None

    # Must refuse when PM2.5 fails >= 16/24h completeness leaving only 2 valid pollutants
    incomplete = compute_cpcb_aqi(
        pollutant_averages={"pm25": 95.0, "pm10": 120.0, "no2": 50.0},
        sample_counts={"pm25": 10, "pm10": 18, "no2": 18},
        require_averaging_completeness=True,
    )
    assert incomplete["official_aqi_available"] is False
    assert incomplete["valid_pollutant_count"] == 2


def test_cpcb_hourly_co_unit_conversion_and_endpoint() -> None:
    now = utc_now()
    rows = [
        {
            "timestamp": to_iso_utc(now - timedelta(hours=23 - idx)),
            "pm25": 30.0,
            "pm10": 50.0,
            "no2": 40.0,
            "o3": 50.0,
            "co_ug_m3": 2000.0,  # 2.0 mg/m3 -> CPCB sub-index 100.0
        }
        for idx in range(20)
    ]
    res = compute_cpcb_from_hourly_history(rows)
    assert res["official_aqi_available"] is True
    assert res["official_aqi"] == 100
    assert res["dominant_pollutant"] == "CO"

    with TestClient(app) as client:
        api_ok = client.post(
            "/api/aqi/cpcb",
            json={
                "pm25": 90.0,
                "pm10": 150.0,
                "no2": 45.0,
                "require_averaging_completeness": False,
            },
        )
        assert api_ok.status_code == 200
        assert api_ok.json()["official_aqi_available"] is True
        assert api_ok.json()["official_aqi"] == 200

        api_bad = client.post(
            "/api/aqi/cpcb",
            json={
                "no2": 45.0,
                "so2": 30.0,
                "o3": 60.0,
                "require_averaging_completeness": False,
            },
        )
        assert api_bad.status_code == 200
        assert api_bad.json()["official_aqi_available"] is False
        assert api_bad.json()["official_aqi"] is None


def test_data_quality_freshness_and_stale_handling() -> None:
    stale_ts = to_iso_utc(utc_now() - timedelta(hours=6))
    stale_res = assess_data_quality_and_freshness(
        weather={
            "status": "available",
            "measured_at": stale_ts,
            "current": {"temperature_c": 31.0, "humidity_pct": 50.0},
        },
        air_quality={
            "status": "available",
            "measured_at": stale_ts,
            "current": {"pm25": 42.0},
        },
        openaq={"status": "unconfigured", "stations": []},
        cpcb={"status": "unconfigured", "stations": []},
        firms={"status": "unconfigured", "fires": []},
    )
    assert stale_res["freshness"]["is_stale"] is True
    assert stale_res["has_physical_station"] is False
    assert stale_res["primary_observation_type"] == "modeled_analysis"
    assert stale_res["data_quality_score"] < 55.0

    fresh_ts = to_iso_utc(utc_now() - timedelta(minutes=10))
    fresh_res = assess_data_quality_and_freshness(
        weather={
            "status": "available",
            "measured_at": fresh_ts,
            "current": {
                "temperature_c": 31.0,
                "humidity_pct": 50.0,
                "wind_speed_kmh": 11.0,
                "precipitation_mm": 0.0,
            },
        },
        air_quality={
            "status": "available",
            "measured_at": fresh_ts,
            "current": {
                "pm25": 42.0,
                "pm10": 80.0,
                "no2": 35.0,
                "so2": 12.0,
                "co_mg_m3": 0.9,
                "o3": 60.0,
            },
        },
        openaq={"status": "available", "stations": [{"name": "St1", "measured_at": fresh_ts}]},
        cpcb={"status": "unconfigured", "stations": []},
        firms={"status": "available", "fires": []},
    )
    assert fresh_res["freshness"]["is_stale"] is False
    assert fresh_res["has_physical_station"] is True
    assert fresh_res["data_quality_score"] >= 95.0


def test_external_api_rate_limit_failure_and_firms_csv() -> None:
    async def _run() -> None:
        def _handler_429(request: httpx.Request) -> httpx.Response:
            return httpx.Response(429, text="Rate limited", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler_429)) as client:
            w_err = await _fetch_open_meteo_weather(client, 28.6139, 77.2090)
            assert w_err["status"] == "rate_limited"
            assert "429" in w_err["error"]

        csv_body = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,"
            "instrument,confidence,version,bright_ti5,frp,daynight\n"
            "28.625,77.220,342.4,0.4,0.4,2026-12-10,0815,N20,VIIRS,h,2.0NRT,295.1,32.6,D\n"
        )

        def _handler_firms(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=csv_body, request=request)

        settings = get_settings()
        orig_key = settings.nasa_firms_map_key
        settings.nasa_firms_map_key = "test-firms-key"
        try:
            async with httpx.AsyncClient(transport=httpx.MockTransport(_handler_firms)) as client:
                firms_res = await _fetch_nasa_firms_fires(client, 28.6139, 77.2090)
                assert firms_res["status"] == "available"
                assert firms_res["observation_type"] == "satellite_detection"
                assert firms_res["count"] == 1
                assert firms_res["fires"][0]["frp_mw"] == pytest.approx(32.6)
        finally:
            settings.nasa_firms_map_key = orig_key

    asyncio.run(_run())


def test_ml_quality_filtering_persistence_4domains_and_reviewed_eval() -> None:
    reset_test_state()
    now = utc_now()
    clean_recs = [
        {
            "measured_at": to_iso_utc(now - timedelta(hours=30 - idx)),
            "aqi": 48.0 + (idx % 4),
            "pm25": 14.0 + (idx % 3),
            "pm10": 32.0 + (idx % 5),
            "temperature_c": 26.0 + 0.2 * (idx % 5),
            "humidity_pct": 52.0,
            "wind_speed_kmh": 11.0,
            "apparent_temp_c": 27.0,
        }
        for idx in range(26)
    ]
    corrupted_recs = clean_recs + [
        {"measured_at": to_iso_utc(now), "aqi": 45.0, "pm25": -9.0, "pm10": 20.0},
        {"measured_at": to_iso_utc(now), "aqi": 45.0, "humidity_pct": 140.0, "pm25": 12.0},
        {"measured_at": to_iso_utc(now), "aqi": 50.0, "pm25": None},
    ]
    kept, stats = filter_clean_historical_records(corrupted_recs)
    assert len(kept) == 26
    assert stats["filtered_out_records"] == 3

    bundle = get_or_train_bundle(
        kept, scope_key="test_persistence", force_retrain=True, persist_artifact=False
    )
    assert bundle is not None

    spike_obs = {
        "measured_at": to_iso_utc(now),
        "aqi": 260.0,
        "pm25": 175.0,
        "pm10": 280.0,
        "temperature_c": 41.0,
        "humidity_pct": 48.0,
        "wind_speed_kmh": 2.1,
        "apparent_temp_c": 44.0,
    }
    transient_res = check_anomaly_persistence(bundle, kept, spike_obs)
    assert transient_res["persistence_status"] == "single_point_transient"
    assert transient_res["is_transient"] is True
    assert transient_res["is_persistent"] is False

    persistent_res = check_anomaly_persistence(bundle, kept + [spike_obs], spike_obs)
    assert persistent_res["persistence_status"] == "persistent_anomaly"
    assert persistent_res["is_persistent"] is True

    # Persist baseline + verified/rejected reports for 4-domain risk + reviewed ML evaluation
    db = SessionLocal()
    try:
        for idx, rec in enumerate(kept):
            db.add(
                EnvironmentalMeasurement(
                    location_name="Delhi Test Sector",
                    latitude=28.6139,
                    longitude=77.2090,
                    aqi=rec["aqi"],
                    pm25=rec["pm25"],
                    pm10=rec["pm10"],
                    temperature_c=rec["temperature_c"],
                    humidity_pct=rec["humidity_pct"],
                    wind_speed_kmh=rec["wind_speed_kmh"],
                    apparent_temp_c=rec["apparent_temp_c"],
                    source="test",
                    observation_type="station_observation",
                    is_simulated=False,
                    measured_at=now - timedelta(hours=26 - idx),
                )
            )
        # Normal point matched with rejected report + anomalous point matched with verified report
        db.add(
            EnvironmentalMeasurement(
                location_name="Delhi Test Sector",
                latitude=28.6139,
                longitude=77.2090,
                aqi=255.0,
                pm25=170.0,
                pm10=260.0,
                temperature_c=39.0,
                humidity_pct=45.0,
                wind_speed_kmh=2.0,
                source="test",
                is_simulated=False,
                measured_at=now - timedelta(hours=1),
            )
        )
        db.add(
            HazardReport(
                reporter_name="Reviewer A",
                category="smoke",
                title="Confirmed smoke plume",
                description="Dense industrial smoke verified on inspection.",
                location_name="Delhi Test Sector",
                latitude=28.615,
                longitude=77.210,
                severity="high",
                verification_status="verified",
                is_simulated=False,
                observed_at=now - timedelta(minutes=50),
                created_at=now - timedelta(minutes=50),
            )
        )
        db.add(
            HazardReport(
                reporter_name="Reviewer B",
                category="stagnant_water",
                title="Standing drainage water",
                description="Stagnant water logged along low road intersection.",
                location_name="Delhi Test Sector",
                latitude=28.614,
                longitude=77.208,
                severity="low",
                verification_status="rejected",
                is_simulated=False,
                observed_at=now - timedelta(hours=3),
                created_at=now - timedelta(hours=3),
            )
        )
        db.commit()

        risk_out = evaluate_environmental_risk(
            db=db,
            location_name="Delhi Test Sector",
            latitude=28.6139,
            longitude=77.2090,
            aqi=195.0,
            pm25=115.0,
            pm10=180.0,
            temperature_c=40.5,
            humidity_pct=65.0,
            wind_speed_kmh=3.0,
            precip_24h_mm=72.0,
            forecast_precip_24h_mm=45.0,
            firms_fires=[{"latitude": 28.62, "longitude": 77.22, "distance_km": 2.4, "frp_mw": 28.0}],
            quality_info={
                "data_quality_score": 52.0,
                "has_physical_station": False,
                "freshness": {"status": "stale", "is_stale": True, "label": "Stale (5h ago)"},
            },
            aq_forecast=[{"us_aqi": 215.0, "pm25": 130.0}],
            weather_forecast=[{"temperature_c": 42.0, "precipitation_mm": 12.0}],
            persist=True,
            auto_alert=True,
        )
        assert set(risk_out["domain_assessments"].keys()) == {
            "air_pollution",
            "extreme_heat",
            "fire_smoke",
            "water_stagnation",
            "flood_risk",
        }
        assert risk_out["domain_assessments"]["fire_smoke"]["score"] >= 55.0
        assert risk_out["domain_assessments"]["flood_risk"]["score"] >= 50.0
        assert risk_out["forecast_outlook"]["is_anomaly_detection"] is False
        assert risk_out["evidence_quality"]["is_statistically_calibrated"] is False
        assert risk_out["generated_alert"] is not None
        assert risk_out["generated_alert"].is_uncertain is True
        assert risk_out["generated_alert"].uncertainty_reason is not None
        assert risk_out["generated_alert"].expires_at is not None

        # Running second scan immediately at same coordinates must NOT emit duplicate active alert
        risk_second = evaluate_environmental_risk(
            db=db,
            location_name="Delhi Test Sector",
            latitude=28.6139,
            longitude=77.2090,
            aqi=198.0,
            pm25=118.0,
            pm10=182.0,
            temperature_c=40.8,
            humidity_pct=65.0,
            wind_speed_kmh=3.0,
            persist=True,
            auto_alert=True,
        )
        assert risk_second["generated_alert"] is None
    finally:
        db.close()

    with TestClient(app) as client:
        rev_resp = client.get("/api/ml/evaluate-reviewed?mode=live")
        assert rev_resp.status_code == 200
        rev_body = rev_resp.json()
        assert rev_body["evaluated"] is True
        assert rev_body["matched_pairs"] == 2
        assert "precision" in rev_body and "recall" in rev_body
        assert "false_positives" in rev_body and "missed_anomalies" in rev_body


def test_duplicate_citizen_report_moderation_and_time_filtered_map() -> None:
    reset_test_state()
    with TestClient(app) as client:
        r1 = client.post(
            "/api/reports",
            json={
                "reporter_name": "Resident 1",
                "category": "waste_burning",
                "description": "Plastic burning smoke plume behind market complex.",
                "location_name": "South Sector",
                "latitude": 28.6100,
                "longitude": 77.2100,
                "severity": "high",
            },
        )
        assert r1.status_code == 201
        first_id = r1.json()["id"]
        assert r1.json()["is_potential_duplicate"] is False

        # Submit same-category report 100m away -> should flag duplicate
        r2 = client.post(
            "/api/reports",
            json={
                "reporter_name": "Resident 2",
                "category": "waste_burning",
                "description": "Same burning pile emitting thick black smoke nearby.",
                "location_name": "South Sector",
                "latitude": 28.6108,
                "longitude": 77.2104,
                "severity": "high",
            },
        )
        assert r2.status_code == 201
        assert r2.json()["is_potential_duplicate"] is True
        assert r2.json()["duplicate_of_report_id"] == first_id

        # Move first report to under_review
        mod = client.patch(
            f"/api/reports/{first_id}/verify",
            json={
                "verification_status": "under_review",
                "verified_by": "Inspector",
                "verification_notes": "Dispatching team to inspect site.",
            },
        )
        assert mod.status_code == 200
        assert mod.json()["verification_status"] == "under_review"

        # Risk Map returns clear unconfirmed label for under_review and distinguishes estimate zones + fire layer
        map_resp = client.get(
            "/api/risk-map?lat=28.61&lon=77.21&time_window=24h&mode=demo&scenario=high_risk_alert"
        )
        assert map_resp.status_code == 200
        markers = map_resp.json()["markers"]
        assert any(m["marker_type"] == "fire_hotspot" for m in markers)
        assert any(m["marker_type"] == "heat_zone" for m in markers)
        assert any(m["marker_type"] == "pollution_hotspot" for m in markers)
        rep_marker = next(m for m in markers if m.get("report_id") == first_id)
        assert rep_marker["is_verified"] is False
        assert "Under Review" in rep_marker["verification_label"]
        assert all(
            m["is_estimate"] is True
            for m in markers
            if m["marker_type"] in ("pollution_hotspot", "heat_zone")
        )
        assert all(not m["is_simulated"] for m in client.get("/api/measurements").json())

        # Rapid identical verbatim submission at same coords within 2 minutes rejected (409)
        dup_spam = client.post(
            "/api/reports",
            json={
                "reporter_name": "Resident 1",
                "category": "waste_burning",
                "description": "Plastic burning smoke plume behind market complex.",
                "location_name": "South Sector",
                "latitude": 28.6100,
                "longitude": 77.2100,
                "severity": "high",
            },
        )
        assert dup_spam.status_code == 409

        # Resolve report lifecycle & flooding category submission
        res_mod = client.patch(
            f"/api/reports/{first_id}/verify",
            json={
                "verification_status": "resolved",
                "verified_by": "Inspector",
                "verification_notes": "Site extinguished and cleared.",
            },
        )
        assert res_mod.status_code == 200
        assert res_mod.json()["verification_status"] == "resolved"
        assert res_mod.json()["resolved_at"] is not None

        flood_rep = client.post(
            "/api/reports",
            json={
                "reporter_name": "Resident Flood Watcher",
                "category": "flooding",
                "description": "Waterlogged underpass overflowing onto lane after storm.",
                "location_name": "East Underpass",
                "latitude": 28.622,
                "longitude": 77.212,
                "severity": "high",
            },
        )
        assert flood_rep.status_code == 201
        assert flood_rep.json()["category"] == "flooding"


def test_insufficient_evidence_refusal_data_quality_and_anomalies_api() -> None:
    reset_test_state()
    db = SessionLocal()
    try:
        # Must refuse to invent a score when no inputs and no DB history exist
        empty_risk = evaluate_environmental_risk(
            db=db,
            location_name="Offline Grid",
            latitude=28.61,
            longitude=77.20,
            persist=True,
            auto_alert=True,
        )
        assert empty_risk["insufficient_evidence"] is True
        assert empty_risk["risk_score"] is None
        assert empty_risk["risk_category"] == "INSUFFICIENT_DATA"
    finally:
        db.close()

    with TestClient(app) as client:
        # Scenario 6: Stale / unavailable demo feed
        sc6 = client.post(
            "/api/demo/scenario",
            json={"scenario": "stale_or_unavailable", "location_name": "Offline Demo"},
        )
        assert sc6.status_code == 200
        assert sc6.json()["risk_assessment"]["insufficient_evidence"] is True
        assert sc6.json()["risk_assessment"]["risk_score"] is None

        # Scenario 4: Fire hotspot observation
        sc4 = client.post(
            "/api/demo/scenario",
            json={"scenario": "fire_hotspot_observation", "location_name": "Ridge Demo"},
        )
        assert sc4.status_code == 200
        assert sc4.json()["risk_assessment"]["domain_assessments"]["fire_smoke"]["score"] >= 50.0

        # Anomaly log endpoint + Statistical baseline comparison + Settings endpoint
        anoms = client.get("/api/ml/anomalies?mode=demo&scenario=fire_hotspot_observation")
        assert anoms.status_code == 200
        assert isinstance(anoms.json(), list)

        eval_res = client.get("/api/ml/evaluate?mode=demo&scenario=pollution_spike")
        assert eval_res.status_code == 200
        assert "statistical_baseline_comparison" in eval_res.json()

        sys_cfg = client.get("/api/settings/system")
        assert sys_cfg.status_code == 200
        assert "thresholds" in sys_cfg.json()

        # Grounded AI Assistant Q&A across normal vs unavailable vs unverified citizen report
        ask_spike = client.post(
            "/api/assistant/ask",
            json={
                "question": "Why is air pollution high and what citizen reports exist nearby?",
                "location_name": "Ridge Demo",
                "mode": "demo",
                "scenario": "fire_hotspot_observation",
            },
        )
        assert ask_spike.status_code == 200
        ans_body = ask_spike.json()
        assert "SIMULATED DEMO DATA" in ans_body["answer"]
        assert "UNVERIFIED" in ans_body["answer"]
        assert len(ans_body["sources"]) >= 2

        ask_offline = client.post(
            "/api/assistant/ask",
            json={
                "question": "Which pollutant is dominant?",
                "location_name": "Offline Demo",
                "mode": "demo",
                "scenario": "stale_or_unavailable",
            },
        )
        assert ask_offline.status_code == 200
        assert "unavailable" in ask_offline.json()["answer"].lower() or "stale" in ask_offline.json()["answer"].lower()


def test_nasa_firms_placeholder_invalid_key_redaction_and_empty_csv() -> None:
    settings = get_settings()
    orig_key = settings.nasa_firms_map_key
    secret_key = "supersecretfirmskey1234567890abcd"

    async def _run() -> None:
        try:
            # Placeholder string in .env must resolve as unconfigured without external calls
            settings.nasa_firms_map_key = "your_key_here"
            assert is_nasa_firms_configured() is False
            async with httpx.AsyncClient() as client:
                unconf = await _fetch_nasa_firms_fires(client, 12.9716, 77.5946)
            assert unconf["status"] == "unconfigured"
            assert unconf["configured"] is False
            assert unconf["fires"] == []
            assert unconf["count"] == 0

            # Invalid MAP_KEY HTTP 200 text response must classify cleanly as auth_error
            settings.nasa_firms_map_key = secret_key
            assert is_nasa_firms_configured() is True

            def _handler_invalid_key(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, text="Invalid MAP_KEY.", request=request)

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(_handler_invalid_key)
            ) as client:
                auth_err = await _fetch_nasa_firms_fires(client, 12.9716, 77.5946)
            assert auth_err["status"] == "auth_error"
            assert auth_err["fires"] == []
            assert secret_key not in (auth_err.get("error") or "")

            # Empty CSV (header only, 0 fires) must succeed cleanly with available status
            csv_header_only = (
                "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,"
                "instrument,confidence,version,bright_ti5,frp,daynight\n"
            )

            def _handler_empty_csv(request: httpx.Request) -> httpx.Response:
                return httpx.Response(200, text=csv_header_only, request=request)

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(_handler_empty_csv)
            ) as client:
                empty_res = await _fetch_nasa_firms_fires(client, 12.9716, 77.5946)
            assert empty_res["status"] == "available"
            assert empty_res["count"] == 0
            assert empty_res["fires"] == []
            assert empty_res["bbox"]["west"] == pytest.approx(77.1446)

            # Network errors mentioning FIRMS URL must NEVER leak MAP_KEY in error string
            def _handler_connect_err(request: httpx.Request) -> httpx.Response:
                raise httpx.ConnectError(f"Connect failed for {request.url}", request=request)

            async with httpx.AsyncClient(
                transport=httpx.MockTransport(_handler_connect_err)
            ) as client:
                net_err = await _fetch_nasa_firms_fires(client, 12.9716, 77.5946)
            assert net_err["status"] == "unavailable"
            assert secret_key not in (net_err.get("error") or "")
            assert secret_key not in (net_err.get("message") or "")
        finally:
            settings.nasa_firms_map_key = orig_key

    asyncio.run(_run())


def test_firms_endpoint_and_bengaluru_default() -> None:
    reset_test_state()
    settings = get_settings()
    orig_key = settings.nasa_firms_map_key
    assert settings.default_location_name == "Bengaluru"
    assert settings.default_latitude == pytest.approx(12.9716)
    assert settings.default_longitude == pytest.approx(77.5946)

    settings.nasa_firms_map_key = ""
    try:
        with TestClient(app) as client:
            live_res = client.get("/api/firms")
            assert live_res.status_code == 200
            body = live_res.json()
            assert body["status"] == "unconfigured"
            assert body["location_name"] == "Bengaluru"
            assert body["fires"] == []

            demo_res = client.get("/api/firms?mode=demo&scenario=fire_hotspot_observation")
            assert demo_res.status_code == 200
            demo_body = demo_res.json()
            assert demo_body["status"] == "simulated"
            assert demo_body["is_simulated"] is True
            assert demo_body["location_name"] == "Bengaluru"
            assert len(demo_body["fires"]) >= 1

            bad_bbox = client.get("/api/firms?west=77.1&east=77.8")
            assert bad_bbox.status_code == 400
    finally:
        settings.nasa_firms_map_key = orig_key


def test_render_database_and_cors_configuration(monkeypatch: pytest.MonkeyPatch) -> None:
    from app.config import Settings

    pg_legacy = Settings(database_url="postgres://user:pass@dpg-123.oregon-postgres.render.com/ecopulse")
    assert pg_legacy.sqlalchemy_database_url.startswith("postgresql+psycopg://user:pass@")

    pg_std = Settings(database_url="postgresql://user:pass@host:5432/ecopulse")
    assert pg_std.sqlalchemy_database_url.startswith("postgresql+psycopg://user:pass@")

    sqlite_cfg = Settings(database_url="sqlite:///./ecopulse.db")
    assert sqlite_cfg.sqlalchemy_database_url == "sqlite:///./ecopulse.db"

    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("RENDER_EXTERNAL_URL", "https://ecopulse-api.onrender.com")
    render_cfg = Settings(frontend_url="ecopulse-web.onrender.com")
    assert "https://ecopulse-web.onrender.com" in render_cfg.cors_origins_list
    assert "https://ecopulse-api.onrender.com" in render_cfg.cors_origins_list
    assert render_cfg.resolved_cors_origin_regex == r"^https://[a-zA-Z0-9-]+\.onrender\.com$"


def test_demo_scenario_switch_serializes_generated_alert_cleanly() -> None:
    reset_test_state()
    with TestClient(app) as client:
        resp = client.post(
            "/api/demo/scenario",
            json={
                "scenario": "pollution_spike",
                "location_name": "Bengaluru",
                "latitude": 12.9716,
                "longitude": 77.5946,
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["active_scenario"] == "pollution_spike"
        gen_alert = body["risk_assessment"].get("generated_alert")
        assert gen_alert is None or isinstance(gen_alert, dict)


def test_firms_detections_endpoint_csv_filtering_caching_and_demo_isolation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_test_state()
    clear_firms_cache()
    settings = get_settings()
    orig_key = settings.nasa_firms_map_key
    secret_key = "1234567890abcdef1234567890abcdef"
    settings.nasa_firms_map_key = secret_key

    # Sample FIRMS VIIRS_NOAA20_NRT CSV containing 1 valid in-bounds hotspot,
    # 1 out-of-bounds hotspot, and 1 malformed coordinate row.
    sample_csv = (
        "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,"
        "instrument,confidence,version,bright_ti5,frp,daynight\n"
        "12.9821,77.6114,328.4,0.4,0.4,2026-12-10,0815,N20,VIIRS,n,2.0NRT,295.1,6.7,D\n"
        "13.5500,77.6100,340.0,0.4,0.4,2026-12-10,0815,N20,VIIRS,h,2.0NRT,298.0,15.2,D\n"
        "NaN,77.6000,320.0,0.4,0.4,2026-12-10,0815,N20,VIIRS,l,2.0NRT,290.0,2.1,N\n"
    )
    captured_urls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        captured_urls.append(str(request.url))
        return httpx.Response(200, text=sample_csv, request=request)

    async def _run_async_checks() -> None:
        async with httpx.AsyncClient(transport=httpx.MockTransport(_handler)) as mock_client:
            parsed = await _fetch_nasa_firms_fires(
                mock_client,
                lat=12.9716,
                lon=77.5946,
                west=77.4,
                south=12.8,
                east=77.8,
                north=13.2,
                day_range=2,
                source="VIIRS_NOAA20_NRT",
            )
        assert len(captured_urls) == 1
        assert "/VIIRS_NOAA20_NRT/77.4,12.8,77.8,13.2/2" in captured_urls[0]
        assert parsed["status"] == "available"
        assert parsed["source"] == "VIIRS_NOAA20_NRT"
        assert parsed["day_range"] == 2
        assert parsed["bbox"]["string"] == "77.4,12.8,77.8,13.2"
        assert parsed["count"] == 1
        assert len(parsed["detections"]) == 1
        hit = parsed["detections"][0]
        assert hit["latitude"] == pytest.approx(12.9821)
        assert hit["longitude"] == pytest.approx(77.6114)
        assert hit["bright_ti4"] == pytest.approx(328.4)
        assert hit["bright_ti5"] == pytest.approx(295.1)
        assert hit["scan"] == pytest.approx(0.4)
        assert hit["track"] == pytest.approx(0.4)
        assert hit["version"] == "2.0NRT"
        assert hit["acq_date"] == "2026-12-10"
        assert hit["acq_time"] == "0815"
        assert hit["satellite"] == "N20"
        assert hit["instrument"] == "VIIRS"
        assert hit["confidence"] == "n"
        assert hit["frp"] == pytest.approx(6.7)
        assert hit["daynight"] == "D"
        assert hit["is_simulated"] is False
        assert parsed["query_bbox"] == "77.4,12.8,77.8,13.2"
        assert parsed["requested_days"] == 2
        assert parsed["records_count"] == 1
        assert parsed["data_timestamp"] == "2026-12-10T08:15:00Z"
        assert parsed["fetched_at"] is not None
        assert parsed["http_status"] == 200
        assert "latitude" in parsed["available_columns"]

        # Verify UTF-8 BOM + missing optional columns are parsed without discarding valid rows
        bom_csv = "\ufefflatitude,longitude,frp\n12.4000,76.9000,\n"

        def _bom_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text=bom_csv, request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(_bom_handler)) as bom_client:
            bom_parsed = await _fetch_nasa_firms_fires(
                bom_client,
                lat=12.9716,
                lon=77.5946,
                west=76.5,
                south=12.0,
                east=79.0,
                north=14.5,
                day_range=5,
                source="VIIRS_NOAA21_NRT",
            )
        assert bom_parsed["status"] == "available"
        assert bom_parsed["source"] == "VIIRS_NOAA21_NRT"
        assert bom_parsed["requested_days"] == 5
        assert bom_parsed["query_bbox"] == "76.5,12.0,79.0,14.5"
        assert bom_parsed["records_count"] == 1
        assert bom_parsed["detections"][0]["frp"] is None

    try:
        asyncio.run(_run_async_checks())

        # Verify in-memory cache behavior for fetch_nasa_firms_fires & GET /api/firms/detections
        call_count = 0
        serve_empty = False
        empty_header_csv = (
            "latitude,longitude,bright_ti4,scan,track,acq_date,acq_time,satellite,"
            "instrument,confidence,version,bright_ti5,frp,daynight\n"
        )

        async def _fake_get_with_retry(_client, url: str, params=None):
            nonlocal call_count
            call_count += 1
            body_text = empty_header_csv if serve_empty else sample_csv
            return httpx.Response(200, text=body_text, request=httpx.Request("GET", url))

        monkeypatch.setattr("app.services.external_apis._get_with_retry", _fake_get_with_retry)
        with TestClient(app) as client:
            # Empty responses must NOT stay stuck in cache and must report exact empty message
            serve_empty = True
            empty1 = client.get("/api/firms/detections?bbox=76.5,12.0,79.0,14.5&day_range=5")
            assert empty1.status_code == 200
            eb1 = empty1.json()
            assert eb1["status"] == "available"
            assert eb1["records_count"] == 0
            assert eb1["cached"] is False
            assert eb1["message"] == "No satellite thermal anomalies were returned for this area and time period."
            assert len(_FIRMS_CACHE) == 0

            serve_empty = False
            call_count = 0
            first = client.get("/api/firms/detections")
            assert first.status_code == 200
            body1 = first.json()
            assert body1["status"] == "available"
            assert body1["cached"] is False
            assert body1["bbox"]["string"] == "77.4,12.8,77.8,13.2"
            assert body1["query_bbox"] == "77.4,12.8,77.8,13.2"
            assert body1["records_count"] == 1
            assert body1["source"] == "VIIRS_NOAA20_NRT"
            assert body1["day_range"] == 2
            assert body1["requested_days"] == 2
            assert len(body1["detections"]) == 1
            assert secret_key not in first.text

            second = client.get("/api/firms/detections")
            assert second.status_code == 200
            body2 = second.json()
            assert body2["cached"] is True
            assert call_count == 1
            assert len(_FIRMS_CACHE) == 1

            forced = client.get("/api/firms/detections?refresh=true")
            assert forced.status_code == 200
            assert forced.json()["cached"] is False
            assert call_count == 2

            # Demo isolation check
            demo = client.get("/api/firms/detections?mode=demo&scenario=fire_hotspot_observation")
            assert demo.status_code == 200
            demo_body = demo.json()
            assert demo_body["status"] == "simulated"
            assert demo_body["is_simulated"] is True
            assert demo_body["mode"] == "demo"
            assert len(demo_body["detections"]) >= 1

            # Invalid bbox query validation
            bad_bbox = client.get("/api/firms/detections?bbox=77.8,12.8,77.4,13.2")
            assert bad_bbox.status_code == 400
            bad_fmt = client.get("/api/firms/detections?bbox=not-a-bbox")
            assert bad_fmt.status_code == 400
    finally:
        clear_firms_cache()
        settings.nasa_firms_map_key = orig_key


def test_firms_mapkey_status_endpoint_and_redaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    reset_test_state()
    settings = get_settings()
    orig_key = settings.nasa_firms_map_key
    secret_key = "fedcba0987654321fedcba0987654321"

    async def _run_async_checks() -> None:
        settings.nasa_firms_map_key = ""
        unconf = await check_nasa_firms_mapkey_status()
        assert unconf["status"] == "unconfigured"
        assert unconf["valid"] is False

        settings.nasa_firms_map_key = secret_key

        def _valid_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "transaction_limit": 5000,
                    "current_transactions": 14,
                    "transaction_interval": "10 minutes",
                },
                request=request,
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(_valid_handler)) as client:
            valid_res = await check_nasa_firms_mapkey_status(client=client)
        assert valid_res["status"] == "valid"
        assert valid_res["valid"] is True
        assert valid_res["transaction_limit"] == 5000
        assert valid_res["current_transactions"] == 14
        assert secret_key not in str(valid_res)

        def _invalid_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                text=f"Invalid MAP_KEY value ({secret_key})",
                request=request,
            )

        async with httpx.AsyncClient(transport=httpx.MockTransport(_invalid_handler)) as client:
            invalid_res = await check_nasa_firms_mapkey_status(client=client)
        assert invalid_res["status"] == "auth_error"
        assert invalid_res["valid"] is False
        assert secret_key not in str(invalid_res)

        def _rate_handler(request: httpx.Request) -> httpx.Response:
            return httpx.Response(200, text="Exceeds transaction limit", request=request)

        async with httpx.AsyncClient(transport=httpx.MockTransport(_rate_handler)) as client:
            rate_res = await check_nasa_firms_mapkey_status(client=client)
        assert rate_res["status"] == "rate_limited"
        assert rate_res["valid"] is False

    try:
        asyncio.run(_run_async_checks())

        async def _mock_status_call(_client=None):
            return {
                "status": "valid",
                "configured": True,
                "valid": True,
                "provider": "NASA FIRMS mapkey_status",
                "transaction_limit": 5000,
                "current_transactions": 1,
                "transaction_interval": "10 minutes",
                "message": "Verified via mock",
                "error": None,
            }

        monkeypatch.setattr("app.services.external_apis._get_with_retry", lambda *a, **k: None)
        monkeypatch.setattr("app.routers.monitoring.check_nasa_firms_mapkey_status", _mock_status_call)
        with TestClient(app) as client:
            resp = client.get("/api/firms/status")
            assert resp.status_code == 200
            body = resp.json()
            assert body["valid"] is True
            assert secret_key not in resp.text
    finally:
        settings.nasa_firms_map_key = orig_key


def test_demo_switching_all_scenarios_and_concurrent_sync() -> None:
    """Verify every demo scenario switches cleanly across dashboard/alerts/reports/recs and parallel SQLite syncs."""
    from concurrent.futures import ThreadPoolExecutor

    from app.services.demo_service import DEMO_SCENARIOS, sync_demo_scenario_records

    reset_test_state()

    def _concurrent_sync(sc_id: str):
        db = SessionLocal()
        try:
            return sync_demo_scenario_records(
                db, sc_id, "Bengaluru", 12.9716, 77.5946, force_reset=False
            )
        finally:
            db.close()

    with ThreadPoolExecutor(max_workers=6) as pool:
        results = list(pool.map(_concurrent_sync, ["extreme_heat"] * 6))
    assert len(results) == 6
    assert all(r["scenario"]["id"] == "extreme_heat" for r in results)

    reset_test_state()
    with TestClient(app) as client:
        # Direct tab access in demo mode without prior POST /api/demo/scenario
        alerts_direct = client.get("/api/alerts?mode=demo&scenario=high_risk_alert")
        assert alerts_direct.status_code == 200
        assert any(a["demo_scenario"] == "high_risk_alert" for a in alerts_direct.json())

        reports_direct = client.get("/api/reports?mode=demo&scenario=waste_burning")
        assert reports_direct.status_code == 200
        assert any(r["demo_scenario"] == "waste_burning" for r in reports_direct.json())

        recs_direct = client.get("/api/recommendations?mode=demo&scenario=extreme_heat")
        assert recs_direct.status_code == 200
        assert len(recs_direct.json()["recommendations"]) >= 1

        # Cycle cleanly through every supported demo scenario via POST /api/demo/scenario & GET /api/dashboard
        for sc_id in DEMO_SCENARIOS:
            sw = client.post(
                "/api/demo/scenario",
                json={
                    "scenario": sc_id,
                    "location_name": "Bengaluru",
                    "latitude": 12.9716,
                    "longitude": 77.5946,
                },
            )
            assert sw.status_code == 200
            sw_body = sw.json()
            assert sw_body["active_scenario"] == sc_id
            assert sw_body["is_simulated"] is True

            dash = client.get(f"/api/dashboard?mode=demo&scenario={sc_id}&location=Bengaluru")
            assert dash.status_code == 200
            dash_body = dash.json()
            assert dash_body["mode"] == "demo"
            assert dash_body["scenario"] == sc_id
            assert dash_body["is_simulated"] is True
            if sc_id == "stale_or_unavailable":
                assert dash_body["current_metrics"] is None
                assert dash_body["risk_assessment"]["risk_category"] == "INSUFFICIENT_DATA"
            else:
                assert dash_body["current_metrics"] is not None
                assert dash_body["risk_assessment"]["risk_score"] is not None
