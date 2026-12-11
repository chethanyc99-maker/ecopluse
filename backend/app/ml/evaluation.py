"""Model evaluation utilities for EcoPulse's experimental Isolation Forest pipeline.

Provides two distinct evaluation modes without fabricating accuracy claims:
1. Unsupervised structural metrics + temporal split consistency + seeded synthetic
   stress probes (explicitly labeled as synthetic perturbation checks).
2. Ground-truth supervised classification metrics (precision, recall, F1, ROC AUC)
   when caller-provided labeled validation records are available.
"""

from typing import Any, Dict, List, Optional

import numpy as np
from sklearn.metrics import (
    confusion_matrix,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)

from .pipeline import (
    MIN_TRAINING_SAMPLES,
    TrainedAnomalyBundle,
    build_feature_matrix,
    build_feature_vector,
    compute_apparent_temp,
    create_isolation_forest_pipeline,
    extract_baselines,
)


def _evaluate_statistical_zscore_baseline(
    observations: List[Dict[str, Any]],
    y_true: np.ndarray,
    baselines: Dict[str, float],
    z_threshold: float = 2.5,
) -> Dict[str, Any]:
    """Compare simple univariate Z-score outlier detection against IsolationForest."""
    preds: List[int] = []
    aqi_mean = baselines.get("aqi", 60.0)
    aqi_std = max(baselines.get("aqi_std", 15.0), 5.0)
    pm25_mean = baselines.get("pm25", 18.0)
    pm25_std = max(baselines.get("pm25_std", 8.0), 3.0)
    temp_mean = baselines.get("temperature_c", 26.0)
    temp_std = max(baselines.get("temp_std", 3.0), 1.5)

    for obs in observations:
        flagged = False
        aqi_v = obs.get("aqi")
        pm25_v = obs.get("pm25")
        temp_v = obs.get("temperature_c")
        if aqi_v is not None and (float(aqi_v) - aqi_mean) / aqi_std >= z_threshold:
            flagged = True
        if pm25_v is not None and (float(pm25_v) - pm25_mean) / pm25_std >= z_threshold:
            flagged = True
        if temp_v is not None and (float(temp_v) - temp_mean) / temp_std >= z_threshold:
            flagged = True
        preds.append(1 if flagged else 0)

    y_pred = np.array(preds, dtype=int)
    cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    tn, fp, fn, tp = int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1])
    return {
        "baseline_name": f"Univariate Statistical Z-Score (>= +{z_threshold}σ)",
        "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_true, y_pred, zero_division=0)), 4),
        "false_positives": fp,
        "missed_anomalies": fn,
        "true_positives": tp,
        "true_negatives": tn,
    }


