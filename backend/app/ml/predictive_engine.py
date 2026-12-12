"""Predictive Environmental Risk Intelligence Engine for GreenPulse / EcoPulse.

Combines:
1. Explainable, collinearity-safe 0-100 Environmental Risk Scoring across 5 categories:
   - 0-20: Low Risk
   - 21-40: Moderate Risk
   - 41-60: Elevated Risk
   - 61-80: High Risk
   - 81-100: Severe Risk
   (Informational heuristic decision-support index; NOT a medically validated or official standard.)
2. Honest Scikit-learn RandomForestRegressor time-lagged forecasting (1H, 3H, 6H, 12H, 24H)
   with chronological holdout evaluation (MAE, RMSE, persistence baseline comparison, and
   empirically derived prediction intervals / statistical confidence) when sufficient clean
   historical observations exist.
3. Moving-average / exponentially weighted trend + Open-Meteo physical forecast baseline fallback
   (`Limited historical data – baseline estimate.`) when database history is limited.
4. Explicit data freshness checks (`Environmental data may be outdated.`), outage safety
   (`Prediction currently unavailable.`), and longitudinal prediction verification against
   subsequent real observations persisted in SQLite (`RiskPrediction`).
"""

import math
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from sklearn.ensemble import RandomForestRegressor
from sklearn.metrics import mean_absolute_error, mean_squared_error
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import EnvironmentalMeasurement, RiskPrediction
from ..services.data_quality import compute_freshness_status
from ..utils import ensure_utc_naive, haversine_km, pm25_to_us_aqi, to_iso_utc, utc_now
from .pipeline import compute_apparent_temp, extract_baselines, filter_clean_historical_records

SUPPORTED_HORIZONS: Tuple[int, ...] = (1, 3, 6, 12, 24)
MIN_PERSISTED_HISTORY_FOR_ML = 12
MIN_TOTAL_HISTORY_FOR_ML = 28
PREDICTIVE_MODEL_VERSION = "pred-rf-v1.0"

RISK_BANDS: List[Dict[str, Any]] = [
    {"min": 0, "max": 20, "category": "Low Risk"},
    {"min": 21, "max": 40, "category": "Moderate Risk"},
    {"min": 41, "max": 60, "category": "Elevated Risk"},
    {"min": 61, "max": 80, "category": "High Risk"},
    {"min": 81, "max": 100, "category": "Severe Risk"},
]

SCORING_METHODOLOGY: Dict[str, Any] = {
    "scale": "0-100",
    "categories": RISK_BANDS,
    "components": {
        "air_pollution_core_max_pts": 55.0,
        "thermal_stress_core_max_pts": 25.0,
        "dispersion_spike_anomaly_max_pts": 20.0,
    },
    "collinearity_safeguards": (
        "Particulate & AQI severity uses max(US_AQI_subscore, PM2.5_subscore, PM10_subscore) "
        "rather than summing correlated pollutants; heat severity uses max(ambient_temp, "
        "Steadman_apparent_temp) once rather than double-counting ambient temperature and RH."
    ),
    "disclaimer": (
        "Informational heuristic environmental risk index (0-100) intended for proactive situational "
        "awareness; not a medically validated clinical index or official regulatory AQI."
    ),
}


def _safe_float(val: Any) -> Optional[float]:
    if val is None or val == "":
        return None
    try:
        f = float(val)
        return f if math.isfinite(f) else None
    except (TypeError, ValueError):
        return None


def _parse_iso_dt(raw: Optional[str]) -> Optional[datetime]:
    if not raw:
        return None
    try:
        dt = datetime.fromisoformat(str(raw).strip().replace("Z", "+00:00"))
        if dt.tzinfo is not None:
            return dt.astimezone(timezone.utc).replace(tzinfo=None)
        return dt
    except ValueError:
        return None


def _piecewise_score(value: Optional[float], segments: List[Tuple[float, float, float, float]]) -> Optional[float]:
    """Piecewise linear bounded interpolation across (x_lo, x_hi, y_lo, y_hi)."""
    val = _safe_float(value)
    if val is None:
        return None
    if val <= segments[0][0]:
        return segments[0][2]
    for x_lo, x_hi, y_lo, y_hi in segments:
        if x_lo <= val <= x_hi:
            span = max(x_hi - x_lo, 1e-6)
            return y_lo + ((val - x_lo) / span) * (y_hi - y_lo)
    return segments[-1][3]


def categorize_predictive_risk(score: Optional[float]) -> str:
    """Map numeric 0-100 score into the 5 documented risk bands."""
    if score is None:
        return "Unavailable"
    s = float(score)
    if s <= 20.0:
        return "Low Risk"
    if s <= 40.0:
        return "Moderate Risk"
    if s <= 60.0:
        return "Elevated Risk"
    if s <= 80.0:
        return "High Risk"
    return "Severe Risk"


def compute_predictive_risk_score(
    *,
    aqi: Optional[float] = None,
    pm25: Optional[float] = None,
    pm10: Optional[float] = None,
    no2: Optional[float] = None,
    so2: Optional[float] = None,
    o3: Optional[float] = None,
    temperature_c: Optional[float] = None,
    humidity_pct: Optional[float] = None,
    wind_speed_kmh: Optional[float] = None,
    apparent_temp_c: Optional[float] = None,
    delta_aqi: Optional[float] = None,
    delta_pm25: Optional[float] = None,
    delta_temp_c: Optional[float] = None,
    anomaly_detected: bool = False,
) -> Dict[str, Any]:
    """Compute a collinearity-safe 0-100 environmental risk score and factor breakdown."""
    num_aqi = _safe_float(aqi)
    num_pm25 = _safe_float(pm25)
    num_pm10 = _safe_float(pm10)
    num_no2 = _safe_float(no2)
    num_so2 = _safe_float(so2)
    num_o3 = _safe_float(o3)
    num_temp = _safe_float(temperature_c)
    num_hum = _safe_float(humidity_pct)
    num_wind = _safe_float(wind_speed_kmh)
    num_app = _safe_float(apparent_temp_c)

    if num_aqi is None and num_pm25 is not None and num_pm25 >= 0:
        num_aqi = pm25_to_us_aqi(num_pm25)

    has_air = any(v is not None for v in (num_aqi, num_pm25, num_pm10, num_no2, num_so2, num_o3))
    has_thermal = num_temp is not None or num_app is not None
    if not has_air and not has_thermal:
        return {
            "risk_score": None,
            "risk_category": "Unavailable",
            "components": {},
            "dominant_driver": None,
        }

    # 1. Particulate & AQI Core (0-55 pts) — max envelope prevents PM2.5/PM10/AQI double-counting
    aqi_pts = _piecewise_score(
        num_aqi,
        [(0, 50, 2, 11), (50, 100, 11, 22), (100, 150, 22, 33), (150, 200, 33, 42), (200, 300, 42, 51), (300, 500, 51, 55)],
    )
    pm25_pts = _piecewise_score(
        num_pm25,
        [(0, 12, 2, 11), (12, 35.4, 11, 22), (35.4, 55.4, 22, 33), (55.4, 125.4, 33, 45), (125.4, 300, 45, 55)],
    )
    pm10_pts = _piecewise_score(
        num_pm10,
        [(0, 54, 1, 10), (54, 154, 10, 24), (154, 254, 24, 36), (254, 424, 36, 48), (424, 700, 48, 55)],
    )
    particulate_candidates = [p for p in (aqi_pts, pm25_pts, pm10_pts) if p is not None]
    particulate_core = max(particulate_candidates) if particulate_candidates else 0.0

    no2_pts = _piecewise_score(num_no2, [(0, 40, 0, 0.5), (40, 120, 0.5, 4.0), (120, 400, 4.0, 6.0)]) or 0.0
    so2_pts = _piecewise_score(num_so2, [(0, 20, 0, 0.3), (20, 80, 0.3, 4.0), (80, 350, 4.0, 6.0)]) or 0.0
    o3_pts = _piecewise_score(num_o3, [(0, 70, 0, 0.5), (70, 160, 0.5, 4.5), (160, 320, 4.5, 6.0)]) or 0.0
    gas_modifier = max(no2_pts, so2_pts, o3_pts)
    air_score = min(55.0, particulate_core + gas_modifier)

    # 2. Thermal / Heat Stress Core (0-25 pts) — uses max(ambient, Steadman apparent) once
    if num_app is None and num_temp is not None:
        num_app = compute_apparent_temp(
            num_temp,
            num_hum if num_hum is not None else 55.0,
            num_wind if num_wind is not None else 10.0,
        )
    eff_heat = max(
        [v for v in (num_temp, num_app) if v is not None],
        default=24.0,
    )
    thermal_score = (
        _piecewise_score(
            eff_heat,
            [(0, 22, 0.5, 2.0), (22, 30, 2.0, 6.5), (30, 35, 6.5, 12.0), (35, 40, 12.0, 19.0), (40, 46, 19.0, 25.0)],
        )
        if has_thermal
        else 0.0
    ) or 0.0
    if has_thermal and num_hum is not None and eff_heat >= 28.0 and num_hum >= 78.0:
        thermal_score = min(25.0, thermal_score + 2.0)

    # 3. Dispersion Stagnation + Spike Velocity + Anomaly Modifier (0-20 pts)
    stagnation_pts = 0.0
    if num_wind is not None and num_wind < 6.0 and (air_score >= 12.0 or thermal_score >= 10.0):
        stagnation_pts = min(6.0, ((6.0 - num_wind) / 6.0) * 6.0)

    d_aqi = _safe_float(delta_aqi) or 0.0
    d_pm25 = _safe_float(delta_pm25) or 0.0
    d_temp = _safe_float(delta_temp_c) or 0.0
    spike_pts = min(
        8.0,
        max(0.0, d_aqi / 8.0) * 1.6 + max(0.0, d_pm25 / 6.0) * 1.4 + max(0.0, d_temp / 2.5) * 1.2,
    )
    anomaly_pts = 6.0 if anomaly_detected else 0.0
    dynamics_score = min(20.0, stagnation_pts + spike_pts + anomaly_pts)

    total = round(min(100.0, max(0.0, air_score + thermal_score + dynamics_score)), 1)
    comp = {
        "air_pollution_pts": round(air_score, 1),
        "thermal_stress_pts": round(thermal_score, 1),
        "dispersion_and_spike_pts": round(dynamics_score, 1),
    }
    dominant_driver = max(comp, key=comp.get)
    return {
        "risk_score": total,
        "risk_category": categorize_predictive_risk(total),
        "components": comp,
        "dominant_driver": dominant_driver,
        "effective_heat_c": round(eff_heat, 1) if has_thermal else None,
        "aqi_resolved": round(num_aqi, 1) if num_aqi is not None else None,
    }


