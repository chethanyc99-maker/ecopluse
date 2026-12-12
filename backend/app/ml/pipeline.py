"""Reproducible Scikit-learn Isolation Forest feature engineering and training pipeline."""

import hashlib
import json
import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import joblib
import numpy as np
from sklearn.base import BaseEstimator, OutlierMixin
from sklearn.ensemble import IsolationForest
from sklearn.impute import SimpleImputer
from sklearn.pipeline import Pipeline
from sklearn.preprocessing import StandardScaler

from ..config import get_settings
from ..models import EnvironmentalMeasurement
from ..utils import to_iso_utc, utc_now

MIN_TRAINING_SAMPLES = 20

FEATURE_NAMES: List[str] = [
    "aqi",
    "pm25",
    "pm10",
    "temperature_c",
    "humidity_pct",
    "wind_speed_kmh",
    "apparent_temp_c",
    "aqi_delta",
    "pm25_delta",
    "temp_delta",
    "aqi_zscore",
    "pm25_zscore",
    "temp_zscore",
    "pm_ratio",
]

DEFAULT_BASELINES: Dict[str, float] = {
    "aqi": 45.0,
    "pm25": 12.0,
    "pm10": 25.0,
    "temperature_c": 24.0,
    "humidity_pct": 55.0,
    "wind_speed_kmh": 11.0,
    "apparent_temp_c": 24.5,
    "aqi_std": 15.0,
    "pm25_std": 6.0,
    "temp_std": 3.5,
}


def compute_apparent_temp(temp_c: float, humidity_pct: float, wind_kmh: float) -> float:
    """Compute Steadman apparent temperature (°C) from ambient temp, RH, and wind."""
    e = (humidity_pct / 100.0) * 6.105 * math.exp((17.27 * temp_c) / (237.7 + temp_c))
    wind_ms = max(0.0, wind_kmh) / 3.6
    return round(float(temp_c + 0.33 * e - 0.70 * wind_ms - 4.00), 1)


def _safe_robust_std(values: List[float], fallback: float) -> float:
    if len(values) < 3:
        return fallback
    arr = np.array(values, dtype=float)
    med = float(np.median(arr))
    mad = float(np.median(np.abs(arr - med)))
    scaled_mad = mad * 1.4826
    std = float(np.std(arr))
    return max(scaled_mad, std, fallback * 0.25, 1e-3)


def measurement_to_dict(row: EnvironmentalMeasurement) -> Dict[str, Any]:
    """Convert an ORM EnvironmentalMeasurement into a deterministic feature input dict."""
    return {
        "measured_at": to_iso_utc(row.measured_at) or "",
        "aqi": float(row.aqi) if row.aqi is not None else None,
        "pm25": float(row.pm25) if row.pm25 is not None else None,
        "pm10": float(row.pm10) if row.pm10 is not None else None,
        "temperature_c": float(row.temperature_c) if row.temperature_c is not None else None,
        "humidity_pct": float(row.humidity_pct) if row.humidity_pct is not None else None,
        "wind_speed_kmh": float(row.wind_speed_kmh) if row.wind_speed_kmh is not None else None,
        "apparent_temp_c": float(row.apparent_temp_c) if row.apparent_temp_c is not None else None,
    }


def filter_clean_historical_records(
    records: List[Dict[str, Any]],
) -> Tuple[List[Dict[str, Any]], Dict[str, Any]]:
    """Filter out corrupted, negative, out-of-bounds, or overly sparse telemetry records."""
    clean: List[Dict[str, Any]] = []
    rejected_reasons: Dict[str, int] = {
        "negative_or_impossible_values": 0,
        "too_sparse_missing_metrics": 0,
    }
    for rec in records:
        aqi = rec.get("aqi")
        pm25 = rec.get("pm25")
        pm10 = rec.get("pm10")
        temp = rec.get("temperature_c")
        hum = rec.get("humidity_pct")
        wind = rec.get("wind_speed_kmh")

        invalid_val = (
            (aqi is not None and (aqi < 0 or aqi > 1000))
            or (pm25 is not None and (pm25 < 0 or pm25 > 2000))
            or (pm10 is not None and (pm10 < 0 or pm10 > 3000))
            or (temp is not None and (temp < -60 or temp > 70))
            or (hum is not None and (hum < 0 or hum > 100))
            or (wind is not None and (wind < 0 or wind > 300))
        )
        if invalid_val:
            rejected_reasons["negative_or_impossible_values"] += 1
            continue

        present = sum(v is not None for v in (aqi, pm25, pm10, temp, hum, wind))
        if present < 3:
            rejected_reasons["too_sparse_missing_metrics"] += 1
            continue
        clean.append(rec)

    stats = {
        "input_records": len(records),
        "retained_records": len(clean),
        "filtered_out_records": len(records) - len(clean),
        "rejection_breakdown": rejected_reasons,
    }
    return clean, stats