def evaluate_unsupervised_pipeline(
    records: List[Dict[str, Any]],
    bundle: TrainedAnomalyBundle,
    random_state: int = 42,
) -> Dict[str, Any]:
    """Evaluate IsolationForest stability, temporal consistency, and synthetic stress sensitivity."""
    sorted_recs = sorted(records, key=lambda r: str(r.get("measured_at", "")))
    matrix, baselines = build_feature_matrix(sorted_recs)
    train_scores = bundle.pipeline.decision_function(matrix)
    train_preds = bundle.pipeline.predict(matrix)

    # 1. Temporal Holdout Consistency Check (75% earlier -> 25% latest)
    temporal_split: Dict[str, Any] = {
        "evaluated": False,
        "reason": "Requires at least 28 chronological historical records for temporal split check.",
    }
    if len(sorted_recs) >= 28:
        split_idx = max(MIN_TRAINING_SAMPLES, int(len(sorted_recs) * 0.75))
        if len(sorted_recs) - split_idx >= 5:
            earlier_recs = sorted_recs[:split_idx]
            later_recs = sorted_recs[split_idx:]
            x_early, _ = build_feature_matrix(earlier_recs)
            x_late, _ = build_feature_matrix(later_recs)

            split_pipe = create_isolation_forest_pipeline(
                random_state=bundle.random_state,
                contamination=bundle.contamination,
                n_estimators=bundle.n_estimators,
            )
            split_pipe.fit(x_early)
            early_scores = split_pipe.decision_function(x_early)
            late_scores = split_pipe.decision_function(x_late)
            late_preds = split_pipe.predict(x_late)
            temporal_split = {
                "evaluated": True,
                "train_window_size": len(earlier_recs),
                "holdout_window_size": len(later_recs),
                "train_mean_score": round(float(np.mean(early_scores)), 4),
                "holdout_mean_score": round(float(np.mean(late_scores)), 4),
                "holdout_outlier_rate": round(float(np.mean(late_preds == -1)), 4),
                "score_drift": round(
                    abs(float(np.mean(early_scores)) - float(np.mean(late_scores))), 4
                ),
            }

    # 2. Controlled Seeded Synthetic Stress-Probe Check
    # Measures whether the fitted model reacts to synthetic AQI/PM2.5 spikes and heatwaves.
    rng = np.random.default_rng(random_state)
    prev_baseline_rec = {
        "aqi": baselines["aqi"],
        "pm25": baselines["pm25"],
        "pm10": baselines["pm10"],
        "temperature_c": baselines["temperature_c"],
        "humidity_pct": baselines["humidity_pct"],
        "wind_speed_kmh": baselines["wind_speed_kmh"],
    }

    normal_vecs = []
    probe_observations: List[Dict[str, Any]] = []
    for _ in range(15):
        aqi_n = max(5.0, baselines["aqi"] + float(rng.normal(0.0, baselines["aqi_std"] * 0.25)))
        pm25_n = max(1.0, baselines["pm25"] + float(rng.normal(0.0, baselines["pm25_std"] * 0.25)))
        pm10_n = max(pm25_n * 1.4, baselines["pm10"] + float(rng.normal(0.0, 3.0)))
        temp_n = baselines["temperature_c"] + float(rng.normal(0.0, baselines["temp_std"] * 0.25))
        hum_n = float(np.clip(baselines["humidity_pct"] + rng.normal(0.0, 3.0), 10.0, 95.0))
        wind_n = max(1.0, baselines["wind_speed_kmh"] + float(rng.normal(0.0, 1.5)))
        obs = {
            "aqi": aqi_n,
            "pm25": pm25_n,
            "pm10": pm10_n,
            "temperature_c": temp_n,
            "humidity_pct": hum_n,
            "wind_speed_kmh": wind_n,
            "apparent_temp_c": compute_apparent_temp(temp_n, hum_n, wind_n),
        }
        probe_observations.append(obs)
        normal_vecs.append(build_feature_vector(obs, baselines, prev_baseline_rec))

    spike_vecs = []
    for _ in range(10):
        aqi_s = baselines["aqi"] + float(rng.uniform(95.0, 165.0))
        pm25_s = baselines["pm25"] + float(rng.uniform(60.0, 120.0))
        pm10_s = pm25_s * 1.55
        temp_s = baselines["temperature_c"] + float(rng.uniform(0.5, 4.0))
        hum_s = float(np.clip(baselines["humidity_pct"] + 8.0, 15.0, 95.0))
        wind_s = float(rng.uniform(1.5, 4.0))
        obs = {
            "aqi": aqi_s,
            "pm25": pm25_s,
            "pm10": pm10_s,
            "temperature_c": temp_s,
            "humidity_pct": hum_s,
            "wind_speed_kmh": wind_s,
            "apparent_temp_c": compute_apparent_temp(temp_s, hum_s, wind_s),
        }
        probe_observations.append(obs)
        spike_vecs.append(build_feature_vector(obs, baselines, prev_baseline_rec))

    heat_vecs = []
    for _ in range(10):
        temp_h = max(41.0, baselines["temperature_c"] + float(rng.uniform(12.0, 18.0)))
        hum_h = float(np.clip(baselines["humidity_pct"] + rng.uniform(5.0, 15.0), 35.0, 90.0))
        wind_h = float(rng.uniform(2.0, 5.5))
        obs = {
            "aqi": baselines["aqi"] + float(rng.uniform(10.0, 35.0)),
            "pm25": baselines["pm25"] + float(rng.uniform(4.0, 15.0)),
            "pm10": baselines["pm10"] + float(rng.uniform(10.0, 30.0)),
            "temperature_c": temp_h,
            "humidity_pct": hum_h,
            "wind_speed_kmh": wind_h,
            "apparent_temp_c": compute_apparent_temp(temp_h, hum_h, wind_h),
        }
        probe_observations.append(obs)
        heat_vecs.append(build_feature_vector(obs, baselines, prev_baseline_rec))

    x_norm = np.array(normal_vecs, dtype=float)
    x_spike = np.array(spike_vecs, dtype=float)
    x_heat = np.array(heat_vecs, dtype=float)

    norm_preds = bundle.pipeline.predict(x_norm)
    spike_preds = bundle.pipeline.predict(x_spike)
    heat_preds = bundle.pipeline.predict(x_heat)

    norm_scores = bundle.pipeline.decision_function(x_norm)
    spike_scores = bundle.pipeline.decision_function(x_spike)
    heat_scores = bundle.pipeline.decision_function(x_heat)

    y_true = np.array([0] * len(x_norm) + [1] * (len(x_spike) + len(x_heat)))
    y_pred = np.concatenate(
        [
            np.where(norm_preds == -1, 1, 0),
            np.where(spike_preds == -1, 1, 0),
            np.where(heat_preds == -1, 1, 0),
        ]
    )
    probe_cm = confusion_matrix(y_true, y_pred, labels=[0, 1])
    p_tn, p_fp, p_fn, p_tp = (
        int(probe_cm[0, 0]),
        int(probe_cm[0, 1]),
        int(probe_cm[1, 0]),
        int(probe_cm[1, 1]),
    )
    all_anomaly_scores = -np.concatenate([norm_scores, spike_scores, heat_scores])
    try:
        probe_auc = round(float(roc_auc_score(y_true, all_anomaly_scores)), 4)
    except Exception:
        probe_auc = None

    mean_norm_score = float(np.mean(norm_scores))
    mean_anom_score = float(np.mean(np.concatenate([spike_scores, heat_scores])))

    return {
        "evaluation_type": "unsupervised_distribution_plus_synthetic_stress_probes",
        "is_experimental": True,
        "model_version": bundle.model_version,
        "dataset_hash": bundle.dataset_hash,
        "random_state": bundle.random_state,
        "training_samples": len(sorted_recs),
        "feature_count": len(bundle.feature_names),
        "unsupervised_distribution": {
            "baseline_outlier_rate": round(float(np.mean(train_preds == -1)), 4),
            "decision_score_mean": round(float(np.mean(train_scores)), 4),
            "decision_score_std": round(float(np.std(train_scores)), 4),
            "decision_score_p05": round(float(np.percentile(train_scores, 5)), 4),
            "decision_score_p50": round(float(np.percentile(train_scores, 50)), 4),
            "decision_score_p95": round(float(np.percentile(train_scores, 95)), 4),
        },
        "temporal_split_consistency": temporal_split,
        "synthetic_stress_probes": {
            "total_probes": len(y_true),
            "precision": round(float(precision_score(y_true, y_pred, zero_division=0)), 4),
            "recall": round(float(recall_score(y_true, y_pred, zero_division=0)), 4),
            "false_positives": p_fp,
            "missed_anomalies": p_fn,
            "true_positives": p_tp,
            "true_negatives": p_tn,
            "aqi_pm25_spike_detection_rate": round(float(np.mean(spike_preds == -1)), 4),
            "heat_anomaly_detection_rate": round(float(np.mean(heat_preds == -1)), 4),
            "normal_baseline_specificity": round(float(np.mean(norm_preds == 1)), 4),
            "synthetic_probe_roc_auc": probe_auc,
            "score_separation_margin": round(mean_norm_score - mean_anom_score, 4),
        },
        "statistical_baseline_comparison": _evaluate_statistical_zscore_baseline(
            probe_observations, y_true, baselines
        ),
        "disclaimer": (
            "Synthetic stress-probe metrics (precision, recall, false positives, missed anomalies) "
            "measure sensitivity to injected perturbations relative to baseline. Real-world predictive "
            "accuracy is not claimed until evaluated against labeled ground-truth incident records."
        ),
    }