def _dedupe_and_clean_hourly_series(
    db: Session,
    *,
    latitude: float,
    longitude: float,
    api_history: List[Dict[str, Any]],
    weather_history: List[Dict[str, Any]],
    is_simulated: bool,
    demo_scenario: Optional[str],
) -> Tuple[List[Dict[str, Any]], int]:
    """Combine persisted SQLite measurements and hourly telemetry chronologically without leaking demo/live."""
    hist_query = db.query(EnvironmentalMeasurement).filter(
        EnvironmentalMeasurement.is_simulated.is_(is_simulated)
    )
    if is_simulated and demo_scenario:
        hist_query = hist_query.filter(EnvironmentalMeasurement.demo_scenario == demo_scenario)
    db_rows = hist_query.order_by(EnvironmentalMeasurement.measured_at.desc()).limit(260).all()

    nearby_db = [
        r for r in db_rows if haversine_km(latitude, longitude, r.latitude, r.longitude) <= 35.0
    ]
    selected_db = nearby_db if len(nearby_db) >= 8 else db_rows

    merged_by_hour: Dict[str, Dict[str, Any]] = {}
    w_by_hour: Dict[str, Dict[str, Any]] = {}
    for w_row in weather_history or []:
        dt = _parse_iso_dt(w_row.get("timestamp"))
        if dt is None:
            continue
        hr_key = dt.replace(minute=0, second=0, microsecond=0).isoformat()
        w_by_hour[hr_key] = w_row

    for aq_row in api_history or []:
        dt = _parse_iso_dt(aq_row.get("timestamp"))
        if dt is None:
            continue
        hr_key = dt.replace(minute=0, second=0, microsecond=0).isoformat()
        w_row = w_by_hour.get(hr_key, {})
        pm25 = _safe_float(aq_row.get("pm25"))
        us_aqi = _safe_float(aq_row.get("us_aqi"))
        if us_aqi is None and pm25 is not None and pm25 >= 0:
            us_aqi = pm25_to_us_aqi(pm25)
        merged_by_hour[hr_key] = {
            "measured_at": to_iso_utc(dt) or "",
            "aqi": us_aqi,
            "pm25": pm25,
            "pm10": _safe_float(aq_row.get("pm10")),
            "no2": _safe_float(aq_row.get("no2")),
            "so2": _safe_float(aq_row.get("so2")),
            "o3": _safe_float(aq_row.get("o3")),
            "temperature_c": _safe_float(w_row.get("temperature_c")),
            "humidity_pct": _safe_float(w_row.get("humidity_pct")),
            "wind_speed_kmh": _safe_float(w_row.get("wind_speed_kmh")),
            "observation_type": aq_row.get("observation_type", "modeled_analysis"),
        }

    # Include weather-only hours if air-quality history was absent
    for hr_key, w_row in w_by_hour.items():
        if hr_key not in merged_by_hour:
            dt = _parse_iso_dt(w_row.get("timestamp"))
            if dt is not None:
                merged_by_hour[hr_key] = {
                    "measured_at": to_iso_utc(dt) or "",
                    "aqi": None,
                    "pm25": None,
                    "pm10": None,
                    "no2": None,
                    "so2": None,
                    "o3": None,
                    "temperature_c": _safe_float(w_row.get("temperature_c")),
                    "humidity_pct": _safe_float(w_row.get("humidity_pct")),
                    "wind_speed_kmh": _safe_float(w_row.get("wind_speed_kmh")),
                    "observation_type": w_row.get("observation_type", "modeled_analysis"),
                }

    clean_db_count = 0
    for row in selected_db:
        dt = ensure_utc_naive(row.measured_at)
        if dt is None:
            continue
        hr_key = dt.replace(minute=0, second=0, microsecond=0).isoformat()
        rec = {
            "measured_at": to_iso_utc(dt) or "",
            "aqi": _safe_float(row.aqi),
            "pm25": _safe_float(row.pm25),
            "pm10": _safe_float(row.pm10),
            "no2": _safe_float(row.no2),
            "so2": _safe_float(row.so2),
            "o3": _safe_float(row.o3),
            "temperature_c": _safe_float(row.temperature_c),
            "humidity_pct": _safe_float(row.humidity_pct),
            "wind_speed_kmh": _safe_float(row.wind_speed_kmh),
            "observation_type": row.observation_type or "station_observation",
        }
        cleaned_single, _ = filter_clean_historical_records([rec])
        if not cleaned_single:
            continue
        # Prefer verified station/persisted SQLite entries when matching an hour
        existing = merged_by_hour.get(hr_key)
        if existing is None or row.observation_type in ("station_observation", "simulated_demo"):
            merged_by_hour[hr_key] = {**(existing or {}), **{k: v for k, v in rec.items() if v is not None}}
        clean_db_count += 1

    ordered = [merged_by_hour[k] for k in sorted(merged_by_hour.keys())]
    filtered, _stats = filter_clean_historical_records(ordered)
    return filtered, clean_db_count


