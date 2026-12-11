"""Routes for reproducible Isolation Forest training, status, and model evaluation."""

from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.evaluation import evaluate_labeled_benchmark, evaluate_unsupervised_pipeline
from ..ml.pipeline import (
    FEATURE_NAMES,
    MIN_TRAINING_SAMPLES,
    fit_isolation_forest_bundle,
    get_or_train_bundle,
    load_bundle_artifact,
    measurement_to_dict,
    save_bundle_artifact,
)
from ..ml.risk_engine import load_historical_records_for_scope
from ..models import AnomalyRecord, EnvironmentalMeasurement, HazardReport
from ..schemas import MLEvaluateLabeledRequest, MLTrainRequest
from ..security import enforce_read_rate_limit, enforce_write_rate_limit
from ..services.demo_service import (
    DEMO_SCENARIOS,
    get_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..utils import haversine_km, to_iso_utc

router = APIRouter(prefix="/ml", tags=["AI/ML Pipeline & Evaluation"])


def _resolve_scope(mode: str, scenario: Optional[str]) -> tuple[bool, Optional[str], str]:
    is_demo = mode == "demo"
    chosen = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None
    scope = f"demo_{chosen}" if is_demo else "live"
    return is_demo, chosen, scope


@router.get("/status", dependencies=[Depends(enforce_read_rate_limit)])
def get_ml_pipeline_status(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Inspect reproducible Isolation Forest pipeline state, features, and cached artifact info."""
    settings = get_settings()
    is_demo, chosen, scope = _resolve_scope(mode, scenario)
    records = load_historical_records_for_scope(
        db=db, is_simulated=is_demo, demo_scenario=chosen
    )
    bundle = load_bundle_artifact(scope)

    return {
        "mode": mode,
        "scenario": chosen,
        "is_simulated": is_demo,
        "algorithm": "Scikit-learn IsolationForest (SimpleImputer + StandardScaler)",
        "reproducible": True,
        "random_state": settings.ml_random_state,
        "contamination": settings.ml_contamination,
        "n_estimators": settings.ml_n_estimators,
        "min_training_samples": MIN_TRAINING_SAMPLES,
        "available_historical_samples": len(records),
        "ready_to_train": len(records) >= MIN_TRAINING_SAMPLES,
        "feature_count": len(FEATURE_NAMES),
        "features": FEATURE_NAMES,
        "artifact_loaded": bundle is not None,
        "artifact": (
            {
                "model_version": bundle.model_version,
                "dataset_hash": bundle.dataset_hash,
                "training_samples": bundle.training_samples,
                "trained_at": bundle.trained_at,
                "random_state": bundle.random_state,
                "score_stats": bundle.score_stats,
            }
            if bundle is not None
            else None
        ),
        "separation_policy": (
            "Experimental Isolation Forest outputs are always reported separately from "
            "deterministic heuristic domain scores."
        ),
    }


@router.post("/train", dependencies=[Depends(enforce_write_rate_limit)])
def train_ml_pipeline(
    payload: MLTrainRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Reproducibly train and evaluate the Isolation Forest pipeline on persisted historical data."""
    settings = get_settings()
    is_demo, chosen, scope = _resolve_scope(payload.mode, payload.scenario)

    if is_demo:
        sync_demo_scenario_records(
            db,
            chosen or "normal",
            payload.location_name or settings.default_location_name,
            payload.latitude if payload.latitude is not None else settings.default_latitude,
            payload.longitude if payload.longitude is not None else settings.default_longitude,
        )

    records = load_historical_records_for_scope(
        db=db,
        latitude=payload.latitude,
        longitude=payload.longitude,
        is_simulated=is_demo,
        demo_scenario=chosen,
    )
    if len(records) < MIN_TRAINING_SAMPLES:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Insufficient historical data to train Isolation Forest: found {len(records)} "
                f"records, minimum {MIN_TRAINING_SAMPLES} required. Deterministic heuristic scoring remains active."
            ),
        )

    rs = settings.ml_random_state if payload.random_state is None else payload.random_state
    if payload.force_retrain or payload.random_state is not None:
        bundle = fit_isolation_forest_bundle(
            records=records, scope_key=scope, random_state=rs
        )
        artifact_path = save_bundle_artifact(bundle)
    else:
        bundle = get_or_train_bundle(records=records, scope_key=scope, persist_artifact=True)
        artifact_path = settings.ml_artifact_path / f"ecopulse_{scope}.joblib"

    assert bundle is not None
    evaluation = evaluate_unsupervised_pipeline(records, bundle, random_state=rs)

    return {
        "status": "trained",
        "is_experimental": True,
        "mode": payload.mode,
        "scenario": chosen,
        "is_simulated": is_demo,
        "model_version": bundle.model_version,
        "dataset_hash": bundle.dataset_hash,
        "random_state": bundle.random_state,
        "training_samples": bundle.training_samples,
        "trained_at": bundle.trained_at,
        "artifact_file": artifact_path.name,
        "baselines": bundle.baselines,
        "evaluation": evaluation,
    }


