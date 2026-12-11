"""Explainable 5-Domain Environmental Risk Engine & Isolation Forest Anomaly Detector.

Produces:
1. Five separate, domain-specific explainable risk assessments:
   - air_pollution
   - extreme_heat
   - fire_smoke
   - water_stagnation
   - flood_risk
2. Explicit insufficient-evidence handling (refuses to invent risk scores without core inputs).
3. Reproducible Scikit-learn Isolation Forest anomaly detection with:
   - Data-quality filtering prior to training
   - Persistence checks across consecutive intervals (persistent vs. transient)
   - Structured AnomalyRecord persistence in SQLite
   - Strict separation from deterministic heuristic scores & future risk forecast outlook
4. Configurable, deduplicated, expiring, uncertainty-labeled early warning alerts.
"""

from datetime import timedelta
from typing import Any, Dict, List, Optional

import numpy as np
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    AnomalyRecord,
    EnvironmentalAlert,
    EnvironmentalMeasurement,
    HazardReport,
    Recommendation,
    RiskAssessment,
)
from ..services.recommendation_engine import generate_recommendations
from ..utils import haversine_km, pm25_to_us_aqi, utc_now
from .evaluation import evaluate_unsupervised_pipeline
from .pipeline import (
    MIN_TRAINING_SAMPLES,
    check_anomaly_persistence,
    compute_apparent_temp,
    extract_baselines,
    filter_clean_historical_records,
    get_or_train_bundle,
    measurement_to_dict,
    score_observation_with_bundle,
)


def _wind_cardinal(deg: Optional[float]) -> str:
    if deg is None:
        return "Variable"
    dirs = ["N", "NE", "E", "SE", "S", "SW", "W", "NW"]
    return f"{round(float(deg))}° ({dirs[int((float(deg) + 22.5) // 45.0) % 8]})"


def _categorize_risk(score: float) -> str:
    if score >= 75.0:
        return "CRITICAL"
    if score >= 50.0:
        return "HIGH"
    if score >= 25.0:
        return "MODERATE"
    return "LOW"


def _fetch_nearby_reports(
    db: Session,
    lat: float,
    lon: float,
    is_simulated: bool,
    scenario: Optional[str],
    radius_km: float = 15.0,
) -> List[HazardReport]:
    query = db.query(HazardReport).filter(
        HazardReport.is_simulated.is_(is_simulated),
        HazardReport.verification_status != "rejected",
    )
    if is_simulated and scenario:
        query = query.filter(HazardReport.demo_scenario == scenario)
    reports = query.order_by(HazardReport.created_at.desc()).limit(100).all()
    return [
        r for r in reports if haversine_km(lat, lon, r.latitude, r.longitude) <= radius_km
    ]


def _scope_key(is_simulated: bool, demo_scenario: Optional[str]) -> str:
    if is_simulated:
        return f"demo_{demo_scenario or 'default'}"
    return "live"


def load_historical_records_for_scope(
    db: Session,
    latitude: Optional[float] = None,
    longitude: Optional[float] = None,
    is_simulated: bool = False,
    demo_scenario: Optional[str] = None,
) -> List[Dict[str, Any]]:
    """Fetch chronologically ordered historical records strictly isolated by mode."""
    hist_query = db.query(EnvironmentalMeasurement).filter(
        EnvironmentalMeasurement.is_simulated.is_(is_simulated)
    )
    if is_simulated and demo_scenario:
        hist_query = hist_query.filter(
            EnvironmentalMeasurement.demo_scenario == demo_scenario
        )
    history_rows = (
        hist_query.order_by(EnvironmentalMeasurement.measured_at.desc()).limit(300).all()
    )

    if latitude is not None and longitude is not None:
        nearby_hist = [
            r
            for r in history_rows
            if haversine_km(latitude, longitude, r.latitude, r.longitude) <= 35.0
        ]
        selected_rows = nearby_hist if len(nearby_hist) >= 10 else history_rows
    else:
        selected_rows = history_rows

    chronological = sorted(selected_rows, key=lambda r: r.measured_at)
    return [measurement_to_dict(r) for r in chronological]


def _build_forecast_outlook(
    aq_forecast: Optional[List[Dict[str, Any]]],
    weather_forecast: Optional[List[Dict[str, Any]]],
    current_aqi: float,
    current_temp: float,
) -> Dict[str, Any]:
    """Summarize future modeled forecast separately from historical anomaly detection."""
    aq_rows = aq_forecast or []
    w_rows = weather_forecast or []
    if not aq_rows and not w_rows:
        return {
            "available": False,
            "is_anomaly_detection": False,
            "horizon_hours": 0,
            "summary": "Future modeled forecast series unavailable.",
        }

    aqis = [float(r["us_aqi"]) for r in aq_rows if r.get("us_aqi") is not None]
    pm25s = [float(r["pm25"]) for r in aq_rows if r.get("pm25") is not None]
    temps = [float(r["temperature_c"]) for r in w_rows if r.get("temperature_c") is not None]
    rain_total = round(sum(float(r.get("precipitation_mm") or 0.0) for r in w_rows), 1)

    peak_aqi = round(max(aqis), 1) if aqis else None
    peak_pm25 = round(max(pm25s), 1) if pm25s else None
    peak_temp = round(max(temps), 1) if temps else None

    trend = "stable"
    if peak_aqi is not None and peak_aqi - current_aqi >= 20.0:
        trend = "worsening_air_quality"
    elif peak_aqi is not None and current_aqi - peak_aqi >= 20.0:
        trend = "improving_air_quality"
    elif peak_temp is not None and peak_temp - current_temp >= 4.0:
        trend = "warming_trend"

    return {
        "available": True,
        "is_anomaly_detection": False,
        "source_type": "modeled_forecast",
        "horizon_hours": max(len(aq_rows), len(w_rows)),
        "peak_forecast_aqi": peak_aqi,
        "peak_forecast_pm25": peak_pm25,
        "peak_forecast_temp_c": peak_temp,
        "forecast_rain_24h_mm": rain_total,
        "trajectory": trend,
        "summary": (
            f"Next {max(len(aq_rows), len(w_rows))}h modeled forecast: "
            f"peak AQI {peak_aqi if peak_aqi is not None else 'N/A'}, "
            f"peak temp {peak_temp if peak_temp is not None else 'N/A'}°C, "
            f"expected rain {rain_total} mm."
        ),
    }