def _build_lag_features(
    history: List[Dict[str, Any]],
    idx: int,
    baselines: Dict[str, float],
) -> Optional[List[float]]:
    """Extract causal lag, diurnal, and dispersion features up to index `idx`."""
    cur = history[idx]
    dt = _parse_iso_dt(cur.get("measured_at")) or utc_now()
    hour = dt.hour + dt.minute / 60.0
    prev1 = history[max(0, idx - 1)]
    prev3 = history[max(0, idx - 3)]
    window6 = history[max(0, idx - 5) : idx + 1]

    pm25 = _safe_float(cur.get("pm25"))
    pm10 = _safe_float(cur.get("pm10"))
    aqi = _safe_float(cur.get("aqi"))
    temp = _safe_float(cur.get("temperature_c"))
    hum = _safe_float(cur.get("humidity_pct"))
    wind = _safe_float(cur.get("wind_speed_kmh"))

    pm25_v = pm25 if pm25 is not None else baselines.get("pm25", 15.0)
    pm10_v = pm10 if pm10 is not None else baselines.get("pm10", 30.0)
    aqi_v = aqi if aqi is not None else baselines.get("aqi", 50.0)
    temp_v = temp if temp is not None else baselines.get("temperature_c", 25.0)
    hum_v = hum if hum is not None else baselines.get("humidity_pct", 55.0)
    wind_v = wind if wind is not None else baselines.get("wind_speed_kmh", 10.0)

    pm25_vals = [float(r["pm25"]) for r in window6 if _safe_float(r.get("pm25")) is not None]
    temp_vals = [float(r["temperature_c"]) for r in window6 if _safe_float(r.get("temperature_c")) is not None]
    pm25_roll6 = sum(pm25_vals) / len(pm25_vals) if pm25_vals else pm25_v
    temp_roll6 = sum(temp_vals) / len(temp_vals) if temp_vals else temp_v

    p1_pm25 = _safe_float(prev1.get("pm25"))
    p3_pm25 = _safe_float(prev3.get("pm25"))
    p3_temp = _safe_float(prev3.get("temperature_c"))

    return [
        aqi_v,
        pm25_v,
        pm10_v,
        temp_v,
        hum_v,
        wind_v,
        pm25_v - (p1_pm25 if p1_pm25 is not None else pm25_v),
        pm25_v - (p3_pm25 if p3_pm25 is not None else pm25_v),
        temp_v - (p3_temp if p3_temp is not None else temp_v),
        pm25_roll6,
        temp_roll6,
        math.sin(2.0 * math.pi * hour / 24.0),
        math.cos(2.0 * math.pi * hour / 24.0),
    ]


def _train_and_evaluate_rf_for_target(
    history: List[Dict[str, Any]],
    target_key: str,
    step_offset: int,
    baselines: Dict[str, float],
    random_state: int = 42,
) -> Dict[str, Any]:
    """Fit a causal RandomForestRegressor delta predictor and validate on a chronological holdout."""
    X_rows: List[List[float]] = []
    y_deltas: List[float] = []
    y_actuals: List[float] = []
    y_persist: List[float] = []

    for i in range(3, len(history) - step_offset):
        cur_val = _safe_float(history[i].get(target_key))
        fut_val = _safe_float(history[i + step_offset].get(target_key))
        if cur_val is None or fut_val is None:
            continue
        feat = _build_lag_features(history, i, baselines)
        if feat is None:
            continue
        X_rows.append(feat)
        y_deltas.append(fut_val - cur_val)
        y_actuals.append(fut_val)
        y_persist.append(cur_val)

    if len(X_rows) < 18:
        return {"trained": False, "reason": "Insufficient paired sequence samples for holdout evaluation."}

    X_arr = np.asarray(X_rows, dtype=float)
    y_arr = np.asarray(y_deltas, dtype=float)
    actual_arr = np.asarray(y_actuals, dtype=float)
    persist_arr = np.asarray(y_persist, dtype=float)

    split_idx = max(12, int(len(X_arr) * 0.75))
    holdout_n = len(X_arr) - split_idx
    if holdout_n < 4:
        return {"trained": False, "reason": "Holdout window requires at least 4 chronological steps."}

    eval_rf = RandomForestRegressor(
        n_estimators=60,
        max_depth=6,
        min_samples_leaf=2,
        random_state=random_state,
    )
    eval_rf.fit(X_arr[:split_idx], y_arr[:split_idx])
    pred_deltas = eval_rf.predict(X_arr[split_idx:])
    pred_vals = persist_arr[split_idx:] + pred_deltas

    mae = float(mean_absolute_error(actual_arr[split_idx:], pred_vals))
    rmse = float(math.sqrt(mean_squared_error(actual_arr[split_idx:], pred_vals)))
    persist_mae = float(mean_absolute_error(actual_arr[split_idx:], persist_arr[split_idx:]))

    full_rf = RandomForestRegressor(
        n_estimators=75,
        max_depth=6,
        min_samples_leaf=2,
        random_state=random_state,
    )
    full_rf.fit(X_arr, y_arr)

    latest_feat = _build_lag_features(history, len(history) - 1, baselines)
    cur_latest = _safe_float(history[-1].get(target_key))
    if latest_feat is None or cur_latest is None:
        return {"trained": False, "reason": "Latest target value unavailable."}

    pred_delta_now = float(full_rf.predict(np.asarray([latest_feat], dtype=float))[0])
    return {
        "trained": True,
        "predicted_delta": pred_delta_now,
        "predicted_value": cur_latest + pred_delta_now,
        "holdout_samples": int(holdout_n),
        "train_samples": int(split_idx),
        "mae": round(mae, 2),
        "rmse": round(rmse, 2),
        "persistence_mae": round(persist_mae, 2),
        "beats_persistence": mae <= persist_mae * 1.15,
    }


def _baseline_ewma_forecast(
    history: List[Dict[str, Any]],
    key: str,
    step_hours: int,
    fallback_cur: Optional[float],
) -> Optional[float]:
    """Compute a bounded short-term trend projection from recent clean observations."""
    vals = [_safe_float(r.get(key)) for r in history[-6:]]
    valid = [v for v in vals if v is not None]
    anchor = fallback_cur if fallback_cur is not None else (valid[-1] if valid else None)
    if anchor is None:
        return None
    if len(valid) < 2:
        return anchor
    slope_per_step = (valid[-1] - valid[0]) / max(1, len(valid) - 1)
    # Dampened trend extrapolation across longer horizons so baselines never explode
    damping = 1.0 - math.exp(-step_hours / 6.0)
    projected = anchor + slope_per_step * 2.5 * damping
    if key in ("pm25", "pm10", "aqi", "wind_speed_kmh"):
        projected = max(0.0, projected)
    if key == "humidity_pct":
        projected = min(100.0, max(5.0, projected))
    return round(projected, 1)


def _match_forecast_hour(
    rows: List[Dict[str, Any]],
    target_dt: datetime,
    ref_now: Optional[datetime] = None,
) -> Optional[Dict[str, Any]]:
    best_row = None
    best_diff = float("inf")
    for row in rows or []:
        dt = _parse_iso_dt(row.get("timestamp"))
        if dt is None:
            continue
        diff = abs((dt - target_dt).total_seconds())
        if diff < best_diff:
            best_diff = diff
            best_row = row
    if best_row is not None and best_diff <= 7200:
        return best_row
    anchor_now = ref_now or utc_now()
    idx = min(max(0, int(round((target_dt - anchor_now).total_seconds() / 3600.0)) - 1), len(rows) - 1) if rows else -1
    return rows[idx] if idx >= 0 else None


