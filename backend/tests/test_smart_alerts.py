"""Comprehensive unit and API tests for GreenPulse Smart Environmental Alert & Early Warning System."""

import asyncio
from datetime import timedelta
from typing import Any, Dict

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import EnvironmentalAlert
from app.services.alert_engine import (
    evaluate_current_and_anomaly_alerts,
    evaluate_predictive_early_warning,
)
from app.services.background_monitor import run_monitoring_cycle
from app.utils import to_iso_utc, utc_now
from conftest import reset_test_state


def setup_module(_module) -> None:
    reset_test_state()


def _make_predictive_payload(
    *,
    cur_score: float = 34.0,
    pred_score: float = 73.0,
    trend: str = "increasing",
    warnings: list | None = None,
    horizon_hours: int = 6,
) -> Dict[str, Any]:
    now = utc_now()
    return {
        "location": {"name": "Bengaluru", "latitude": 12.9716, "longitude": 77.5946},
        "prediction_timestamp": to_iso_utc(now),
        "target_timestamp": to_iso_utc(now + timedelta(hours=horizon_hours)),
        "horizon_hours": horizon_hours,
        "mode": "live",
        "is_simulated": False,
        "scenario": None,
        "current_risk": {
            "risk_score": cur_score,
            "risk_category": "Moderate Risk",
            "observation_type": "modeled_analysis",
        },
        "predicted_risk": {
            "risk_score": pred_score if (warnings or []) == [] or "unavailable" not in str(warnings) else None,
            "risk_category": "High Risk" if pred_score >= 61 else "Moderate Risk",
            "observation_type": "model_prediction",
            "aqi": 168.0,
            "pm25": 84.0,
            "temperature_c": 37.5,
        },
        "risk_trend": trend,
        "contributing_factors": [
            {"factor": "PM2.5 Increasing", "detail": "PM2.5 is projected to rise sharply over the next 6h."}
        ],
        "recommendations": [
            {"action_text": "Monitor air quality and limit prolonged outdoor exposure if conditions deteriorate."}
        ],
        "warnings": warnings or [],
        "model_information": {
            "model_name": "Scikit-learn RandomForestRegressor + Physical Forecast Hybrid",
            "confidence": 0.72,
            "data_quality": "good",
            "is_baseline_fallback": False,
            "ml_trained": True,
            "status_notice": "Holdout validated",
        },
    }


def test_threshold_aqi_pm25_gases_heat_anomaly_and_deduplication() -> None:
    reset_test_state()
    db = SessionLocal()
    try:
        # 1-3, 5, 7: AQI, PM2.5, NO2/SO2/O3, Heat, Anomaly triggered; NO FIRMS -> zero fire alerts
        first = evaluate_current_and_anomaly_alerts(
            db=db,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            aqi=178.0,
            pm25=92.0,
            pm10=165.0,
            no2=220.0,
            so2=95.0,
            o3=145.0,
            temperature_c=41.2,
            humidity_pct=42.0,
            apparent_temp_c=42.5,
            wind_speed_kmh=3.2,
            aqi_delta=42.0,
            pm25_delta=28.0,
            firms_fires=[],
            anomaly_detected=True,
            anomaly_summary="Sudden AQI & thermal excursion detected.",
            risk_score=76.0,
        )
        db.commit()
        cats = {a.category for a in first["created_alerts"]}
        types = {a.alert_type for a in first["created_alerts"]}
        assert "air_quality_spike" in cats
        assert "unusual_pm_levels" in cats
        assert "unusual_gas_pollutants" in cats
        assert "extreme_heat" in cats
        assert "anomaly" in cats
        assert "nearby_fire_hotspot" not in cats
        assert {"current_condition", "ai_anomaly"}.issubset(types)

        aqi_alert = next(a for a in first["created_alerts"] if a.category == "air_quality_spike")
        assert aqi_alert.metadata_json["aqi_standard"] == "US EPA AQI (0-500)"

        # 9a: Repeat unchanged readings inside cooldown -> updated cleanly without duplicate rows
        repeat = evaluate_current_and_anomaly_alerts(
            db=db,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            aqi=180.0,
            pm25=94.0,
            pm10=168.0,
            no2=222.0,
            so2=96.0,
            o3=146.0,
            temperature_c=41.3,
            humidity_pct=42.0,
            apparent_temp_c=42.6,
            wind_speed_kmh=3.2,
            firms_fires=[],
            anomaly_detected=True,
            risk_score=77.0,
        )
        db.commit()
        assert len(repeat["created_alerts"]) == 0
        assert repeat["updated_existing_count"] >= 4
        db.refresh(aqi_alert)
        assert int(aqi_alert.metadata_json.get("occurrence_count", 1)) == 2

        # 9b: Genuine escalation to CRITICAL emergency must NOT be suppressed
        escalate = evaluate_current_and_anomaly_alerts(
            db=db,
            location_name="Bengaluru",
            latitude=12.9716,
            longitude=77.5946,
            aqi=255.0,
            pm25=175.0,
            pm10=290.0,
            temperature_c=44.5,
            humidity_pct=35.0,
            apparent_temp_c=46.0,
            wind_speed_kmh=2.0,
            firms_fires=[],
            anomaly_detected=True,
            risk_score=91.0,
        )
        db.commit()
        assert any(a.severity == "CRITICAL" for a in escalate["created_alerts"])
    finally:
        db.close()