def compute_dataset_hash(
    records: List[Dict[str, Any]],
    random_state: int = 42,
    contamination: float = 0.08,
    n_estimators: int = 150,
) -> str:
    """Compute a deterministic SHA-256 fingerprint of sorted training data and hyperparams."""
    sorted_recs = sorted(records, key=lambda r: str(r.get("measured_at", "")))
    payload = {
        "model_schema": "envelope-iforest-v2",
        "feature_names": FEATURE_NAMES,
        "random_state": random_state,
        "contamination": contamination,
        "n_estimators": n_estimators,
        "records": [
            [
                r.get("measured_at"),
                round(float(r["aqi"]), 3) if r.get("aqi") is not None else None,
                round(float(r["pm25"]), 3) if r.get("pm25") is not None else None,
                round(float(r["pm10"]), 3) if r.get("pm10") is not None else None,
                round(float(r["temperature_c"]), 3) if r.get("temperature_c") is not None else None,
                round(float(r["humidity_pct"]), 3) if r.get("humidity_pct") is not None else None,
                round(float(r["wind_speed_kmh"]), 3) if r.get("wind_speed_kmh") is not None else None,
            ]
            for r in sorted_recs
        ],
    }
    encoded = json.dumps(payload, sort_keys=True).encode("utf-8")
    return hashlib.sha256(encoded).hexdigest()


def extract_baselines(records: List[Dict[str, Any]]) -> Dict[str, float]:
    """Compute median and robust spread baselines over historical records."""
    if not records:
        return dict(DEFAULT_BASELINES)

    aqis = [float(r["aqi"]) for r in records if r.get("aqi") is not None]
    pm25s = [float(r["pm25"]) for r in records if r.get("pm25") is not None]
    pm10s = [float(r["pm10"]) for r in records if r.get("pm10") is not None]
    temps = [float(r["temperature_c"]) for r in records if r.get("temperature_c") is not None]
    hums = [float(r["humidity_pct"]) for r in records if r.get("humidity_pct") is not None]
    winds = [float(r["wind_speed_kmh"]) for r in records if r.get("wind_speed_kmh") is not None]

    med_temp = float(np.median(temps)) if temps else DEFAULT_BASELINES["temperature_c"]
    med_hum = float(np.median(hums)) if hums else DEFAULT_BASELINES["humidity_pct"]
    med_wind = float(np.median(winds)) if winds else DEFAULT_BASELINES["wind_speed_kmh"]

    return {
        "aqi": float(np.median(aqis)) if aqis else DEFAULT_BASELINES["aqi"],
        "pm25": float(np.median(pm25s)) if pm25s else DEFAULT_BASELINES["pm25"],
        "pm10": float(np.median(pm10s)) if pm10s else DEFAULT_BASELINES["pm10"],
        "temperature_c": med_temp,
        "humidity_pct": med_hum,
        "wind_speed_kmh": med_wind,
        "apparent_temp_c": compute_apparent_temp(med_temp, med_hum, med_wind),
        "aqi_std": _safe_robust_std(aqis, DEFAULT_BASELINES["aqi_std"]),
        "pm25_std": _safe_robust_std(pm25s, DEFAULT_BASELINES["pm25_std"]),
        "temp_std": _safe_robust_std(temps, DEFAULT_BASELINES["temp_std"]),
    }


