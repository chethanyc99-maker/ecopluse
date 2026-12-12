"""FastAPI router for location-based Predictive Environmental Risk Intelligence."""

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.predictive_engine import (
    SUPPORTED_HORIZONS,
    generate_predictive_risk_assessment,
)
from ..models import RiskPrediction
from ..schemas import PredictiveRiskResponse
from ..security import enforce_read_rate_limit
from ..services.demo_service import (
    DEMO_SCENARIOS,
    build_demo_environmental_payload,
    get_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..services.external_apis import (
    fetch_live_environmental_data,
    persist_live_telemetry,
)
from ..services.geo_service import is_coordinates_in_india, reverse_geocode_location
from ..utils import haversine_km, to_iso_utc

router = APIRouter(tags=["Predictive Risk Intelligence"])


def _resolve_coordinates(
    latitude: Optional[float],
    longitude: Optional[float],
    lat: Optional[float],
    lon: Optional[float],
) -> tuple[float, float]:
    settings = get_settings()
    eff_lat = latitude if latitude is not None else lat
    eff_lon = longitude if longitude is not None else lon
    if (eff_lat is None) ^ (eff_lon is None):
        raise HTTPException(
            status_code=400,
            detail="Provide both latitude and longitude query parameters together.",
        )
    target_lat = float(eff_lat) if eff_lat is not None else float(settings.default_latitude)
    target_lon = float(eff_lon) if eff_lon is not None else float(settings.default_longitude)
    return target_lat, target_lon


async def _fetch_scoped_telemetry(
    *,
    db: Session,
    target_lat: float,
    target_lon: float,
    target_loc: str,
    mode: str,
    scenario: Optional[str],
    refresh: bool,
) -> tuple[Dict[str, Any], Optional[str], bool]:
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
            lat=target_lat,
            lon=target_lon,
            location_name=target_loc,
            force_refresh=refresh,
            radius_km=10.0,
        )
        if telemetry.get("status") == "available":
            try:
                persist_live_telemetry(db, target_loc, target_lat, target_lon, telemetry)
            except Exception:
                db.rollback()
    return telemetry, chosen_scenario, is_demo