def test_firms_thermal_anomaly_and_predictive_early_warnings() -> None:
    reset_test_state()
    db = SessionLocal()
    try:
        # 6: FIRMS thermal anomaly creates unconfirmed satellite observation alert
        firms_out = evaluate_current_and_anomaly_alerts(
            db=db,
            location_name="Rural Sector",
            latitude=13.05,
            longitude=77.65,
            aqi=75.0,
            pm25=24.0,
            firms_fires=[
                {"latitude": 13.06, "longitude": 77.66, "distance_km": 1.6, "frp": 22.4}
            ],
            risk_score=58.0,
        )
        db.commit()
        fire_al = next(a for a in firms_out["created_alerts"] if a.category == "nearby_fire_hotspot")
        assert fire_al.verification_status == "satellite_thermal_anomaly"
        assert fire_al.is_uncertain is True
        assert "not automatically confirm" in fire_al.explanation.lower()

        # 4: Predictive early warning generated when risk rises 34 -> 73 (+6H)
        pred_ok = evaluate_predictive_early_warning(
            db=db,
            predictive_result=_make_predictive_payload(cur_score=34.0, pred_score=73.0),
        )
        db.commit()
        assert pred_ok is not None
        assert pred_ok.alert_type == "predictive_warning"
        assert pred_ok.severity == "HIGH"
        assert pred_ok.metadata_json["horizon_hours"] == 6
        assert "next 6 hours" in pred_ok.explanation

        # Unchanged predictive repeat is deduplicated
        pred_dup = evaluate_predictive_early_warning(
            db=db,
            predictive_result=_make_predictive_payload(cur_score=34.0, pred_score=73.0),
        )
        db.commit()
        assert pred_dup is None

        # Stale / unavailable predictive payload refuses to emit predictive alerts
        pred_stale = evaluate_predictive_early_warning(
            db=db,
            predictive_result=_make_predictive_payload(
                cur_score=40.0,
                pred_score=85.0,
                horizon_hours=12,
                warnings=["Environmental data may be outdated."],
            ),
        )
        assert pred_stale is None
    finally:
        db.close()