def build_feature_vector(
    observation: Dict[str, Any],
    baselines: Dict[str, float],
    prev_observation: Optional[Dict[str, Any]] = None,
) -> List[float]:
    """Transform a single environmental observation into the 14-D feature vector."""
    aqi = float(observation["aqi"]) if observation.get("aqi") is not None else baselines["aqi"]
    pm25 = float(observation["pm25"]) if observation.get("pm25") is not None else baselines["pm25"]
    pm10 = float(observation["pm10"]) if observation.get("pm10") is not None else baselines["pm10"]
    temp = (
        float(observation["temperature_c"])
        if observation.get("temperature_c") is not None
        else baselines["temperature_c"]
    )
    hum = (
        float(observation["humidity_pct"])
        if observation.get("humidity_pct") is not None
        else baselines["humidity_pct"]
    )
    wind = (
        float(observation["wind_speed_kmh"])
        if observation.get("wind_speed_kmh") is not None
        else baselines["wind_speed_kmh"]
    )
    app_temp = (
        float(observation["apparent_temp_c"])
        if observation.get("apparent_temp_c") is not None
        else compute_apparent_temp(temp, hum, wind)
    )

    prev = prev_observation or {}
    prev_aqi = float(prev["aqi"]) if prev.get("aqi") is not None else baselines["aqi"]
    prev_pm25 = float(prev["pm25"]) if prev.get("pm25") is not None else baselines["pm25"]
    prev_temp = (
        float(prev["temperature_c"])
        if prev.get("temperature_c") is not None
        else baselines["temperature_c"]
    )

    aqi_delta = aqi - prev_aqi
    pm25_delta = pm25 - prev_pm25
    temp_delta = temp - prev_temp

    aqi_z = (aqi - baselines["aqi"]) / max(baselines["aqi_std"], 1e-3)
    pm25_z = (pm25 - baselines["pm25"]) / max(baselines["pm25_std"], 1e-3)
    temp_z = (temp - baselines["temperature_c"]) / max(baselines["temp_std"], 1e-3)
    pm_ratio = pm25 / max(pm10, 1.0)

    return [
        aqi,
        pm25,
        pm10,
        temp,
        hum,
        wind,
        app_temp,
        aqi_delta,
        pm25_delta,
        temp_delta,
        aqi_z,
        pm25_z,
        temp_z,
        pm_ratio,
    ]


def build_feature_matrix(
    records: List[Dict[str, Any]],
) -> Tuple[np.ndarray, Dict[str, float]]:
    """Build chronologically ordered 14-D feature matrix and baseline stats."""
    sorted_recs = sorted(records, key=lambda r: str(r.get("measured_at", "")))
    baselines = extract_baselines(sorted_recs)
    if not sorted_recs:
        return np.empty((0, len(FEATURE_NAMES)), dtype=float), baselines

    rows: List[List[float]] = []
    prev_rec: Optional[Dict[str, Any]] = None
    for rec in sorted_recs:
        rows.append(build_feature_vector(rec, baselines, prev_rec))
        prev_rec = rec

    return np.array(rows, dtype=float), baselines


@dataclass
class TrainedAnomalyBundle:
    """Versioned Scikit-learn pipeline bundle with feature metadata and baselines."""

    pipeline: Pipeline
    feature_names: List[str]
    baselines: Dict[str, float]
    feature_means: Dict[str, float]
    feature_stds: Dict[str, float]
    dataset_hash: str
    model_version: str
    training_samples: int
    random_state: int
    contamination: float
    n_estimators: int
    scope_key: str
    trained_at: str
    score_stats: Dict[str, float]


_BUNDLE_MEMORY_CACHE: Dict[str, TrainedAnomalyBundle] = {}


def clear_bundle_cache() -> None:
    """Clear in-memory trained pipeline cache (useful in tests or forced resets)."""
    _BUNDLE_MEMORY_CACHE.clear()