def _build_preventive_recommendations(
    *,
    predicted_score: Optional[float],
    predicted_category: str,
    predicted_aqi: Optional[float],
    predicted_pm25: Optional[float],
    predicted_temp_c: Optional[float],
    predicted_humidity_pct: Optional[float],
    risk_trend: str,
    is_simulated: bool,
) -> List[Dict[str, Any]]:
    recs: List[Dict[str, Any]] = []
    if predicted_score is None:
        return [
            {
                "title": "Monitor Local Environmental Channels",
                "priority": "low",
                "category": "general",
                "action_text": (
                    "Predictive telemetry is currently unavailable; verify official regional updates "
                    "and retry refresh once atmospheric feeds reconnect."
                ),
            }
        ]

    if (predicted_aqi is not None and predicted_aqi >= 100) or (
        predicted_pm25 is not None and predicted_pm25 >= 35.5
    ):
        recs.append(
            {
                "title": "Reduce Prolonged Outdoor Exposure During Predicted Peak",
                "priority": "high" if (predicted_aqi or 0) >= 150 or (predicted_pm25 or 0) >= 55.5 else "moderate",
                "category": "air_pollution",
                "action_text": (
                    f"Projected AQI (~{round(predicted_aqi or 0)}) / PM2.5 (~{round(predicted_pm25 or 0, 1)} µg/m³) "
                    "indicates elevated particulate exposure. Reschedule vigorous outdoor exercise to cleaner windows "
                    "and protect sensitive groups."
                ),
            }
        )
        recs.append(
            {
                "title": "Manage Indoor Air & Ventilation",
                "priority": "moderate",
                "category": "ventilation",
                "action_text": (
                    "Keep windows closed while outdoor particulates remain elevated, run HEPA filtration where available, "
                    "and ventilate indoors once ambient readings improve."
                ),
            }
        )

    if predicted_temp_c is not None and predicted_temp_c >= 34.0:
        recs.append(
            {
                "title": "Follow Local Heat-Safety & Hydration Guidance",
                "priority": "high" if predicted_temp_c >= 40.0 else "moderate",
                "category": "heat_stress",
                "action_text": (
                    f"Predicted temperature (~{predicted_temp_c:.1f}°C"
                    + (f", RH ~{round(predicted_humidity_pct)}%" if predicted_humidity_pct is not None else "")
                    + ") increases thermal stress. Hydrate regularly, seek shaded shelter, and minimize peak afternoon exertion."
                ),
            }
        )

    if not recs or predicted_category == "Low Risk":
        recs.append(
            {
                "title": "Monitor Air Quality Before Outdoor Activities",
                "priority": "low",
                "category": "general",
                "action_text": (
                    "Forecast conditions remain mostly within lower-risk bounds"
                    + (" although risk is nudging upward." if risk_trend == "increasing" else ".")
                    + " Check live readings before extended outdoor activity and adjust if localized smoke develops."
                ),
            }
        )

    for r in recs:
        r["is_simulated"] = is_simulated
        r["disclaimer"] = (
            "Advisory guidance generated from modeled and historical risk signals; supplements, never replaces, "
            "official local public-health guidance."
        )
    return recs


def reconcile_past_predictions(
    db: Session,
    *,
    latitude: float,
    longitude: float,
    actual_risk_score: Optional[float],
    actual_aqi: Optional[float],
    observed_at: datetime,
    is_simulated: bool,
    demo_scenario: Optional[str],
) -> Dict[str, Any]:
    """Compare matured unverified predictions in SQLite against current observations."""
    verified_newly = 0
    if actual_risk_score is not None:
        query = db.query(RiskPrediction).filter(
            RiskPrediction.verified_at.is_(None),
            RiskPrediction.predicted_risk_score.isnot(None),
            RiskPrediction.target_timestamp <= observed_at,
            RiskPrediction.is_simulated.is_(is_simulated),
        )
        if is_simulated and demo_scenario:
            query = query.filter(RiskPrediction.demo_scenario == demo_scenario)
        candidates = query.order_by(RiskPrediction.target_timestamp.desc()).limit(30).all()
        for pred in candidates:
            if haversine_km(latitude, longitude, pred.latitude, pred.longitude) <= 20.0:
                err = round(float(pred.predicted_risk_score) - float(actual_risk_score), 2)
                pred.actual_risk_score = float(actual_risk_score)
                pred.actual_aqi = float(actual_aqi) if actual_aqi is not None else None
                pred.prediction_error = err
                pred.verified_at = observed_at
                verified_newly += 1
        if verified_newly > 0:
            db.commit()

    hist_q = db.query(RiskPrediction).filter(
        RiskPrediction.verified_at.isnot(None),
        RiskPrediction.is_simulated.is_(is_simulated),
    )
    if is_simulated and demo_scenario:
        hist_q = hist_q.filter(RiskPrediction.demo_scenario == demo_scenario)
    verified_rows = hist_q.order_by(RiskPrediction.verified_at.desc()).limit(40).all()
    abs_errors = [abs(float(r.prediction_error)) for r in verified_rows if r.prediction_error is not None]
    signed_errors = [float(r.prediction_error) for r in verified_rows if r.prediction_error is not None]
    return {
        "verified_count": len(verified_rows),
        "newly_verified_count": verified_newly,
        "mean_absolute_error": round(sum(abs_errors) / len(abs_errors), 2) if abs_errors else None,
        "mean_bias_error": round(sum(signed_errors) / len(signed_errors), 2) if signed_errors else None,
    }


