"""Comprehensive unit and API tests for GreenPulse Predictive Environmental Risk Engine."""

from datetime import timedelta
from typing import Any, Dict, List

import pytest
from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.ml.predictive_engine import (
    categorize_predictive_risk,
    compute_predictive_risk_score,
    generate_predictive_risk_assessment,
)
from app.models import EnvironmentalMeasurement, RiskPrediction
from app.utils import to_iso_utc, utc_now
from conftest import reset_test_state


def setup_module(_module) -> None:
    reset_test_state()


def _make_mock_telemetry(
    *,
    lat: float = 12.9716,
    lon: float = 77.5946,
    loc_name: str = "Bengaluru",
    status: str = "available",
    age_minutes: int = 10,
    aqi: float = 82.0,
    pm25: float = 28.0,
    pm10: float = 48.0,
    temp: float = 29.0,
    hum: float = 60.0,
    wind: float = 5.5,
    forecast_aqi_slope: float = 6.0,
    forecast_temp_slope: float = 0.8,
) -> Dict[str, Any]:
    now = utc_now()
    measured_dt = now - timedelta(minutes=age_minutes)
    measured_iso = to_iso_utc(measured_dt)
    if status == "unavailable":
        return {
            "mode": "live",
            "location_name": loc_name,
            "latitude": lat,
            "longitude": lon,
            "status": "unavailable",
            "summary": None,
            "quality": {
                "quality_tier": "unavailable",
                "freshness": {"status": "unavailable", "is_stale": True, "label": "No timestamp"},
            },
            "weather": {"status": "unavailable", "hourly_history": [], "hourly_forecast": []},
            "air_quality": {"status": "unavailable", "hourly_history": [], "hourly_forecast": []},
            "openaq": {"status": "unavailable", "stations": []},
            "cpcb": {"status": "unavailable", "stations": []},
            "firms": {"status": "unavailable", "fires": []},
        }

    aq_hist: List[Dict[str, Any]] = []
    w_hist: List[Dict[str, Any]] = []
    for back in range(36, 0, -1):
        dt = now - timedelta(hours=back)
        iso = to_iso_utc(dt)
        aq_hist.append(
            {
                "timestamp": iso,
                "pm25": round(max(5.0, pm25 - 6.0 + (36 - back) * 0.18), 1),
                "pm10": round(max(10.0, pm10 - 8.0 + (36 - back) * 0.25), 1),
                "us_aqi": round(max(15.0, aqi - 12.0 + (36 - back) * 0.35), 1),
                "no2": 26.0,
                "so2": 10.0,
                "o3": 42.0,
                "observation_type": "modeled_analysis",
            }
        )
        w_hist.append(
            {
                "timestamp": iso,
                "temperature_c": round(temp - 2.0 + (back % 4) * 0.6, 1),
                "humidity_pct": hum,
                "wind_speed_kmh": wind,
                "observation_type": "modeled_analysis",
            }
        )

    aq_fcst: List[Dict[str, Any]] = []
    w_fcst: List[Dict[str, Any]] = []
    for fwd in range(1, 25):
        dt = now + timedelta(hours=fwd)
        iso = to_iso_utc(dt)
        aq_fcst.append(
            {
                "timestamp": iso,
                "pm25": round(max(4.0, pm25 + fwd * (forecast_aqi_slope * 0.45)), 1),
                "pm10": round(max(8.0, pm10 + fwd * (forecast_aqi_slope * 0.65)), 1),
                "us_aqi": round(min(450.0, max(10.0, aqi + fwd * forecast_aqi_slope)), 1),
                "no2": 32.0 + fwd * 0.8,
                "so2": 12.0,
                "o3": 48.0,
                "observation_type": "modeled_forecast",
            }
        )
        w_fcst.append(
            {
                "timestamp": iso,
                "temperature_c": round(min(50.0, temp + fwd * forecast_temp_slope * 0.35), 1),
                "humidity_pct": max(20.0, min(95.0, hum - fwd * 0.3)),
                "wind_speed_kmh": wind,
                "observation_type": "modeled_forecast",
            }
        )

    is_stale = age_minutes > 180
    return {
        "mode": "live",
        "location_name": loc_name,
        "latitude": lat,
        "longitude": lon,
        "status": "available",
        "quality": {
            "quality_tier": "stale" if is_stale else "good",
            "freshness": {
                "status": "stale" if is_stale else "fresh",
                "age_minutes": age_minutes,
                "is_stale": is_stale,
                "label": f"Stale ({age_minutes}m ago)" if is_stale else f"Fresh ({age_minutes}m ago)",
            },
        },
        "summary": {
            "aqi": aqi,
            "pm25": pm25,
            "pm10": pm10,
            "no2": 28.0,
            "so2": 11.0,
            "o3": 45.0,
            "temperature_c": temp,
            "humidity_pct": hum,
            "wind_speed_kmh": wind,
            "apparent_temp_c": temp + 1.0,
            "measured_at": measured_iso,
            "observation_type": "modeled_analysis",
        },
        "weather": {
            "status": "available",
            "measured_at": measured_iso,
            "hourly_history": w_hist,
            "hourly_forecast": w_fcst,
        },
        "air_quality": {
            "status": "available",
            "measured_at": measured_iso,
            "hourly_history": aq_hist,
            "hourly_forecast": aq_fcst,
        },
        "openaq": {"status": "no_stations_nearby", "stations": []},
        "cpcb": {"status": "unconfigured", "stations": []},
        "firms": {"status": "available", "fires": []},
    }