def test_notifications_preferences_expiry_reports_and_endpoints() -> None:
    reset_test_state()
    with TestClient(app) as client:
        # 13: Preferences default + PUT update persists
        pref_init = client.get("/api/alert-preferences")
        assert pref_init.status_code == 200
        assert pref_init.json()["enabled"] is True

        pref_upd = client.put(
            "/api/alert-preferences",
            json={
                "enabled": True,
                "preferred_severity": "HIGH",
                "enabled_categories": ["air_pollution", "community_reports", "predictive_warning"],
                "notification_radius": 25.0,
                "predictive_alerts_enabled": True,
                "browser_notifications_enabled": True,
                "monitored_locations": [
                    {
                        "location_name": "Bengaluru",
                        "latitude": 12.9716,
                        "longitude": 77.5946,
                        "radius_km": 25.0,
                    }
                ],
            },
        )
        assert pref_upd.status_code == 200
        assert pref_upd.json()["preferred_severity"] == "HIGH"
        assert pref_upd.json()["notification_radius"] == 25.0
        assert len(pref_upd.json()["monitored_locations"]) == 1

        # Create LOW manual alert -> notification filtered out by HIGH min preference if dispatched
        # whereas manual endpoint uses bypass_preference_filter=True -> notification appears!
        manual = client.post(
            "/api/alerts",
            json={
                "title": "Severe smoke plume test alert",
                "location_name": "Bengaluru Central",
                "latitude": 12.972,
                "longitude": 77.595,
                "severity": "HIGH",
                "category": "air_quality_spike",
                "explanation": "Simulated smoke threshold test for notification lifecycle verification.",
                "recommended_action": "Close nearby windows and check sensor station readings.",
            },
        )
        assert manual.status_code == 201
        manual_id = manual.json()["id"]

        # 8: Citizen hazard report creates unverified preliminary community alert,
        # verification upgrades it, resolution closes it
        rep = client.post(
            "/api/reports",
            json={
                "reporter_name": "Civic Watcher",
                "category": "waste_burning",
                "description": "Open burning near ring road producing thick black smoke.",
                "location_name": "Ring Road East",
                "latitude": 12.976,
                "longitude": 77.598,
                "severity": "high",
            },
        )
        assert rep.status_code == 201
        rep_id = rep.json()["id"]

        rep_alerts = client.get("/api/alerts?alert_type=community_report").json()
        prelim = next(a for a in rep_alerts if a["report_id"] == rep_id)
        assert prelim["verification_status"] == "unverified_preliminary"
        assert prelim["is_uncertain"] is True

        ver = client.patch(
            f"/api/reports/{rep_id}/verify",
            json={"verification_status": "verified", "verified_by": "Duty Officer"},
        )
        assert ver.status_code == 200
        upgraded = client.get(f"/api/alerts/{prelim['id']}").json()
        assert upgraded["verification_status"] == "verified_citizen_report"
        assert upgraded["is_uncertain"] is False

        # 11-12: Notifications unread count, mark single read, mark all read, summary & nearby
        notif_list = client.get("/api/notifications?lat=12.9716&lon=77.5946").json()
        assert notif_list["unread_count"] >= 1
        first_notif_id = notif_list["notifications"][0]["id"]

        mark_one = client.post(f"/api/notifications/{first_notif_id}/read")
        assert mark_one.status_code == 200
        assert mark_one.json()["is_read"] is True

        sum_res = client.get("/api/alerts/summary?lat=12.9716&lon=77.5946")
        assert sum_res.status_code == 200
        assert sum_res.json()["active_alerts"] >= 2

        nearby_res = client.get("/api/alerts/nearby?lat=12.9716&lon=77.5946&radius_km=25")
        assert nearby_res.status_code == 200
        assert nearby_res.json()["count"] >= 2
        assert nearby_res.json()["alerts"][0]["distance_km"] is not None

        mark_all = client.post("/api/notifications/read-all")
        assert mark_all.status_code == 200
        assert client.get("/api/notifications").json()["unread_count"] == 0

        # 15: Expired alerts transition to `expired` cleanly
        db = SessionLocal()
        try:
            row = db.query(EnvironmentalAlert).filter(EnvironmentalAlert.id == manual_id).first()
            row.expires_at = utc_now() - timedelta(minutes=10)
            db.commit()
        finally:
            db.close()

        expired_row = client.get(f"/api/alerts/{manual_id}").json()
        assert expired_row["status"] == "expired"


def test_background_monitor_handles_api_failures_and_stale_feeds_gracefully(monkeypatch) -> None:
    reset_test_state()

    async def fail_and_stale_fetch(
        lat: float,
        lon: float,
        location_name: str = "",
        force_refresh: bool = False,
        radius_km: float = 10.0,
    ) -> Dict[str, Any]:
        if lat > 20.0:
            raise RuntimeError("Simulated upstream timeout")
        # Return stale live payload -> background monitor MUST skip without creating alerts
        return {
            "status": "available",
            "quality": {
                "data_quality_score": 45.0,
                "freshness": {"status": "stale", "is_stale": True, "label": "Stale (6h ago)"},
            },
            "summary": {
                "aqi": 210.0,
                "pm25": 140.0,
                "temperature_c": 42.0,
            },
            "weather": {"hourly_history": [], "hourly_forecast": []},
            "air_quality": {"hourly_history": [], "hourly_forecast": []},
            "firms": {"fires": []},
        }

    monkeypatch.setattr(
        "app.services.background_monitor.fetch_live_environmental_data",
        fail_and_stale_fetch,
    )

    db = SessionLocal()
    try:
        res = asyncio.run(
            run_monitoring_cycle(
                db,
                locations=[
                    {"location_name": "Delhi Fail", "latitude": 28.6139, "longitude": 77.2090, "radius_km": 10.0},
                    {"location_name": "Stale City", "latitude": 12.9716, "longitude": 77.5946, "radius_km": 10.0},
                ],
            )
        )
        assert res["checked_locations"] == 2
        assert res["skipped_unavailable"] == 1
        assert res["skipped_stale"] == 1
        assert res["alerts_created"] == 0
        assert db.query(EnvironmentalAlert).count() == 0
    finally:
        db.close()