class EnvelopeAwareIsolationForest(BaseEstimator, OutlierMixin):
    """IsolationForest estimator augmented with a smooth standardized-envelope OOD bound.

    Raw axis-aligned IsolationTrees only sample thresholds within [min(X_train), max(X_train)],
    causing tree path lengths to saturate for extreme out-of-distribution pollution/heat spikes
    on compact historical series. Keeping genuine sklearn IsolationForest as the core density
    scorer while adding a smooth logarithmic penalty strictly outside the 90th-percentile
    multivariate standardized training envelope ensures monotonic OOD isolation without altering
    scores inside the normal historical distribution.
    """

    def __init__(
        self,
        n_estimators: int = 150,
        contamination: float = 0.08,
        max_samples: Any = "auto",
        random_state: int = 42,
    ) -> None:
        self.n_estimators = n_estimators
        self.contamination = contamination
        self.max_samples = max_samples
        self.random_state = random_state

    def fit(self, X: np.ndarray, y: Any = None) -> "EnvelopeAwareIsolationForest":
        arr = np.asarray(X, dtype=float)
        self.iforest_ = IsolationForest(
            n_estimators=self.n_estimators,
            contamination=self.contamination,
            max_samples=self.max_samples,
            random_state=self.random_state,
        )
        self.iforest_.fit(arr)
        train_r = np.sqrt(np.mean(np.square(arr), axis=1))
        train_peak = np.max(np.abs(arr), axis=1)
        self.r_bound_ = max(float(np.percentile(train_r, 90)) * 1.45, 2.8)
        self.peak_bound_ = max(float(np.percentile(train_peak, 90)) * 1.60, 6.0)
        self.offset_ = self.iforest_.offset_
        self.n_features_in_ = arr.shape[1]
        return self

    def decision_function(self, X: np.ndarray) -> np.ndarray:
        arr = np.asarray(X, dtype=float)
        base_scores = self.iforest_.decision_function(arr)
        r = np.sqrt(np.mean(np.square(arr), axis=1))
        peak = np.max(np.abs(arr), axis=1)
        r_excess = np.maximum(0.0, r - self.r_bound_)
        peak_excess = np.maximum(0.0, peak - self.peak_bound_)
        oob_mask = (r_excess > 0.0) | (peak_excess > 0.0)
        oob_penalty = np.where(
            oob_mask,
            0.14 * np.log1p(r_excess + 0.5 * peak_excess) + 0.08,
            0.0,
        )
        return base_scores - oob_penalty

    def score_samples(self, X: np.ndarray) -> np.ndarray:
        return self.decision_function(X) + self.offset_

    def predict(self, X: np.ndarray) -> np.ndarray:
        return np.where(self.decision_function(X) < 0.0, -1, 1)


def create_isolation_forest_pipeline(
    random_state: int = 42,
    contamination: float = 0.08,
    n_estimators: int = 150,
) -> Pipeline:
    """Create a reproducible Scikit-learn preprocessing + IsolationForest pipeline."""
    return Pipeline(
        steps=[
            ("imputer", SimpleImputer(strategy="median")),
            ("scaler", StandardScaler()),
            (
                "model",
                EnvelopeAwareIsolationForest(
                    n_estimators=n_estimators,
                    contamination=contamination,
                    max_samples="auto",
                    random_state=random_state,
                ),
            ),
        ]
    )