def _seed_sqlite_measurements(n: int = 34, lat: float = 12.9716, lon: float = 77.5946) -> None:
    db = SessionLocal()
    now = utc_now()
    try:
        for idx in range(n):
            dt = now - timedelta(hours=n - idx)
            pm25 = 18.0 + (idx % 6) * 2.5 + idx * 0.25
            aqi = 58.0 + (idx % 6) * 5.0 + idx * 0.7
            db.add(
                EnvironmentalMeasurement(
                    location_name="Bengaluru",
                    latitude=lat,
                    longitude=lon,
                    aqi=round(aqi, 1),
                    pm25=round(pm25, 1),
                    pm10=round(pm25 * 1.75, 1),
                    temperature_c=round(26.0 + (idx % 5) * 0.9, 1),
                    humidity_pct=58.0,
                    wind_speed_kmh=6.5,
                    source="open-meteo",
                    observation_type="modeled_analysis",
                    is_simulated=False,
                    data_quality="modeled_api",
                    measured_at=dt,
                )
            )
        db.commit()
    finally:
        db.close()


def test_risk_score_bands_missing_data_and_no_double_counting() -> None:
    assert categorize_predictive_risk(15) == "Low Risk"
    assert categorize_predictive_risk(32) == "Moderate Risk"
    assert categorize_predictive_risk(50) == "Elevated Risk"
    assert categorize_predictive_risk(72) == "High Risk"
    assert categorize_predictive_risk(88) == "Severe Risk"
    assert categorize_predictive_risk(None) == "Unavailable"

    missing = compute_predictive_risk_score()
    assert missing["risk_score"] is None
    assert missing["risk_category"] == "Unavailable"

    # Collinearity protection: high PM2.5 + redundant matching US AQI does NOT sum linearly past 55
    high_air = compute_predictive_risk_score(
        aqi=195.0,
        pm25=120.0,
        pm10=210.0,
        temperature_c=24.0,
        humidity_pct=50.0,
        wind_speed_kmh=14.0,
    )
    pm25_only = compute_predictive_risk_score(
        pm25=120.0,
        temperature_c=24.0,
        humidity_pct=50.0,
        wind_speed_kmh=14.0,
    )
    assert abs(high_air["risk_score"] - pm25_only["risk_score"]) <= 4.0
    assert high_air["components"]["air_pollution_pts"] <= 55.0


def test_insufficient_history_uses_baseline_and_never_fabricates_confidence() -> None:
    reset_test_state()
    db = SessionLocal()
    try:
        tel = _make_mock_telemetry(aqi=68.0, pm25=22.0, forecast_aqi_slope=5.0)
        res = generate_predictive_risk_assessment(
            db=db,
            telemetry=tel,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            horizon_hours=6,
            mode="live",
            persist=True,
        )
        assert res["model_information"]["ml_trained"] is False
        assert res["model_information"]["is_baseline_fallback"] is True
        assert res["model_information"]["confidence"] is None
        assert "Limited historical data – baseline estimate." in res["model_information"]["status_notice"]
        assert "Limited historical data – baseline estimate." in res["warnings"]
        assert res["predicted_risk"]["risk_score"] is not None
        assert res["risk_trend"] == "increasing"
        assert res["prediction_record_id"] is not None
    finally:
        db.close()


def test_ml_random_forest_with_holdout_eval_and_prediction_reconciliation() -> None:
    reset_test_state()
    _seed_sqlite_measurements(n=36)
    db = SessionLocal()
    try:
        # Insert a matured past prediction ready for automatic observation reconciliation
        past_pred = RiskPrediction(
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            prediction_timestamp=utc_now() - timedelta(hours=8),
            target_timestamp=utc_now() - timedelta(hours=2),
            horizon_hours=6,
            current_risk_score=31.0,
            predicted_risk_score=38.5,
            risk_category="Moderate Risk",
            risk_trend="increasing",
            model_name="Test Prior Model",
            model_version="v1",
            prediction_method="baseline_trend_forecast",
            data_quality="good",
            is_simulated=False,
        )
        db.add(past_pred)
        db.commit()

        tel = _make_mock_telemetry(aqi=92.0, pm25=34.0, forecast_aqi_slope=4.5)
        res = generate_predictive_risk_assessment(
            db=db,
            telemetry=tel,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            horizon_hours=6,
            mode="live",
            persist=True,
        )
        assert res["model_information"]["ml_trained"] is True
        assert res["model_information"]["prediction_method"] == "ml_random_forest_hybrid"
        holdout = res["model_information"]["holdout_evaluation"]
        assert holdout is not None and holdout["evaluated"] is True
        assert "pm25" in holdout["targets"]
        assert holdout["targets"]["pm25"]["mae"] >= 0.0
        assert res["model_information"]["confidence"] is not None
        assert 0.2 <= res["model_information"]["confidence"] <= 0.95
        assert res["verification_summary"]["newly_verified_count"] >= 1
        assert res["verification_summary"]["mean_absolute_error"] is not None
    finally:
        db.close()


