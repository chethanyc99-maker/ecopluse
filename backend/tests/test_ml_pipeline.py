"""Unit & API integration tests for EcoPulse's Isolation Forest pipeline and evaluation."""

from datetime import timedelta

from fastapi.testclient import TestClient

from app.database import SessionLocal
from app.main import app
from app.ml.evaluation import (
    evaluate_labeled_benchmark,
    evaluate_unsupervised_pipeline,
)
from app.ml.pipeline import (
    FEATURE_NAMES,
    fit_isolation_forest_bundle,
    load_bundle_artifact,
    save_bundle_artifact,
    score_observation_with_bundle,
)
from app.models import EnvironmentalMeasurement
from app.utils import to_iso_utc, utc_now
from conftest import reset_test_state


def _make_synthetic_history(n: int = 32):
    now = utc_now()
    records = []
    for idx in range(n):
        ts = now - timedelta(hours=n - idx)
        records.append(
            {
                "measured_at": to_iso_utc(ts),
                "aqi": 40.0 + (idx % 5) * 2.0,
                "pm25": 10.5 + (idx % 4) * 1.1,
                "pm10": 21.0 + (idx % 5) * 1.8,
                "temperature_c": 23.0 + (idx % 3) * 0.8,
                "humidity_pct": 52.0 + (idx % 4) * 1.5,
                "wind_speed_kmh": 11.5 + (idx % 3) * 0.9,
            }
        )
    return records


def setup_module(_module) -> None:
    reset_test_state()


def test_reproducible_training_pipeline_and_artifact_persistence(tmp_path) -> None:
    records = _make_synthetic_history(32)
    bundle_a = fit_isolation_forest_bundle(records, scope_key="repro_test", random_state=42)
    bundle_b = fit_isolation_forest_bundle(records, scope_key="repro_test", random_state=42)

    assert bundle_a.dataset_hash == bundle_b.dataset_hash
    assert bundle_a.model_version == bundle_b.model_version
    assert bundle_a.score_stats == bundle_b.score_stats
    assert len(bundle_a.feature_names) == len(FEATURE_NAMES)

    spike_obs = {
        "aqi": 195.0,
        "pm25": 120.0,
        "pm10": 185.0,
        "temperature_c": 26.0,
        "humidity_pct": 62.0,
        "wind_speed_kmh": 3.0,
    }
    score_a = score_observation_with_bundle(bundle_a, spike_obs, records[-1])
    score_b = score_observation_with_bundle(bundle_b, spike_obs, records[-1])
    assert score_a["raw_decision_score"] == score_b["raw_decision_score"]
    assert score_a["anomaly_flag"] is True
    assert score_a["is_experimental"] is True

    artifact_file = save_bundle_artifact(bundle_a, artifact_dir=tmp_path)
    assert artifact_file.is_file()
    reloaded = load_bundle_artifact("repro_test", artifact_dir=tmp_path)
    assert reloaded is not None
    assert reloaded.model_version == bundle_a.model_version


def test_model_evaluation_and_labeled_benchmark() -> None:
    records = _make_synthetic_history(32)
    bundle = fit_isolation_forest_bundle(records, scope_key="eval_test", random_state=42)

    unsup = evaluate_unsupervised_pipeline(records, bundle, random_state=42)
    assert unsup["temporal_split_consistency"]["evaluated"] is True
    assert unsup["synthetic_stress_probes"]["aqi_pm25_spike_detection_rate"] >= 0.8
    assert unsup["synthetic_stress_probes"]["heat_anomaly_detection_rate"] >= 0.8
    assert unsup["synthetic_stress_probes"]["normal_baseline_specificity"] >= 0.7

    labeled = [
        {**records[0], "is_anomaly": False},
        {**records[1], "is_anomaly": False},
        {
            "aqi": 220.0,
            "pm25": 150.0,
            "pm10": 230.0,
            "temperature_c": 29.0,
            "humidity_pct": 65.0,
            "wind_speed_kmh": 2.5,
            "is_anomaly": True,
        },
        {
            "aqi": 95.0,
            "pm25": 35.0,
            "pm10": 75.0,
            "temperature_c": 44.0,
            "humidity_pct": 58.0,
            "wind_speed_kmh": 4.0,
            "is_anomaly": True,
        },
    ]
    sup = evaluate_labeled_benchmark(bundle, labeled)
    assert sup["precision"] >= 0.5
    assert sup["recall"] == 1.0
    assert sup["confusion_matrix"]["tp"] == 2