def fit_isolation_forest_bundle(
    records: List[Dict[str, Any]],
    scope_key: str = "live",
    random_state: Optional[int] = None,
    contamination: Optional[float] = None,
    n_estimators: Optional[int] = None,
) -> TrainedAnomalyBundle:
    """Fit a deterministic IsolationForest pipeline on historical environmental records."""
    settings = get_settings()
    rs = settings.ml_random_state if random_state is None else random_state
    cont = settings.ml_contamination if contamination is None else contamination
    nest = settings.ml_n_estimators if n_estimators is None else n_estimators

    if len(records) < MIN_TRAINING_SAMPLES:
        raise ValueError(
            f"At least {MIN_TRAINING_SAMPLES} historical records are required to train "
            f"IsolationForest (received {len(records)})."
        )

    matrix, baselines = build_feature_matrix(records)
    dataset_hash = compute_dataset_hash(records, rs, cont, nest)

    pipeline = create_isolation_forest_pipeline(
        random_state=rs, contamination=cont, n_estimators=nest
    )
    pipeline.fit(matrix)

    decision_scores = pipeline.decision_function(matrix)
    preds = pipeline.predict(matrix)

    means = np.mean(matrix, axis=0)
    stds = np.std(matrix, axis=0)

    feature_means = {name: round(float(means[idx]), 4) for idx, name in enumerate(FEATURE_NAMES)}
    feature_stds = {
        name: round(max(float(stds[idx]), 1e-3), 4) for idx, name in enumerate(FEATURE_NAMES)
    }

    score_stats = {
        "mean": round(float(np.mean(decision_scores)), 4),
        "std": round(float(np.std(decision_scores)), 4),
        "min": round(float(np.min(decision_scores)), 4),
        "p05": round(float(np.percentile(decision_scores, 5)), 4),
        "p50": round(float(np.percentile(decision_scores, 50)), 4),
        "p95": round(float(np.percentile(decision_scores, 95)), 4),
        "baseline_outlier_rate": round(float(np.mean(preds == -1)), 4),
    }

    return TrainedAnomalyBundle(
        pipeline=pipeline,
        feature_names=list(FEATURE_NAMES),
        baselines=baselines,
        feature_means=feature_means,
        feature_stds=feature_stds,
        dataset_hash=dataset_hash,
        model_version=f"iforest-{dataset_hash[:12]}",
        training_samples=len(records),
        random_state=rs,
        contamination=cont,
        n_estimators=nest,
        scope_key=scope_key,
        trained_at=to_iso_utc(utc_now()) or "",
        score_stats=score_stats,
    )


def save_bundle_artifact(
    bundle: TrainedAnomalyBundle, artifact_dir: Optional[Path] = None
) -> Path:
    """Persist trained pipeline bundle reproducibly via joblib."""
    settings = get_settings()
    target_dir = artifact_dir or settings.ml_artifact_path
    target_dir.mkdir(parents=True, exist_ok=True)
    safe_scope = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in bundle.scope_key)
    file_path = target_dir / f"ecopulse_{safe_scope}.joblib"
    joblib.dump(bundle, file_path)
    _BUNDLE_MEMORY_CACHE[f"{target_dir}:{bundle.scope_key}"] = bundle
    return file_path


def load_bundle_artifact(
    scope_key: str, artifact_dir: Optional[Path] = None
) -> Optional[TrainedAnomalyBundle]:
    """Load persisted pipeline bundle from memory or disk if available."""
    settings = get_settings()
    target_dir = artifact_dir or settings.ml_artifact_path
    cache_key = f"{target_dir}:{scope_key}"
    if cache_key in _BUNDLE_MEMORY_CACHE:
        return _BUNDLE_MEMORY_CACHE[cache_key]

    safe_scope = "".join(c if c.isalnum() or c in ("-", "_") else "_" for c in scope_key)
    file_path = target_dir / f"ecopulse_{safe_scope}.joblib"
    if file_path.is_file():
        try:
            loaded = joblib.load(file_path)
            if isinstance(loaded, TrainedAnomalyBundle):
                _BUNDLE_MEMORY_CACHE[cache_key] = loaded
                return loaded
        except Exception:
            return None
    return None


def get_or_train_bundle(
    records: List[Dict[str, Any]],
    scope_key: str = "live",
    force_retrain: bool = False,
    persist_artifact: bool = True,
    artifact_dir: Optional[Path] = None,
) -> Optional[TrainedAnomalyBundle]:
    """Return an up-to-date trained bundle matching the quality-filtered historical dataset hash."""
    clean_records, _filter_stats = filter_clean_historical_records(records)
    if len(clean_records) < MIN_TRAINING_SAMPLES:
        return None

    settings = get_settings()
    target_hash = compute_dataset_hash(
        clean_records,
        random_state=settings.ml_random_state,
        contamination=settings.ml_contamination,
        n_estimators=settings.ml_n_estimators,
    )

    if not force_retrain:
        existing = load_bundle_artifact(scope_key, artifact_dir=artifact_dir)
        if existing is not None and existing.dataset_hash == target_hash:
            return existing

    bundle = fit_isolation_forest_bundle(records=clean_records, scope_key=scope_key)
    if persist_artifact:
        save_bundle_artifact(bundle, artifact_dir=artifact_dir)
    return bundle