def test_stale_data_and_unavailable_outage_states() -> None:
    reset_test_state()
    db = SessionLocal()
    try:
        stale_tel = _make_mock_telemetry(age_minutes=260)
        stale_res = generate_predictive_risk_assessment(
            db=db,
            telemetry=stale_tel,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            horizon_hours=3,
            persist=False,
        )
        assert "Environmental data may be outdated." in stale_res["warnings"]

        outage_tel = _make_mock_telemetry(status="unavailable")
        outage_res = generate_predictive_risk_assessment(
            db=db,
            telemetry=outage_tel,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            horizon_hours=6,
            persist=True,
        )
        assert outage_res["predicted_risk"]["risk_score"] is None
        assert outage_res["predicted_risk"]["risk_category"] == "Unavailable"
        assert "Prediction currently unavailable." in outage_res["warnings"]
        assert outage_res["prediction_record_id"] is None
    finally:
        db.close()


def test_predictive_api_endpoints_horizons_locations_and_validation(monkeypatch) -> None:
    reset_test_state()
    client = TestClient(app)

    async def fake_fetch_live(
        lat: float,
        lon: float,
        location_name: str = "Custom",
        force_refresh: bool = False,
        radius_km: float = 10.0,
    ) -> Dict[str, Any]:
        # Distinct readings per coordinates so switching locations reflects location-specific forecast
        base_aqi = 138.0 if lat > 25.0 else 58.0
        return _make_mock_telemetry(
            lat=lat,
            lon=lon,
            loc_name=location_name,
            aqi=base_aqi,
            pm25=52.0 if lat > 25.0 else 17.5,
            temp=37.0 if lat > 25.0 else 24.5,
            forecast_aqi_slope=5.0,
        )

    monkeypatch.setattr("app.routers.predictive.fetch_live_environmental_data", fake_fetch_live)
    monkeypatch.setattr("app.routers.monitoring.fetch_live_environmental_data", fake_fetch_live)

    # 1. Invalid coordinates & invalid horizon
    bad_coord = client.get("/api/predictive-risk?latitude=140&longitude=77.5&horizon_hours=6")
    assert bad_coord.status_code == 422

    partial_coord = client.get("/api/predictive-risk?latitude=12.97&horizon_hours=6")
    assert partial_coord.status_code == 400

    bad_horizon = client.get("/api/predictive-risk?latitude=12.97&longitude=77.59&horizon_hours=8")
    assert bad_horizon.status_code == 422

    # 2. All supported horizons (1, 3, 6, 12, 24)
    for h in (1, 3, 6, 12, 24):
        resp = client.get(
            f"/api/predictive-risk?latitude=12.9716&longitude=77.5946&location=Bengaluru&horizon_hours={h}"
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["horizon_hours"] == h
        assert body["location"]["name"] == "Bengaluru"
        assert body["predicted_risk"]["risk_score"] is not None
        assert body["indicator_forecasts"]["pm25"]["unit"] == "µg/m³"

    # 3. Location change updates scores distinctly
    delhi = client.get(
        "/api/predictive-risk?latitude=28.6139&longitude=77.2090&location=New+Delhi&horizon_hours=6"
    )
    assert delhi.status_code == 200
    assert delhi.json()["predicted_risk"]["risk_score"] > 45.0

    # 4. Multi-window comparison + SQLite prediction history
    comp = client.get("/api/predictive-risk/comparison?latitude=12.9716&longitude=77.5946&location=Bengaluru")
    assert comp.status_code == 200
    assert [item["horizon_hours"] for item in comp.json()["horizons"]] == [1, 3, 6, 12, 24]

    hist = client.get("/api/predictive-risk/history?mode=live")
    assert hist.status_code == 200
    assert hist.json()["count"] >= 2

    # 5. Demo mode isolation & Risk Map predictive marker integration
    demo_res = client.get(
        "/api/predictive-risk?latitude=12.9716&longitude=77.5946&horizon_hours=6&mode=demo&scenario=pollution_spike"
    )
    assert demo_res.status_code == 200
    assert demo_res.json()["is_simulated"] is True

    risk_map = client.get("/api/risk-map?latitude=12.9716&longitude=77.5946&mode=live")
    assert risk_map.status_code == 200
    marker_types = {m["marker_type"] for m in risk_map.json()["markers"]}
    assert "predictive_risk" in marker_types
