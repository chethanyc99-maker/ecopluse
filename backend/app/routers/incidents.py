"""Routes for environmental alerts, citizen hazard reports, analytics, and AI risk analysis."""

from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from fastapi.responses import FileResponse
from pydantic import ValidationError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.risk_engine import evaluate_environmental_risk
from ..models import (
    AnomalyRecord,
    EnvironmentalAlert,
    EnvironmentalMeasurement,
    HazardReport,
    RiskAssessment,
)
from ..schemas import (
    AlertCreateRequest,
    AlertOut,
    AlertStatusUpdateRequest,
    AnalyzeRiskRequest,
    HazardReportCreate,
    HazardReportOut,
    HazardReportVerifyRequest,
    RiskAssessmentOut,
)
from ..security import (
    enforce_read_rate_limit,
    enforce_write_rate_limit,
    resolve_safe_upload_file,
    save_validated_image,
)
from ..services.demo_service import (
    DEMO_SCENARIOS,
    build_demo_environmental_payload,
    get_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..services.external_apis import fetch_live_environmental_data, persist_live_telemetry
from ..utils import ensure_utc_naive, haversine_km, to_iso_utc, utc_now

router = APIRouter(tags=["Alerts, Reports & AI Risk"])

CATEGORY_LABELS: Dict[str, str] = {
    "waste_burning": "Waste Burning",
    "smoke": "Localized Smoke",
    "dust_pollution": "Dust Pollution",
    "stagnant_water": "Stagnant Water",
    "flooding": "Flood Hazard",
    "industrial_pollution": "Industrial Pollution",
    "other": "Other Hazard",
}


def _parse_date_bound(raw: str, end_of_day: bool = False) -> datetime:
    cleaned = raw.strip().replace("Z", "+00:00")
    dt = ensure_utc_naive(datetime.fromisoformat(cleaned))
    assert dt is not None
    if end_of_day and len(raw.strip()) <= 10:
        dt = dt.replace(hour=23, minute=59, second=59)
    return dt


def _default_report_title(category: str, location_name: str) -> str:
    label = CATEGORY_LABELS.get(category, "Environmental Hazard")
    return f"{label} reported near {location_name}"[:160]


# ==============================================================================
# Alerts Endpoints
# ==============================================================================


@router.get(
    "/alerts",
    response_model=List[AlertOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def list_alerts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    include_simulated: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[EnvironmentalAlert]:
    """List automated and manual environmental alerts after automatically expiring outdated ones."""
    now = utc_now()
    db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.status == "active",
        EnvironmentalAlert.expires_at.is_not(None),
        EnvironmentalAlert.expires_at < now,
    ).update({"status": "expired"}, synchronize_session=False)
    db.commit()

    query = db.query(EnvironmentalAlert)
    if mode == "demo":
        chosen = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        query = query.filter(
            (EnvironmentalAlert.is_simulated.is_(False))
            | (
                (EnvironmentalAlert.is_simulated.is_(True))
                & (EnvironmentalAlert.demo_scenario == chosen)
            )
        )
    elif not include_simulated:
        query = query.filter(EnvironmentalAlert.is_simulated.is_(False))

    if status_filter and status_filter.lower() != "all":
        query = query.filter(EnvironmentalAlert.status == status_filter.lower())
    if severity and severity.lower() != "all":
        query = query.filter(EnvironmentalAlert.severity == severity.upper())

    return query.order_by(EnvironmentalAlert.detected_at.desc()).limit(limit).all()


@router.post(
    "/alerts",
    response_model=AlertOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def create_alert(
    payload: AlertCreateRequest,
    db: Session = Depends(get_db),
) -> EnvironmentalAlert:
    """Create and persist a new environmental warning alert."""
    now = utc_now()
    alert = EnvironmentalAlert(
        title=payload.title.strip(),
        location_name=payload.location_name.strip(),
        latitude=payload.latitude,
        longitude=payload.longitude,
        severity=payload.severity,
        category=payload.category.strip(),
        explanation=payload.explanation.strip(),
        recommended_action=payload.recommended_action.strip(),
        status="active",
        source_type=payload.source_type.strip(),
        verification_status="corroborated",
        expires_at=now + timedelta(hours=get_settings().alert_expiry_hours),
        is_simulated=False,
        detected_at=now,
    )
    db.add(alert)
    db.commit()
    db.refresh(alert)
    return alert


@router.patch(
    "/alerts/{alert_id}/status",
    response_model=AlertOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def update_alert_status(
    alert_id: int,
    payload: AlertStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> EnvironmentalAlert:
    """Acknowledge, resolve, or reopen an environmental alert."""
    alert = db.query(EnvironmentalAlert).filter(EnvironmentalAlert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found.")

    now = utc_now()
    alert.status = payload.status
    if payload.status == "acknowledged":
        alert.acknowledged_at = now
    elif payload.status == "resolved":
        alert.resolved_at = now
    else:
        alert.resolved_at = None

    db.commit()
    db.refresh(alert)
    return alert


# ==============================================================================
# Citizen Hazard Reports Endpoints
# ==============================================================================


@router.get(
    "/reports",
    response_model=List[HazardReportOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def list_reports(
    category: Optional[str] = Query(default=None),
    verification_status: Optional[str] = Query(default=None),
    severity: Optional[str] = Query(default=None),
    location: Optional[str] = Query(default=None),
    search: Optional[str] = Query(default=None),
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    include_simulated: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[HazardReport]:
    """List citizen hazard reports with category, verification, date, and search filters."""
    query = db.query(HazardReport)
    if mode == "demo":
        chosen = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        query = query.filter(
            (HazardReport.is_simulated.is_(False))
            | (
                (HazardReport.is_simulated.is_(True))
                & (HazardReport.demo_scenario == chosen)
            )
        )
    elif not include_simulated:
        query = query.filter(HazardReport.is_simulated.is_(False))

    if category and category.lower() != "all":
        query = query.filter(HazardReport.category == category.lower())
    if verification_status and verification_status.lower() != "all":
        query = query.filter(HazardReport.verification_status == verification_status.lower())
    if severity and severity.lower() != "all":
        query = query.filter(HazardReport.severity == severity.lower())
    if location:
        query = query.filter(HazardReport.location_name.ilike(f"%{location.strip()}%"))
    if search:
        term = f"%{search.strip()}%"
        query = query.filter(
            HazardReport.title.ilike(term)
            | HazardReport.description.ilike(term)
            | HazardReport.location_name.ilike(term)
        )
    if start_date:
        try:
            start_dt = _parse_date_bound(start_date, end_of_day=False)
            query = query.filter(HazardReport.created_at >= start_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid start_date format. Use YYYY-MM-DD.")
    if end_date:
        try:
            end_dt = _parse_date_bound(end_date, end_of_day=True)
            query = query.filter(HazardReport.created_at <= end_dt)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid end_date format. Use YYYY-MM-DD.")

    return query.order_by(HazardReport.created_at.desc()).limit(limit).all()


@router.post(
    "/reports",
    response_model=HazardReportOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_write_rate_limit)],
)
async def create_hazard_report(
    request: Request,
    db: Session = Depends(get_db),
) -> HazardReport:
    """Submit a citizen environmental hazard report (supports JSON or multipart/form-data with photo)."""
    content_type = (request.headers.get("content-type") or "").lower()
    saved_filename: Optional[str] = None

    if "multipart/form-data" in content_type:
        form = await request.form()
        raw_data = {
            "reporter_name": form.get("reporter_name") or "Community Reporter",
            "category": form.get("category"),
            "title": form.get("title") or None,
            "description": form.get("description"),
            "location_name": form.get("location_name"),
            "latitude": form.get("latitude"),
            "longitude": form.get("longitude"),
            "severity": form.get("severity") or "moderate",
            "observed_at": form.get("observed_at") or None,
        }
        upload_field = form.get("image")
        if upload_field is not None and hasattr(upload_field, "read") and getattr(upload_field, "filename", ""):
            saved_filename = await save_validated_image(upload_field)
    else:
        try:
            raw_data = await request.json()
        except Exception:
            raise HTTPException(status_code=400, detail="Invalid JSON request payload.")

    try:
        validated = HazardReportCreate(**raw_data)
    except ValidationError as exc:
        raise HTTPException(status_code=422, detail=exc.errors())

    now = utc_now()
    obs_dt = ensure_utc_naive(validated.observed_at) or now
    title = (
        validated.title.strip()
        if validated.title
        else _default_report_title(validated.category, validated.location_name)
    )

    # Duplicate detection: check same-category non-rejected reports within 0.6 km and 2 hours
    dup_cutoff = now - timedelta(hours=2)
    recent_same_cat = (
        db.query(HazardReport)
        .filter(
            HazardReport.category == validated.category,
            HazardReport.verification_status != "rejected",
            HazardReport.is_simulated.is_(False),
            HazardReport.created_at >= dup_cutoff,
        )
        .order_by(HazardReport.created_at.desc())
        .all()
    )
    # Rapid exact-duplicate prevention (verbatim identical description within 0.1 km and 2 minutes)
    rapid_cutoff = now - timedelta(minutes=2)
    norm_desc = validated.description.strip().lower()
    for recent in recent_same_cat:
        if (
            recent.created_at >= rapid_cutoff
            and recent.description.strip().lower() == norm_desc
            and haversine_km(validated.latitude, validated.longitude, recent.latitude, recent.longitude) <= 0.1
        ):
            raise HTTPException(
                status_code=status.HTTP_409_CONFLICT,
                detail="Duplicate submission detected within 2 minutes at the same coordinates.",
            )

    matched_dup = next(
        (
            r
            for r in recent_same_cat
            if haversine_km(validated.latitude, validated.longitude, r.latitude, r.longitude) <= 0.6
        ),
        None,
    )

    report = HazardReport(
        reporter_name=validated.reporter_name,
        category=validated.category,
        title=title,
        description=validated.description,
        location_name=validated.location_name,
        latitude=validated.latitude,
        longitude=validated.longitude,
        severity=validated.severity,
        image_path=saved_filename,
        verification_status="pending",
        observed_at=obs_dt,
        is_potential_duplicate=matched_dup is not None,
        duplicate_of_report_id=matched_dup.id if matched_dup is not None else None,
        is_simulated=False,
        created_at=now,
        updated_at=now,
    )
    db.add(report)
    db.commit()
    db.refresh(report)
    return report


@router.patch(
    "/reports/{report_id}/verify",
    response_model=HazardReportOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def verify_hazard_report(
    report_id: int,
    payload: HazardReportVerifyRequest,
    db: Session = Depends(get_db),
) -> HazardReport:
    """Update citizen report verification status (pending, verified, rejected)."""
    report = db.query(HazardReport).filter(HazardReport.id == report_id).first()
    if not report:
        raise HTTPException(status_code=404, detail=f"Hazard report {report_id} not found.")

    now = utc_now()
    report.verification_status = payload.verification_status
    report.verified_by = payload.verified_by.strip()
    notes_clean = payload.verification_notes.strip() if payload.verification_notes else None
    report.verification_notes = notes_clean
    if payload.verification_status in ("verified", "rejected"):
        report.verified_at = now
    elif payload.verification_status == "resolved":
        report.resolved_at = now
        report.resolution_notes = notes_clean
    else:
        report.verified_at = None
    report.updated_at = now

    if (
        payload.verification_status == "verified"
        and payload.trigger_alert_if_verified
        and report.severity in ("high", "critical")
    ):
        existing_alert = (
            db.query(EnvironmentalAlert)
            .filter(
                EnvironmentalAlert.report_id == report.id,
                EnvironmentalAlert.status == "active",
            )
            .first()
        )
        if not existing_alert:
            cat_label = CATEGORY_LABELS.get(report.category, report.category)
            action_map = {
                "waste_burning": "Notify municipal fire and environmental enforcement teams to inspect and extinguish open burning.",
                "smoke": "Advise nearby residents to close windows and limit outdoor exposure until smoke dissipates.",
                "stagnant_water": "Dispatch sanitation/vector-control personnel for safe drainage inspection.",
                "industrial_pollution": "Alert local environmental regulatory officers for emission compliance inspection.",
                "dust_pollution": "Require immediate dust suppression measures at the reported site.",
            }
            db.add(
                EnvironmentalAlert(
                    report_id=report.id,
                    title=f"VERIFIED REPORT: {cat_label} in {report.location_name}",
                    location_name=report.location_name,
                    latitude=report.latitude,
                    longitude=report.longitude,
                    severity="CRITICAL" if report.severity == "critical" else "HIGH",
                    category=report.category,
                    explanation=f"Verified citizen report ({report.verified_by}): {report.description}",
                    recommended_action=action_map.get(
                        report.category,
                        "Dispatch field inspection team and advise local residents to exercise caution.",
                    ),
                    status="active",
                    source_type="citizen_report",
                    is_simulated=report.is_simulated,
                    demo_scenario=report.demo_scenario,
                    detected_at=now,
                )
            )

    db.commit()
    db.refresh(report)
    return report


@router.get("/uploads/{filename}", dependencies=[Depends(enforce_read_rate_limit)])
def serve_uploaded_image(filename: str) -> FileResponse:
    """Serve validated citizen hazard upload images safely."""
    file_path, media_type = resolve_safe_upload_file(filename)
    return FileResponse(path=str(file_path), media_type=media_type)


# ==============================================================================
# Analytics Endpoint
# ==============================================================================


@router.get("/analytics", dependencies=[Depends(enforce_read_rate_limit)])
def get_analytics(
    start_date: Optional[str] = Query(default=None),
    end_date: Optional[str] = Query(default=None),
    location: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Aggregated environmental trends, hazard distributions, high-risk zones, and comparisons."""
    settings = get_settings()
    is_demo = mode == "demo"
    chosen_scenario = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    if is_demo:
        has_demo_rows = (
            db.query(EnvironmentalMeasurement.id)
            .filter(
                EnvironmentalMeasurement.is_simulated.is_(True),
                EnvironmentalMeasurement.demo_scenario == chosen_scenario,
            )
            .first()
        )
        if not has_demo_rows:
            sync_demo_scenario_records(
                db,
                chosen_scenario or "normal",
                settings.default_location_name,
                settings.default_latitude,
                settings.default_longitude,
            )

    start_dt: Optional[datetime] = None
    end_dt: Optional[datetime] = None
    if start_date:
        try:
            start_dt = _parse_date_bound(start_date, end_of_day=False)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid start_date format. Use YYYY-MM-DD.")
    if end_date:
        try:
            end_dt = _parse_date_bound(end_date, end_of_day=True)
        except ValueError:
            raise HTTPException(status_code=400, detail="Invalid end_date format. Use YYYY-MM-DD.")
    if start_dt and end_dt and start_dt > end_dt:
        raise HTTPException(status_code=400, detail="start_date cannot be after end_date.")

    # Query measurements
    m_query = db.query(EnvironmentalMeasurement).filter(
        EnvironmentalMeasurement.is_simulated.is_(is_demo)
    )
    if is_demo and chosen_scenario:
        m_query = m_query.filter(EnvironmentalMeasurement.demo_scenario == chosen_scenario)
    if location and location.strip():
        m_query = m_query.filter(
            EnvironmentalMeasurement.location_name.ilike(f"%{location.strip()}%")
        )
    if start_dt:
        m_query = m_query.filter(EnvironmentalMeasurement.measured_at >= start_dt)
    if end_dt:
        m_query = m_query.filter(EnvironmentalMeasurement.measured_at <= end_dt)

    measurements = (
        m_query.order_by(EnvironmentalMeasurement.measured_at.asc()).limit(500).all()
    )

    # Query reports
    r_query = db.query(HazardReport)
    if is_demo:
        r_query = r_query.filter(
            (HazardReport.is_simulated.is_(False))
            | (
                (HazardReport.is_simulated.is_(True))
                & (HazardReport.demo_scenario == chosen_scenario)
            )
        )
    else:
        r_query = r_query.filter(HazardReport.is_simulated.is_(False))
    if location and location.strip():
        r_query = r_query.filter(HazardReport.location_name.ilike(f"%{location.strip()}%"))
    if category and category.lower() != "all":
        r_query = r_query.filter(HazardReport.category == category.lower())
    if start_dt:
        r_query = r_query.filter(HazardReport.created_at >= start_dt)
    if end_dt:
        r_query = r_query.filter(HazardReport.created_at <= end_dt)

    reports = r_query.order_by(HazardReport.created_at.desc()).limit(500).all()

    # Query alerts
    a_query = db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.is_simulated.is_(is_demo)
    )
    if is_demo and chosen_scenario:
        a_query = a_query.filter(EnvironmentalAlert.demo_scenario == chosen_scenario)
    if location and location.strip():
        a_query = a_query.filter(
            EnvironmentalAlert.location_name.ilike(f"%{location.strip()}%")
        )
    if start_dt:
        a_query = a_query.filter(EnvironmentalAlert.detected_at >= start_dt)
    if end_dt:
        a_query = a_query.filter(EnvironmentalAlert.detected_at <= end_dt)
    alerts = a_query.order_by(EnvironmentalAlert.detected_at.desc()).limit(250).all()

    aqi_history = [
        {
            "timestamp": to_iso_utc(m.measured_at),
            "aqi": m.aqi,
            "pm25": m.pm25,
            "pm10": m.pm10,
            "location_name": m.location_name,
        }
        for m in measurements
    ]
    temperature_history = [
        {
            "timestamp": to_iso_utc(m.measured_at),
            "temperature_c": m.temperature_c,
            "humidity_pct": m.humidity_pct,
            "wind_speed_kmh": m.wind_speed_kmh,
            "location_name": m.location_name,
        }
        for m in measurements
    ]

    # Daily / hourly aggregated pollution trends
    buckets: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    use_hourly_buckets = len(measurements) <= 48
    for m in measurements:
        key = (
            m.measured_at.strftime("%Y-%m-%d %H:00")
            if use_hourly_buckets
            else m.measured_at.strftime("%Y-%m-%d")
        )
        if m.aqi is not None:
            buckets[key]["aqi"].append(float(m.aqi))
        if m.pm25 is not None:
            buckets[key]["pm25"].append(float(m.pm25))
        if m.pm10 is not None:
            buckets[key]["pm10"].append(float(m.pm10))
        if m.temperature_c is not None:
            buckets[key]["temp"].append(float(m.temperature_c))

    pollution_trends = []
    for period in sorted(buckets.keys()):
        b = buckets[period]
        pollution_trends.append(
            {
                "period": period,
                "avg_aqi": round(sum(b["aqi"]) / len(b["aqi"]), 1) if b["aqi"] else None,
                "avg_pm25": round(sum(b["pm25"]) / len(b["pm25"]), 1) if b["pm25"] else None,
                "avg_pm10": round(sum(b["pm10"]) / len(b["pm10"]), 1) if b["pm10"] else None,
                "avg_temperature_c": round(sum(b["temp"]) / len(b["temp"]), 1) if b["temp"] else None,
            }
        )

    # Category counts across reports
    cat_counts: Dict[str, Dict[str, int]] = {}
    for cat_key, cat_label in CATEGORY_LABELS.items():
        cat_counts[cat_key] = {
            "category": cat_key,
            "label": cat_label,
            "count": 0,
            "verified_count": 0,
            "pending_count": 0,
        }
    for r in reports:
        entry = cat_counts.setdefault(
            r.category,
            {
                "category": r.category,
                "label": CATEGORY_LABELS.get(r.category, r.category),
                "count": 0,
                "verified_count": 0,
                "pending_count": 0,
            },
        )
        entry["count"] += 1
        if r.verification_status == "verified":
            entry["verified_count"] += 1
        elif r.verification_status == "pending":
            entry["pending_count"] += 1

    hazard_category_counts = sorted(cat_counts.values(), key=lambda x: x["count"], reverse=True)

    # High-risk areas aggregation
    area_map: Dict[str, Dict[str, Any]] = {}
    ra_query = db.query(RiskAssessment).filter(RiskAssessment.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        ra_query = ra_query.filter(RiskAssessment.demo_scenario == chosen_scenario)
    for ra in ra_query.order_by(RiskAssessment.assessed_at.desc()).limit(100).all():
        slot = area_map.setdefault(
            ra.location_name,
            {
                "location_name": ra.location_name,
                "latitude": ra.latitude,
                "longitude": ra.longitude,
                "max_risk_score": ra.risk_score,
                "risk_category": ra.risk_category,
                "assessments_count": 0,
                "incidents_count": 0,
            },
        )
        slot["assessments_count"] += 1
        if ra.risk_score > slot["max_risk_score"]:
            slot["max_risk_score"] = ra.risk_score
            slot["risk_category"] = ra.risk_category

    for r in reports:
        if r.verification_status == "rejected":
            continue
        slot = area_map.setdefault(
            r.location_name,
            {
                "location_name": r.location_name,
                "latitude": r.latitude,
                "longitude": r.longitude,
                "max_risk_score": 65.0 if r.severity in ("high", "critical") else 35.0,
                "risk_category": r.severity.upper(),
                "assessments_count": 0,
                "incidents_count": 0,
            },
        )
        slot["incidents_count"] += 1

    high_risk_areas = sorted(
        area_map.values(),
        key=lambda x: (x["max_risk_score"], x["incidents_count"]),
        reverse=True,
    )[:8]

    # Persisted anomaly counts by day/hour & location comparison across measurements
    an_query = db.query(AnomalyRecord).filter(AnomalyRecord.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        an_query = an_query.filter(AnomalyRecord.demo_scenario == chosen_scenario)
    if start_dt:
        an_query = an_query.filter(AnomalyRecord.detected_at >= start_dt)
    if end_dt:
        an_query = an_query.filter(AnomalyRecord.detected_at <= end_dt)
    anomaly_rows = an_query.order_by(AnomalyRecord.detected_at.asc()).limit(500).all()

    anomaly_buckets: Dict[str, int] = defaultdict(int)
    for ar in anomaly_rows:
        ak = ar.detected_at.strftime("%Y-%m-%d %H:00") if use_hourly_buckets else ar.detected_at.strftime("%Y-%m-%d")
        anomaly_buckets[ak] += 1
    anomaly_counts_history = [
        {"period": p, "count": anomaly_buckets[p]} for p in sorted(anomaly_buckets.keys())
    ]

    loc_stats: Dict[str, Dict[str, List[float]]] = defaultdict(lambda: defaultdict(list))
    for m in measurements:
        if m.aqi is not None:
            loc_stats[m.location_name]["aqi"].append(float(m.aqi))
        if m.pm25 is not None:
            loc_stats[m.location_name]["pm25"].append(float(m.pm25))
        if m.temperature_c is not None:
            loc_stats[m.location_name]["temp"].append(float(m.temperature_c))
    location_comparison = [
        {
            "location_name": loc_n,
            "avg_aqi": round(sum(vals["aqi"]) / len(vals["aqi"]), 1) if vals["aqi"] else None,
            "avg_pm25": round(sum(vals["pm25"]) / len(vals["pm25"]), 1) if vals["pm25"] else None,
            "avg_temp_c": round(sum(vals["temp"]) / len(vals["temp"]), 1) if vals["temp"] else None,
            "samples": max(len(vals["aqi"]), len(vals["pm25"]), len(vals["temp"])),
        }
        for loc_n, vals in list(loc_stats.items())[:8]
    ]

    rep_loc_counts: Dict[str, int] = defaultdict(int)
    for r in reports:
        if r.verification_status != "rejected":
            rep_loc_counts[r.location_name] += 1
    report_location_distribution = [
        {"location_name": loc_n, "reports": cnt}
        for loc_n, cnt in sorted(rep_loc_counts.items(), key=lambda kv: kv[1], reverse=True)[:8]
    ]

    # Weekly vs. Monthly comparisons (computed strictly from observed stored records)
    now = utc_now()
    week_ago = now - timedelta(days=7)
    month_ago = now - timedelta(days=30)

    def _window_stats(since: datetime) -> Dict[str, Any]:
        win_m = [m for m in measurements if m.measured_at >= since]
        win_r = [r for r in reports if r.created_at >= since and r.verification_status != "rejected"]
        win_a = [a for a in alerts if a.detected_at >= since]
        aqis = [float(m.aqi) for m in win_m if m.aqi is not None]
        pm25s = [float(m.pm25) for m in win_m if m.pm25 is not None]
        temps = [float(m.temperature_c) for m in win_m if m.temperature_c is not None]
        return {
            "sample_count": len(win_m),
            "avg_aqi": round(sum(aqis) / len(aqis), 1) if aqis else None,
            "avg_pm25": round(sum(pm25s) / len(pm25s), 1) if pm25s else None,
            "avg_temperature_c": round(sum(temps) / len(temps), 1) if temps else None,
            "reports_count": len(win_r),
            "alerts_count": len(win_a),
        }

    weekly = _window_stats(week_ago)
    monthly = _window_stats(month_ago)

    all_aqis = [float(m.aqi) for m in measurements if m.aqi is not None]
    all_temps = [float(m.temperature_c) for m in measurements if m.temperature_c is not None]
    active_alerts_count = sum(1 for a in alerts if a.status == "active")
    non_rejected_reports = sum(1 for r in reports if r.verification_status != "rejected")

    return {
        "mode": mode,
        "scenario": chosen_scenario,
        "is_simulated": is_demo,
        "filters_applied": {
            "start_date": start_date,
            "end_date": end_date,
            "location": location,
            "category": category,
        },
        "summary_stats": {
            "total_measurements": len(measurements),
            "total_reports": len(reports),
            "verified_reports": sum(1 for r in reports if r.verification_status == "verified"),
            "active_alerts": active_alerts_count,
            "active_hazards_count": active_alerts_count + non_rejected_reports,
            "avg_aqi": round(sum(all_aqis) / len(all_aqis), 1) if all_aqis else None,
            "max_aqi": round(max(all_aqis), 1) if all_aqis else None,
            "avg_temperature_c": round(sum(all_temps) / len(all_temps), 1) if all_temps else None,
        },
        "aqi_history": aqi_history,
        "temperature_history": temperature_history,
        "pollution_trends": pollution_trends,
        "hazard_category_counts": hazard_category_counts,
        "high_risk_areas": high_risk_areas,
        "anomaly_counts_history": anomaly_counts_history,
        "location_comparison": location_comparison,
        "report_location_distribution": report_location_distribution,
        "weekly_vs_monthly_comparison": {
            "weekly_7d": weekly,
            "monthly_30d": monthly,
            "note": (
                "Simulated 24h demo scenario history"
                if is_demo
                else "Computed from persisted SQLite historical observations (no fabricated historical entries)."
            ),
        },
    }


# ==============================================================================
# AI-Powered Risk Analysis Endpoint
# ==============================================================================


@router.post(
    "/analyze-risk",
    response_model=RiskAssessmentOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
async def analyze_risk(
    payload: AnalyzeRiskRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Run Isolation Forest + explainable risk scoring engine on live, demo, or custom inputs."""
    is_demo = payload.mode == "demo"
    chosen_scenario = (
        payload.scenario if payload.scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    aqi = payload.aqi
    pm25 = payload.pm25
    pm10 = payload.pm10
    temp = payload.temperature_c
    hum = payload.humidity_pct
    wind = payload.wind_speed_kmh
    wind_dir = payload.wind_direction_deg
    app_temp = payload.apparent_temp_c
    co_mg_m3 = payload.co_mg_m3
    precipitation_mm = payload.precipitation_mm
    precip_24h_mm = payload.precip_24h_mm
    forecast_precip_24h_mm = payload.forecast_precip_24h_mm
    weather_cond = payload.weather_condition
    cpcb_aqi: Optional[float] = None
    firms_fires: List[Dict[str, Any]] = []
    quality_info: Optional[Dict[str, Any]] = None
    aq_forecast: List[Dict[str, Any]] = []
    weather_forecast: List[Dict[str, Any]] = []
    measurement_id: Optional[int] = None
    station_id: Optional[int] = None

    has_manual_metrics = any(
        v is not None for v in (aqi, pm25, pm10, temp, hum, wind, co_mg_m3, precipitation_mm)
    )

    if not has_manual_metrics and payload.use_latest_if_omitted:
        if is_demo:
            synced = sync_demo_scenario_records(
                db,
                chosen_scenario or "normal",
                payload.location_name,
                payload.latitude,
                payload.longitude,
            )
            demo_payload = build_demo_environmental_payload(
                chosen_scenario or "normal",
                payload.location_name,
                payload.latitude,
                payload.longitude,
            )
            s = demo_payload.get("summary") or {}
            aqi, pm25, pm10 = s.get("aqi"), s.get("pm25"), s.get("pm10")
            temp, hum, wind, app_temp = (
                s.get("temperature_c"),
                s.get("humidity_pct"),
                s.get("wind_speed_kmh"),
                s.get("apparent_temp_c"),
            )
            wind_dir = s.get("wind_direction_deg")
            weather_cond = s.get("weather_condition")
            co_mg_m3 = s.get("co_mg_m3")
            precipitation_mm = s.get("precipitation_mm")
            precip_24h_mm = s.get("precip_24h_mm")
            forecast_precip_24h_mm = s.get("forecast_precip_24h_mm")
            cpcb_aqi = s.get("cpcb_aqi")
            firms_fires = (demo_payload.get("firms") or {}).get("fires") or []
            quality_info = demo_payload.get("quality")
            aq_forecast = (demo_payload.get("air_quality") or {}).get("hourly_forecast") or []
            weather_forecast = (demo_payload.get("weather") or {}).get("hourly_forecast") or []
            if synced.get("latest_measurement"):
                measurement_id = synced["latest_measurement"].id
                station_id = synced["latest_measurement"].station_id
        else:
            telemetry = await fetch_live_environmental_data(
                lat=payload.latitude,
                lon=payload.longitude,
                location_name=payload.location_name,
            )
            if telemetry.get("status") == "available":
                persisted = persist_live_telemetry(
                    db, payload.location_name, payload.latitude, payload.longitude, telemetry
                )
                s = telemetry.get("summary") or {}
                aqi, pm25, pm10 = s.get("aqi"), s.get("pm25"), s.get("pm10")
                temp, hum, wind, app_temp = (
                    s.get("temperature_c"),
                    s.get("humidity_pct"),
                    s.get("wind_speed_kmh"),
                    s.get("apparent_temp_c"),
                )
                wind_dir = s.get("wind_direction_deg")
                weather_cond = s.get("weather_condition")
                co_mg_m3 = s.get("co_mg_m3")
                precipitation_mm = s.get("precipitation_mm")
                precip_24h_mm = s.get("precip_24h_mm")
                forecast_precip_24h_mm = s.get("forecast_precip_24h_mm")
                cpcb_aqi = s.get("cpcb_aqi")
                firms_fires = (telemetry.get("firms") or {}).get("fires") or []
                quality_info = telemetry.get("quality")
                aq_forecast = (telemetry.get("air_quality") or {}).get("hourly_forecast") or []
                weather_forecast = (telemetry.get("weather") or {}).get("hourly_forecast") or []
                if persisted:
                    measurement_id = persisted.id
                    station_id = persisted.station_id
            else:
                latest_db = (
                    db.query(EnvironmentalMeasurement)
                    .filter(EnvironmentalMeasurement.is_simulated.is_(False))
                    .order_by(EnvironmentalMeasurement.measured_at.desc())
                    .first()
                )
                if not latest_db:
                    raise HTTPException(
                        status_code=503,
                        detail=(
                            "No live telemetry available from external APIs and no historical measurement "
                            "is stored yet. Provide custom metrics in the request or switch to Demo Mode."
                        ),
                    )
                aqi, pm25, pm10 = latest_db.aqi, latest_db.pm25, latest_db.pm10
                temp, hum, wind, app_temp = (
                    latest_db.temperature_c,
                    latest_db.humidity_pct,
                    latest_db.wind_speed_kmh,
                    latest_db.apparent_temp_c,
                )
                wind_dir = latest_db.wind_direction_deg
                co_mg_m3 = latest_db.co_mg_m3
                precipitation_mm = latest_db.precipitation_mm
                cpcb_aqi = latest_db.cpcb_aqi
                measurement_id = latest_db.id
                station_id = latest_db.station_id

    result = evaluate_environmental_risk(
        db=db,
        location_name=payload.location_name,
        latitude=payload.latitude,
        longitude=payload.longitude,
        aqi=aqi,
        pm25=pm25,
        pm10=pm10,
        temperature_c=temp,
        humidity_pct=hum,
        wind_speed_kmh=wind,
        wind_direction_deg=wind_dir,
        apparent_temp_c=app_temp,
        co_mg_m3=co_mg_m3,
        precipitation_mm=precipitation_mm,
        precip_24h_mm=precip_24h_mm,
        forecast_precip_24h_mm=forecast_precip_24h_mm,
        weather_condition=weather_cond,
        cpcb_aqi=cpcb_aqi,
        firms_fires=firms_fires,
        quality_info=quality_info,
        aq_forecast=aq_forecast,
        weather_forecast=weather_forecast,
        is_simulated=is_demo,
        demo_scenario=chosen_scenario,
        measurement_id=measurement_id,
        station_id=station_id,
        persist=payload.persist,
        auto_alert=payload.auto_alert,
        include_evaluation=payload.include_evaluation,
    )
    return result
