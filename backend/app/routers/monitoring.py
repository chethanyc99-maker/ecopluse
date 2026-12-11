"""Routes for health, dashboard, live monitoring, CPCB NAQI, risk map, recommendations, and demo mode."""

from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, or_, text
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.pipeline import FEATURE_NAMES
from ..ml.risk_engine import MIN_TRAINING_SAMPLES, evaluate_environmental_risk
from ..models import (
    AnomalyRecord,
    EnvironmentalAlert,
    EnvironmentalMeasurement,
    HazardReport,
    MonitoringStation,
    Recommendation,
    RiskAssessment,
)
from ..schemas import (
    AlertOut,
    CPCBComputeRequest,
    DemoScenarioSwitchRequest,
    HealthResponse,
    MeasurementOut,
    MonitoringStationOut,
)
from ..security import enforce_read_rate_limit, enforce_write_rate_limit
from ..services.cpcb_aqi import compute_cpcb_aqi
from ..services.demo_service import (
    DEMO_SCENARIOS,
    build_demo_environmental_payload,
    get_active_demo_scenario,
    list_demo_scenarios,
    set_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..services.external_apis import (
    fetch_live_environmental_data,
    fetch_nasa_firms_fires,
    is_nasa_firms_configured,
    persist_live_telemetry,
)
from ..utils import ensure_utc_naive, to_iso_utc, utc_now

router = APIRouter(tags=["Monitoring & Intelligence"])


def _risk_color(level: str) -> str:
    lvl = level.upper()
    if lvl in ("HIGH", "CRITICAL"):
        return "red"
    if lvl == "MODERATE":
        return "yellow"
    return "green"


def _serialize_risk_payload(risk: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
    """Convert any ORM EnvironmentalAlert inside risk_assessment into JSON-safe dict."""
    if not isinstance(risk, dict):
        return risk
    out = dict(risk)
    gen_alert = out.get("generated_alert")
    if gen_alert is not None and not isinstance(gen_alert, dict):
        out["generated_alert"] = AlertOut.model_validate(gen_alert).model_dump(mode="json")
    return out


def _aqi_risk_level(aqi: Optional[float], pm25: Optional[float], temp: Optional[float]) -> str:
    if (
        (aqi is not None and aqi >= 150)
        or (pm25 is not None and pm25 >= 55.5)
        or (temp is not None and temp >= 40.0)
    ):
        return "HIGH"
    if (
        (aqi is not None and aqi >= 75)
        or (pm25 is not None and pm25 >= 25.0)
        or (temp is not None and temp >= 34.0)
    ):
        return "MODERATE"
    return "LOW"


def _severity_to_risk_level(sev: str) -> str:
    mapping = {
        "critical": "CRITICAL",
        "high": "HIGH",
        "moderate": "MODERATE",
        "low": "LOW",
    }
    return mapping.get(sev.lower(), "MODERATE")


def _time_window_cutoff(time_window: str) -> Optional[datetime]:
    now = utc_now()
    if time_window == "1h":
        return now - timedelta(hours=1)
    if time_window == "24h":
        return now - timedelta(hours=24)
    if time_window == "7d":
        return now - timedelta(days=7)
    return None


@router.get("/health", response_model=HealthResponse)
def get_health(db: Session = Depends(get_db)) -> HealthResponse:
    """System health, SQLite status, AI/ML readiness, and external API configuration state."""
    settings = get_settings()
    db_ok = False
    real_samples = 0
    try:
        db.execute(text("SELECT 1"))
        db_ok = True
        real_samples = (
            db.query(EnvironmentalMeasurement.id)
            .filter(EnvironmentalMeasurement.is_simulated.is_(False))
            .count()
        )
    except Exception:
        db_ok = False

    ml_ready = real_samples >= MIN_TRAINING_SAMPLES
    return HealthResponse(
        status="healthy" if db_ok else "degraded",
        app_name=settings.app_name,
        environment=settings.app_env,
        database_connected=db_ok,
        ml_engine={
            "algorithm": "Scikit-learn IsolationForest + 4-Domain Heuristic Rules",
            "mode": "experimental_isolation_forest_hybrid" if ml_ready else "rules_baseline",
            "ml_trained": ml_ready,
            "real_historical_samples": real_samples,
            "min_samples_required": MIN_TRAINING_SAMPLES,
            "feature_count": len(FEATURE_NAMES),
            "random_state": settings.ml_random_state,
            "reproducible_pipeline": True,
            "note": (
                "Experimental unsupervised anomaly detector reported separately from deterministic heuristic scores."
            ),
        },
        external_apis={
            "open_meteo_weather": {"configured": True, "url": settings.open_meteo_weather_url},
            "open_meteo_air_quality": {
                "configured": True,
                "url": settings.open_meteo_air_quality_url,
            },
            "openaq_v3": {
                "configured": bool(settings.openaq_api_key),
                "requires_key": True,
                "status": "key_present" if settings.openaq_api_key else "unconfigured",
            },
            "cpcb_data_gov_in": {
                "configured": bool(settings.data_gov_in_api_key),
                "requires_key": True,
                "status": "key_present" if settings.data_gov_in_api_key else "unconfigured",
            },
            "nasa_firms": {
                "configured": is_nasa_firms_configured(),
                "requires_key": True,
                "source": settings.nasa_firms_source,
                "status": "key_present" if is_nasa_firms_configured() else "unconfigured",
            },
        },
        timestamp=utc_now(),
    )


@router.post("/aqi/cpcb", dependencies=[Depends(enforce_read_rate_limit)])
def calculate_cpcb_naqi(payload: CPCBComputeRequest) -> Dict[str, Any]:
    """Compute official CPCB National AQI sub-indices and validity check."""
    averages = {
        "pm25": payload.pm25,
        "pm10": payload.pm10,
        "no2": payload.no2,
        "so2": payload.so2,
        "co": payload.co,
        "o3": payload.o3,
        "nh3": payload.nh3,
        "pb": payload.pb,
    }
    return compute_cpcb_aqi(
        pollutant_averages=averages,
        sample_counts=payload.sample_counts,
        require_averaging_completeness=payload.require_averaging_completeness,
    )


@router.get("/environmental-data", dependencies=[Depends(enforce_read_rate_limit)])
async def get_environmental_data(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    location: Optional[str] = Query(default=None, max_length=160),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Fetch live Open-Meteo/OpenAQ/CPCB/FIRMS telemetry or explicitly labeled Demo telemetry."""
    settings = get_settings()
    target_lat = lat if lat is not None else settings.default_latitude
    target_lon = lon if lon is not None else settings.default_longitude
    target_loc = (location or settings.default_location_name).strip()

    if mode == "demo":
        chosen_scenario = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        sync_demo_scenario_records(db, chosen_scenario, target_loc, target_lat, target_lon)
        return build_demo_environmental_payload(chosen_scenario, target_loc, target_lat, target_lon)

    telemetry = await fetch_live_environmental_data(
        lat=target_lat, lon=target_lon, location_name=target_loc, force_refresh=refresh
    )
    if telemetry.get("status") == "available":
        try:
            persist_live_telemetry(db, target_loc, target_lat, target_lon, telemetry)
        except Exception:
            db.rollback()
    return telemetry


@router.get("/firms", dependencies=[Depends(enforce_read_rate_limit)])
async def get_nasa_firms_detections(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    west: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    south: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    east: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    north: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    day_range: int = Query(default=2, ge=1, le=5),
    location: Optional[str] = Query(default=None, max_length=160),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
) -> Dict[str, Any]:
    """Retrieve NASA FIRMS satellite thermal detections for a bounding box or location without exposing API keys."""
    settings = get_settings()
    bbox_parts = (west, south, east, north)
    has_any_bbox = any(v is not None for v in bbox_parts)
    has_all_bbox = all(v is not None for v in bbox_parts)
    if has_any_bbox and not has_all_bbox:
        raise HTTPException(
            status_code=400,
            detail="Provide all four bounding box parameters: west, south, east, north.",
        )
    if has_all_bbox and (west >= east or south >= north):
        raise HTTPException(
            status_code=400,
            detail="Invalid bounding box: ensure west < east and south < north.",
        )

    target_lat = (
        lat
        if lat is not None
        else (round((south + north) / 2.0, 4) if has_all_bbox else settings.default_latitude)
    )
    target_lon = (
        lon
        if lon is not None
        else (round((west + east) / 2.0, 4) if has_all_bbox else settings.default_longitude)
    )
    target_loc = (location or settings.default_location_name).strip()

    if mode == "demo":
        chosen_scenario = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        demo_payload = build_demo_environmental_payload(
            chosen_scenario, target_loc, target_lat, target_lon
        )
        demo_firms = dict(demo_payload.get("firms") or {})
        demo_firms.setdefault(
            "bbox",
            {
                "west": west if has_all_bbox else round(max(-180.0, target_lon - 0.45), 4),
                "south": south if has_all_bbox else round(max(-90.0, target_lat - 0.45), 4),
                "east": east if has_all_bbox else round(min(180.0, target_lon + 0.45), 4),
                "north": north if has_all_bbox else round(min(90.0, target_lat + 0.45), 4),
            },
        )
        demo_firms.setdefault("day_range", day_range)
        demo_firms.setdefault(
            "limitations",
            "SIMULATED DEMO DATA: Synthetic thermal hotspots for demonstration only.",
        )
        demo_firms["mode"] = "demo"
        demo_firms["scenario"] = chosen_scenario
        demo_firms["location_name"] = target_loc
        demo_firms["latitude"] = target_lat
        demo_firms["longitude"] = target_lon
        return demo_firms

    result = await fetch_nasa_firms_fires(
        lat=target_lat,
        lon=target_lon,
        west=west,
        south=south,
        east=east,
        north=north,
        day_range=day_range,
    )
    result["mode"] = "live"
    result["location_name"] = target_loc
    result["latitude"] = target_lat
    result["longitude"] = target_lon
    return result


@router.get("/dashboard", dependencies=[Depends(enforce_read_rate_limit)])
async def get_dashboard(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    location: Optional[str] = Query(default=None, max_length=160),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Unified overview dashboard payload with 4-domain risk, CPCB NAQI, freshness, and forecasts."""
    settings = get_settings()
    target_lat = lat if lat is not None else settings.default_latitude
    target_lon = lon if lon is not None else settings.default_longitude
    target_loc = (location or settings.default_location_name).strip()
    is_demo = mode == "demo"
    chosen_scenario = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    persisted_measurement: Optional[EnvironmentalMeasurement] = None
    if is_demo:
        synced = sync_demo_scenario_records(
            db, chosen_scenario or "normal", target_loc, target_lat, target_lon
        )
        persisted_measurement = synced.get("latest_measurement")
        telemetry = build_demo_environmental_payload(
            chosen_scenario or "normal", target_loc, target_lat, target_lon
        )
    else:
        telemetry = await fetch_live_environmental_data(
            lat=target_lat, lon=target_lon, location_name=target_loc, force_refresh=refresh
        )
        if telemetry.get("status") == "available":
            try:
                persisted_measurement = persist_live_telemetry(
                    db, target_loc, target_lat, target_lon, telemetry
                )
            except Exception:
                db.rollback()

    summary = telemetry.get("summary") or {}
    aq_obj = telemetry.get("air_quality") or {}
    w_obj = telemetry.get("weather") or {}
    firms_obj = telemetry.get("firms") or {}
    openaq_obj = telemetry.get("openaq") or {}
    cpcb_obj = telemetry.get("cpcb") or {}
    quality_info = telemetry.get("quality") or {}
    cpcb_naqi = telemetry.get("cpcb_naqi")

    has_telemetry = telemetry.get("status") in ("available", "simulated") and (
        summary.get("aqi") is not None
        or summary.get("pm25") is not None
        or summary.get("temperature_c") is not None
    )

    risk_assessment: Dict[str, Any] = evaluate_environmental_risk(
        db=db,
        location_name=target_loc,
        latitude=target_lat,
        longitude=target_lon,
        aqi=summary.get("aqi"),
        pm25=summary.get("pm25"),
        pm10=summary.get("pm10"),
        temperature_c=summary.get("temperature_c"),
        humidity_pct=summary.get("humidity_pct"),
        wind_speed_kmh=summary.get("wind_speed_kmh"),
        wind_direction_deg=summary.get("wind_direction_deg"),
        apparent_temp_c=summary.get("apparent_temp_c"),
        co_mg_m3=summary.get("co_mg_m3"),
        precipitation_mm=summary.get("precipitation_mm"),
        precip_24h_mm=summary.get("precip_24h_mm"),
        forecast_precip_24h_mm=summary.get("forecast_precip_24h_mm"),
        weather_condition=summary.get("weather_condition"),
        cpcb_aqi=summary.get("cpcb_aqi"),
        firms_fires=firms_obj.get("fires") or [],
        quality_info=quality_info,
        aq_forecast=aq_obj.get("hourly_forecast") or [],
        weather_forecast=w_obj.get("hourly_forecast") or [],
        is_simulated=is_demo,
        demo_scenario=chosen_scenario,
        measurement_id=persisted_measurement.id if persisted_measurement else None,
        station_id=persisted_measurement.station_id if persisted_measurement else None,
        persist=True,
        auto_alert=True,
    )

    # Observed 24h trend series (falls back to weather timeline if AQ feed alone failed)
    aq_hist = aq_obj.get("hourly_history") or []
    w_hist = w_obj.get("hourly_history") or []
    w_by_ts = {item["timestamp"]: item for item in w_hist}
    trends: List[Dict[str, Any]] = []
    if aq_hist:
        for item in aq_hist[-24:]:
            ts = item.get("timestamp")
            w_item = w_by_ts.get(ts, {})
            trends.append(
                {
                    "timestamp": ts,
                    "aqi": item.get("us_aqi"),
                    "pm25": item.get("pm25"),
                    "pm10": item.get("pm10"),
                    "no2": item.get("no2"),
                    "o3": item.get("o3"),
                    "temperature_c": w_item.get("temperature_c"),
                    "humidity_pct": w_item.get("humidity_pct"),
                    "wind_speed_kmh": w_item.get("wind_speed_kmh"),
                    "precipitation_mm": w_item.get("precipitation_mm"),
                    "observation_type": item.get("observation_type", "modeled_analysis"),
                }
            )
    else:
        for w_item in w_hist[-24:]:
            trends.append(
                {
                    "timestamp": w_item.get("timestamp"),
                    "aqi": None,
                    "pm25": None,
                    "pm10": None,
                    "no2": None,
                    "o3": None,
                    "temperature_c": w_item.get("temperature_c"),
                    "humidity_pct": w_item.get("humidity_pct"),
                    "wind_speed_kmh": w_item.get("wind_speed_kmh"),
                    "precipitation_mm": w_item.get("precipitation_mm"),
                    "observation_type": w_item.get("observation_type", "modeled_analysis"),
                }
            )

    # Forecast vs Observed Comparison Timeline (last 12 observed hours + next 12 forecast hours)
    aq_fcst = aq_obj.get("hourly_forecast") or []
    w_fcst = w_obj.get("hourly_forecast") or []
    w_fcst_by_ts = {item["timestamp"]: item for item in w_fcst}
    forecast_vs_observed: List[Dict[str, Any]] = []
    if aq_hist or aq_fcst:
        for item in aq_hist[-12:]:
            ts = item.get("timestamp")
            w_item = w_by_ts.get(ts, {})
            forecast_vs_observed.append(
                {
                    "timestamp": ts,
                    "observed_aqi": item.get("us_aqi"),
                    "forecast_aqi": None,
                    "observed_pm25": item.get("pm25"),
                    "forecast_pm25": None,
                    "observed_temp_c": w_item.get("temperature_c"),
                    "forecast_temp_c": None,
                    "segment": "observed",
                }
            )
        if aq_hist and aq_fcst:
            last_obs = aq_hist[-1]
            last_w = w_by_ts.get(last_obs.get("timestamp"), {})
            forecast_vs_observed[-1]["forecast_aqi"] = last_obs.get("us_aqi")
            forecast_vs_observed[-1]["forecast_pm25"] = last_obs.get("pm25")
            forecast_vs_observed[-1]["forecast_temp_c"] = last_w.get("temperature_c")
        for item in aq_fcst[:12]:
            ts = item.get("timestamp")
            w_item = w_fcst_by_ts.get(ts, {})
            forecast_vs_observed.append(
                {
                    "timestamp": ts,
                    "observed_aqi": None,
                    "forecast_aqi": item.get("us_aqi"),
                    "observed_pm25": None,
                    "forecast_pm25": item.get("pm25"),
                    "observed_temp_c": None,
                    "forecast_temp_c": w_item.get("temperature_c"),
                    "segment": "forecast",
                }
            )
    elif w_hist or w_fcst:
        for w_item in w_hist[-12:]:
            forecast_vs_observed.append(
                {
                    "timestamp": w_item.get("timestamp"),
                    "observed_aqi": None,
                    "forecast_aqi": None,
                    "observed_pm25": None,
                    "forecast_pm25": None,
                    "observed_temp_c": w_item.get("temperature_c"),
                    "forecast_temp_c": None,
                    "segment": "observed",
                }
            )
        if w_hist and w_fcst:
            forecast_vs_observed[-1]["forecast_temp_c"] = w_hist[-1].get("temperature_c")
        for w_item in w_fcst[:12]:
            forecast_vs_observed.append(
                {
                    "timestamp": w_item.get("timestamp"),
                    "observed_aqi": None,
                    "forecast_aqi": None,
                    "observed_pm25": None,
                    "forecast_pm25": None,
                    "observed_temp_c": None,
                    "forecast_temp_c": w_item.get("temperature_c"),
                    "segment": "forecast",
                }
            )

    # Active alerts & recent hazard reports isolated cleanly by live vs demo
    alert_query = db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.is_simulated.is_(is_demo)
    )
    if is_demo and chosen_scenario:
        alert_query = alert_query.filter(EnvironmentalAlert.demo_scenario == chosen_scenario)
    active_alerts = (
        alert_query.filter(EnvironmentalAlert.status == "active")
        .order_by(EnvironmentalAlert.detected_at.desc())
        .limit(8)
        .all()
    )

    report_query = db.query(HazardReport).filter(HazardReport.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        report_query = report_query.filter(HazardReport.demo_scenario == chosen_scenario)
    recent_reports = report_query.order_by(HazardReport.created_at.desc()).limit(6).all()

    # Risk History from persisted RiskAssessment records
    rh_query = db.query(RiskAssessment).filter(RiskAssessment.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        rh_query = rh_query.filter(RiskAssessment.demo_scenario == chosen_scenario)
    risk_history_rows = (
        rh_query.order_by(RiskAssessment.assessed_at.desc()).limit(24).all()
    )
    risk_history = [
        {
            "id": ra.id,
            "assessed_at": to_iso_utc(ra.assessed_at),
            "risk_score": ra.risk_score,
            "risk_category": ra.risk_category,
            "anomaly_detected": ra.anomaly_detected,
            "location_name": ra.location_name,
            "domain_scores": ra.domain_scores_json,
        }
        for ra in reversed(risk_history_rows)
    ]

    # Station summary list (OpenAQ + CPCB + Primary grid)
    stations_summary: List[Dict[str, Any]] = []
    for st in cpcb_obj.get("stations") or []:
        stations_summary.append(
            {
                "name": st["name"],
                "source": "CPCB (data.gov.in)",
                "observation_type": "station_observation",
                "latitude": st["latitude"],
                "longitude": st["longitude"],
                "distance_km": st.get("distance_km"),
                "pm25": st.get("pm25"),
                "pm10": st.get("pm10"),
                "aqi": st.get("cpcb_aqi"),
                "aqi_scale": "CPCB NAQI",
                "measured_at": st.get("measured_at"),
                "freshness": st.get("freshness"),
            }
        )
    for st in openaq_obj.get("stations") or []:
        stations_summary.append(
            {
                "name": st["name"],
                "source": st.get("provider_name") or "OpenAQ v3",
                "observation_type": st.get("observation_type", "station_observation"),
                "latitude": st["latitude"],
                "longitude": st["longitude"],
                "distance_km": st.get("distance_km"),
                "pm25": st.get("pm25"),
                "pm10": st.get("pm10"),
                "aqi": st.get("us_aqi"),
                "aqi_scale": "US AQI",
                "measured_at": st.get("measured_at"),
                "freshness": st.get("freshness"),
            }
        )

    return {
        "mode": mode,
        "scenario": chosen_scenario,
        "is_simulated": is_demo,
        "location": {
            "name": target_loc,
            "latitude": target_lat,
            "longitude": target_lon,
        },
        "telemetry_status": telemetry.get("status"),
        "quality": quality_info,
        "cpcb_naqi": cpcb_naqi,
        "current_metrics": summary if has_telemetry else None,
        "sources": {
            "weather": {
                "provider": w_obj.get("provider"),
                "observation_type": w_obj.get("observation_type"),
                "status": w_obj.get("status"),
                "measured_at": w_obj.get("measured_at"),
                "error": w_obj.get("error"),
            },
            "air_quality": {
                "provider": aq_obj.get("provider"),
                "observation_type": aq_obj.get("observation_type"),
                "status": aq_obj.get("status"),
                "measured_at": aq_obj.get("measured_at"),
                "error": aq_obj.get("error"),
            },
            "openaq": {
                "provider": openaq_obj.get("provider"),
                "observation_type": openaq_obj.get("observation_type"),
                "status": openaq_obj.get("status"),
                "station_count": len(openaq_obj.get("stations") or []),
                "message": openaq_obj.get("message"),
                "error": openaq_obj.get("error"),
            },
            "cpcb": {
                "provider": cpcb_obj.get("provider"),
                "observation_type": cpcb_obj.get("observation_type"),
                "status": cpcb_obj.get("status"),
                "station_count": len(cpcb_obj.get("stations") or []),
                "message": cpcb_obj.get("message"),
                "error": cpcb_obj.get("error"),
            },
            "firms": {
                "provider": firms_obj.get("provider"),
                "observation_type": firms_obj.get("observation_type"),
                "status": firms_obj.get("status"),
                "fire_count": firms_obj.get("count", 0),
                "message": firms_obj.get("message"),
                "error": firms_obj.get("error"),
            },
        },
        "stations": stations_summary,
        "firms_fires": firms_obj.get("fires") or [],
        "daily_forecast": w_obj.get("daily_forecast") or [],
        "risk_assessment": _serialize_risk_payload(risk_assessment),
        "risk_history": risk_history,
        "recent_anomalies": [
            {
                "id": ar.id,
                "variable_name": ar.variable_name,
                "previous_baseline": ar.previous_baseline,
                "current_reading": ar.current_reading,
                "deviation_value": ar.deviation_value,
                "z_score": ar.z_score,
                "severity": ar.severity,
                "persistence_status": ar.persistence_status,
                "explanation": ar.explanation,
                "detected_at": to_iso_utc(ar.detected_at),
            }
            for ar in db.query(AnomalyRecord)
            .filter(AnomalyRecord.is_simulated.is_(is_demo))
            .order_by(AnomalyRecord.detected_at.desc())
            .limit(8)
            .all()
        ],
        "trends": trends,
        "forecast_vs_observed": forecast_vs_observed,
        "active_alerts": [
            {
                "id": a.id,
                "title": a.title,
                "location_name": a.location_name,
                "severity": a.severity,
                "category": a.category,
                "explanation": a.explanation,
                "recommended_action": a.recommended_action,
                "status": a.status,
                "source_type": a.source_type,
                "is_uncertain": bool(a.is_uncertain),
                "uncertainty_reason": a.uncertainty_reason,
                "is_simulated": a.is_simulated,
                "detected_at": to_iso_utc(a.detected_at),
            }
            for a in active_alerts
        ],
        "recent_reports": [
            {
                "id": r.id,
                "title": r.title,
                "category": r.category,
                "location_name": r.location_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "severity": r.severity,
                "verification_status": r.verification_status,
                "is_potential_duplicate": bool(r.is_potential_duplicate),
                "duplicate_of_report_id": r.duplicate_of_report_id,
                "description": r.description,
                "is_simulated": r.is_simulated,
                "created_at": to_iso_utc(r.created_at),
            }
            for r in recent_reports
        ],
        "recommendations": (risk_assessment or {}).get("recommendations", []),
        "generated_at": to_iso_utc(utc_now()),
    }


@router.get(
    "/measurements",
    response_model=List[MeasurementOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_measurements(
    location: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    include_simulated: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[EnvironmentalMeasurement]:
    """Query historical environmental measurements from SQLite."""
    query = db.query(EnvironmentalMeasurement)
    if not include_simulated:
        query = query.filter(EnvironmentalMeasurement.is_simulated.is_(False))
    if location:
        query = query.filter(EnvironmentalMeasurement.location_name.ilike(f"%{location.strip()}%"))

    start_dt: Optional[datetime] = None
    end_dt: Optional[datetime] = None
    if start_date:
        try:
            start_dt = ensure_utc_naive(
                datetime.fromisoformat(start_date.strip().replace("Z", "+00:00"))
            )
            query = query.filter(EnvironmentalMeasurement.measured_at >= start_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid start_date format. Use YYYY-MM-DD.")
    if end_date:
        try:
            raw_end = end_date.strip()
            end_dt = ensure_utc_naive(datetime.fromisoformat(raw_end.replace("Z", "+00:00")))
            if end_dt is not None and len(raw_end) <= 10:
                end_dt = end_dt.replace(hour=23, minute=59, second=59)
            query = query.filter(EnvironmentalMeasurement.measured_at <= end_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid end_date format. Use YYYY-MM-DD.")
    if start_dt and end_dt and start_dt > end_dt:
        raise HTTPException(status_code=400, detail="start_date cannot be after end_date.")
    return query.order_by(EnvironmentalMeasurement.measured_at.desc()).limit(limit).all()


@router.get(
    "/monitoring-stations",
    response_model=List[MonitoringStationOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_monitoring_stations(
    include_simulated: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> List[MonitoringStationOut]:
    """Return known monitoring stations with their most recent persisted reading."""
    query = db.query(MonitoringStation)
    if not include_simulated:
        query = query.filter(MonitoringStation.is_simulated.is_(False))
    stations = query.order_by(MonitoringStation.last_seen_at.desc()).limit(50).all()
    results: List[MonitoringStationOut] = []
    for st in stations:
        latest = (
            db.query(EnvironmentalMeasurement)
            .filter(EnvironmentalMeasurement.station_id == st.id)
            .order_by(EnvironmentalMeasurement.measured_at.desc())
            .first()
        )
        out = MonitoringStationOut.model_validate(st)
        out.latest_measurement = MeasurementOut.model_validate(latest) if latest else None
        results.append(out)
    return results


@router.get("/risk-map", dependencies=[Depends(enforce_read_rate_limit)])
async def get_risk_map(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    location: Optional[str] = Query(default=None, max_length=160),
    time_window: str = Query(default="all", pattern="^(all|1h|24h|7d)$"),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Build hyperlocal layers for stations, interpolated estimates, fires, heat, and citizen reports."""
    settings = get_settings()
    target_lat = lat if lat is not None else settings.default_latitude
    target_lon = lon if lon is not None else settings.default_longitude
    target_loc = (location or settings.default_location_name).strip()
    is_demo = mode == "demo"
    chosen_scenario = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    if is_demo:
        sync_demo_scenario_records(
            db, chosen_scenario or "normal", target_loc, target_lat, target_lon
        )
        telemetry = build_demo_environmental_payload(
            chosen_scenario or "normal", target_loc, target_lat, target_lon
        )
    else:
        telemetry = await fetch_live_environmental_data(
            lat=target_lat, lon=target_lon, location_name=target_loc, force_refresh=False
        )
        if telemetry.get("status") == "available":
            try:
                persist_live_telemetry(db, target_loc, target_lat, target_lon, telemetry)
            except Exception:
                db.rollback()

    markers: List[Dict[str, Any]] = []
    summary = telemetry.get("summary") or {}

    # 1. Modeled atmospheric grid + explicitly labeled interpolated estimate zones
    if telemetry.get("status") in ("available", "simulated") and summary:
        lvl = _aqi_risk_level(
            summary.get("aqi"), summary.get("pm25"), summary.get("temperature_c")
        )
        markers.append(
            {
                "id": "primary-station",
                "marker_type": "monitoring_station",
                "observation_type": "simulated_demo" if is_demo else "modeled_analysis",
                "is_estimate": True,
                "location_name": target_loc,
                "latitude": target_lat,
                "longitude": target_lon,
                "hazard_category": "monitoring_station",
                "risk_level": lvl,
                "color": _risk_color(lvl),
                "title": f"{'[DEMO] ' if is_demo else ''}{target_loc} Atmospheric Grid (Modeled)",
                "description": (
                    f"AQI: {summary.get('aqi') or 'N/A'} | PM2.5: {summary.get('pm25') or 'N/A'} µg/m³ | "
                    f"Temp: {summary.get('temperature_c') or 'N/A'}°C | Wind: {summary.get('wind_speed_kmh') or 'N/A'} km/h"
                ),
                "is_verified": True,
                "verification_status": "simulated_grid" if is_demo else "modeled_grid_estimate",
                "is_simulated": is_demo,
                "source": "EcoPulse Demo Simulator" if is_demo else "Open-Meteo Modeled Analysis",
                "last_updated": summary.get("measured_at") or to_iso_utc(utc_now()),
            }
        )

        pm25_val = summary.get("pm25")
        aqi_val = summary.get("aqi")
        if (aqi_val is not None and aqi_val >= 100) or (pm25_val is not None and pm25_val >= 35.5):
            hotspot_lvl = "HIGH" if (aqi_val or 0) >= 150 or (pm25_val or 0) >= 55.5 else "MODERATE"
            markers.append(
                {
                    "id": "air-hotspot-zone",
                    "marker_type": "pollution_hotspot",
                    "observation_type": "simulated_demo" if is_demo else "spatial_estimate",
                    "is_estimate": True,
                    "location_name": f"{target_loc} Interpolated Pollution Zone",
                    "latitude": round(target_lat + 0.004, 5),
                    "longitude": round(target_lon - 0.004, 5),
                    "hazard_category": "air_pollution_hotspot",
                    "risk_level": hotspot_lvl,
                    "color": _risk_color(hotspot_lvl),
                    "title": f"{'[DEMO] ' if is_demo else ''}Estimated Air Pollution Zone (Interpolated)",
                    "description": (
                        f"Spatial estimate based on elevated ambient PM2.5 ({pm25_val} µg/m³) and "
                        f"US AQI ({aqi_val}). Not a physical fence-line sensor boundary."
                    ),
                    "is_verified": True,
                    "verification_status": "spatial_estimate",
                    "is_simulated": is_demo,
                    "source": "EcoPulse Spatial Risk Estimate",
                    "last_updated": summary.get("measured_at") or to_iso_utc(utc_now()),
                    "radius_m": 1800,
                }
            )

        temp_val = summary.get("temperature_c")
        app_temp = summary.get("apparent_temp_c") or temp_val
        if app_temp is not None and app_temp >= 35.0:
            heat_lvl = "CRITICAL" if app_temp >= 43.0 else ("HIGH" if app_temp >= 39.0 else "MODERATE")
            markers.append(
                {
                    "id": "heat-risk-zone",
                    "marker_type": "heat_zone",
                    "observation_type": "simulated_demo" if is_demo else "spatial_estimate",
                    "is_estimate": True,
                    "location_name": f"{target_loc} Estimated Urban Heat Zone",
                    "latitude": round(target_lat - 0.005, 5),
                    "longitude": round(target_lon + 0.005, 5),
                    "hazard_category": "heat_risk_zone",
                    "risk_level": heat_lvl,
                    "color": _risk_color(heat_lvl),
                    "title": f"{'[DEMO] ' if is_demo else ''}Estimated Heat-Risk Zone (Interpolated)",
                    "description": (
                        f"Spatial thermal estimate: ambient {temp_val}°C (apparent heat index {app_temp}°C)."
                    ),
                    "is_verified": True,
                    "verification_status": "spatial_estimate",
                    "is_simulated": is_demo,
                    "source": "EcoPulse Thermal Estimate",
                    "last_updated": summary.get("measured_at") or to_iso_utc(utc_now()),
                    "radius_m": 2200,
                }
            )

    # 2. Physical ground stations (OpenAQ v3 + CPCB data.gov.in) + separate PM2.5/PM10 measurement layer
    for st in (telemetry.get("cpcb") or {}).get("stations") or []:
        st_lvl = _aqi_risk_level(st.get("cpcb_aqi"), st.get("pm25"), None)
        markers.append(
            {
                "id": st["external_id"],
                "marker_type": "monitoring_station",
                "layer_id": "monitoring_station",
                "observation_type": "station_observation",
                "is_estimate": False,
                "location_name": st["name"],
                "latitude": st["latitude"],
                "longitude": st["longitude"],
                "hazard_category": "ground_station",
                "risk_level": st_lvl,
                "color": _risk_color(st_lvl),
                "title": f"{st['name']} (CPCB Official Station)",
                "description": (
                    f"CPCB NAQI: {st.get('cpcb_aqi') or 'Insufficient data'} | "
                    f"PM2.5: {st.get('pm25', 'N/A')} µg/m³ | PM10: {st.get('pm10', 'N/A')} µg/m³"
                ),
                "is_verified": True,
                "verification_status": "verified_station_observation",
                "is_simulated": False,
                "source": "CPCB CAAQMS (data.gov.in)",
                "last_updated": st.get("measured_at") or to_iso_utc(utc_now()),
            }
        )
        if st.get("pm25") is not None or st.get("pm10") is not None:
            markers.append(
                {
                    "id": f"pm-{st['external_id']}",
                    "marker_type": "pm_measurement",
                    "layer_id": "pm_measurement",
                    "observation_type": "station_observation",
                    "is_estimate": False,
                    "location_name": st["name"],
                    "latitude": round(st["latitude"] + 0.0006, 5),
                    "longitude": round(st["longitude"] + 0.0006, 5),
                    "hazard_category": "particulate_measurement",
                    "risk_level": st_lvl,
                    "color": _risk_color(st_lvl),
                    "title": f"PM Reading • {st['name']}",
                    "description": f"PM2.5: {st.get('pm25', 'N/A')} µg/m³ | PM10: {st.get('pm10', 'N/A')} µg/m³",
                    "is_verified": True,
                    "verification_status": "verified_station_observation",
                    "is_simulated": False,
                    "source": "CPCB CAAQMS",
                    "last_updated": st.get("measured_at") or to_iso_utc(utc_now()),
                }
            )

    for st in (telemetry.get("openaq") or {}).get("stations") or []:
        st_lvl = _aqi_risk_level(st.get("us_aqi"), st.get("pm25"), None)
        markers.append(
            {
                "id": st.get("external_id"),
                "marker_type": "monitoring_station",
                "layer_id": "monitoring_station",
                "observation_type": st.get("observation_type", "station_observation"),
                "is_estimate": bool(st.get("is_simulated", is_demo)),
                "location_name": st.get("name"),
                "latitude": st.get("latitude"),
                "longitude": st.get("longitude"),
                "hazard_category": "ground_station",
                "risk_level": st_lvl,
                "color": _risk_color(st_lvl),
                "title": st.get("name"),
                "description": (
                    f"Station ({st.get('provider_name', 'OpenAQ')}) | "
                    f"PM2.5: {st.get('pm25', 'N/A')} µg/m³ | PM10: {st.get('pm10', 'N/A')} µg/m³"
                ),
                "is_verified": True,
                "verification_status": "simulated_station" if is_demo else "verified_station_observation",
                "is_simulated": bool(st.get("is_simulated", is_demo)),
                "source": st.get("provider_name", "OpenAQ v3"),
                "last_updated": st.get("measured_at") or to_iso_utc(utc_now()),
            }
        )
        if st.get("pm25") is not None or st.get("pm10") is not None:
            markers.append(
                {
                    "id": f"pm-{st.get('external_id')}",
                    "marker_type": "pm_measurement",
                    "layer_id": "pm_measurement",
                    "observation_type": st.get("observation_type", "station_observation"),
                    "is_estimate": bool(st.get("is_simulated", is_demo)),
                    "location_name": st.get("name"),
                    "latitude": round(float(st.get("latitude", target_lat)) + 0.0006, 5),
                    "longitude": round(float(st.get("longitude", target_lon)) + 0.0006, 5),
                    "hazard_category": "particulate_measurement",
                    "risk_level": st_lvl,
                    "color": _risk_color(st_lvl),
                    "title": f"PM Reading • {st.get('name')}",
                    "description": f"PM2.5: {st.get('pm25', 'N/A')} µg/m³ | PM10: {st.get('pm10', 'N/A')} µg/m³",
                    "is_verified": True,
                    "verification_status": "simulated_station" if is_demo else "verified_station_observation",
                    "is_simulated": bool(st.get("is_simulated", is_demo)),
                    "source": st.get("provider_name", "OpenAQ v3"),
                    "last_updated": st.get("measured_at") or to_iso_utc(utc_now()),
                }
            )

    # 3. Satellite Fire Detections (NASA FIRMS or Demo Fires)
    for fire in (telemetry.get("firms") or {}).get("fires") or []:
        frp = fire.get("frp_mw")
        f_lvl = "CRITICAL" if (frp or 0) >= 25.0 else "HIGH"
        markers.append(
            {
                "id": fire["id"],
                "marker_type": "fire_hotspot",
                "observation_type": fire.get("observation_type", "satellite_detection"),
                "is_estimate": False,
                "location_name": f"{target_loc} Thermal Anomaly ({fire['distance_km']} km)",
                "latitude": fire["latitude"],
                "longitude": fire["longitude"],
                "hazard_category": "active_fire_detection",
                "risk_level": f_lvl,
                "color": "red",
                "title": f"{'[DEMO] ' if fire.get('is_simulated') else ''}Satellite Fire Hotspot ({fire.get('instrument', 'VIIRS')})",
                "description": (
                    f"Brightness: {fire.get('bright_ti4_k', 'N/A')} K | "
                    f"FRP: {frp if frp is not None else 'N/A'} MW | Confidence: {fire.get('confidence', 'n')}"
                ),
                "is_verified": True,
                "verification_status": "simulated_fire" if fire.get("is_simulated") else "satellite_detection",
                "is_simulated": bool(fire.get("is_simulated", is_demo)),
                "source": f"NASA FIRMS ({fire.get('satellite', 'VIIRS')})",
                "last_updated": fire.get("detected_at") or to_iso_utc(utc_now()),
            }
        )

    # 4. Citizen Hazard Reports with Time Filter & Clear Unverified Labels
    cutoff_dt = _time_window_cutoff(time_window)
    report_query = db.query(HazardReport).filter(
        HazardReport.verification_status != "rejected"
    )
    if cutoff_dt is not None:
        report_query = report_query.filter(HazardReport.created_at >= cutoff_dt)

    if is_demo:
        report_query = report_query.filter(
            or_(
                HazardReport.is_simulated.is_(False),
                and_(
                    HazardReport.is_simulated.is_(True),
                    HazardReport.demo_scenario == chosen_scenario,
                ),
            )
        )
    else:
        report_query = report_query.filter(HazardReport.is_simulated.is_(False))

    reports = report_query.order_by(HazardReport.created_at.desc()).limit(100).all()
    for rep in reports:
        lvl = _severity_to_risk_level(rep.severity)
        is_confirmed = rep.verification_status in ("verified", "resolved")
        layer_map = {
            "smoke": "smoke_report",
            "waste_burning": "waste_burning_report",
            "stagnant_water": "water_stagnation_report",
            "flooding": "flood_report",
            "dust_pollution": "smoke_report",
            "industrial_pollution": "smoke_report",
            "other": "citizen_report",
        }
        status_label = (
            "Resolved Incident"
            if rep.verification_status == "resolved"
            else (
                "Verified Incident"
                if rep.verification_status == "verified"
                else (
                    "Under Review (Unconfirmed)"
                    if rep.verification_status == "under_review"
                    else "Reported (Unverified Citizen Submission)"
                )
            )
        )
        markers.append(
            {
                "id": f"report-{rep.id}",
                "report_id": rep.id,
                "marker_type": "citizen_report",
                "layer_id": layer_map.get(rep.category, "citizen_report"),
                "observation_type": "simulated_demo" if rep.is_simulated else "citizen_report",
                "is_estimate": False,
                "location_name": rep.location_name,
                "latitude": rep.latitude,
                "longitude": rep.longitude,
                "hazard_category": rep.category,
                "risk_level": lvl,
                "color": _risk_color(lvl),
                "title": rep.title,
                "description": (
                    f"{rep.description}"
                    + (" [Note: Flagged as potential nearby duplicate]" if rep.is_potential_duplicate else "")
                ),
                "is_verified": is_confirmed,
                "verification_status": rep.verification_status,
                "verification_label": status_label,
                "is_potential_duplicate": bool(rep.is_potential_duplicate),
                "is_simulated": rep.is_simulated,
                "source": f"Citizen Report ({rep.reporter_name})",
                "image_url": f"/api/uploads/{rep.image_path}" if rep.image_path else None,
                "last_updated": to_iso_utc(rep.observed_at or rep.updated_at or rep.created_at),
            }
        )

    return {
        "mode": mode,
        "scenario": chosen_scenario,
        "time_window": time_window,
        "is_simulated": is_demo,
        "center": {"latitude": target_lat, "longitude": target_lon, "location_name": target_loc},
        "total_markers": len(markers),
        "markers": markers,
    }


@router.get("/recommendations", dependencies=[Depends(enforce_read_rate_limit)])
def get_recommendations(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Return latest generated smart recommendations for communities and authorities."""
    is_demo = mode == "demo"
    chosen_scenario = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None
    query = db.query(Recommendation).filter(
        Recommendation.is_active.is_(True),
        Recommendation.is_simulated.is_(is_demo),
    )
    if is_demo and chosen_scenario:
        query = query.filter(Recommendation.demo_scenario == chosen_scenario)
    items = query.order_by(Recommendation.id.desc()).limit(12).all()
    return {
        "mode": mode,
        "is_simulated": is_demo,
        "recommendations": [
            {
                "id": r.id,
                "target_audience": r.target_audience,
                "hazard_type": r.hazard_type,
                "priority": r.priority,
                "title": r.title,
                "action_text": r.action_text,
                "advisory_note": r.advisory_note,
                "is_simulated": r.is_simulated,
            }
            for r in items
        ],
    }


@router.get("/demo/scenarios", dependencies=[Depends(enforce_read_rate_limit)])
def get_demo_scenarios() -> Dict[str, Any]:
    """List all 5 demo scenarios with explicit simulation labels."""
    return {
        "active_scenario": get_active_demo_scenario(),
        "scenarios": list_demo_scenarios(),
    }


@router.post("/demo/scenario", dependencies=[Depends(enforce_write_rate_limit)])
def switch_demo_scenario(
    payload: DemoScenarioSwitchRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Switch the active Demo Mode scenario and refresh simulated database records."""
    settings = get_settings()
    loc_name = (payload.location_name or settings.default_location_name).strip()
    lat = payload.latitude if payload.latitude is not None else settings.default_latitude
    lon = payload.longitude if payload.longitude is not None else settings.default_longitude

    set_active_demo_scenario(payload.scenario)
    synced = sync_demo_scenario_records(
        db, payload.scenario, loc_name, lat, lon, force_reset=True
    )
    telemetry = build_demo_environmental_payload(payload.scenario, loc_name, lat, lon)
    summary = telemetry.get("summary") or {}

    risk = evaluate_environmental_risk(
        db=db,
        location_name=loc_name,
        latitude=lat,
        longitude=lon,
        aqi=summary.get("aqi"),
        pm25=summary.get("pm25"),
        pm10=summary.get("pm10"),
        temperature_c=summary.get("temperature_c"),
        humidity_pct=summary.get("humidity_pct"),
        wind_speed_kmh=summary.get("wind_speed_kmh"),
        wind_direction_deg=summary.get("wind_direction_deg"),
        apparent_temp_c=summary.get("apparent_temp_c"),
        co_mg_m3=summary.get("co_mg_m3"),
        precipitation_mm=summary.get("precipitation_mm"),
        precip_24h_mm=summary.get("precip_24h_mm"),
        forecast_precip_24h_mm=summary.get("forecast_precip_24h_mm"),
        weather_condition=summary.get("weather_condition"),
        cpcb_aqi=summary.get("cpcb_aqi"),
        firms_fires=(telemetry.get("firms") or {}).get("fires") or [],
        quality_info=telemetry.get("quality"),
        aq_forecast=(telemetry.get("air_quality") or {}).get("hourly_forecast") or [],
        weather_forecast=(telemetry.get("weather") or {}).get("hourly_forecast") or [],
        is_simulated=True,
        demo_scenario=payload.scenario,
        measurement_id=synced["latest_measurement"].id if synced.get("latest_measurement") else None,
        station_id=synced["station"].id if synced.get("station") else None,
        persist=True,
        auto_alert=True,
    )

    return {
        "active_scenario": payload.scenario,
        "scenario_info": synced["scenario"],
        "is_simulated": True,
        "risk_assessment": _serialize_risk_payload(risk),
    }


@router.get("/settings/system", dependencies=[Depends(enforce_read_rate_limit)])
def get_system_settings_status() -> Dict[str, Any]:
    """Return non-secret configuration, API availability state, and active alert thresholds."""
    settings = get_settings()
    return {
        "app_name": settings.app_name,
        "environment": settings.app_env,
        "database_backend": "postgresql" if "postgresql" in settings.database_url.lower() else "sqlite",
        "stale_data_threshold_minutes": settings.stale_data_threshold_minutes,
        "thresholds": {
            "aqi_alert_threshold": settings.aqi_alert_threshold,
            "pm25_alert_threshold": settings.pm25_alert_threshold,
            "pm10_alert_threshold": settings.pm10_alert_threshold,
            "heat_alert_threshold_c": settings.heat_alert_threshold_c,
            "rain_flood_threshold_mm": settings.rain_flood_threshold_mm,
            "alert_cooldown_minutes": settings.alert_cooldown_minutes,
            "alert_expiry_hours": settings.alert_expiry_hours,
        },
        "providers": {
            "open_meteo": {"configured": True, "requires_key": False},
            "openaq_v3": {"configured": bool(settings.openaq_api_key), "requires_key": True},
            "cpcb_data_gov_in": {"configured": bool(settings.data_gov_in_api_key), "requires_key": True},
            "nasa_firms": {
                "configured": is_nasa_firms_configured(),
                "requires_key": True,
                "source": settings.nasa_firms_source,
            },
            "ai_assistant_llm": {
                "configured": bool(settings.gemini_api_key or settings.openai_api_key),
                "mode": (
                    "gemini_plus_grounded_fallback"
                    if settings.gemini_api_key
                    else (
                        "openai_plus_grounded_fallback"
                        if settings.openai_api_key
                        else "grounded_rule_engine_no_key_required"
                    )
                ),
            },
        },
    }