@router.get(
    "/predictive-risk",
    response_model=PredictiveRiskResponse,
    dependencies=[Depends(enforce_read_rate_limit)],
)
async def get_predictive_risk(
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    horizon_hours: int = Query(
        default=6,
        description="Predictive look-ahead window in hours (1, 3, 6, 12, or 24).",
    ),
    location: Optional[str] = Query(default=None, max_length=160),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    refresh: bool = Query(default=False),
    persist: bool = Query(default=True),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Forecast short-term environmental risk (1H/3H/6H/12H/24H) for any selected location."""
    if horizon_hours not in SUPPORTED_HORIZONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported horizon_hours={horizon_hours}. Supported horizons: {SUPPORTED_HORIZONS}.",
        )

    settings = get_settings()
    target_lat, target_lon = _resolve_coordinates(latitude, longitude, lat, lon)
    target_loc = (location or "").strip()
    if not target_loc:
        if (
            abs(target_lat - settings.default_latitude) < 1e-4
            and abs(target_lon - settings.default_longitude) < 1e-4
        ):
            target_loc = settings.default_location_name
        else:
            try:
                rev = await reverse_geocode_location(target_lat, target_lon)
                target_loc = rev.get("display_name") or rev.get("name") or f"{target_lat:.3f}, {target_lon:.3f}"
            except Exception:
                target_loc = f"{target_lat:.3f}, {target_lon:.3f}"

    telemetry, chosen_scenario, _is_demo = await _fetch_scoped_telemetry(
        db=db,
        target_lat=target_lat,
        target_lon=target_lon,
        target_loc=target_loc,
        mode=mode,
        scenario=scenario,
        refresh=refresh,
    )

    result = generate_predictive_risk_assessment(
        db=db,
        telemetry=telemetry,
        location_name=target_loc,
        latitude=target_lat,
        longitude=target_lon,
        horizon_hours=horizon_hours,
        mode=mode,
        scenario=chosen_scenario,
        persist=persist,
    )
    result["location"]["in_india"] = is_coordinates_in_india(target_lat, target_lon)
    return result


@router.get("/predictive-risk/comparison", dependencies=[Depends(enforce_read_rate_limit)])
async def get_predictive_risk_horizon_comparison(
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    location: Optional[str] = Query(default=None, max_length=160),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    refresh: bool = Query(default=False),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Compare predicted risk across all supported windows (1H, 3H, 6H, 12H, 24H) cleanly."""
    settings = get_settings()
    target_lat, target_lon = _resolve_coordinates(latitude, longitude, lat, lon)
    target_loc = (location or settings.default_location_name).strip()

    telemetry, chosen_scenario, _is_demo = await _fetch_scoped_telemetry(
        db=db,
        target_lat=target_lat,
        target_lon=target_lon,
        target_loc=target_loc,
        mode=mode,
        scenario=scenario,
        refresh=refresh,
    )

    horizons: List[Dict[str, Any]] = []
    for h in SUPPORTED_HORIZONS:
        res = generate_predictive_risk_assessment(
            db=db,
            telemetry=telemetry,
            location_name=target_loc,
            latitude=target_lat,
            longitude=target_lon,
            horizon_hours=h,
            mode=mode,
            scenario=chosen_scenario,
            persist=False,
        )
        horizons.append(
            {
                "horizon_hours": h,
                "target_timestamp": res["target_timestamp"],
                "predicted_risk_score": res["predicted_risk"]["risk_score"],
                "risk_category": res["predicted_risk"]["risk_category"],
                "risk_trend": res["risk_trend"],
                "risk_delta": res["risk_delta"],
                "aqi": res["predicted_risk"]["aqi"],
                "pm25": res["predicted_risk"]["pm25"],
                "temperature_c": res["predicted_risk"]["temperature_c"],
                "prediction_method": res["model_information"]["prediction_method"],
            }
        )

    return {
        "location": {"name": target_loc, "latitude": target_lat, "longitude": target_lon},
        "mode": mode,
        "scenario": chosen_scenario,
        "horizons": horizons,
    }


@router.get("/predictive-risk/history", dependencies=[Depends(enforce_read_rate_limit)])
def get_predictive_risk_history(
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    horizon_hours: Optional[int] = Query(default=None),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """List persisted prediction records and prediction-vs-observation error statistics."""
    if horizon_hours is not None and horizon_hours not in SUPPORTED_HORIZONS:
        raise HTTPException(
            status_code=422,
            detail=f"Unsupported horizon_hours={horizon_hours}. Supported horizons: {SUPPORTED_HORIZONS}.",
        )
    is_demo = mode == "demo"
    chosen_scenario = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    query = db.query(RiskPrediction).filter(RiskPrediction.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        query = query.filter(RiskPrediction.demo_scenario == chosen_scenario)
    if horizon_hours is not None:
        query = query.filter(RiskPrediction.horizon_hours == horizon_hours)

    rows = query.order_by(RiskPrediction.prediction_timestamp.desc()).limit(limit * 2).all()
    if latitude is not None and longitude is not None and not is_demo:
        rows = [r for r in rows if haversine_km(latitude, longitude, r.latitude, r.longitude) <= 35.0]
    rows = rows[:limit]

    abs_errors = [abs(float(r.prediction_error)) for r in rows if r.prediction_error is not None]
    signed_errors = [float(r.prediction_error) for r in rows if r.prediction_error is not None]
    return {
        "mode": mode,
        "scenario": chosen_scenario,
        "count": len(rows),
        "verification_summary": {
            "verified_count": len(abs_errors),
            "mean_absolute_error": round(sum(abs_errors) / len(abs_errors), 2) if abs_errors else None,
            "mean_bias_error": round(sum(signed_errors) / len(signed_errors), 2) if signed_errors else None,
        },
        "predictions": [
            {
                "id": r.id,
                "location_name": r.location_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "horizon_hours": r.horizon_hours,
                "prediction_timestamp": to_iso_utc(r.prediction_timestamp),
                "target_timestamp": to_iso_utc(r.target_timestamp),
                "current_risk_score": r.current_risk_score,
                "predicted_risk_score": r.predicted_risk_score,
                "risk_category": r.risk_category,
                "risk_trend": r.risk_trend,
                "model_name": r.model_name,
                "model_version": r.model_version,
                "prediction_method": r.prediction_method,
                "confidence": r.confidence,
                "data_quality": r.data_quality,
                "actual_risk_score": r.actual_risk_score,
                "actual_aqi": r.actual_aqi,
                "prediction_error": r.prediction_error,
                "verified_at": to_iso_utc(r.verified_at),
                "is_simulated": r.is_simulated,
            }
            for r in rows
        ],
    }