def evaluate_labeled_benchmark(
    bundle: TrainedAnomalyBundle,
    labeled_samples: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Evaluate trained IsolationForest against caller-provided ground-truth labels."""
    if not labeled_samples:
        raise ValueError("labeled_samples cannot be empty.")

    baselines = bundle.baselines or extract_baselines(labeled_samples)
    vecs = []
    y_true = []
    prev_sample: Optional[Dict[str, Any]] = None
    for sample in labeled_samples:
        vecs.append(build_feature_vector(sample, baselines, prev_sample))
        y_true.append(1 if bool(sample.get("is_anomaly")) else 0)
        prev_sample = sample

    x_eval = np.array(vecs, dtype=float)
    y_arr = np.array(y_true, dtype=int)
    raw_preds = bundle.pipeline.predict(x_eval)
    y_pred = np.where(raw_preds == -1, 1, 0)
    decision_scores = bundle.pipeline.decision_function(x_eval)

    cm = confusion_matrix(y_arr, y_pred, labels=[0, 1])
    tn, fp, fn, tp = int(cm[0, 0]), int(cm[0, 1]), int(cm[1, 0]), int(cm[1, 1])
    roc_auc: Optional[float] = None
    if len(set(y_true)) == 2:
        roc_auc = round(float(roc_auc_score(y_arr, -decision_scores)), 4)

    return {
        "evaluation_type": "labeled_benchmark",
        "is_experimental": True,
        "model_version": bundle.model_version,
        "sample_count": len(labeled_samples),
        "positive_anomalies": int(np.sum(y_arr == 1)),
        "negative_normals": int(np.sum(y_arr == 0)),
        "precision": round(float(precision_score(y_arr, y_pred, zero_division=0)), 4),
        "recall": round(float(recall_score(y_arr, y_pred, zero_division=0)), 4),
        "f1_score": round(float(f1_score(y_arr, y_pred, zero_division=0)), 4),
        "false_positives": fp,
        "missed_anomalies": fn,
        "true_positives": tp,
        "true_negatives": tn,
        "roc_auc": roc_auc,
        "confusion_matrix": {
            "tn": tn,
            "fp": fp,
            "fn": fn,
            "tp": tp,
        },
        "statistical_baseline_comparison": _evaluate_statistical_zscore_baseline(
            labeled_samples, y_arr, baselines
        ),
    }