def test_heuristic_vs_experimental_ml_separation_and_ml_api_endpoints() -> None:
    reset_test_state()

    # Check heuristic score BEFORE ML training (< 20 samples)
    spike_payload = {
        "location_name": "ML Eval City",
        "latitude": 28.61,
        "longitude": 77.21,
        "aqi": 195.0,
        "pm25": 118.0,
        "pm10": 182.0,
        "temperature_c": 26.5,
        "humidity_pct": 62.0,
        "wind_speed_kmh": 3.0,
        "mode": "live",
        "persist": False,
        "auto_alert": False,
    }
    with TestClient(app) as client:
        pre_resp = client.post("/api/analyze-risk", json=spike_payload)
        assert pre_resp.status_code == 200
        pre_body = pre_resp.json()
        assert pre_body["experimental_ml_output"]["ml_active"] is False
        assert pre_body["experimental_ml_score"] is None

    # Seed 30 clean historical rows into DB
    db = SessionLocal()
    try:
        now = utc_now()
        for idx in range(30):
            db.add(
                EnvironmentalMeasurement(
                    location_name="ML Eval City",
                    latitude=28.61,
                    longitude=77.21,
                    aqi=42.0 + (idx % 4) * 2.0,
                    pm25=11.0 + (idx % 3) * 1.2,
                    pm10=23.0 + (idx % 4) * 2.0,
                    temperature_c=23.5 + (idx % 3) * 0.7,
                    humidity_pct=54.0,
                    wind_speed_kmh=12.0,
                    source="test-seed",
                    is_simulated=False,
                    measured_at=now - timedelta(hours=31 - idx),
                )
            )
        db.commit()
    finally:
        db.close()

    with TestClient(app) as client:
        # 1. ML Status endpoint
        status_resp = client.get("/api/ml/status?mode=live")
        assert status_resp.status_code == 200
        st = status_resp.json()
        assert st["reproducible"] is True
        assert st["ready_to_train"] is True
        assert st["available_historical_samples"] == 30

        # 2. Reproducible Train endpoint
        train_resp = client.post(
            "/api/ml/train",
            json={"mode": "live", "force_retrain": True, "random_state": 42},
        )
        assert train_resp.status_code == 200
        trained = train_resp.json()
        assert trained["status"] == "trained"
        assert trained["is_experimental"] is True
        assert trained["evaluation"]["temporal_split_consistency"]["evaluated"] is True

        # 3. Evaluate endpoint
        eval_resp = client.get("/api/ml/evaluate?mode=live")
        assert eval_resp.status_code == 200
        assert eval_resp.json()["evaluated"] is True

        # 4. Sudden AQI & PM2.5 Spike detection via /api/analyze-risk
        spike_resp = client.post(
            "/api/analyze-risk",
            json={**spike_payload, "include_evaluation": True},
        )
        assert spike_resp.status_code == 200
        spike_body = spike_resp.json()
        assert spike_body["aqi_pm25_spike_detected"] is True
        assert spike_body["ml_anomaly_detected"] is True
        assert spike_body["experimental_ml_output"]["is_experimental"] is True
        assert spike_body["experimental_ml_output"]["ml_active"] is True
        assert spike_body["experimental_ml_score"] is not None
        assert spike_body["heuristic_score"] == spike_body["heuristic_assessment"]["heuristic_score"]
        assert "evaluation" in spike_body["experimental_ml_output"]

        # 5. Heat anomaly detection via /api/analyze-risk
        heat_resp = client.post(
            "/api/analyze-risk",
            json={
                "location_name": "ML Eval City",
                "latitude": 28.61,
                "longitude": 77.21,
                "aqi": 82.0,
                "pm25": 24.0,
                "pm10": 48.0,
                "temperature_c": 43.8,
                "humidity_pct": 58.0,
                "wind_speed_kmh": 5.5,
                "mode": "live",
                "persist": False,
                "auto_alert": False,
            },
        )
        assert heat_resp.status_code == 200
        heat_body = heat_resp.json()
        assert heat_body["heat_anomaly_detected"] is True
        assert heat_body["ml_anomaly_detected"] is True
        assert heat_body["anomaly_detected"] is True

        # 6. Labeled evaluation endpoint
        labeled_resp = client.post(
            "/api/ml/evaluate",
            json={
                "mode": "live",
                "samples": [
                    {
                        "aqi": 43.0,
                        "pm25": 11.5,
                        "pm10": 24.0,
                        "temperature_c": 24.0,
                        "humidity_pct": 54.0,
                        "wind_speed_kmh": 12.0,
                        "is_anomaly": False,
                    },
                    {
                        "aqi": 215.0,
                        "pm25": 145.0,
                        "pm10": 225.0,
                        "temperature_c": 29.0,
                        "humidity_pct": 64.0,
                        "wind_speed_kmh": 2.5,
                        "is_anomaly": True,
                    },
                ],
            },
        )
        assert labeled_resp.status_code == 200
        assert labeled_resp.json()["evaluation_type"] == "labeled_benchmark"