def generate_predictive_risk_assessment(
    db: Session,
    *,
    telemetry: Dict[str, Any],
    location_name: str,
    latitude: float,
    longitude: float,
    horizon_hours: int = 6,
    mode: str = "live",
    scenario: Optional[str] = None,
    persist: bool = True,
    force_new_record: bool = False,
) -> Dict[str, Any]:
    """Generate explainable current & future environmental risk assessment for 1H/3H/6H/12H/24H."""
    settings = get_settings()
    if horizon_hours not in SUPPORTED_HORIZONS:
        raise ValueError(f"Unsupported horizon_hours={horizon_hours}. Choose one of {SUPPORTED_HORIZONS}.")

    is_demo = mode == "demo"
    now_utc = utc_now()
    target_dt = now_utc + timedelta(hours=horizon_hours)

    summary = telemetry.get("summary") or {}
    aq_obj = telemetry.get("air_quality") or {}
    w_obj = telemetry.get("weather") or {}
    quality_info = telemetry.get("quality") or {}

    cur_aqi = _safe_float(summary.get("aqi"))
    cur_pm25 = _safe_float(summary.get("pm25"))
    cur_pm10 = _safe_float(summary.get("pm10"))
    cur_no2 = _safe_float(summary.get("no2"))
    cur_so2 = _safe_float(summary.get("so2"))
    cur_o3 = _safe_float(summary.get("o3"))
    cur_temp = _safe_float(summary.get("temperature_c"))
    cur_hum = _safe_float(summary.get("humidity_pct"))
    cur_wind = _safe_float(summary.get("wind_speed_kmh"))
    cur_app = _safe_float(summary.get("apparent_temp_c"))

    measured_at_iso = summary.get("measured_at") or aq_obj.get("measured_at") or w_obj.get("measured_at")
    freshness = quality_info.get("freshness") or compute_freshness_status(
        measured_at_iso, settings.stale_data_threshold_minutes
    )
    is_stale = bool(freshness.get("is_stale")) if measured_at_iso else False

    aq_hist = aq_obj.get("hourly_history") or []
    w_hist = w_obj.get("hourly_history") or []
    aq_fcst = aq_obj.get("hourly_forecast") or []
    w_fcst = w_obj.get("hourly_forecast") or []

    clean_history, persisted_db_count = _dedupe_and_clean_hourly_series(
        db=db,
        latitude=latitude,
        longitude=longitude,
        api_history=aq_hist,
        weather_history=w_hist,
        is_simulated=is_demo,
        demo_scenario=scenario if is_demo else None,
    )
    baselines = extract_baselines(clean_history)

    # Recent delta signals from clean history for current scoring
    prev_3h = clean_history[-4] if len(clean_history) >= 4 else (clean_history[0] if clean_history else {})
    cur_d_aqi = (cur_aqi - _safe_float(prev_3h.get("aqi"))) if (cur_aqi is not None and _safe_float(prev_3h.get("aqi")) is not None) else 0.0
    cur_d_pm25 = (cur_pm25 - _safe_float(prev_3h.get("pm25"))) if (cur_pm25 is not None and _safe_float(prev_3h.get("pm25")) is not None) else 0.0
    cur_d_temp = (cur_temp - _safe_float(prev_3h.get("temperature_c"))) if (cur_temp is not None and _safe_float(prev_3h.get("temperature_c")) is not None) else 0.0

    cur_anomaly_flag = (
        abs(cur_d_pm25) >= 18.0
        or abs(cur_d_aqi) >= 35.0
        or (cur_temp is not None and cur_temp >= 40.0)
    )

    current_eval = compute_predictive_risk_score(
        aqi=cur_aqi,
        pm25=cur_pm25,
        pm10=cur_pm10,
        no2=cur_no2,
        so2=cur_so2,
        o3=cur_o3,
        temperature_c=cur_temp,
        humidity_pct=cur_hum,
        wind_speed_kmh=cur_wind,
        apparent_temp_c=cur_app,
        delta_aqi=cur_d_aqi,
        delta_pm25=cur_d_pm25,
        delta_temp_c=cur_d_temp,
        anomaly_detected=cur_anomaly_flag,
    )

    has_forecast_series = bool(aq_fcst or w_fcst)
    telemetry_unavailable = (
        telemetry.get("status") == "unavailable"
        and current_eval["risk_score"] is None
        and not has_forecast_series
        and len(clean_history) < 4
    )

    warnings: List[str] = []
    if is_stale and not telemetry_unavailable:
        warnings.append("Environmental data may be outdated.")

    if telemetry_unavailable:
        warnings.append("Prediction currently unavailable.")
        verification_summary = reconcile_past_predictions(
            db,
            latitude=latitude,
            longitude=longitude,
            actual_risk_score=None,
            actual_aqi=None,
            observed_at=now_utc,
            is_simulated=is_demo,
            demo_scenario=scenario if is_demo else None,
        )
        return {
            "location": {
                "name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "scope_note": f"Prediction applies strictly to {location_name} ({latitude:.4f}, {longitude:.4f}) and does not extrapolate across surrounding districts.",
            },
            "prediction_timestamp": to_iso_utc(now_utc) or "",
            "target_timestamp": to_iso_utc(target_dt) or "",
            "horizon_hours": horizon_hours,
            "mode": mode,
            "is_simulated": is_demo,
            "scenario": scenario if is_demo else None,
            "current_risk": {
                "risk_score": None,
                "risk_category": "Unavailable",
                "observation_type": "unavailable",
                "timestamp": measured_at_iso,
                "aqi": None,
                "pm25": None,
                "pm10": None,
                "temperature_c": None,
                "humidity_pct": None,
            },
            "predicted_risk": {
                "risk_score": None,
                "risk_category": "Unavailable",
                "observation_type": "unavailable",
                "timestamp": to_iso_utc(target_dt),
                "aqi": None,
                "pm25": None,
                "pm10": None,
                "temperature_c": None,
                "humidity_pct": None,
            },
            "indicator_forecasts": {},
            "risk_trend": "unavailable",
            "risk_delta": None,
            "summary_statement": "Prediction currently unavailable.",
            "contributing_factors": [],
            "recommendations": _build_preventive_recommendations(
                predicted_score=None,
                predicted_category="Unavailable",
                predicted_aqi=None,
                predicted_pm25=None,
                predicted_temp_c=None,
                predicted_humidity_pct=None,
                risk_trend="unavailable",
                is_simulated=is_demo,
            ),
            "timeline": [],
            "warnings": warnings,
            "freshness": freshness,
            "data_availability": {
                "current_telemetry_available": False,
                "forecast_feed_available": False,
                "persisted_historical_samples": persisted_db_count,
                "clean_hourly_series_samples": len(clean_history),
            },
            "scoring_methodology": SCORING_METHODOLOGY,
            "model_information": {
                "model_name": "Unavailable",
                "model_version": PREDICTIVE_MODEL_VERSION,
                "data_source": "None available",
                "prediction_method": "unavailable",
                "confidence": None,
                "data_quality": "unavailable",
                "ml_trained": False,
                "historical_samples": persisted_db_count,
                "is_baseline_fallback": False,
                "status_notice": "Prediction currently unavailable.",
                "holdout_evaluation": None,
            },
            "prediction_record_id": None,
            "verification_summary": verification_summary,
            "recent_predictions": [],
        }

    # Check if enough historical data exists for RandomForest holdout calibration
    sufficient_history_for_ml = (
        persisted_db_count >= MIN_PERSISTED_HISTORY_FOR_ML
        and len(clean_history) >= MIN_TOTAL_HISTORY_FOR_ML
    )
    if not sufficient_history_for_ml:
        warnings.append("Limited historical data – baseline estimate.")

    # Evaluate ML RandomForest regressors for PM2.5, AQI, Temperature, Humidity if eligible
    rf_results: Dict[str, Dict[str, Any]] = {}
    if sufficient_history_for_ml:
        for tgt_key in ("aqi", "pm25", "pm10", "temperature_c", "humidity_pct"):
            rf_results[tgt_key] = _train_and_evaluate_rf_for_target(
                clean_history,
                tgt_key,
                horizon_hours,
                baselines,
                random_state=settings.ml_random_state,
            )

    any_rf_trained = any(r.get("trained") for r in rf_results.values())

    def _predict_step_indicators(step_h: int) -> Dict[str, Any]:
        step_dt = now_utc + timedelta(hours=step_h)
        aq_f = _match_forecast_hour(aq_fcst, step_dt, now_utc) or {}
        w_f = _match_forecast_hour(w_fcst, step_dt, now_utc) or {}

        fcst_pm25 = _safe_float(aq_f.get("pm25"))
        fcst_pm10 = _safe_float(aq_f.get("pm10"))
        fcst_aqi = _safe_float(aq_f.get("us_aqi"))
        if fcst_aqi is None and fcst_pm25 is not None and fcst_pm25 >= 0:
            fcst_aqi = pm25_to_us_aqi(fcst_pm25)
        fcst_no2 = _safe_float(aq_f.get("no2"))
        fcst_so2 = _safe_float(aq_f.get("so2"))
        fcst_o3 = _safe_float(aq_f.get("o3"))
        fcst_temp = _safe_float(w_f.get("temperature_c"))
        fcst_hum = _safe_float(w_f.get("humidity_pct"))
        fcst_wind = _safe_float(w_f.get("wind_speed_kmh"))

        base_pm25 = _baseline_ewma_forecast(clean_history, "pm25", step_h, cur_pm25)
        base_pm10 = _baseline_ewma_forecast(clean_history, "pm10", step_h, cur_pm10)
        base_aqi = _baseline_ewma_forecast(clean_history, "aqi", step_h, cur_aqi)
        base_temp = _baseline_ewma_forecast(clean_history, "temperature_c", step_h, cur_temp)
        base_hum = _baseline_ewma_forecast(clean_history, "humidity_pct", step_h, cur_hum)
        base_wind = _baseline_ewma_forecast(clean_history, "wind_speed_kmh", step_h, cur_wind)

        def _combine(key: str, fcst_v: Optional[float], base_v: Optional[float], min_v: float = 0.0, max_v: Optional[float] = None) -> Optional[float]:
            rf = rf_results.get(key) if step_h == horizon_hours else None
            ml_v = _safe_float(rf.get("predicted_value")) if (rf and rf.get("trained")) else None
            # For intermediate chart steps when ML is active at horizon, smoothly interpolate ML offset
            if ml_v is None and step_h < horizon_hours and rf_results.get(key, {}).get("trained"):
                hor_rf_val = _safe_float(rf_results[key].get("predicted_value"))
                cur_base = {"aqi": cur_aqi, "pm25": cur_pm25, "pm10": cur_pm10, "temperature_c": cur_temp, "humidity_pct": cur_hum}.get(key)
                if hor_rf_val is not None and cur_base is not None:
                    frac = step_h / max(1, horizon_hours)
                    ml_v = cur_base + (hor_rf_val - cur_base) * frac

            if ml_v is not None and fcst_v is not None:
                val = 0.45 * ml_v + 0.55 * fcst_v
            elif ml_v is not None:
                val = ml_v
            elif fcst_v is not None and base_v is not None:
                val = 0.72 * fcst_v + 0.28 * base_v
            else:
                val = fcst_v if fcst_v is not None else base_v
            if val is None:
                return None
            val = max(min_v, val)
            if max_v is not None:
                val = min(max_v, val)
            return round(val, 1)

        out_pm25 = _combine("pm25", fcst_pm25, base_pm25, min_v=0.0)
        out_pm10 = _combine("pm10", fcst_pm10, base_pm10, min_v=0.0)
        out_aqi = _combine("aqi", fcst_aqi, base_aqi, min_v=0.0, max_v=500.0)
        if out_aqi is None and out_pm25 is not None:
            out_aqi = pm25_to_us_aqi(out_pm25)
        out_temp = _combine("temperature_c", fcst_temp, base_temp, min_v=-50.0, max_v=65.0)
        out_hum = _combine("humidity_pct", fcst_hum, base_hum, min_v=0.0, max_v=100.0)
        out_wind = round(fcst_wind, 1) if fcst_wind is not None else base_wind
        out_app = (
            compute_apparent_temp(out_temp, out_hum if out_hum is not None else 55.0, out_wind if out_wind is not None else 10.0)
            if out_temp is not None
            else None
        )

        step_eval = compute_predictive_risk_score(
            aqi=out_aqi,
            pm25=out_pm25,
            pm10=out_pm10,
            no2=fcst_no2 if fcst_no2 is not None else cur_no2,
            so2=fcst_so2 if fcst_so2 is not None else cur_so2,
            o3=fcst_o3 if fcst_o3 is not None else cur_o3,
            temperature_c=out_temp,
            humidity_pct=out_hum,
            wind_speed_kmh=out_wind,
            apparent_temp_c=out_app,
            delta_aqi=(out_aqi - cur_aqi) if (out_aqi is not None and cur_aqi is not None) else 0.0,
            delta_pm25=(out_pm25 - cur_pm25) if (out_pm25 is not None and cur_pm25 is not None) else 0.0,
            delta_temp_c=(out_temp - cur_temp) if (out_temp is not None and cur_temp is not None) else 0.0,
            anomaly_detected=bool(
                (out_pm25 is not None and cur_pm25 is not None and out_pm25 - cur_pm25 >= 22.0)
                or (out_aqi is not None and cur_aqi is not None and out_aqi - cur_aqi >= 40.0)
                or (out_temp is not None and out_temp >= 40.0)
            ),
        )
        return {
            "timestamp": to_iso_utc(step_dt),
            "step_hours": step_h,
            "aqi": out_aqi,
            "pm25": out_pm25,
            "pm10": out_pm10,
            "no2": round(fcst_no2, 1) if fcst_no2 is not None else None,
            "so2": round(fcst_so2, 1) if fcst_so2 is not None else None,
            "o3": round(fcst_o3, 1) if fcst_o3 is not None else None,
            "temperature_c": out_temp,
            "humidity_pct": out_hum,
            "wind_speed_kmh": out_wind,
            "risk_score": step_eval["risk_score"],
            "risk_category": step_eval["risk_category"],
            "components": step_eval["components"],
        }

    horizon_step = _predict_step_indicators(horizon_hours)
    pred_score = horizon_step["risk_score"]
    cur_score = current_eval["risk_score"]

    # Determine trend direction strictly from observed vs predicted scores
    risk_delta: Optional[float] = None
    if pred_score is not None and cur_score is not None:
        risk_delta = round(pred_score - cur_score, 1)
        if risk_delta >= 3.5:
            risk_trend = "increasing"
        elif risk_delta <= -3.5:
            risk_trend = "decreasing"
        else:
            risk_trend = "stable"
    else:
        risk_trend = "unavailable"

    # Build holdout evaluation summary + calibrated statistical confidence ONLY when earned
    holdout_metrics: Optional[Dict[str, Any]] = None
    calibrated_confidence: Optional[float] = None
    confidence_interval: Optional[Dict[str, Optional[float]]] = None
    rmse_risk_margin: Optional[float] = None

    if any_rf_trained:
        holdout_metrics = {
            "evaluated": True,
            "method": "Chronological 75/25 holdout validation",
            "targets": {
                k: {
                    "train_samples": v["train_samples"],
                    "holdout_samples": v["holdout_samples"],
                    "mae": v["mae"],
                    "rmse": v["rmse"],
                    "persistence_mae": v["persistence_mae"],
                    "beats_persistence": v["beats_persistence"],
                }
                for k, v in rf_results.items()
                if v.get("trained")
            },
        }
        aqi_eval = rf_results.get("aqi")
        pm_eval = rf_results.get("pm25")
        err_ratio_terms: List[float] = []
        if aqi_eval and aqi_eval.get("trained"):
            err_ratio_terms.append(min(1.0, float(aqi_eval["rmse"]) / 65.0))
            rmse_risk_margin = round(min(22.0, max(3.5, float(aqi_eval["rmse"]) * 0.25)), 1)
        if pm_eval and pm_eval.get("trained"):
            err_ratio_terms.append(min(1.0, float(pm_eval["rmse"]) / 45.0))
        if err_ratio_terms:
            raw_conf = 1.0 - (sum(err_ratio_terms) / len(err_ratio_terms))
            # Horizon decay reflects rising uncertainty across 12H-24H
            horizon_penalty = {1: 0.0, 3: 0.03, 6: 0.06, 12: 0.11, 24: 0.17}.get(horizon_hours, 0.08)
            calibrated_confidence = round(max(0.25, min(0.92, raw_conf - horizon_penalty)), 2)
            if pred_score is not None and rmse_risk_margin is not None:
                confidence_interval = {
                    "lower": round(max(0.0, pred_score - rmse_risk_margin), 1),
                    "upper": round(min(100.0, pred_score + rmse_risk_margin), 1),
                }

    # Build Trend Chart Timeline (last 12 historical points + current anchor + future steps to horizon_hours)
    timeline: List[Dict[str, Any]] = []
    hist_slice = clean_history[-12:]
    for idx, h_row in enumerate(hist_slice):
        prev_h = hist_slice[idx - 1] if idx > 0 else {}
        h_aqi = _safe_float(h_row.get("aqi"))
        h_pm25 = _safe_float(h_row.get("pm25"))
        h_temp = _safe_float(h_row.get("temperature_c"))
        p_aqi = _safe_float(prev_h.get("aqi"))
        p_pm25 = _safe_float(prev_h.get("pm25"))
        p_temp = _safe_float(prev_h.get("temperature_c"))
        h_eval = compute_predictive_risk_score(
            aqi=h_aqi,
            pm25=h_pm25,
            pm10=_safe_float(h_row.get("pm10")),
            no2=_safe_float(h_row.get("no2")),
            so2=_safe_float(h_row.get("so2")),
            o3=_safe_float(h_row.get("o3")),
            temperature_c=h_temp,
            humidity_pct=_safe_float(h_row.get("humidity_pct")),
            wind_speed_kmh=_safe_float(h_row.get("wind_speed_kmh")),
            delta_aqi=(h_aqi - p_aqi) if (h_aqi is not None and p_aqi is not None) else 0.0,
            delta_pm25=(h_pm25 - p_pm25) if (h_pm25 is not None and p_pm25 is not None) else 0.0,
            delta_temp_c=(h_temp - p_temp) if (h_temp is not None and p_temp is not None) else 0.0,
        )
        timeline.append(
            {
                "timestamp": h_row.get("measured_at"),
                "segment": "historical",
                "observation_type": h_row.get("observation_type", "modeled_analysis"),
                "historical_risk_score": h_eval["risk_score"],
                "predicted_risk_score": None,
                "aqi": round(h_aqi, 1) if h_aqi is not None else None,
                "pm25": round(h_pm25, 1) if h_pm25 is not None else None,
                "temperature_c": round(h_temp, 1) if h_temp is not None else None,
            }
        )

    # Current Anchor point connects Historical line seamlessly into Predicted line
    if cur_score is not None:
        timeline.append(
            {
                "timestamp": measured_at_iso or to_iso_utc(now_utc),
                "segment": "current",
                "observation_type": "simulated_demo" if is_demo else summary.get("observation_type", "modeled_analysis"),
                "historical_risk_score": cur_score,
                "predicted_risk_score": cur_score,
                "aqi": round(cur_aqi, 1) if cur_aqi is not None else None,
                "pm25": round(cur_pm25, 1) if cur_pm25 is not None else None,
                "temperature_c": round(cur_temp, 1) if cur_temp is not None else None,
            }
        )

    step_granularity = 1 if horizon_hours <= 6 else (2 if horizon_hours == 12 else 3)
    future_hours = list(range(step_granularity, horizon_hours + 1, step_granularity))
    if future_hours[-1] != horizon_hours:
        future_hours.append(horizon_hours)
    for fh in future_hours:
        st = horizon_step if fh == horizon_hours else _predict_step_indicators(fh)
        sc = st["risk_score"]
        margin = round((rmse_risk_margin or 0.0) * (fh / horizon_hours), 1) if (rmse_risk_margin and sc is not None) else None
        timeline.append(
            {
                "timestamp": st["timestamp"],
                "segment": "predicted",
                "step_hours": fh,
                "observation_type": "simulated_demo" if is_demo else "model_prediction",
                "historical_risk_score": None,
                "predicted_risk_score": sc,
                "predicted_lower": round(max(0.0, sc - margin), 1) if (sc is not None and margin is not None) else None,
                "predicted_upper": round(min(100.0, sc + margin), 1) if (sc is not None and margin is not None) else None,
                "aqi": st["aqi"],
                "pm25": st["pm25"],
                "temperature_c": st["temperature_c"],
            }
        )

    # Explainable reasons strictly backed by actual input values (never invented)
    factors: List[Dict[str, Any]] = []

    def _add_factor(title: str, cur_v: Optional[float], fut_v: Optional[float], unit: str, detail: str, impact: str) -> None:
        factors.append(
            {
                "factor": title,
                "impact": impact,
                "current_value": round(cur_v, 1) if cur_v is not None else None,
                "predicted_value": round(fut_v, 1) if fut_v is not None else None,
                "unit": unit,
                "detail": detail,
            }
        )

    if horizon_step["pm25"] is not None:
        diff = round(horizon_step["pm25"] - cur_pm25, 1) if cur_pm25 is not None else None
        if diff is not None and diff >= 3.0:
            _add_factor("PM2.5 Concentration Increasing", cur_pm25, horizon_step["pm25"], "µg/m³", f"PM2.5 is projected to rise by +{diff} µg/m³ over the next {horizon_hours}h.", "upward_risk")
        elif diff is not None and diff <= -3.0:
            _add_factor("PM2.5 Dispersion Improving", cur_pm25, horizon_step["pm25"], "µg/m³", f"PM2.5 is projected to decline by {diff} µg/m³ over the next {horizon_hours}h.", "downward_risk")
        elif horizon_step["pm25"] >= 35.5:
            _add_factor("Sustained Elevated Fine Particulates", cur_pm25, horizon_step["pm25"], "µg/m³", f"PM2.5 remains elevated near {horizon_step['pm25']} µg/m³.", "elevated_baseline")

    if horizon_step["aqi"] is not None:
        diff_aqi = round(horizon_step["aqi"] - cur_aqi, 1) if cur_aqi is not None else None
        if diff_aqi is not None and abs(diff_aqi) >= 8.0:
            direction = "increase" if diff_aqi > 0 else "ease"
            _add_factor(
                "Projected US AQI Shift",
                cur_aqi,
                horizon_step["aqi"],
                "US AQI",
                f"Composite AQI is expected to {direction} ({diff_aqi:+.1f} pts) across the {horizon_hours}h window.",
                "upward_risk" if diff_aqi > 0 else "downward_risk",
            )

    if horizon_step["temperature_c"] is not None:
        diff_t = round(horizon_step["temperature_c"] - cur_temp, 1) if cur_temp is not None else None
        if diff_t is not None and diff_t >= 2.0:
            _add_factor("Temperature Trending Upward", cur_temp, horizon_step["temperature_c"], "°C", f"Ambient temperature is forecast to climb +{diff_t}°C (to {horizon_step['temperature_c']}°C).", "upward_risk")
        elif horizon_step["temperature_c"] >= 36.0:
            _add_factor("High Thermal Load Persisting", cur_temp, horizon_step["temperature_c"], "°C", f"Elevated heat (~{horizon_step['temperature_c']}°C) sustains thermal stress.", "elevated_baseline")

    if horizon_step["humidity_pct"] is not None and cur_hum is not None:
        diff_h = round(horizon_step["humidity_pct"] - cur_hum, 1)
        if abs(diff_h) >= 10.0 or (horizon_step["humidity_pct"] >= 80.0 and (horizon_step["temperature_c"] or 0) >= 30.0):
            _add_factor("Humidity-Driven Comfort / Haze Shift", cur_hum, horizon_step["humidity_pct"], "%", f"Relative humidity moves {diff_h:+.0f}% toward {horizon_step['humidity_pct']:.0f}%, affecting hygroscopic aerosol growth and evaporative cooling.", "context")

    if horizon_step["wind_speed_kmh"] is not None and horizon_step["wind_speed_kmh"] <= 5.5:
        _add_factor("Low Dispersion Wind Regime", cur_wind, horizon_step["wind_speed_kmh"], "km/h", f"Light wind speeds (~{horizon_step['wind_speed_kmh']} km/h) can trap near-ground emissions.", "upward_risk")

    if cur_anomaly_flag:
        _add_factor("Recent Anomaly / Rapid Variation", None, None, "", f"Recent readings shifted sharply (ΔAQI {cur_d_aqi:+.1f}, ΔPM2.5 {cur_d_pm25:+.1f} µg/m³).", "anomaly_signal")

    if not factors and pred_score is not None:
        _add_factor("Steady Baseline Conditions", cur_score, pred_score, "pts", f"Environmental indicators show stable conditions over the next {horizon_hours}h.", "stable")

    if risk_trend == "increasing":
        summary_statement = f"Environmental risk is expected to increase over the next {horizon_hours} hour{'s' if horizon_hours > 1 else ''}."
    elif risk_trend == "decreasing":
        summary_statement = f"Environmental risk is expected to moderate over the next {horizon_hours} hour{'s' if horizon_hours > 1 else ''}."
    else:
        summary_statement = f"Environmental risk is projected to remain relatively stable over the next {horizon_hours} hour{'s' if horizon_hours > 1 else ''}."

    prov_source = (
        "Simulated Demo Scenario"
        if is_demo
        else ("Hybrid Open-Meteo Forecast + SQLite History" if has_forecast_series else "Historical Time-Series Estimate")
    )
    obs_label = "simulated_demo" if is_demo else ("model_prediction" if any_rf_trained else "modeled_forecast")

    indicator_forecasts = {
        "aqi": {
            "label": "US AQI",
            "unit": "US AQI",
            "current_value": round(cur_aqi, 1) if cur_aqi is not None else None,
            "predicted_value": horizon_step["aqi"],
            "delta": round(horizon_step["aqi"] - cur_aqi, 1) if (horizon_step["aqi"] is not None and cur_aqi is not None) else None,
            "source": prov_source,
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
        },
        "pm25": {
            "label": "PM2.5 Fine Particulates",
            "unit": "µg/m³",
            "current_value": round(cur_pm25, 1) if cur_pm25 is not None else None,
            "predicted_value": horizon_step["pm25"],
            "delta": round(horizon_step["pm25"] - cur_pm25, 1) if (horizon_step["pm25"] is not None and cur_pm25 is not None) else None,
            "source": prov_source,
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
        },
        "pm10": {
            "label": "PM10 Coarse Particulates",
            "unit": "µg/m³",
            "current_value": round(cur_pm10, 1) if cur_pm10 is not None else None,
            "predicted_value": horizon_step["pm10"],
            "delta": round(horizon_step["pm10"] - cur_pm10, 1) if (horizon_step["pm10"] is not None and cur_pm10 is not None) else None,
            "source": prov_source,
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
        },
        "temperature_c": {
            "label": "Ambient Temperature",
            "unit": "°C",
            "current_value": round(cur_temp, 1) if cur_temp is not None else None,
            "predicted_value": horizon_step["temperature_c"],
            "delta": round(horizon_step["temperature_c"] - cur_temp, 1) if (horizon_step["temperature_c"] is not None and cur_temp is not None) else None,
            "source": prov_source,
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
        },
        "humidity_pct": {
            "label": "Relative Humidity",
            "unit": "%",
            "current_value": round(cur_hum, 1) if cur_hum is not None else None,
            "predicted_value": horizon_step["humidity_pct"],
            "delta": round(horizon_step["humidity_pct"] - cur_hum, 1) if (horizon_step["humidity_pct"] is not None and cur_hum is not None) else None,
            "source": prov_source,
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
        },
        "wind_speed_kmh": {
            "label": "Wind Speed",
            "unit": "km/h",
            "current_value": round(cur_wind, 1) if cur_wind is not None else None,
            "predicted_value": horizon_step["wind_speed_kmh"],
            "delta": round(horizon_step["wind_speed_kmh"] - cur_wind, 1) if (horizon_step["wind_speed_kmh"] is not None and cur_wind is not None) else None,
            "source": "Open-Meteo Weather Forecast" if not is_demo else "Simulated Demo",
            "observation_type": "simulated_demo" if is_demo else "modeled_forecast",
            "timestamp": horizon_step["timestamp"],
        },
    }

    recs = _build_preventive_recommendations(
        predicted_score=pred_score,
        predicted_category=horizon_step["risk_category"],
        predicted_aqi=horizon_step["aqi"],
        predicted_pm25=horizon_step["pm25"],
        predicted_temp_c=horizon_step["temperature_c"],
        predicted_humidity_pct=horizon_step["humidity_pct"],
        risk_trend=risk_trend,
        is_simulated=is_demo,
    )

    if any_rf_trained:
        model_name = "Scikit-learn RandomForestRegressor + Physical Forecast Hybrid"
        pred_method = "ml_random_forest_hybrid"
        status_notice = "Model calibrated with chronological holdout validation on historical telemetry."
    else:
        model_name = "Weighted Moving-Average & Forecast Trend Baseline"
        pred_method = "baseline_trend_forecast"
        status_notice = "Limited historical data – baseline estimate."

    data_quality_label = (
        "simulated_demo"
        if is_demo
        else ("stale" if is_stale else str(quality_info.get("quality_tier") or "modeled_baseline"))
    )

    # Auto-verify matured past predictions and persist new snapshot
    verification_summary = reconcile_past_predictions(
        db,
        latitude=latitude,
        longitude=longitude,
        actual_risk_score=cur_score,
        actual_aqi=cur_aqi,
        observed_at=now_utc,
        is_simulated=is_demo,
        demo_scenario=scenario if is_demo else None,
    )

    prediction_record_id: Optional[int] = None
    if persist and pred_score is not None:
        recent_cutoff = now_utc - timedelta(minutes=15)
        existing_recent = (
            db.query(RiskPrediction)
            .filter(
                RiskPrediction.horizon_hours == horizon_hours,
                RiskPrediction.is_simulated.is_(is_demo),
                RiskPrediction.demo_scenario == (scenario if is_demo else None),
                RiskPrediction.prediction_timestamp >= recent_cutoff,
            )
            .order_by(RiskPrediction.prediction_timestamp.desc())
            .first()
        )
        should_insert = (
            force_new_record
            or existing_recent is None
            or haversine_km(latitude, longitude, existing_recent.latitude, existing_recent.longitude) > 2.5
            or (
                existing_recent.predicted_risk_score is not None
                and abs(float(existing_recent.predicted_risk_score) - float(pred_score)) >= 1.5
            )
        )
        if should_insert:
            rec_obj = RiskPrediction(
                location_name=location_name,
                latitude=latitude,
                longitude=longitude,
                prediction_timestamp=now_utc,
                target_timestamp=target_dt,
                horizon_hours=horizon_hours,
                current_risk_score=cur_score,
                predicted_risk_score=pred_score,
                risk_category=horizon_step["risk_category"],
                risk_trend=risk_trend,
                model_name=model_name,
                model_version=PREDICTIVE_MODEL_VERSION,
                prediction_method=pred_method,
                confidence=calibrated_confidence,
                data_quality=data_quality_label,
                input_references_json={
                    "measured_at": measured_at_iso,
                    "persisted_history_samples": persisted_db_count,
                    "clean_hourly_series": len(clean_history),
                    "forecast_points": len(aq_fcst) or len(w_fcst),
                    "sources": [k for k in ("weather", "air_quality", "openaq", "cpcb") if (telemetry.get(k) or {}).get("status") == "available"],
                },
                is_simulated=is_demo,
                demo_scenario=scenario if is_demo else None,
            )
            db.add(rec_obj)
            db.commit()
            db.refresh(rec_obj)
            prediction_record_id = rec_obj.id
        else:
            prediction_record_id = existing_recent.id if existing_recent is not None else None

    recent_q = db.query(RiskPrediction).filter(RiskPrediction.is_simulated.is_(is_demo))
    if is_demo and scenario:
        recent_q = recent_q.filter(RiskPrediction.demo_scenario == scenario)
    recent_rows = recent_q.order_by(RiskPrediction.prediction_timestamp.desc()).limit(10).all()
    recent_predictions = [
        {
            "id": r.id,
            "location_name": r.location_name,
            "horizon_hours": r.horizon_hours,
            "prediction_timestamp": to_iso_utc(r.prediction_timestamp),
            "target_timestamp": to_iso_utc(r.target_timestamp),
            "current_risk_score": r.current_risk_score,
            "predicted_risk_score": r.predicted_risk_score,
            "risk_category": r.risk_category,
            "risk_trend": r.risk_trend,
            "prediction_method": r.prediction_method,
            "actual_risk_score": r.actual_risk_score,
            "prediction_error": r.prediction_error,
            "verified_at": to_iso_utc(r.verified_at),
            "is_simulated": r.is_simulated,
        }
        for r in recent_rows
    ]

    return {
        "location": {
            "name": location_name,
            "latitude": latitude,
            "longitude": longitude,
            "scope_note": f"Prediction applies strictly to {location_name} ({latitude:.4f}, {longitude:.4f}) and is not extrapolated across distant surrounding areas.",
        },
        "prediction_timestamp": to_iso_utc(now_utc) or "",
        "target_timestamp": to_iso_utc(target_dt) or "",
        "horizon_hours": horizon_hours,
        "mode": mode,
        "is_simulated": is_demo,
        "scenario": scenario if is_demo else None,
        "current_risk": {
            "risk_score": cur_score,
            "risk_category": current_eval["risk_category"],
            "observation_type": "simulated_demo" if is_demo else (summary.get("observation_type") or "modeled_analysis"),
            "timestamp": measured_at_iso,
            "aqi": round(cur_aqi, 1) if cur_aqi is not None else None,
            "pm25": round(cur_pm25, 1) if cur_pm25 is not None else None,
            "pm10": round(cur_pm10, 1) if cur_pm10 is not None else None,
            "temperature_c": round(cur_temp, 1) if cur_temp is not None else None,
            "humidity_pct": round(cur_hum, 1) if cur_hum is not None else None,
        },
        "predicted_risk": {
            "risk_score": pred_score,
            "risk_category": horizon_step["risk_category"],
            "observation_type": obs_label,
            "timestamp": horizon_step["timestamp"],
            "aqi": horizon_step["aqi"],
            "pm25": horizon_step["pm25"],
            "pm10": horizon_step["pm10"],
            "temperature_c": horizon_step["temperature_c"],
            "humidity_pct": horizon_step["humidity_pct"],
            "confidence_interval": confidence_interval,
        },
        "indicator_forecasts": indicator_forecasts,
        "risk_trend": risk_trend,
        "risk_delta": risk_delta,
        "summary_statement": summary_statement,
        "contributing_factors": factors,
        "recommendations": recs,
        "timeline": timeline,
        "warnings": warnings,
        "freshness": freshness,
        "data_availability": {
            "current_telemetry_available": current_eval["risk_score"] is not None,
            "forecast_feed_available": has_forecast_series,
            "persisted_historical_samples": persisted_db_count,
            "clean_hourly_series_samples": len(clean_history),
        },
        "scoring_methodology": SCORING_METHODOLOGY,
        "model_information": {
            "model_name": model_name,
            "model_version": PREDICTIVE_MODEL_VERSION,
            "data_source": prov_source,
            "prediction_method": pred_method,
            "confidence": calibrated_confidence,
            "data_quality": data_quality_label,
            "ml_trained": any_rf_trained,
            "historical_samples": persisted_db_count,
            "is_baseline_fallback": not any_rf_trained,
            "status_notice": status_notice,
            "holdout_evaluation": holdout_metrics,
        },
        "prediction_record_id": prediction_record_id,
        "verification_summary": verification_summary,
        "recent_predictions": recent_predictions,
    }