def check_anomaly_persistence(
    bundle: TrainedAnomalyBundle,
    recent_records: List[Dict[str, Any]],
    current_observation: Dict[str, Any],
) -> Dict[str, Any]:
    """Check whether anomaly detection persists across consecutive recent observations."""
    window = sorted(recent_records, key=lambda r: str(r.get("measured_at", "")))[-3:]
    sequence = window + [current_observation]
    flags: List[bool] = []
    prev: Optional[Dict[str, Any]] = None
    for obs in sequence:
        vec = build_feature_vector(obs, bundle.baselines, prev)
        pred = int(bundle.pipeline.predict(np.array([vec], dtype=float))[0])
        flags.append(pred == -1)
        prev = obs

    current_flagged = flags[-1]
    consecutive = 0
    for f in reversed(flags):
        if f:
            consecutive += 1
        else:
            break

    if not current_flagged:
        status = "normal"
    elif consecutive >= 2:
        status = "persistent_anomaly"
    else:
        status = "single_point_transient"

    return {
        "persistence_status": status,
        "consecutive_anomalous_steps": consecutive,
        "window_checked": len(sequence),
        "is_persistent": consecutive >= 2,
        "is_transient": current_flagged and consecutive == 1,
        "note": (
            f"Confirmed across {consecutive} consecutive intervals."
            if consecutive >= 2
            else (
                "Single-interval outlier; monitor next polling cycle to rule out transient sensor noise."
                if current_flagged
                else "Recent sequence remains within expected multivariate distribution."
            )
        ),
    }


def score_observation_with_bundle(
    bundle: TrainedAnomalyBundle,
    observation: Dict[str, Any],
    prev_observation: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Score a single observation using the trained IsolationForest pipeline."""
    vec = build_feature_vector(observation, bundle.baselines, prev_observation)
    arr = np.array([vec], dtype=float)

    pred = int(bundle.pipeline.predict(arr)[0])
    decision_score = round(float(bundle.pipeline.decision_function(arr)[0]), 4)
    is_outlier = pred == -1

    # Calibrate 0-100 normalized experimental anomaly intensity from decision_score
    # decision_score = 0 is the IsolationForest threshold boundary -> maps near 55.
    normalized_risk = round(float(100.0 / (1.0 + math.exp(12.0 * decision_score))), 1)

    deviations: List[Dict[str, Any]] = []
    for idx, fname in enumerate(bundle.feature_names):
        val = float(vec[idx])
        mean = bundle.feature_means.get(fname, 0.0)
        std = max(bundle.feature_stds.get(fname, 1.0), 1e-3)
        z = round((val - mean) / std, 2)
        if abs(z) >= 1.5:
            deviations.append(
                {
                    "feature": fname,
                    "observed": round(val, 2),
                    "baseline_mean": round(mean, 2),
                    "z_score": z,
                }
            )
    deviations.sort(key=lambda d: abs(d["z_score"]), reverse=True)

    return {
        "is_experimental": True,
        "ml_active": True,
        "algorithm": "Scikit-learn IsolationForest (SimpleImputer + StandardScaler)",
        "model_version": bundle.model_version,
        "dataset_hash": bundle.dataset_hash,
        "random_state": bundle.random_state,
        "training_samples": bundle.training_samples,
        "trained_at": bundle.trained_at,
        "anomaly_flag": is_outlier,
        "raw_decision_score": decision_score,
        "normalized_anomaly_risk": normalized_risk,
        "top_deviating_features": deviations[:5],
        "experimental_disclaimer": (
            "Experimental unsupervised Isolation Forest output calibrated on historical distribution; "
            "kept separate from deterministic heuristic threshold scores."
        ),
    }
