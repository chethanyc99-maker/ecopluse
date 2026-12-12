"""FastAPI routes for Smart Environmental Alerts, Notifications & Alert Preferences."""

from datetime import timedelta
from typing import Any, Dict, List, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.predictive_engine import generate_predictive_risk_assessment
from ..ml.risk_engine import evaluate_environmental_risk
from ..models import EnvironmentalAlert, UserNotification
from ..schemas import (
    AlertCreateRequest,
    AlertEvaluateRequest,
    AlertOut,
    AlertPreferenceOut,
    AlertPreferenceUpdateRequest,
    AlertStatusUpdateRequest,
    AlertSummaryOut,
    NotificationListOut,
    UserNotificationOut,
)
from ..security import enforce_read_rate_limit, enforce_write_rate_limit
from ..services.alert_engine import (
    create_notification_for_alert,
    evaluate_predictive_early_warning,
    expire_outdated_alerts,
    get_or_create_preferences,
    normalize_category_domain,
)
from ..services.background_monitor import (
    get_background_monitor_status,
    run_monitoring_cycle,
)
from ..services.demo_service import (
    DEMO_SCENARIOS,
    build_demo_environmental_payload,
    ensure_demo_scenario_seeded,
    get_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..utils import haversine_km, utc_now

router = APIRouter(tags=["Smart Alerts & Notifications"])


def _serialize_alert(
    alert: EnvironmentalAlert,
    ref_lat: Optional[float] = None,
    ref_lon: Optional[float] = None,
) -> AlertOut:
    out = AlertOut.model_validate(alert)
    if (
        ref_lat is not None
        and ref_lon is not None
        and alert.latitude is not None
        and alert.longitude is not None
    ):
        out.distance_km = round(
            haversine_km(ref_lat, ref_lon, alert.latitude, alert.longitude), 2
        )
    return out


def _filtered_alert_query(
    db: Session,
    *,
    status_filter: Optional[str],
    severity: Optional[str],
    category: Optional[str],
    alert_type: Optional[str],
    mode: str,
    scenario: Optional[str],
    include_simulated: bool,
):
    expire_outdated_alerts(db)
    query = db.query(EnvironmentalAlert)
    if mode == "demo":
        chosen = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        ensure_demo_scenario_seeded(db, chosen, include_risk=True)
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
    if alert_type and alert_type.lower() != "all":
        query = query.filter(EnvironmentalAlert.alert_type == alert_type.lower())

    return query, category


def _apply_category_and_geo_filters(
    alerts: List[EnvironmentalAlert],
    *,
    category: Optional[str],
    eff_lat: Optional[float],
    eff_lon: Optional[float],
    radius_km: float,
    mode: str,
) -> List[EnvironmentalAlert]:
    results = alerts
    if category and category.lower() != "all":
        cat_clean = category.strip().lower()
        results = [
            a
            for a in results
            if (a.category or "").strip().lower() == cat_clean
            or normalize_category_domain(a.category) == cat_clean
        ]

    if eff_lat is not None and eff_lon is not None and mode != "demo":
        max_dist = max(2.0, float(radius_km))
        results = [
            a
            for a in results
            if a.latitude is None
            or a.longitude is None
            or haversine_km(eff_lat, eff_lon, a.latitude, a.longitude) <= max_dist
        ]
    return results


@router.get(
    "/alerts",
    response_model=List[AlertOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def list_alerts(
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    alert_type: Optional[str] = Query(default=None),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float = Query(default=10.0, ge=1.0, le=250.0),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    include_simulated: bool = Query(default=False),
    offset: int = Query(default=0, ge=0, le=5000),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[AlertOut]:
    """List automated and manual environmental alerts with filtering, expiry check, and distance."""
    eff_lat = latitude if latitude is not None else lat
    eff_lon = longitude if longitude is not None else lon
    if (eff_lat is None) ^ (eff_lon is None):
        raise HTTPException(
            status_code=400,
            detail="Provide both latitude and longitude query parameters together.",
        )

    query, _ = _filtered_alert_query(
        db,
        status_filter=status_filter,
        severity=severity,
        category=category,
        alert_type=alert_type,
        mode=mode,
        scenario=scenario,
        include_simulated=include_simulated,
    )
    raw = query.order_by(EnvironmentalAlert.detected_at.desc()).limit(500).all()
    filtered = _apply_category_and_geo_filters(
        raw,
        category=category,
        eff_lat=eff_lat,
        eff_lon=eff_lon,
        radius_km=radius_km,
        mode=mode,
    )
    sliced = filtered[offset : offset + limit]
    return [_serialize_alert(a, eff_lat, eff_lon) for a in sliced]


@router.get(
    "/alerts/summary",
    response_model=AlertSummaryOut,
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_alerts_summary(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float = Query(default=25.0, ge=1.0, le=250.0),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> AlertSummaryOut:
    """Return severity/status breakdown counts and unread notification count."""
    eff_lat = latitude if latitude is not None else lat
    eff_lon = longitude if longitude is not None else lon
    query, _ = _filtered_alert_query(
        db,
        status_filter=None,
        severity=None,
        category=None,
        alert_type=None,
        mode=mode,
        scenario=scenario,
        include_simulated=False,
    )
    alerts = _apply_category_and_geo_filters(
        query.order_by(EnvironmentalAlert.detected_at.desc()).limit(500).all(),
        category=None,
        eff_lat=eff_lat,
        eff_lon=eff_lon,
        radius_km=radius_km,
        mode=mode,
    )
    active_items = [a for a in alerts if a.status == "active"]
    by_type: Dict[str, int] = {}
    by_category: Dict[str, int] = {}
    for a in active_items:
        t_key = a.alert_type or "current_condition"
        by_type[t_key] = by_type.get(t_key, 0) + 1
        dom = normalize_category_domain(a.category)
        by_category[dom] = by_category.get(dom, 0) + 1

    chosen = (
        scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if mode == "demo" else None

    unread_count = (
        db.query(UserNotification)
        .join(EnvironmentalAlert, UserNotification.alert_id == EnvironmentalAlert.id)
        .filter(
            UserNotification.is_read.is_(False),
            EnvironmentalAlert.is_simulated.is_(mode == "demo"),
        )
        .count()
    )

    return AlertSummaryOut(
        mode=mode,
        scenario=chosen,
        total_alerts=len(alerts),
        active_alerts=len(active_items),
        acknowledged_alerts=sum(1 for a in alerts if a.status == "acknowledged"),
        critical_alerts=sum(1 for a in active_items if a.severity == "CRITICAL"),
        high_alerts=sum(1 for a in active_items if a.severity == "HIGH"),
        moderate_alerts=sum(1 for a in active_items if a.severity == "MODERATE"),
        low_alerts=sum(1 for a in active_items if a.severity == "LOW"),
        resolved_alerts=sum(1 for a in alerts if a.status == "resolved"),
        expired_alerts=sum(1 for a in alerts if a.status == "expired"),
        unread_notifications=unread_count,
        by_type=by_type,
        by_category=by_category,
    )


@router.get(
    "/alerts/nearby",
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_nearby_alerts(
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius_km: Optional[float] = Query(default=None, ge=1.0, le=250.0),
    status_filter: Optional[str] = Query(default="active", alias="status"),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Retrieve location-scoped alerts sorted by proximity to the user's coordinates."""
    settings = get_settings()
    pref = get_or_create_preferences(db)
    eff_lat = latitude if latitude is not None else lat
    eff_lon = longitude if longitude is not None else lon
    target_lat = float(eff_lat) if eff_lat is not None else float(settings.default_latitude)
    target_lon = float(eff_lon) if eff_lon is not None else float(settings.default_longitude)
    eff_radius = float(radius_km) if radius_km is not None else float(pref.notification_radius or 10.0)

    items = list_alerts(
        status_filter=status_filter,
        severity=None,
        category=None,
        alert_type=None,
        lat=None,
        lon=None,
        latitude=target_lat,
        longitude=target_lon,
        radius_km=eff_radius,
        mode=mode,
        scenario=scenario,
        include_simulated=False,
        offset=0,
        limit=limit,
        db=db,
    )
    items.sort(key=lambda a: (a.distance_km if a.distance_km is not None else 9999.0))
    return {
        "center": {"latitude": target_lat, "longitude": target_lon, "radius_km": eff_radius},
        "count": len(items),
        "alerts": [i.model_dump(mode="json") for i in items],
    }


@router.get(
    "/alerts/monitor/status",
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_alert_monitor_telemetry() -> Dict[str, Any]:
    """Return status metadata for the periodic background environmental monitoring loop."""
    return get_background_monitor_status()


@router.post(
    "/alerts/evaluate",
    dependencies=[Depends(enforce_write_rate_limit)],
)
async def evaluate_alerts_for_location(
    payload: AlertEvaluateRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Run an on-demand monitoring + predictive early-warning sweep for a selected location."""
    settings = get_settings()
    target_lat = float(payload.latitude) if payload.latitude is not None else float(settings.default_latitude)
    target_lon = float(payload.longitude) if payload.longitude is not None else float(settings.default_longitude)
    target_loc = (payload.location_name or settings.default_location_name).strip()

    if payload.mode == "demo":
        chosen = payload.scenario if payload.scenario in DEMO_SCENARIOS else get_active_demo_scenario()
        synced = sync_demo_scenario_records(
            db, chosen or "normal", target_loc, target_lat, target_lon
        )
        telemetry = build_demo_environmental_payload(
            chosen or "normal", target_loc, target_lat, target_lon
        )
        summary = telemetry.get("summary") or {}
        if telemetry.get("status") == "unavailable" or not summary:
            return {
                "mode": "demo",
                "scenario": chosen,
                "alerts_created": 0,
                "skipped_stale": 1,
                "skipped_unavailable": 1,
                "message": "Simulated scenario has unavailable telemetry; no new alerts emitted.",
            }
        risk = evaluate_environmental_risk(
            db=db,
            location_name=target_loc,
            latitude=target_lat,
            longitude=target_lon,
            aqi=summary.get("aqi"),
            pm25=summary.get("pm25"),
            pm10=summary.get("pm10"),
            no2=summary.get("no2"),
            so2=summary.get("so2"),
            o3=summary.get("o3"),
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
            demo_scenario=chosen,
            measurement_id=synced["latest_measurement"].id if synced.get("latest_measurement") else None,
            station_id=synced["station"].id if synced.get("station") else None,
            radius_km=payload.radius_km,
            persist=True,
            auto_alert=True,
        )
        pred = generate_predictive_risk_assessment(
            db=db,
            telemetry=telemetry,
            location_name=target_loc,
            latitude=target_lat,
            longitude=target_lon,
            horizon_hours=payload.horizon_hours,
            mode="demo",
            scenario=chosen,
            persist=False,
        )
        pred_alert = evaluate_predictive_early_warning(
            db, predictive_result=pred, radius_km=payload.radius_km
        )
        if pred_alert is not None:
            db.commit()
        return {
            "mode": "demo",
            "scenario": chosen,
            "checked_locations": 1,
            "alerts_created": int(risk.get("alerts_created_count") or 0) + (1 if pred_alert else 0),
            "skipped_stale": 0,
            "skipped_unavailable": 0,
        }

    result = await run_monitoring_cycle(
        db,
        locations=[
            {
                "location_name": target_loc,
                "latitude": target_lat,
                "longitude": target_lon,
                "radius_km": payload.radius_km,
            }
        ],
        force_refresh=payload.refresh,
    )
    return {"mode": "live", **result}


@router.get(
    "/alerts/{alert_id}",
    response_model=AlertOut,
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_alert_detail(
    alert_id: int,
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    db: Session = Depends(get_db),
) -> AlertOut:
    """Retrieve complete details for a single environmental alert."""
    expire_outdated_alerts(db)
    alert = db.query(EnvironmentalAlert).filter(EnvironmentalAlert.id == alert_id).first()
    if not alert:
        raise HTTPException(status_code=404, detail=f"Alert {alert_id} not found.")
    eff_lat = latitude if latitude is not None else lat
    eff_lon = longitude if longitude is not None else lon
    return _serialize_alert(alert, eff_lat, eff_lon)


@router.get(
    "/environmental/alerts",
    response_model=List[AlertOut],
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_environmental_alerts(
    latitude: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    longitude: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    radius_km: float = Query(default=10.0, ge=1.0, le=250.0),
    status_filter: Optional[str] = Query(default=None, alias="status"),
    severity: Optional[str] = Query(default=None),
    category: Optional[str] = Query(default=None),
    alert_type: Optional[str] = Query(default=None),
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    limit: int = Query(default=100, ge=1, le=500),
    db: Session = Depends(get_db),
) -> List[AlertOut]:
    """Location-scoped alerts endpoint returning active and historical alerts within radius_km."""
    return list_alerts(
        status_filter=status_filter,
        severity=severity,
        category=category,
        alert_type=alert_type,
        lat=lat,
        lon=lon,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        mode=mode,
        scenario=scenario,
        include_simulated=False,
        offset=0,
        limit=limit,
        db=db,
    )


@router.post(
    "/alerts",
    response_model=AlertOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def create_alert(
    payload: AlertCreateRequest,
    db: Session = Depends(get_db),
) -> AlertOut:
    """Create and persist a new manual environmental warning alert + in-app notification."""
    now = utc_now()
    alert = EnvironmentalAlert(
        title=payload.title.strip(),
        location_name=payload.location_name.strip(),
        latitude=payload.latitude,
        longitude=payload.longitude,
        severity=payload.severity,
        category=payload.category.strip(),
        alert_type=payload.alert_type,
        explanation=payload.explanation.strip(),
        recommended_action=payload.recommended_action.strip(),
        status="active",
        source_type=payload.source_type.strip(),
        data_source=payload.data_source or "Manual Duty Officer Dispatch",
        risk_score=payload.risk_score,
        metadata_json=payload.metadata,
        verification_status="corroborated",
        expires_at=now + timedelta(hours=get_settings().alert_expiry_hours),
        is_simulated=False,
        detected_at=now,
    )
    db.add(alert)
    db.flush()
    create_notification_for_alert(db, alert, bypass_preference_filter=True)
    db.commit()
    db.refresh(alert)
    return _serialize_alert(alert)


@router.patch(
    "/alerts/{alert_id}/status",
    response_model=AlertOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def update_alert_status(
    alert_id: int,
    payload: AlertStatusUpdateRequest,
    db: Session = Depends(get_db),
) -> AlertOut:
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
        db.query(UserNotification).filter(
            UserNotification.alert_id == alert_id,
            UserNotification.is_read.is_(False),
        ).update({"is_read": True, "read_at": now}, synchronize_session=False)
    else:
        alert.resolved_at = None

    db.commit()
    db.refresh(alert)
    return _serialize_alert(alert)


# ==============================================================================
# Notifications Endpoints
# ==============================================================================


@router.get(
    "/notifications",
    response_model=NotificationListOut,
    dependencies=[Depends(enforce_read_rate_limit)],
)
def list_notifications(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    unread_only: bool = Query(default=False),
    lat: Optional[float] = Query(default=None, ge=-90.0, le=90.0),
    lon: Optional[float] = Query(default=None, ge=-180.0, le=180.0),
    limit: int = Query(default=30, ge=1, le=200),
    db: Session = Depends(get_db),
) -> NotificationListOut:
    """List in-app notifications paired with alert details and unread badge count."""
    expire_outdated_alerts(db)
    is_demo = mode == "demo"
    chosen = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    if is_demo:
        ensure_demo_scenario_seeded(db, chosen, include_risk=True)

    q = (
        db.query(UserNotification)
        .join(EnvironmentalAlert, UserNotification.alert_id == EnvironmentalAlert.id)
        .filter(EnvironmentalAlert.is_simulated.is_(is_demo))
    )
    if is_demo and chosen:
        q = q.filter(EnvironmentalAlert.demo_scenario == chosen)

    all_rows = q.order_by(UserNotification.created_at.desc()).limit(200).all()
    unread_total = sum(1 for n in all_rows if not n.is_read)

    filtered = [n for n in all_rows if (not unread_only or not n.is_read)][:limit]
    items = [
        UserNotificationOut(
            id=n.id,
            alert_id=n.alert_id,
            user_id=n.user_id,
            is_read=n.is_read,
            read_at=n.read_at,
            delivery_channel=n.delivery_channel,
            created_at=n.created_at,
            alert=_serialize_alert(n.alert, lat, lon),
        )
        for n in filtered
        if n.alert is not None
    ]
    return NotificationListOut(
        unread_count=unread_total,
        total=len(all_rows),
        notifications=items,
    )


@router.post(
    "/notifications/{notification_id}/read",
    response_model=UserNotificationOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def mark_notification_read(
    notification_id: int,
    db: Session = Depends(get_db),
) -> UserNotificationOut:
    """Mark a single notification item as read."""
    notif = (
        db.query(UserNotification)
        .filter(UserNotification.id == notification_id)
        .first()
    )
    if not notif or not notif.alert:
        raise HTTPException(
            status_code=404, detail=f"Notification {notification_id} not found."
        )
    if not notif.is_read:
        notif.is_read = True
        notif.read_at = utc_now()
        db.commit()
        db.refresh(notif)
    return UserNotificationOut(
        id=notif.id,
        alert_id=notif.alert_id,
        user_id=notif.user_id,
        is_read=notif.is_read,
        read_at=notif.read_at,
        delivery_channel=notif.delivery_channel,
        created_at=notif.created_at,
        alert=_serialize_alert(notif.alert),
    )


@router.post(
    "/notifications/read-all",
    dependencies=[Depends(enforce_write_rate_limit)],
)
def mark_all_notifications_read(
    mode: str = Query(default="live", pattern="^(live|demo)$"),
    scenario: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Mark all unread notifications in the active scope (live or demo) as read."""
    is_demo = mode == "demo"
    chosen = scenario if scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    q = (
        db.query(UserNotification)
        .join(EnvironmentalAlert, UserNotification.alert_id == EnvironmentalAlert.id)
        .filter(
            UserNotification.is_read.is_(False),
            EnvironmentalAlert.is_simulated.is_(is_demo),
        )
    )
    if is_demo and chosen:
        q = q.filter(EnvironmentalAlert.demo_scenario == chosen)
    rows = q.all()
    now = utc_now()
    for r in rows:
        r.is_read = True
        r.read_at = now
    db.commit()
    return {"marked_read": len(rows), "mode": mode}


# ==============================================================================
# Alert Preferences Endpoints
# ==============================================================================


def _serialize_pref(pref) -> AlertPreferenceOut:
    settings = get_settings()
    email_configured = bool(
        settings.smtp_host and settings.smtp_from_email and settings.smtp_to_email
    )
    return AlertPreferenceOut(
        id=pref.id,
        user_id=pref.user_id,
        enabled=bool(pref.enabled),
        preferred_severity=pref.preferred_severity,
        enabled_categories=list(pref.enabled_categories or []),
        monitored_locations=list(pref.monitored_locations_json or []),
        notification_radius=float(pref.notification_radius),
        predictive_alerts_enabled=bool(pref.predictive_alerts_enabled),
        browser_notifications_enabled=bool(pref.browser_notifications_enabled),
        email_notifications_enabled=bool(pref.email_notifications_enabled),
        email_transport_configured=email_configured,
        updated_at=pref.updated_at,
    )


@router.get(
    "/alert-preferences",
    response_model=AlertPreferenceOut,
    dependencies=[Depends(enforce_read_rate_limit)],
)
def get_alert_preferences(
    user_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> AlertPreferenceOut:
    """Fetch persisted user or default workspace alert & delivery preferences."""
    pref = get_or_create_preferences(db, user_id=user_id)
    return _serialize_pref(pref)


@router.put(
    "/alert-preferences",
    response_model=AlertPreferenceOut,
    dependencies=[Depends(enforce_write_rate_limit)],
)
def update_alert_preferences(
    payload: AlertPreferenceUpdateRequest,
    user_id: Optional[int] = Query(default=None, ge=1),
    db: Session = Depends(get_db),
) -> AlertPreferenceOut:
    """Update and persist user alert severity, category, radius, and channel preferences."""
    pref = get_or_create_preferences(db, user_id=user_id)
    if payload.enabled is not None:
        pref.enabled = payload.enabled
    if payload.preferred_severity is not None:
        pref.preferred_severity = payload.preferred_severity
    if payload.enabled_categories is not None:
        pref.enabled_categories = [
            str(c).strip().lower() for c in payload.enabled_categories if str(c).strip()
        ]
    if payload.monitored_locations is not None:
        pref.monitored_locations_json = [
            item.model_dump() for item in payload.monitored_locations[:8]
        ]
    if payload.notification_radius is not None:
        pref.notification_radius = float(payload.notification_radius)
    if payload.predictive_alerts_enabled is not None:
        pref.predictive_alerts_enabled = payload.predictive_alerts_enabled
    if payload.browser_notifications_enabled is not None:
        pref.browser_notifications_enabled = payload.browser_notifications_enabled
    if payload.email_notifications_enabled is not None:
        pref.email_notifications_enabled = payload.email_notifications_enabled

    pref.updated_at = utc_now()
    db.commit()
    db.refresh(pref)
    return _serialize_pref(pref)