@router.get("/evaluate", dependencies=[Depends(enforce_read_rate_limit)])
def evaluate_ml_pipeline(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluate the experimental Isolation Forest pipeline using historical data & stress probes."""
    settings = get_settings()
    is_demo, chosen, scope = _resolve_scope(mode, scenario)

    if is_demo:
        sync_demo_scenario_records(
            db,
            chosen or "normal",
            settings.default_location_name,
            settings.default_latitude,
            settings.default_longitude,
        )

    records = load_historical_records_for_scope(
        db=db, is_simulated=is_demo, demo_scenario=chosen
    )
    if len(records) < MIN_TRAINING_SAMPLES:
        return {
            "evaluated": False,
            "is_experimental": True,
            "mode": mode,
            "scenario": chosen,
            "available_historical_samples": len(records),
            "min_training_samples": MIN_TRAINING_SAMPLES,
            "message": (
                f"Evaluation standby: {len(records)}/{MIN_TRAINING_SAMPLES} historical samples "
                "available. Collect more live telemetry or switch to Demo Mode."
            ),
        }

    bundle = get_or_train_bundle(records=records, scope_key=scope, persist_artifact=True)
    assert bundle is not None
    report = evaluate_unsupervised_pipeline(
        records, bundle, random_state=settings.ml_random_state
    )
    return {"evaluated": True, "mode": mode, "scenario": chosen, **report}


@router.post("/evaluate", dependencies=[Depends(enforce_write_rate_limit)])
def evaluate_ml_pipeline_on_labels(
    payload: MLEvaluateLabeledRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluate the trained experimental Isolation Forest on caller-supplied labeled records."""
    is_demo, chosen, scope = _resolve_scope(payload.mode, payload.scenario)
    records = load_historical_records_for_scope(
        db=db, is_simulated=is_demo, demo_scenario=chosen
    )
    bundle = get_or_train_bundle(records=records, scope_key=scope, persist_artifact=True)
    if bundle is None:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Cannot run labeled evaluation before training on >= {MIN_TRAINING_SAMPLES} "
                f"historical records (currently {len(records)})."
            ),
        )

    labeled_dicts = [sample.model_dump() for sample in payload.samples]
    return evaluate_labeled_benchmark(bundle, labeled_dicts)


@router.get("/evaluate-reviewed", dependencies=[Depends(enforce_read_rate_limit)])
def evaluate_ml_on_reviewed_incidents(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Evaluate Isolation Forest against reviewed citizen reports matched to measurements."""
    is_demo, chosen, scope = _resolve_scope(mode, scenario)
    records = load_historical_records_for_scope(
        db=db, is_simulated=is_demo, demo_scenario=chosen
    )
    bundle = get_or_train_bundle(records=records, scope_key=scope, persist_artifact=True)
    if bundle is None:
        return {
            "evaluated": False,
            "reason": f"Requires >= {MIN_TRAINING_SAMPLES} historical measurements to fit pipeline.",
        }

    rep_query = db.query(HazardReport).filter(
        HazardReport.verification_status.in_(["verified", "rejected"]),
        HazardReport.is_simulated.is_(is_demo),
    )
    if is_demo and chosen:
        rep_query = rep_query.filter(HazardReport.demo_scenario == chosen)
    reviewed = rep_query.order_by(HazardReport.created_at.desc()).limit(100).all()

    meas_rows = (
        db.query(EnvironmentalMeasurement)
        .filter(EnvironmentalMeasurement.is_simulated.is_(is_demo))
        .order_by(EnvironmentalMeasurement.measured_at.desc())
        .limit(500)
        .all()
    )

    matched_samples: List[Dict[str, Any]] = []
    for rep in reviewed:
        ref_time = rep.observed_at or rep.created_at
        candidates = [
            m
            for m in meas_rows
            if abs((m.measured_at - ref_time).total_seconds()) <= 3 * 3600
            and haversine_km(rep.latitude, rep.longitude, m.latitude, m.longitude) <= 25.0
        ]
        if candidates:
            nearest = min(
                candidates,
                key=lambda m: abs((m.measured_at - ref_time).total_seconds()),
            )
            sample = measurement_to_dict(nearest)
            sample["is_anomaly"] = rep.verification_status == "verified"
            matched_samples.append(sample)

    if len(matched_samples) < 2:
        return {
            "evaluated": False,
            "reviewed_reports_found": len(reviewed),
            "matched_pairs": len(matched_samples),
            "reason": (
                "Insufficient reviewed (verified/rejected) reports temporally & spatially matched "
                "to measurements to compute ground-truth precision/recall."
            ),
        }

    report = evaluate_labeled_benchmark(bundle, matched_samples)
    return {
        "evaluated": True,
        "reviewed_reports_found": len(reviewed),
        "matched_pairs": len(matched_samples),
        **report,
    }


@router.get("/anomalies", dependencies=[Depends(enforce_read_rate_limit)])
def list_anomaly_records(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    variable_name: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> List[Dict[str, Any]]:
    """Return structured persisted environmental anomaly records."""
    is_demo, chosen, _scope = _resolve_scope(mode, scenario)
    query = db.query(AnomalyRecord).filter(AnomalyRecord.is_simulated.is_(is_demo))
    if is_demo and chosen:
        query = query.filter(AnomalyRecord.demo_scenario == chosen)
    if variable_name and variable_name.lower() != "all":
        query = query.filter(AnomalyRecord.variable_name == variable_name.lower())
    rows = query.order_by(AnomalyRecord.detected_at.desc()).limit(limit).all()
    return [
        {
            "id": r.id,
            "location_name": r.location_name,
            "latitude": r.latitude,
            "longitude": r.longitude,
            "variable_name": r.variable_name,
            "previous_baseline": r.previous_baseline,
            "current_reading": r.current_reading,
            "deviation_value": r.deviation_value,
            "z_score": r.z_score,
            "severity": r.severity,
            "detector_type": r.detector_type,
            "persistence_status": r.persistence_status,
            "explanation": r.explanation,
            "supporting_evidence": r.supporting_evidence_json or {},
            "is_simulated": r.is_simulated,
            "detected_at": to_iso_utc(r.detected_at),
        }
        for r in rows
    ]
