"""Backend integration tests covering DB, API endpoints, ML fallback, and security."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.models import EnvironmentalMeasurement
from app.utils import utc_now
from conftest import reset_test_state


def setup_module(_module) -> None:
    reset_test_state()


def test_health_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.get("/api/health")
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "healthy"
        assert body["database_connected"] is True
        assert body["ml_engine"]["ml_trained"] is False
        assert body["ml_engine"]["mode"] == "rules_baseline"
        assert body["ml_engine"]["reproducible_pipeline"] is True


def test_citizen_report_lifecycle_and_verification() -> None:
    with TestClient(app) as client:
        create_resp = client.post(
            "/api/reports",
            json={
                "reporter_name": "Test Citizen",
                "category": "waste_burning",
                "description": "Smoke rising from plastic waste burning near industrial park gate.",
                "location_name": "East Sector",
                "latitude": 28.621,
                "longitude": 77.215,
                "severity": "high",
            },
        )
        assert create_resp.status_code == 201
        created = create_resp.json()
        assert created["verification_status"] == "pending"
        report_id = created["id"]

        verify_resp = client.patch(
            f"/api/reports/{report_id}/verify",
            json={
                "verification_status": "verified",
                "verified_by": "Duty Officer",
                "verification_notes": "Confirmed via local patrol.",
                "trigger_alert_if_verified": True,
            },
        )
        assert verify_resp.status_code == 200
        assert verify_resp.json()["verification_status"] == "verified"

        alerts_resp = client.get("/api/alerts")
        assert alerts_resp.status_code == 200
        assert any(a["report_id"] == report_id for a in alerts_resp.json())


def test_reject_invalid_image_upload() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/api/reports",
            data={
                "reporter_name": "Security Tester",
                "category": "smoke",
                "description": "Testing spoofed binary upload rejection.",
                "location_name": "North Sector",
                "latitude": "28.63",
                "longitude": "77.20",
                "severity": "moderate",
            },
            files={"image": ("fake.png", b"not-a-real-png-header", "image/png")},
        )
        assert resp.status_code == 400


def test_demo_mode_scenarios_and_isolation() -> None:
    with TestClient(app) as client:
        switch_resp = client.post(
            "/api/demo/scenario",
            json={"scenario": "high_risk_alert", "location_name": "Demo City"},
        )
        assert switch_resp.status_code == 200
        data = switch_resp.json()
        assert data["is_simulated"] is True
        assert data["risk_assessment"]["risk_category"] in ("HIGH", "CRITICAL")
        assert data["risk_assessment"]["ml_trained"] is True
        assert data["risk_assessment"]["experimental_ml_output"]["is_experimental"] is True

        live_meas = client.get("/api/measurements")
        assert live_meas.status_code == 200
        assert all(not row["is_simulated"] for row in live_meas.json())


def test_ai_risk_engine_rules_baseline_and_isolation_forest_activation() -> None:
    reset_test_state()
    with TestClient(app) as client:
        # With <20 real rows, must transparently use rules_baseline
        resp_rules = client.post(
            "/api/analyze-risk",
            json={
                "location_name": "Test Grid",
                "latitude": 28.61,
                "longitude": 77.21,
                "aqi": 175,
                "pm25": 98.0,
                "pm10": 150.0,
                "temperature_c": 31.0,
                "humidity_pct": 60.0,
                "wind_speed_kmh": 3.0,
                "mode": "live",
                "persist": False,
                "auto_alert": False,
            },
        )
        assert resp_rules.status_code == 200
        body_rules = resp_rules.json()
        assert body_rules["model_mode"] == "rules_baseline"
        assert body_rules["ml_trained"] is False
        assert body_rules["experimental_ml_output"]["ml_active"] is False
        assert body_rules["heuristic_score"] >= 50.0

        # Insert 25 normal real observations so IsolationForest activates
        db = SessionLocal()
        try:
            now = utc_now()
            for idx in range(25):
                db.add(
                    EnvironmentalMeasurement(
                        location_name="Test Grid",
                        latitude=28.61,
                        longitude=77.21,
                        aqi=42.0 + (idx % 4),
                        pm25=11.0 + (idx % 3),
                        pm10=22.0 + (idx % 5),
                        temperature_c=24.0 + (idx % 2),
                        humidity_pct=52.0,
                        wind_speed_kmh=12.0,
                        source="test-fixture",
                        is_simulated=False,
                        measured_at=now - timedelta(hours=26 - idx),
                    )
                )
            db.commit()
        finally:
            db.close()

        resp_ml = client.post(
            "/api/analyze-risk",
            json={
                "location_name": "Test Grid",
                "latitude": 28.61,
                "longitude": 77.21,
                "aqi": 210,
                "pm25": 140.0,
                "pm10": 215.0,
                "temperature_c": 36.0,
                "humidity_pct": 65.0,
                "wind_speed_kmh": 2.5,
                "mode": "live",
                "persist": True,
                "auto_alert": True,
            },
        )
        assert resp_ml.status_code == 200
        body_ml = resp_ml.json()
        assert body_ml["model_mode"] == "experimental_isolation_forest_hybrid"
        assert body_ml["ml_trained"] is True
        assert body_ml["experimental_ml_output"]["ml_active"] is True
        assert body_ml["anomaly_detected"] is True
        assert body_ml["risk_category"] in ("HIGH", "CRITICAL")


def test_cors_validation_analytics_and_demo_state_persistence() -> None:
    reset_test_state()
    with TestClient(app) as client:
        # 1. CORS headers for Vite dev and preview ports
        cors_resp = client.options(
            "/api/health",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )
        assert cors_resp.status_code == 200
        assert cors_resp.headers.get("access-control-allow-origin") == "http://localhost:5173"

        # 2. Whitespace-only report / alert inputs must be rejected (422)
        ws_report = client.post(
            "/api/reports",
            json={
                "reporter_name": "   ",
                "category": "smoke",
                "description": "          ",
                "location_name": "North",
                "latitude": 28.6,
                "longitude": 77.2,
            },
        )
        assert ws_report.status_code == 422

        ws_alert = client.post(
            "/api/alerts",
            json={
                "title": "     ",
                "location_name": "North",
                "severity": "HIGH",
                "explanation": "               ",
                "recommended_action": "               ",
            },
        )
        assert ws_alert.status_code == 422

        # 3. Invalid date bounds rejected cleanly (400)
        bad_dates = client.get(
            "/api/analytics?start_date=2026-12-20&end_date=2026-12-01"
        )
        assert bad_dates.status_code == 400

        # 4. Demo state preservation: verifying a pending demo report survives subsequent GETs
        switch_resp = client.post(
            "/api/demo/scenario",
            json={"scenario": "pollution_spike", "location_name": "New Delhi"},
        )
        assert switch_resp.status_code == 200

        demo_reports = client.get("/api/reports?mode=demo&scenario=pollution_spike").json()
        pending_rep = next(r for r in demo_reports if r["verification_status"] == "pending")
        verify_resp = client.patch(
            f"/api/reports/{pending_rep['id']}/verify",
            json={"verification_status": "verified", "verified_by": "Audit Tester"},
        )
        assert verify_resp.status_code == 200

        # Subsequent GET /api/dashboard & GET /api/analytics in demo mode must NOT wipe verification
        dash_demo = client.get(
            "/api/dashboard?mode=demo&scenario=pollution_spike&location=New%20Delhi"
        )
        assert dash_demo.status_code == 200
        ana_demo = client.get("/api/analytics?mode=demo&scenario=pollution_spike")
        assert ana_demo.status_code == 200

        refetched_reports = client.get(
            "/api/reports?mode=demo&scenario=pollution_spike"
        ).json()
        target = next(r for r in refetched_reports if r["id"] == pending_rep["id"])
        assert target["verification_status"] == "verified"