def evaluate_environmental_risk(
    db: Session,
    location_name: str,
    latitude: float,
    longitude: float,
    aqi: Optional[float] = None,
    pm25: Optional[float] = None,
    pm10: Optional[float] = None,
    temperature_c: Optional[float] = None,
    humidity_pct: Optional[float] = None,
    wind_speed_kmh: Optional[float] = None,
    wind_direction_deg: Optional[float] = None,
    apparent_temp_c: Optional[float] = None,
    co_mg_m3: Optional[float] = None,
    precipitation_mm: Optional[float] = None,
    precip_24h_mm: Optional[float] = None,
    forecast_precip_24h_mm: Optional[float] = None,
    weather_condition: Optional[str] = None,
    cpcb_aqi: Optional[float] = None,
    firms_fires: Optional[List[Dict[str, Any]]] = None,
    quality_info: Optional[Dict[str, Any]] = None,
    aq_forecast: Optional[List[Dict[str, Any]]] = None,
    weather_forecast: Optional[List[Dict[str, Any]]] = None,
    is_simulated: bool = False,
    demo_scenario: Optional[str] = None,
    measurement_id: Optional[int] = None,
    station_id: Optional[int] = None,
    persist: bool = True,
    auto_alert: bool = True,
    include_evaluation: bool = False,
) -> Dict[str, Any]:
    """Run 4-domain explainable risk scoring + reproducible Isolation Forest pipeline."""
    settings = get_settings()
    all_records = load_historical_records_for_scope(
        db=db,
        latitude=latitude,
        longitude=longitude,
        is_simulated=is_simulated,
        demo_scenario=demo_scenario,
    )

    real_history_count = (
        db.query(EnvironmentalMeasurement.id)
        .filter(EnvironmentalMeasurement.is_simulated.is_(False))
        .count()
    )

    observed_fields = sum(
        v is not None
        for v in (aqi, pm25, pm10, temperature_c, humidity_pct, wind_speed_kmh)
    )
    latest_ref = all_records[-1] if all_records else None

    has_air_evidence = any(v is not None for v in (aqi, pm25, pm10, cpcb_aqi)) or (
        latest_ref is not None
        and any(latest_ref.get(k) is not None for k in ("aqi", "pm25", "pm10"))
    )
    has_heat_evidence = (temperature_c is not None or apparent_temp_c is not None) or (
        latest_ref is not None and latest_ref.get("temperature_c") is not None
    )

    nearby_reports = _fetch_nearby_reports(
        db, latitude, longitude, is_simulated=is_simulated, scenario=demo_scenario
    )
    fires = firms_fires or []
    has_fire_evidence = bool(fires) or any(
        r.category in ("waste_burning", "smoke") for r in nearby_reports
    ) or has_air_evidence
    has_water_evidence = any(
        v is not None for v in (precipitation_mm, precip_24h_mm, forecast_precip_24h_mm, humidity_pct)
    ) or any(r.category in ("stagnant_water", "flooding") for r in nearby_reports)

    assessed_at = utc_now()
    # Expire outdated active alerts transparently
    db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.status == "active",
        EnvironmentalAlert.expires_at.is_not(None),
        EnvironmentalAlert.expires_at < assessed_at,
    ).update({"status": "expired"}, synchronize_session=False)

    if not has_air_evidence and not has_heat_evidence and not fires and not nearby_reports:
        insuff_reason = (
            "Insufficient evidence: neither current sensor/API readings, physical station telemetry, "
            "nor local hazard reports are available. EcoPulse refuses to invent a risk score."
        )
        return {
            "id": None,
            "location_name": location_name,
            "latitude": latitude,
            "longitude": longitude,
            "risk_score": None,
            "risk_category": "INSUFFICIENT_DATA",
            "insufficient_evidence": True,
            "insufficiency_reason": insuff_reason,
            "heuristic_score": None,
            "experimental_ml_score": None,
            "domain_assessments": {
                d: {
                    "domain": d,
                    "title": d.replace("_", " ").title(),
                    "score": None,
                    "category": "INSUFFICIENT_DATA",
                    "insufficient_evidence": True,
                    "primary_driver": "Insufficient Data",
                    "factors": [],
                    "data_quality_note": insuff_reason,
                }
                for d in ("air_pollution", "extreme_heat", "fire_smoke", "water_stagnation", "flood_risk")
            },
            "heuristic_assessment": {
                "heuristic_score": None,
                "heuristic_category": "INSUFFICIENT_DATA",
                "aqi_pm25_spike_detected": False,
                "heat_anomaly_detected": False,
                "score_basis": "Withheld due to insufficient telemetry evidence",
                "insufficient_evidence": True,
            },
            "experimental_ml_output": {
                "is_experimental": True,
                "ml_active": False,
                "algorithm": "Scikit-learn IsolationForest (SimpleImputer + StandardScaler)",
                "model_version": None,
                "dataset_hash": None,
                "random_state": settings.ml_random_state,
                "training_samples": 0,
                "trained_at": None,
                "anomaly_flag": None,
                "raw_decision_score": None,
                "normalized_anomaly_risk": None,
                "top_deviating_features": [],
                "persistence": {"persistence_status": "standby", "is_persistent": False, "is_transient": False},
                "quality_filter": {"input_records": len(all_records), "retained_records": 0, "filtered_out_records": 0},
                "experimental_disclaimer": insuff_reason,
            },
            "forecast_outlook": _build_forecast_outlook(
                aq_forecast=aq_forecast,
                weather_forecast=weather_forecast,
                current_aqi=0.0,
                current_temp=0.0,
            ),
            "aqi_pm25_spike_detected": False,
            "heat_anomaly_detected": False,
            "ml_anomaly_detected": False,
            "anomaly_detected": False,
            "anomaly_signals": [],
            "anomaly_score": None,
            "anomaly_summary": insuff_reason,
            "model_mode": "insufficient_evidence",
            "model_status": insuff_reason,
            "ml_trained": False,
            "training_samples": 0,
            "evaluation_disclaimer": insuff_reason,
            "evidence_quality": {
                "score": float((quality_info or {}).get("data_quality_score", 0.0)),
                "tier": (quality_info or {}).get("quality_tier", "insufficient"),
                "is_statistically_calibrated": False,
                "methodology_note": "Heuristic data-quality indicator (NOT a statistically calibrated probability).",
                "missing_fields": (quality_info or {}).get("missing_fields", ["aqi", "pm25", "pm10", "temperature_c"]),
                "freshness": (quality_info or {}).get("freshness", {"status": "unavailable", "is_stale": True, "label": "Unavailable"}),
            },
            "confidence": {
                "level": "insufficient",
                "score": 0.0,
                "is_statistically_calibrated": False,
                "heuristic_only": True,
                "observed_fields": f"{observed_fields}/6",
                "data_quality": "insufficient",
                "quality_score": 0.0,
                "freshness": {"status": "unavailable", "is_stale": True, "label": "Unavailable"},
                "historical_depth": len(all_records),
            },
            "contributing_factors": [],
            "recommended_action": "Verify API credentials, check connectivity, or enable Demo Mode before taking decisions based on incomplete telemetry.",
            "recommendations": [],
            "generated_alert": None,
            "is_simulated": is_simulated,
            "assessed_at": assessed_at,
        }

    eff_pm25 = (
        float(pm25)
        if pm25 is not None
        else (float(latest_ref["pm25"]) if latest_ref and latest_ref.get("pm25") is not None else None)
    )
    eff_pm10 = (
        float(pm10)
        if pm10 is not None
        else (float(latest_ref["pm10"]) if latest_ref and latest_ref.get("pm10") is not None else None)
    )
    eff_aqi = (
        float(aqi)
        if aqi is not None
        else (
            float(latest_ref["aqi"])
            if latest_ref and latest_ref.get("aqi") is not None
            else (pm25_to_us_aqi(eff_pm25) if eff_pm25 is not None else None)
        )
    )
    eff_temp = (
        float(temperature_c)
        if temperature_c is not None
        else (
            float(latest_ref["temperature_c"])
            if latest_ref and latest_ref.get("temperature_c") is not None
            else None
        )
    )
    eff_hum = (
        float(humidity_pct)
        if humidity_pct is not None
        else (
            float(latest_ref["humidity_pct"])
            if latest_ref and latest_ref.get("humidity_pct") is not None
            else 55.0
        )
    )
    eff_wind = (
        float(wind_speed_kmh)
        if wind_speed_kmh is not None
        else (
            float(latest_ref["wind_speed_kmh"])
            if latest_ref and latest_ref.get("wind_speed_kmh") is not None
            else 10.0
        )
    )
    eff_apparent = (
        float(apparent_temp_c)
        if apparent_temp_c is not None
        else (compute_apparent_temp(eff_temp, eff_hum, eff_wind) if eff_temp is not None else None)
    )
    eff_co = float(co_mg_m3) if co_mg_m3 is not None else 0.5
    eff_precip_now = float(precipitation_mm) if precipitation_mm is not None else 0.0
    eff_precip_24h = float(precip_24h_mm) if precip_24h_mm is not None else eff_precip_now
    eff_precip_fcst = float(forecast_precip_24h_mm) if forecast_precip_24h_mm is not None else 0.0

    # Safe numerical shims ONLY used for features when partial domain exists
    num_pm25 = eff_pm25 if eff_pm25 is not None else 12.0
    num_pm10 = eff_pm10 if eff_pm10 is not None else 24.0
    num_aqi = eff_aqi if eff_aqi is not None else 42.0
    num_temp = eff_temp if eff_temp is not None else 24.0
    num_apparent = eff_apparent if eff_apparent is not None else num_temp

    # Data quality filtering on historical baseline
    raw_baseline_records = all_records[:-1] if len(all_records) > 1 else all_records
    clean_baseline_records, quality_filter_stats = filter_clean_historical_records(
        raw_baseline_records
    )
    training_count = len(clean_baseline_records)
    baselines = extract_baselines(clean_baseline_records)

    recent_slice = clean_baseline_records[-6:]
    recent_aqis = [float(r["aqi"]) for r in recent_slice if r.get("aqi") is not None]
    recent_pm25s = [float(r["pm25"]) for r in recent_slice if r.get("pm25") is not None]
    recent_temps = [
        float(r["temperature_c"]) for r in recent_slice if r.get("temperature_c") is not None
    ]

    base_aqi = float(np.median(recent_aqis)) if recent_aqis else baselines["aqi"]
    base_pm25 = float(np.median(recent_pm25s)) if recent_pm25s else baselines["pm25"]
    base_temp = float(np.median(recent_temps)) if recent_temps else baselines["temperature_c"]

    aqi_delta = num_aqi - base_aqi
    pm25_delta = num_pm25 - base_pm25
    temp_delta = num_temp - base_temp

    verified_reports = [r for r in nearby_reports if r.verification_status == "verified"]
    pending_reports = [
        r for r in nearby_reports if r.verification_status in ("pending", "under_review")
    ]

    # Freshness & source quality metadata
    q_score = float((quality_info or {}).get("data_quality_score", 78.0))
    freshness = (quality_info or {}).get("freshness") or {
        "status": "fresh",
        "age_minutes": 0,
        "is_stale": False,
        "label": "Current",
    }

    # ==========================================================================
    # PART A: 5 SEPARATE EXPLAINABLE DOMAIN RISK ENGINES
    # ==========================================================================

    # --- Domain 1: Air Pollution Risk (0 - 100) ---
    air_index_ref = max(num_aqi, float(cpcb_aqi)) if cpcb_aqi is not None else num_aqi
    d1_level_pts = round(min(45.0, (air_index_ref / 250.0) * 28.0 + (num_pm25 / 150.0) * 17.0), 1)

    aqi_spike = has_air_evidence and (
        aqi_delta >= 35.0 or (base_aqi > 0 and aqi_delta / max(base_aqi, 1.0) >= 0.45)
    )
    pm25_spike = has_air_evidence and (
        pm25_delta >= 20.0
        or (base_pm25 > 0 and pm25_delta / max(base_pm25, 1.0) >= 0.60 and num_pm25 >= 25.0)
    )
    aqi_pm25_spike_detected = bool(aqi_spike or pm25_spike)
    d1_spike_pts = 0.0
    if aqi_spike:
        d1_spike_pts += min(14.0, max(6.0, (aqi_delta / 90.0) * 14.0))
    if pm25_spike:
        d1_spike_pts += min(11.0, max(5.0, (pm25_delta / 70.0) * 11.0))
    d1_spike_pts = round(min(25.0, d1_spike_pts), 1)

    d1_wind_pts = 0.0
    if eff_wind < 5.0 and (num_aqi >= 70 or num_pm25 >= 25):
        d1_wind_pts = round(min(15.0, (5.5 - eff_wind) * 3.2), 1)
    elif eff_wind < 8.0 and num_aqi >= 110:
        d1_wind_pts = 6.0

    air_reports = [
        r for r in nearby_reports if r.category in ("industrial_pollution", "dust_pollution")
    ]
    d1_rep_pts = 0.0
    for r in air_reports:
        mult = 1.0 if r.verification_status == "verified" else 0.4
        d1_rep_pts += {"critical": 8.0, "high": 6.0, "moderate": 4.0, "low": 2.0}.get(r.severity, 3.0) * mult
    d1_rep_pts = round(min(15.0, d1_rep_pts), 1)

    air_domain_score: Optional[float] = (
        round(min(100.0, d1_level_pts + d1_spike_pts + d1_wind_pts + d1_rep_pts), 1)
        if has_air_evidence
        else None
    )
    wind_dir_str = _wind_cardinal(wind_direction_deg)
    air_domain_factors = [
        {
            "factor": "Particulate & AQI Concentration",
            "current_value": (
                f"US AQI {num_aqi:.0f} | PM2.5 {num_pm25:.1f} µg/m³"
                if has_air_evidence
                else "Insufficient particulate measurements"
            ),
            "baseline_value": f"Rolling median AQI {base_aqi:.0f}",
            "points": d1_level_pts if has_air_evidence else 0.0,
            "explanation": "Scaled against US EPA / CPCB health breakpoints and WHO 24h PM2.5 ref (15 µg/m³).",
        },
        {
            "factor": "Historical Spike Trend",
            "current_value": f"ΔAQI {aqi_delta:+.1f} | ΔPM2.5 {pm25_delta:+.1f} µg/m³",
            "baseline_value": f"Median PM2.5 {base_pm25:.1f} µg/m³",
            "points": d1_spike_pts,
            "explanation": "Detects sudden short-term deterioration relative to trailing median.",
        },
        {
            "factor": "Wind Speed & Direction Dispersion",
            "current_value": f"Wind {eff_wind:.1f} km/h from {wind_dir_str}",
            "baseline_value": f"Median {baselines['wind_speed_kmh']:.1f} km/h",
            "points": d1_wind_pts,
            "explanation": "Calm winds (< 5 km/h) reduce horizontal plume dispersion and track directional advection.",
        },
        {
            "factor": "Nearby Dust / Industrial Reports",
            "current_value": f"{len(air_reports)} local report(s)",
            "baseline_value": "0 reports",
            "points": d1_rep_pts,
            "explanation": "Verified reports carry full weight; pending reports are discounted.",
        },
    ]

    # --- Domain 2: Extreme Heat Risk (0 - 100) ---
    effective_heat = max(num_temp, num_apparent)
    if effective_heat >= 45.0:
        d2_temp_pts = 58.0
    elif effective_heat >= 40.0:
        d2_temp_pts = 40.0 + ((effective_heat - 40.0) / 5.0) * 18.0
    elif effective_heat >= 35.0:
        d2_temp_pts = 20.0 + ((effective_heat - 35.0) / 5.0) * 20.0
    elif effective_heat >= 30.0:
        d2_temp_pts = 5.0 + ((effective_heat - 30.0) / 5.0) * 15.0
    else:
        d2_temp_pts = max(0.0, (effective_heat / 30.0) * 5.0)
    d2_temp_pts = round(d2_temp_pts, 1)

    heat_z = (num_temp - baselines["temperature_c"]) / max(baselines["temp_std"], 1.0)
    heat_surge = has_heat_evidence and (temp_delta >= 5.0 or heat_z >= 2.2)
    d2_trend_pts = round(min(17.0, max(0.0, temp_delta * 2.2 + (5.0 if heat_z >= 2.2 else 0.0))), 1)
    d2_hum_pts = round(15.0 if (num_temp >= 34.0 and eff_hum >= 55.0) else (6.0 if num_temp >= 32.0 and eff_hum >= 70.0 else 0.0), 1)
    # Heat duration across past 12h + next 12h forecast
    past_hot_h = sum(1 for r in clean_baseline_records[-12:] if (r.get("temperature_c") or 0) >= 34.0)
    fcst_hot_h = sum(1 for r in (weather_forecast or [])[:12] if (r.get("temperature_c") or 0) >= 35.0)
    elevated_heat_hours = past_hot_h + fcst_hot_h
    d2_dur_pts = round(min(10.0, elevated_heat_hours * 1.1), 1) if effective_heat >= 32.0 else 0.0

    heat_domain_score: Optional[float] = (
        round(min(100.0, d2_temp_pts + d2_trend_pts + d2_hum_pts + d2_dur_pts), 1)
        if has_heat_evidence
        else None
    )
    heat_anomaly_detected = bool(
        has_heat_evidence and (effective_heat >= 38.0 or (heat_surge and effective_heat >= 33.0))
    )
    heat_domain_factors = [
        {
            "factor": "Ambient & Apparent Heat Index",
            "current_value": (
                f"{num_temp:.1f}°C (Feels like {num_apparent:.1f}°C)"
                if has_heat_evidence
                else "Insufficient temperature readings"
            ),
            "baseline_value": f"Median {base_temp:.1f}°C",
            "points": d2_temp_pts if has_heat_evidence else 0.0,
            "explanation": "Evaluates Steadman apparent temperature against acute thermal stress bands.",
        },
        {
            "factor": "Thermal Anomaly / Surge",
            "current_value": f"ΔT {temp_delta:+.1f}°C (z={heat_z:+.1f}σ)",
            "baseline_value": "Historical seasonal median",
            "points": d2_trend_pts if has_heat_evidence else 0.0,
            "explanation": "Flags rapid temperature climb or >2.2σ positive deviation.",
        },
        {
            "factor": "Heat Duration & Forecast Persistence",
            "current_value": f"{elevated_heat_hours}h elevated (>=34°C)",
            "baseline_value": "< 3 consecutive hot hours",
            "points": d2_dur_pts if has_heat_evidence else 0.0,
            "explanation": "Sustained multi-hour heatwaves compound physiological thermal load.",
        },
        {
            "factor": "Humidity Heat Amplification",
            "current_value": f"RH {eff_hum:.0f}%",
            "baseline_value": f"Median {baselines['humidity_pct']:.0f}%",
            "points": d2_hum_pts if has_heat_evidence else 0.0,
            "explanation": "High relative humidity impairs evaporative cooling during elevated temperatures.",
        },
    ]

    # --- Domain 3: Fire & Smoke Risk (0 - 100) ---
    d3_firms_pts = 0.0
    if fires:
        near_fires = [f for f in fires if (f.get("distance_km") or 99) <= 25.0]
        max_frp = max((float(f.get("frp_mw") or 5.0) for f in fires), default=0.0)
        d3_firms_pts = round(min(45.0, len(fires) * 12.0 + len(near_fires) * 10.0 + min(15.0, max_frp * 0.4)), 1)

    fire_reports = [
        r for r in nearby_reports if r.category in ("waste_burning", "smoke")
    ]
    d3_rep_pts = 0.0
    for r in fire_reports:
        mult = 1.0 if r.verification_status == "verified" else 0.45
        d3_rep_pts += {"critical": 22.0, "high": 16.0, "moderate": 10.0, "low": 5.0}.get(r.severity, 8.0) * mult
    d3_rep_pts = round(min(30.0, d3_rep_pts), 1)

    pm_ratio = num_pm25 / max(num_pm10, 1.0)
    d3_smoke_pts = 0.0
    if has_air_evidence:
        if eff_co >= 2.0:
            d3_smoke_pts += min(12.0, (eff_co - 1.5) * 4.0)
        if num_pm25 >= 50.0 and pm_ratio >= 0.52:
            d3_smoke_pts += min(13.0, (num_pm25 - 40.0) * 0.14)
    d3_smoke_pts = round(min(25.0, d3_smoke_pts), 1)

    fire_domain_score: Optional[float] = (
        round(min(100.0, d3_firms_pts + d3_rep_pts + d3_smoke_pts), 1)
        if has_fire_evidence
        else None
    )
    fire_domain_factors = [
        {
            "factor": "Satellite Fire Hotspots (NASA FIRMS)",
            "current_value": f"{len(fires)} detection(s) within 55 km",
            "baseline_value": "0 thermal anomalies",
            "points": d3_firms_pts,
            "explanation": "Weighted by proximity & FRP (MW). Thermal detections indicate heat/fire activity and do not independently confirm waste burning.",
        },
        {
            "factor": "Waste Burning & Smoke Reports",
            "current_value": f"{len(fire_reports)} report(s) within 15 km",
            "baseline_value": "0 smoke incidents",
            "points": d3_rep_pts,
            "explanation": "Verified local burning/smoke incidents carry full weight; unverified reports remain provisional.",
        },
        {
            "factor": "Combustion Signature (CO & Fine PM Ratio)",
            "current_value": f"CO {eff_co:.2f} mg/m³ | PM2.5/PM10 {pm_ratio:.2f}",
            "baseline_value": "CO < 1.0 mg/m³",
            "points": d3_smoke_pts,
            "explanation": "Elevated CO and high fine-to-coarse PM ratio characterize combustion smoke plumes.",
        },
    ]

    # --- Domain 4: Water Stagnation Risk (0 - 100) [SEPARATE ENGINE] ---
    stagnant_reports = [r for r in nearby_reports if r.category == "stagnant_water"]
    d4_rep_pts = 0.0
    for r in stagnant_reports:
        mult = 1.0 if r.verification_status == "verified" else 0.55
        d4_rep_pts += {"critical": 38.0, "high": 28.0, "moderate": 18.0, "low": 10.0}.get(r.severity, 12.0) * mult
    d4_rep_pts = round(min(55.0, d4_rep_pts), 1)

    d4_hum_pts = round(
        22.0 if (eff_hum >= 82.0 and (eff_precip_24h >= 5.0 or stagnant_reports)) else (10.0 if eff_hum >= 80.0 else 0.0),
        1,
    )
    d4_ponding_pts = round(
        min(23.0, eff_precip_24h * 0.45 if eff_precip_24h >= 4.0 else 0.0)
        + (5.0 if (eff_wind < 6.0 and eff_precip_24h >= 8.0) else 0.0),
        1,
    )
    stagnation_domain_score: Optional[float] = (
        round(min(100.0, d4_rep_pts + d4_hum_pts + d4_ponding_pts), 1)
        if has_water_evidence
        else None
    )
    stagnation_domain_factors = [
        {
            "factor": "Reported Stagnant Water & Blocked Drains",
            "current_value": f"{len(stagnant_reports)} report(s) within 15 km",
            "baseline_value": "0 stagnant water locations",
            "points": d4_rep_pts,
            "explanation": "Community/inspection reports of standing stormwater or clogged culverts.",
        },
        {
            "factor": "Evaporation Suppression (High Humidity)",
            "current_value": f"RH {eff_hum:.0f}%",
            "baseline_value": "RH < 78%",
            "points": d4_hum_pts,
            "explanation": "Saturated air reduces evaporation rate and prolongs vector-breeding puddles.",
        },
        {
            "factor": "Low-Wind Residual Rain Ponding",
            "current_value": f"24h rain {eff_precip_24h:.1f} mm | Wind {eff_wind:.1f} km/h",
            "baseline_value": "< 4 mm/24h",
            "points": d4_ponding_pts,
            "explanation": "Recent rainfall without strong convective drying leaves pooled surface water.",
        },
    ]

    # --- Domain 5: Flood-Related Environmental Risk (0 - 100) [SEPARATE ENGINE] ---
    flood_reports = [r for r in nearby_reports if r.category == "flooding"]
    d5_acute_rain = round(min(30.0, eff_precip_now * 3.0 + eff_precip_24h * 0.45), 1)
    d5_fcst_rain = round(min(25.0, eff_precip_fcst * 0.45), 1)
    d5_rep_pts = 0.0
    for r in flood_reports:
        mult = 1.0 if r.verification_status == "verified" else 0.5
        d5_rep_pts += {"critical": 35.0, "high": 26.0, "moderate": 16.0, "low": 8.0}.get(r.severity, 14.0) * mult
    d5_rep_pts = round(min(35.0, d5_rep_pts), 1)
    is_storm_cond = bool(weather_condition and any(k in weather_condition.lower() for k in ("heavy rain", "thunderstorm", "downpour")))
    d5_storm_pts = 10.0 if is_storm_cond else 0.0

    flood_domain_score: Optional[float] = (
        round(min(100.0, d5_acute_rain + d5_fcst_rain + d5_rep_pts + d5_storm_pts), 1)
        if has_water_evidence
        else None
    )
    flood_domain_factors = [
        {
            "factor": "Observed Rainfall Intensity & 24h Accumulation",
            "current_value": f"{eff_precip_now:.1f} mm/h | {eff_precip_24h:.1f} mm/24h",
            "baseline_value": "< 10 mm/24h",
            "points": d5_acute_rain,
            "explanation": "Acute rainfall rate and 24-hour accumulation driving urban surface runoff.",
        },
        {
            "factor": "Forecast Incoming Precipitation (Next 24h)",
            "current_value": f"{eff_precip_fcst:.1f} mm expected",
            "baseline_value": "< 15 mm forecast",
            "points": d5_fcst_rain,
            "explanation": "Anticipated rainfall loading already-saturated local drainage basins.",
        },
        {
            "factor": "Citizen Flood Reports & Weather Warnings",
            "current_value": f"{len(flood_reports)} flood report(s) | {weather_condition or 'Normal weather'}",
            "baseline_value": "0 flood reports",
            "points": round(d5_rep_pts + d5_storm_pts, 1),
            "explanation": "Field flooding reports and severe thunderstorm/heavy-rain meteorological states.",
        },
    ]

    domain_assessments = {
        "air_pollution": {
            "domain": "air_pollution",
            "title": "Air Pollution Risk",
            "score": air_domain_score,
            "category": _categorize_risk(air_domain_score) if air_domain_score is not None else "INSUFFICIENT_DATA",
            "insufficient_evidence": not has_air_evidence,
            "primary_driver": (
                max(air_domain_factors, key=lambda x: x["points"])["factor"]
                if has_air_evidence
                else "Insufficient particulate measurements"
            ),
            "factors": air_domain_factors,
            "data_quality_note": f"Quality {q_score:.0f}/100 • {freshness['label']}",
        },
        "extreme_heat": {
            "domain": "extreme_heat",
            "title": "Extreme Heat Risk",
            "score": heat_domain_score,
            "category": _categorize_risk(heat_domain_score) if heat_domain_score is not None else "INSUFFICIENT_DATA",
            "insufficient_evidence": not has_heat_evidence,
            "primary_driver": (
                max(heat_domain_factors, key=lambda x: x["points"])["factor"]
                if has_heat_evidence
                else "Insufficient temperature readings"
            ),
            "factors": heat_domain_factors,
            "data_quality_note": f"Quality {q_score:.0f}/100 • {freshness['label']}",
        },
        "fire_smoke": {
            "domain": "fire_smoke",
            "title": "Fire & Smoke Risk",
            "score": fire_domain_score,
            "category": _categorize_risk(fire_domain_score) if fire_domain_score is not None else "INSUFFICIENT_DATA",
            "insufficient_evidence": not has_fire_evidence,
            "primary_driver": (
                max(fire_domain_factors, key=lambda x: x["points"])["factor"]
                if has_fire_evidence
                else "No fire or smoke evidence"
            ),
            "factors": fire_domain_factors,
            "data_quality_note": (
                f"{len(fires)} FIRMS hotspot(s), {len(fire_reports)} smoke/burning report(s)"
            ),
        },
        "water_stagnation": {
            "domain": "water_stagnation",
            "title": "Water Stagnation Risk",
            "score": stagnation_domain_score,
            "category": _categorize_risk(stagnation_domain_score) if stagnation_domain_score is not None else "INSUFFICIENT_DATA",
            "insufficient_evidence": not has_water_evidence,
            "primary_driver": (
                max(stagnation_domain_factors, key=lambda x: x["points"])["factor"]
                if has_water_evidence
                else "Insufficient humidity/rain telemetry"
            ),
            "factors": stagnation_domain_factors,
            "data_quality_note": f"{len(stagnant_reports)} stagnant report(s) • RH {eff_hum:.0f}%",
        },
        "flood_risk": {
            "domain": "flood_risk",
            "title": "Flood Hazard Risk",
            "score": flood_domain_score,
            "category": _categorize_risk(flood_domain_score) if flood_domain_score is not None else "INSUFFICIENT_DATA",
            "insufficient_evidence": not has_water_evidence,
            "primary_driver": (
                max(flood_domain_factors, key=lambda x: x["points"])["factor"]
                if has_water_evidence
                else "Insufficient precipitation telemetry"
            ),
            "factors": flood_domain_factors,
            "data_quality_note": f"24h {eff_precip_24h:.1f} mm • Fcst {eff_precip_fcst:.1f} mm • {len(flood_reports)} report(s)",
        },
    }

    valid_domain_scores = sorted(
        [d["score"] for d in domain_assessments.values() if d["score"] is not None],
        reverse=True,
    )
    top_max = valid_domain_scores[0]
    top2_mean = (
        (valid_domain_scores[0] + valid_domain_scores[1]) / 2.0
        if len(valid_domain_scores) >= 2
        else top_max
    )
    heuristic_score = round(min(100.0, 0.72 * top_max + 0.28 * top2_mean), 1)
    heuristic_category = _categorize_risk(heuristic_score)

    # Top-level factor summary across all 5 domains
    factors: List[Dict[str, Any]] = [
        {
            "factor": "Air Pollution Domain",
            "severity": (domain_assessments["air_pollution"]["category"]).lower(),
            "current_value": f"AQI {num_aqi:.0f} | PM2.5 {num_pm25:.1f} µg/m³",
            "baseline_value": f"Median AQI {base_aqi:.0f}",
            "contribution_points": round((air_domain_score or 0.0) * 0.35, 1),
            "explanation": air_domain_factors[0]["explanation"],
        },
        {
            "factor": "Extreme Heat Domain",
            "severity": (domain_assessments["extreme_heat"]["category"]).lower(),
            "current_value": f"{num_temp:.1f}°C (Feels {num_apparent:.1f}°C)",
            "baseline_value": f"Median {base_temp:.1f}°C",
            "contribution_points": round((heat_domain_score or 0.0) * 0.22, 1),
            "explanation": heat_domain_factors[0]["explanation"],
        },
        {
            "factor": "Fire & Smoke Domain",
            "severity": (domain_assessments["fire_smoke"]["category"]).lower(),
            "current_value": f"{len(fires)} FIRMS | {len(fire_reports)} reports",
            "baseline_value": "0 fires / smoke",
            "contribution_points": round((fire_domain_score or 0.0) * 0.18, 1),
            "explanation": fire_domain_factors[0]["explanation"],
        },
        {
            "factor": "Water Stagnation Domain",
            "severity": (domain_assessments["water_stagnation"]["category"]).lower(),
            "current_value": f"{len(stagnant_reports)} stagnant reports | RH {eff_hum:.0f}%",
            "baseline_value": "0 stagnant reports",
            "contribution_points": round((stagnation_domain_score or 0.0) * 0.12, 1),
            "explanation": stagnation_domain_factors[0]["explanation"],
        },
        {
            "factor": "Flood Hazard Domain",
            "severity": (domain_assessments["flood_risk"]["category"]).lower(),
            "current_value": f"{eff_precip_24h:.1f} mm 24h | {eff_precip_fcst:.1f} mm fcst",
            "baseline_value": "< 10 mm/24h",
            "contribution_points": round((flood_domain_score or 0.0) * 0.13, 1),
            "explanation": flood_domain_factors[0]["explanation"],
        },
    ]

    # ==========================================================================
    # PART B: EXPERIMENTAL ISOLATION FOREST PIPELINE + PERSISTENCE CHECK
    # ==========================================================================
    scope = _scope_key(is_simulated, demo_scenario)
    bundle = None
    if training_count >= MIN_TRAINING_SAMPLES:
        try:
            bundle = get_or_train_bundle(
                records=clean_baseline_records,
                scope_key=scope,
                force_retrain=False,
                persist_artifact=True,
            )
        except Exception:
            bundle = None

    current_obs = {
        "aqi": num_aqi,
        "pm25": num_pm25,
        "pm10": num_pm10,
        "temperature_c": num_temp,
        "humidity_pct": eff_hum,
        "wind_speed_kmh": eff_wind,
        "apparent_temp_c": num_apparent,
    }
    prev_obs = clean_baseline_records[-1] if clean_baseline_records else None

    if bundle is not None:
        experimental_ml_output = score_observation_with_bundle(bundle, current_obs, prev_obs)
        persistence_info = check_anomaly_persistence(
            bundle, clean_baseline_records, current_obs
        )
        experimental_ml_output["persistence"] = persistence_info
        experimental_ml_output["quality_filter"] = quality_filter_stats
        if include_evaluation:
            experimental_ml_output["evaluation"] = evaluate_unsupervised_pipeline(
                clean_baseline_records, bundle, random_state=settings.ml_random_state
            )
        ml_trained = True
        ml_anomaly_detected = bool(experimental_ml_output["anomaly_flag"])
        iso_decision_score = experimental_ml_output["raw_decision_score"]
        experimental_ml_score = experimental_ml_output["normalized_anomaly_risk"]
        model_mode = "experimental_isolation_forest_hybrid"
        model_status = (
            f"Experimental Isolation Forest ({bundle.model_version}, {training_count} "
            f"quality-filtered {'simulated' if is_simulated else 'field'} samples)"
        )
    else:
        experimental_ml_output = {
            "is_experimental": True,
            "ml_active": False,
            "algorithm": "Scikit-learn IsolationForest (SimpleImputer + StandardScaler)",
            "model_version": None,
            "dataset_hash": None,
            "random_state": settings.ml_random_state,
            "training_samples": training_count,
            "trained_at": None,
            "anomaly_flag": None,
            "raw_decision_score": None,
            "normalized_anomaly_risk": None,
            "top_deviating_features": [],
            "persistence": {
                "persistence_status": "standby",
                "consecutive_anomalous_steps": 0,
                "window_checked": 0,
                "is_persistent": False,
                "is_transient": False,
                "note": "Isolation Forest standby (< 20 quality-filtered historical samples).",
            },
            "quality_filter": quality_filter_stats,
            "experimental_disclaimer": (
                f"Experimental ML standby: requires >= {MIN_TRAINING_SAMPLES} quality-filtered "
                f"observations ({training_count}/{MIN_TRAINING_SAMPLES} available)."
            ),
        }
        ml_trained = False
        ml_anomaly_detected = False
        iso_decision_score = None
        experimental_ml_score = None
        model_mode = "rules_baseline"
        model_status = (
            f"Experimental ML standby — 4-domain heuristic scoring active "
            f"({training_count}/{MIN_TRAINING_SAMPLES} clean samples)"
        )

    evaluation_disclaimer = (
        "Deterministic 4-domain heuristic risk scores, experimental Isolation Forest anomaly "
        "detection, and future modeled forecast outlook are strictly separated."
    )

    forecast_outlook = _build_forecast_outlook(
        aq_forecast=aq_forecast,
        weather_forecast=weather_forecast,
        current_aqi=num_aqi,
        current_temp=num_temp,
    )

    anomaly_signals: List[str] = []
    if aqi_pm25_spike_detected:
        anomaly_signals.append("Sudden AQI / PM2.5 Spike")
    if heat_anomaly_detected:
        anomaly_signals.append("Heat Stress Anomaly")
    if fires:
        anomaly_signals.append(f"Satellite Fire Detection ({len(fires)})")
    if ml_anomaly_detected:
        p_status = experimental_ml_output["persistence"]["persistence_status"]
        anomaly_signals.append(
            f"Isolation Forest Outlier ({p_status}, decision={iso_decision_score:.3f})"
        )

    anomaly_detected = bool(anomaly_signals)
    anomaly_parts: List[str] = []
    if aqi_pm25_spike_detected:
        anomaly_parts.append(f"AQI/PM2.5 surge (ΔAQI {aqi_delta:+.1f}, ΔPM2.5 {pm25_delta:+.1f})")
    if heat_anomaly_detected:
        anomaly_parts.append(f"Thermal anomaly ({num_temp:.1f}°C, feels {num_apparent:.1f}°C)")
    if fires:
        anomaly_parts.append(f"{len(fires)} active FIRMS thermal fire detection(s)")
    if ml_anomaly_detected:
        top_feats = ", ".join(
            f"{d['feature']} ({d['z_score']:+.1f}σ)"
            for d in experimental_ml_output["top_deviating_features"][:3]
        )
        p_note = experimental_ml_output["persistence"]["persistence_status"].replace("_", " ")
        anomaly_parts.append(
            f"ML {p_note}" + (f" [{top_feats}]" if top_feats else "")
        )
    if verified_reports:
        anomaly_parts.append(f"{len(verified_reports)} verified local hazard report(s)")

    anomaly_summary = (
        "; ".join(anomaly_parts)
        if anomaly_parts
        else "No sudden pollution spikes, heat shocks, fire anomalies, or ML outliers detected."
    )

    risk_score = heuristic_score
    risk_category = heuristic_category

    completeness = observed_fields / 6.0
    history_factor = min(1.0, training_count / 24.0)
    evidence_score_val = round(0.45 + 0.35 * completeness + 0.20 * history_factor, 2)
    evidence_tier = (
        "high" if evidence_score_val >= 0.8 else ("moderate" if evidence_score_val >= 0.6 else "low")
    )
    data_quality = (
        "simulated_demo_scenario"
        if is_simulated
        else (quality_info or {}).get("primary_observation_type", "modeled_analysis")
    )

    hazard_categories = [r.category for r in nearby_reports]
    recs = generate_recommendations(
        risk_category=risk_category,
        aqi=num_aqi,
        pm25=num_pm25,
        temperature_c=num_temp,
        apparent_temp_c=num_apparent,
        wind_speed_kmh=eff_wind,
        hazard_categories=hazard_categories,
        precip_24h_mm=eff_precip_24h,
        forecast_precip_24h_mm=eff_precip_fcst,
        firms_fire_count=len(fires),
        is_simulated=is_simulated,
    )
    primary_action = recs[0]["action_text"] if recs else "Continue routine monitoring."

    assessment_id: Optional[int] = None
    generated_alert: Optional[EnvironmentalAlert] = None

    if persist:
        assessment = RiskAssessment(
            station_id=station_id,
            measurement_id=measurement_id,
            location_name=location_name,
            latitude=latitude,
            longitude=longitude,
            risk_score=risk_score,
            risk_category=risk_category,
            anomaly_detected=anomaly_detected,
            anomaly_score=iso_decision_score,
            anomaly_summary=anomaly_summary,
            model_mode=model_mode,
            model_status=model_status,
            training_samples=training_count if is_simulated else real_history_count,
            confidence_score=evidence_score_val,
            data_quality_note=f"Evidence {observed_fields}/6; quality {q_score:.0f}/100 ({freshness['label']})",
            contributing_factors_json=factors,
            domain_scores_json=domain_assessments,
            recommended_action=primary_action,
            is_simulated=is_simulated,
            demo_scenario=demo_scenario,
            assessed_at=assessed_at,
        )
        db.add(assessment)
        db.flush()
        assessment_id = assessment.id

        # Persist structured AnomalyRecord rows when anomalies are detected
        p_status = experimental_ml_output["persistence"]["persistence_status"]
        if aqi_pm25_spike_detected:
            db.add(
                AnomalyRecord(
                    assessment_id=assessment.id,
                    location_name=location_name,
                    latitude=latitude,
                    longitude=longitude,
                    variable_name="pm25",
                    previous_baseline=round(base_pm25, 2),
                    current_reading=round(num_pm25, 2),
                    deviation_value=round(pm25_delta, 2),
                    z_score=round((num_pm25 - baselines["pm25"]) / max(baselines["pm25_std"], 1.0), 2),
                    severity="CRITICAL" if num_pm25 >= 120.0 else "HIGH",
                    detector_type="statistical_threshold_rule",
                    persistence_status=p_status if ml_trained else "rule_triggered",
                    explanation=f"PM2.5 climbed {pm25_delta:+.1f} µg/m³ above trailing median {base_pm25:.1f} µg/m³.",
                    supporting_evidence_json={"aqi": num_aqi, "base_aqi": round(base_aqi, 1), "wind_kmh": eff_wind},
                    is_simulated=is_simulated,
                    demo_scenario=demo_scenario,
                    detected_at=assessed_at,
                )
            )
        if heat_anomaly_detected:
            db.add(
                AnomalyRecord(
                    assessment_id=assessment.id,
                    location_name=location_name,
                    latitude=latitude,
                    longitude=longitude,
                    variable_name="temperature_c",
                    previous_baseline=round(base_temp, 2),
                    current_reading=round(num_temp, 2),
                    deviation_value=round(temp_delta, 2),
                    z_score=round(heat_z, 2),
                    severity="CRITICAL" if effective_heat >= 43.0 else "HIGH",
                    detector_type="thermal_threshold_rule",
                    persistence_status=p_status if ml_trained else "rule_triggered",
                    explanation=f"Temperature {num_temp:.1f}°C (apparent {num_apparent:.1f}°C, sustained {elevated_heat_hours}h).",
                    supporting_evidence_json={"apparent_temp_c": round(num_apparent, 1), "humidity_pct": eff_hum},
                    is_simulated=is_simulated,
                    demo_scenario=demo_scenario,
                    detected_at=assessed_at,
                )
            )
        if ml_anomaly_detected:
            top_feat = (experimental_ml_output.get("top_deviating_features") or [{}])[0]
            db.add(
                AnomalyRecord(
                    assessment_id=assessment.id,
                    location_name=location_name,
                    latitude=latitude,
                    longitude=longitude,
                    variable_name=str(top_feat.get("feature", "multivariate")),
                    previous_baseline=top_feat.get("baseline_mean"),
                    current_reading=top_feat.get("observed"),
                    deviation_value=round(iso_decision_score or 0.0, 4),
                    z_score=top_feat.get("z_score"),
                    severity="HIGH" if experimental_ml_output["persistence"]["is_persistent"] else "MODERATE",
                    detector_type="isolation_forest",
                    persistence_status=p_status,
                    explanation=anomaly_summary,
                    supporting_evidence_json={"raw_decision_score": iso_decision_score, "top_features": experimental_ml_output.get("top_deviating_features")},
                    is_simulated=is_simulated,
                    demo_scenario=demo_scenario,
                    detected_at=assessed_at,
                )
            )

        if is_simulated and demo_scenario:
            db.query(Recommendation).filter(
                Recommendation.is_simulated.is_(True),
                Recommendation.demo_scenario == demo_scenario,
            ).delete(synchronize_session=False)
        for rec in recs:
            db.add(
                Recommendation(
                    assessment_id=assessment.id,
                    target_audience=rec["target_audience"],
                    hazard_type=rec["hazard_type"],
                    priority=rec["priority"],
                    title=rec["title"],
                    action_text=rec["action_text"],
                    advisory_note=rec["advisory_note"],
                    is_active=True,
                    is_simulated=is_simulated,
                    demo_scenario=demo_scenario,
                )
            )

        # Automated Alert Generation covering all 7 Alert Types with Persistence, Expiry & Uncertainty
        repeated_smoke = len(fire_reports) >= 2
        if auto_alert and (
            risk_score >= 50.0
            or (anomaly_detected and risk_score >= 42.0)
            or repeated_smoke
        ):
            if repeated_smoke:
                alert_cat = "repeated_smoke_reports"
                alert_title = f"WARNING: Repeated Localized Smoke / Burning Reports in {location_name}"
                alert_expl = (
                    f"{len(fire_reports)} citizen smoke/waste-burning reports logged within 15 km; "
                    f"PM2.5 {num_pm25:.1f} µg/m³."
                )
            elif fires and (fire_domain_score or 0.0) >= 45.0:
                alert_cat = "nearby_fire_hotspot"
                alert_title = f"WARNING: Nearby Satellite Fire Hotspot Detected Near {location_name}"
                alert_expl = (
                    f"{len(fires)} NASA FIRMS thermal detection(s) within 55 km; PM2.5 {num_pm25:.1f} µg/m³. "
                    "Satellite thermal anomalies indicate heat/fire and require ground inspection to determine source."
                )
            elif (flood_domain_score or 0.0) >= 55.0 or eff_precip_24h >= settings.rain_flood_threshold_mm:
                alert_cat = "flood_warning"
                alert_title = f"WARNING: Flood & Heavy Runoff Hazard in {location_name}"
                alert_expl = (
                    f"Observed rainfall {eff_precip_24h:.1f} mm/24h (forecast {eff_precip_fcst:.1f} mm) "
                    f"with {len(flood_reports)} flood report(s)."
                )
            elif (stagnation_domain_score or 0.0) >= 50.0:
                alert_cat = "water_stagnation_report"
                alert_title = f"WARNING: Localized Water Stagnation Risk in {location_name}"
                alert_expl = (
                    f"{len(stagnant_reports)} stagnant water report(s) under RH {eff_hum:.0f}%."
                )
            elif (heat_domain_score or 0.0) >= (air_domain_score or 0.0) and (
                (heat_domain_score or 0.0) >= 55.0 or effective_heat >= settings.heat_alert_threshold_c
            ):
                alert_cat = "extreme_heat"
                alert_title = f"WARNING: Extreme Heat Stress Detected in {location_name}"
                alert_expl = (
                    f"Ambient {num_temp:.1f}°C (apparent {num_apparent:.1f}°C, {elevated_heat_hours}h elevated). "
                    f"{anomaly_summary}."
                )
            elif num_pm25 >= settings.pm25_alert_threshold or num_pm10 >= settings.pm10_alert_threshold:
                alert_cat = "unusual_pm_levels"
                alert_title = f"WARNING: Elevated Particulate Levels (PM2.5/PM10) in {location_name}"
                alert_expl = (
                    f"PM2.5 {num_pm25:.1f} µg/m³ / PM10 {num_pm10:.1f} µg/m³ exceed configured thresholds "
                    f"({settings.pm25_alert_threshold}/{settings.pm10_alert_threshold} µg/m³)."
                )
            else:
                alert_cat = "air_quality_spike"
                alert_title = f"WARNING: Sudden Air Pollution Spike Detected in {location_name}"
                alert_expl = (
                    f"US AQI {num_aqi:.0f} (PM2.5 {num_pm25:.1f} µg/m³). {anomaly_summary}."
                )

            # Determine verification status and uncertainty transparently
            uncertainty_reasons: List[str] = []
            if freshness.get("is_stale"):
                uncertainty_reasons.append(f"Underlying telemetry is stale ({freshness.get('label')}).")
            if not is_simulated and not (quality_info or {}).get("has_physical_station"):
                uncertainty_reasons.append("Derived from modeled atmospheric data without nearby physical station confirmation.")
            if experimental_ml_output["persistence"]["is_transient"] and not aqi_pm25_spike_detected and not heat_anomaly_detected:
                uncertainty_reasons.append("Single-point ML outlier pending consecutive persistence check.")
            if pending_reports and not verified_reports and not fires:
                uncertainty_reasons.append("Triggered with unverified citizen reports awaiting moderation.")

            is_uncertain = bool(uncertainty_reasons)
            uncertainty_note = " ".join(uncertainty_reasons) if uncertainty_reasons else None
            alert_ver_status = (
                "verified_sensor"
                if ((quality_info or {}).get("has_physical_station") or (verified_reports and not is_uncertain))
                else ("corroborated" if (verified_reports or experimental_ml_output["persistence"]["is_persistent"]) else "unverified_preliminary")
            )

            cooldown_cutoff = assessed_at - timedelta(minutes=settings.alert_cooldown_minutes)
            candidate_alerts = (
                db.query(EnvironmentalAlert)
                .filter(
                    EnvironmentalAlert.category == alert_cat,
                    EnvironmentalAlert.is_simulated.is_(is_simulated),
                    EnvironmentalAlert.demo_scenario == demo_scenario,
                    EnvironmentalAlert.detected_at >= cooldown_cutoff,
                )
                .all()
            )
            duplicate_exists = any(
                a.status == "active"
                or (
                    a.latitude is not None
                    and a.longitude is not None
                    and haversine_km(latitude, longitude, a.latitude, a.longitude) <= 15.0
                )
                for a in candidate_alerts
            )

            if not duplicate_exists:
                generated_alert = EnvironmentalAlert(
                    assessment_id=assessment.id,
                    title=(
                        f"[DEMO] {alert_title}"
                        if is_simulated
                        else (f"[UNCERTAIN] {alert_title}" if is_uncertain else alert_title)
                    ),
                    location_name=location_name,
                    latitude=latitude,
                    longitude=longitude,
                    severity=risk_category if risk_category in ("HIGH", "CRITICAL") else "HIGH",
                    category=alert_cat,
                    explanation=alert_expl,
                    recommended_action=primary_action,
                    status="active",
                    source_type=(
                        "ai_anomaly_engine" if anomaly_detected else "automated_threshold"
                    ),
                    verification_status=alert_ver_status,
                    expires_at=assessed_at + timedelta(hours=settings.alert_expiry_hours),
                    is_uncertain=is_uncertain,
                    uncertainty_reason=uncertainty_note,
                    is_simulated=is_simulated,
                    demo_scenario=demo_scenario,
                    detected_at=assessed_at,
                )
                db.add(generated_alert)

        db.commit()
        if generated_alert is not None:
            db.refresh(generated_alert)

    evidence_quality_obj = {
        "score": round(evidence_score_val * 100.0, 1),
        "tier": evidence_tier,
        "data_quality_score": q_score,
        "is_statistically_calibrated": False,
        "heuristic_only": True,
        "observed_fields": f"{observed_fields}/6",
        "data_quality": data_quality,
        "freshness": freshness,
        "historical_depth": training_count,
        "missing_fields": (quality_info or {}).get("missing_fields", []),
        "methodology_note": (
            "Heuristic evidence & telemetry completeness indicator (NOT a statistically calibrated "
            "probability or environmental risk score)."
        ),
    }

    return {
        "id": assessment_id,
        "location_name": location_name,
        "latitude": latitude,
        "longitude": longitude,
        "risk_score": risk_score,
        "risk_category": risk_category,
        "insufficient_evidence": False,
        "insufficiency_reason": None,
        "heuristic_score": heuristic_score,
        "experimental_ml_score": experimental_ml_score,
        "domain_assessments": domain_assessments,
        "heuristic_assessment": {
            "heuristic_score": heuristic_score,
            "heuristic_category": heuristic_category,
            "aqi_pm25_spike_detected": aqi_pm25_spike_detected,
            "heat_anomaly_detected": heat_anomaly_detected,
            "insufficient_evidence": False,
            "score_basis": "5-domain composite (Air Pollution, Extreme Heat, Fire/Smoke, Water Stagnation, Flood Hazard)",
        },
        "experimental_ml_output": experimental_ml_output,
        "forecast_outlook": forecast_outlook,
        "aqi_pm25_spike_detected": aqi_pm25_spike_detected,
        "heat_anomaly_detected": heat_anomaly_detected,
        "ml_anomaly_detected": ml_anomaly_detected,
        "anomaly_detected": anomaly_detected,
        "anomaly_signals": anomaly_signals,
        "anomaly_score": iso_decision_score,
        "anomaly_summary": anomaly_summary,
        "model_mode": model_mode,
        "model_status": model_status,
        "ml_trained": ml_trained,
        "training_samples": training_count if is_simulated else real_history_count,
        "evaluation_disclaimer": evaluation_disclaimer,
        "evidence_quality": evidence_quality_obj,
        "confidence": {
            "level": evidence_tier,
            "score": evidence_score_val,
            "is_statistically_calibrated": False,
            "heuristic_only": True,
            "observed_fields": f"{observed_fields}/6",
            "data_quality": data_quality,
            "quality_score": q_score,
            "freshness": freshness,
            "historical_depth": training_count,
        },
        "contributing_factors": factors,
        "recommended_action": primary_action,
        "recommendations": recs,
        "generated_alert": generated_alert,
        "is_simulated": is_simulated,
        "assessed_at": assessed_at,
    }
