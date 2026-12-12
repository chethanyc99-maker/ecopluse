"""Centralized Smart Environmental Alert, Deduplication, Preference & Notification Engine.

Distinguishes strictly across four alert types:
1. `current_condition`: AQI thresholds/spikes (US EPA AQI 0-500 clearly identified, with CPCB NAQI
   noted when eligible in India), PM2.5/PM10, NO2/SO2/O3, heat stress, rain/flood, and NASA FIRMS
   satellite thermal anomalies (never treated as confirmed fires without verification).
2. `ai_anomaly`: Sudden anomalies detected via Isolation Forest / statistical deviation checks.
3. `predictive_warning`: Forward risk increases computed by the Predictive Environmental Risk Engine
   when valid forecast inputs exist (never fabricated when unavailable or stale).
4. `community_report`: Localized citizen hazard submissions and moderated/verified incidents.
"""

from __future__ import annotations

from datetime import datetime, timedelta
import logging
import smtplib
from email.message import EmailMessage
from typing import Any, Dict, Iterable, List, Optional, Tuple

from sqlalchemy.orm import Session

from ..config import Settings, get_settings
from ..models import (
    AlertPreference,
    EnvironmentalAlert,
    HazardReport,
    UserNotification,
)
from ..utils import haversine_km, to_iso_utc, utc_now
from .push_service import dispatch_push_for_alert

logger = logging.getLogger("ecopulse.alerts")

AQI_STANDARD_LABEL = "US EPA AQI (0-500)"

SEVERITY_RANK: Dict[str, int] = {
    "LOW": 1,
    "MODERATE": 2,
    "HIGH": 3,
    "CRITICAL": 4,
}

CATEGORY_DOMAIN_MAP: Dict[str, str] = {
    "air_quality_spike": "air_pollution",
    "unusual_pm_levels": "air_pollution",
    "unusual_gas_pollutants": "air_pollution",
    "air_pollution": "air_pollution",
    "extreme_heat": "heat_stress",
    "heat_stress": "heat_stress",
    "excessive_heat": "heat_stress",
    "anomaly": "anomaly",
    "ai_anomaly": "anomaly",
    "nearby_fire_hotspot": "fire_thermal",
    "fire_hotspot": "fire_thermal",
    "fire_thermal": "fire_thermal",
    "repeated_smoke_reports": "community_reports",
    "waste_burning": "community_reports",
    "smoke": "community_reports",
    "dust_pollution": "community_reports",
    "industrial_pollution": "community_reports",
    "stagnant_water": "community_reports",
    "water_stagnation_report": "community_reports",
    "flooding": "community_reports",
    "flood_warning": "community_reports",
    "other": "community_reports",
    "community_reports": "community_reports",
    "predictive_environmental_risk": "predictive_warning",
    "predictive_warning": "predictive_warning",
}

REPORT_CATEGORY_LABELS: Dict[str, str] = {
    "waste_burning": "Waste Burning",
    "smoke": "Localized Smoke",
    "dust_pollution": "Dust Pollution",
    "stagnant_water": "Stagnant Water",
    "flooding": "Flood Hazard",
    "excessive_heat": "Excessive Heat",
    "industrial_pollution": "Industrial Pollution",
    "other": "Environmental Hazard",
}


def normalize_category_domain(category: Optional[str]) -> str:
    key = str(category or "").strip().lower()
    return CATEGORY_DOMAIN_MAP.get(key, key or "other")


def expire_outdated_alerts(db: Session, now: Optional[datetime] = None) -> int:
    """Transition expired active alerts to `expired` while preserving full history."""
    ref_now = now or utc_now()
    updated = (
        db.query(EnvironmentalAlert)
        .filter(
            EnvironmentalAlert.status == "active",
            EnvironmentalAlert.expires_at.is_not(None),
            EnvironmentalAlert.expires_at < ref_now,
        )
        .update({"status": "expired"}, synchronize_session=False)
    )
    if updated:
        db.commit()
    return int(updated or 0)


def get_or_create_preferences(
    db: Session, user_id: Optional[int] = None
) -> AlertPreference:
    """Return persisted alert preferences or create safe documented defaults."""
    query = db.query(AlertPreference)
    if user_id is None:
        pref = query.filter(AlertPreference.user_id.is_(None)).first()
    else:
        pref = query.filter(AlertPreference.user_id == user_id).first()

    if pref is None:
        now = utc_now()
        pref = AlertPreference(
            user_id=user_id,
            enabled=True,
            preferred_severity="MODERATE",
            enabled_categories=[
                "air_pollution",
                "heat_stress",
                "anomaly",
                "fire_thermal",
                "community_reports",
                "predictive_warning",
            ],
            monitored_locations_json=[],
            notification_radius=10.0,
            predictive_alerts_enabled=True,
            browser_notifications_enabled=False,
            email_notifications_enabled=False,
            created_at=now,
            updated_at=now,
        )
        db.add(pref)
        db.commit()
        db.refresh(pref)
    return pref


def should_notify_for_alert(pref: AlertPreference, alert: EnvironmentalAlert) -> bool:
    """Apply user severity, category, predictive, and geographic proximity rules."""
    if not pref.enabled:
        return False

    min_rank = SEVERITY_RANK.get(str(pref.preferred_severity or "LOW").upper(), 1)
    alert_rank = SEVERITY_RANK.get(str(alert.severity or "LOW").upper(), 1)
    if alert_rank < min_rank:
        return False

    if alert.alert_type == "predictive_warning" and not pref.predictive_alerts_enabled:
        return False

    enabled_cats = [str(c).strip().lower() for c in (pref.enabled_categories or []) if c]
    if enabled_cats and "all" not in enabled_cats:
        alert_cat = str(alert.category or "").strip().lower()
        alert_domain = normalize_category_domain(alert_cat)
        if alert_cat not in enabled_cats and alert_domain not in enabled_cats:
            return False

    # Spatial proximity guard: live alerts must fall within radius when monitored locations exist
    monitored = pref.monitored_locations_json or []
    if (
        not alert.is_simulated
        and monitored
        and alert.latitude is not None
        and alert.longitude is not None
    ):
        matched_any = False
        for loc in monitored:
            try:
                lat = float(loc.get("latitude"))
                lon = float(loc.get("longitude"))
                rad = float(loc.get("radius_km") or pref.notification_radius or 10.0)
            except (TypeError, ValueError):
                continue
            if haversine_km(lat, lon, alert.latitude, alert.longitude) <= max(2.0, rad):
                matched_any = True
                break
        if not matched_any:
            return False

    return True


def _dispatch_optional_email(settings: Settings, alert: EnvironmentalAlert) -> bool:
    """Send optional SMTP alert email strictly when backend SMTP settings are configured."""
    if not (
        settings.smtp_host
        and settings.smtp_from_email
        and settings.smtp_to_email
    ):
        return False
    try:
        msg = EmailMessage()
        msg["Subject"] = f"[GreenPulse {alert.severity}] {alert.title}"
        msg["From"] = settings.smtp_from_email
        msg["To"] = settings.smtp_to_email
        msg.set_content(
            f"Location: {alert.location_name}\n"
            f"Severity: {alert.severity}\n"
            f"Category: {alert.category} ({alert.alert_type})\n"
            f"Detected At: {to_iso_utc(alert.detected_at)}\n"
            f"Source: {alert.data_source or alert.source_type}\n\n"
            f"{alert.explanation}\n\n"
            f"Recommended Action: {alert.recommended_action}\n"
        )
        with smtplib.SMTP(settings.smtp_host, settings.smtp_port, timeout=6) as server:
            server.ehlo()
            if settings.smtp_username and settings.smtp_password:
                server.starttls()
                server.login(settings.smtp_username, settings.smtp_password)
            server.send_message(msg)
        return True
    except Exception as exc:
        logger.warning("Optional SMTP alert dispatch failed gracefully: %s", exc)
        return False


def create_notification_for_alert(
    db: Session,
    alert: EnvironmentalAlert,
    *,
    user_id: Optional[int] = None,
    bypass_preference_filter: bool = False,
) -> Optional[UserNotification]:
    """Create an in-app UserNotification row for an alert if preferences permit and not duplicated."""
    pref = get_or_create_preferences(db, user_id=user_id)
    if not bypass_preference_filter and not should_notify_for_alert(pref, alert):
        return None

    existing_q = db.query(UserNotification).filter(
        UserNotification.alert_id == alert.id
    )
    if user_id is None:
        existing_q = existing_q.filter(UserNotification.user_id.is_(None))
    else:
        existing_q = existing_q.filter(UserNotification.user_id == user_id)

    existing = existing_q.first()
    if existing is not None:
        return existing

    channels = ["in_app"]
    if pref.email_notifications_enabled and not alert.is_simulated:
        if _dispatch_optional_email(get_settings(), alert):
            channels.append("email")

    if not alert.is_simulated:
        try:
            push_res = dispatch_push_for_alert(db, alert, pref=pref)
            if push_res.get("delivered", 0) > 0:
                channels.append("web_push")
        except Exception as exc:
            logger.warning("Non-fatal Web Push hook error: %s", exc)

    notif = UserNotification(
        alert_id=alert.id,
        user_id=user_id,
        is_read=False,
        delivery_channel="+".join(channels),
        created_at=utc_now(),
    )
    db.add(notif)
    return notif


def _is_within_spatial_scope(
    a: EnvironmentalAlert,
    lat: Optional[float],
    lon: Optional[float],
    location_name: str,
    radius_km: float,
) -> bool:
    if lat is not None and lon is not None and a.latitude is not None and a.longitude is not None:
        return haversine_km(lat, lon, a.latitude, a.longitude) <= max(15.0, float(radius_km))
    return (a.location_name or "").strip().lower() == (location_name or "").strip().lower()


def _should_escalate(existing: EnvironmentalAlert, spec: Dict[str, Any]) -> bool:
    new_rank = SEVERITY_RANK.get(spec["severity"], 1)
    old_rank = SEVERITY_RANK.get(existing.severity, 1)
    if new_rank > old_rank:
        return True

    new_score = spec.get("risk_score")
    old_score = existing.risk_score
    if new_score is not None and old_score is not None and (float(new_score) - float(old_score)) >= 18.0:
        return True

    old_meta = existing.metadata_json or {}
    new_meta = spec.get("metadata") or {}
    old_aqi = (old_meta.get("triggering_indicators") or {}).get("aqi")
    new_aqi = (new_meta.get("triggering_indicators") or {}).get("aqi")
    if old_aqi is not None and new_aqi is not None and (float(new_aqi) - float(old_aqi)) >= 30.0:
        return True

    return False


def upsert_alert_with_dedup(
    db: Session,
    spec: Dict[str, Any],
    *,
    radius_km: float = 10.0,
    now: Optional[datetime] = None,
    bypass_preference_filter: bool = False,
) -> Tuple[Optional[EnvironmentalAlert], bool]:
    """Insert a new alert or update an active ongoing condition within cooldown without spamming.

    Returns `(alert_or_none_if_dedup_updated, is_newly_created)`.
    """
    settings = get_settings()
    ref_now = now or utc_now()
    cooldown_cutoff = ref_now - timedelta(minutes=settings.alert_cooldown_minutes)

    is_sim = bool(spec.get("is_simulated", False))
    demo_sc = spec.get("demo_scenario")
    alert_type = spec.get("alert_type", "current_condition")
    category = spec["category"]
    loc_name = spec["location_name"]
    lat = spec.get("latitude")
    lon = spec.get("longitude")

    candidates = (
        db.query(EnvironmentalAlert)
        .filter(
            EnvironmentalAlert.status.in_(("active", "acknowledged")),
            EnvironmentalAlert.alert_type == alert_type,
            EnvironmentalAlert.category == category,
            EnvironmentalAlert.is_simulated.is_(is_sim),
            EnvironmentalAlert.demo_scenario == demo_sc,
            EnvironmentalAlert.detected_at >= cooldown_cutoff,
        )
        .order_by(EnvironmentalAlert.detected_at.desc())
        .all()
    )

    # Secondary cooldown match: for live risk scans within same location across threshold categories,
    # prevent emitting redundant identical-condition threshold noise inside the same cooldown window.
    matching = next(
        (
            a
            for a in candidates
            if _is_within_spatial_scope(a, lat, lon, loc_name, radius_km)
            and (
                alert_type != "predictive_warning"
                or (a.metadata_json or {}).get("horizon_hours")
                == (spec.get("metadata") or {}).get("horizon_hours")
            )
        ),
        None,
    )

    if matching is not None and not _should_escalate(matching, spec):
        meta = dict(matching.metadata_json or {})
        new_meta = dict(spec.get("metadata") or {})
        meta.update(new_meta)
        meta["occurrence_count"] = int(meta.get("occurrence_count", 1)) + 1
        meta["last_updated_at"] = to_iso_utc(ref_now)

        matching.explanation = spec["explanation"]
        matching.recommended_action = spec["recommended_action"]
        if spec.get("risk_score") is not None:
            matching.risk_score = spec["risk_score"]
        matching.expires_at = ref_now + timedelta(hours=settings.alert_expiry_hours)
        matching.metadata_json = meta
        return None, False

    title = spec["title"]
    if is_sim and not title.startswith("[DEMO]"):
        title = f"[DEMO] {title}"
    elif spec.get("is_uncertain") and "[UNCERTAIN]" not in title and "[REPORTED" not in title:
        title = f"[UNCERTAIN] {title}"

    meta_payload = dict(spec.get("metadata") or {})
    meta_payload.setdefault("occurrence_count", 1)
    meta_payload.setdefault("first_detected_at", to_iso_utc(ref_now))
    meta_payload["last_updated_at"] = to_iso_utc(ref_now)

    created = EnvironmentalAlert(
        assessment_id=spec.get("assessment_id"),
        report_id=spec.get("report_id"),
        title=title[:200],
        location_name=loc_name[:160],
        latitude=lat,
        longitude=lon,
        severity=spec["severity"],
        category=category[:64],
        alert_type=alert_type,
        explanation=spec["explanation"],
        recommended_action=spec["recommended_action"],
        status="active",
        source_type=spec.get("source_type", "automated_threshold"),
        data_source=(spec.get("data_source") or "EcoPulse Alert Engine")[:160],
        risk_score=spec.get("risk_score"),
        metadata_json=meta_payload,
        verification_status=spec.get("verification_status", "unverified_preliminary"),
        expires_at=spec.get("expires_at") or (ref_now + timedelta(hours=settings.alert_expiry_hours)),
        is_uncertain=bool(spec.get("is_uncertain", False)),
        uncertainty_reason=spec.get("uncertainty_reason"),
        is_simulated=is_sim,
        demo_scenario=demo_sc,
        detected_at=ref_now,
    )
    db.add(created)
    db.flush()
    create_notification_for_alert(
        db, created, bypass_preference_filter=bypass_preference_filter
    )
    return created, True


def _build_current_condition_candidates(
    *,
    location_name: str,
    latitude: float,
    longitude: float,
    radius_km: float,
    aqi: Optional[float],
    cpcb_aqi: Optional[float],
    pm25: Optional[float],
    pm10: Optional[float],
    no2: Optional[float],
    so2: Optional[float],
    o3: Optional[float],
    temperature_c: Optional[float],
    humidity_pct: Optional[float],
    apparent_temp_c: Optional[float],
    wind_speed_kmh: Optional[float],
    precip_24h_mm: Optional[float],
    forecast_precip_24h_mm: Optional[float],
    aqi_delta: float,
    pm25_delta: float,
    firms_fires: Iterable[Dict[str, Any]],
    nearby_reports: Iterable[HazardReport],
    quality_info: Optional[Dict[str, Any]],
    assessment_id: Optional[int],
    risk_score: Optional[float],
    is_simulated: bool,
    demo_scenario: Optional[str],
    settings: Settings,
) -> List[Dict[str, Any]]:
    candidates: List[Dict[str, Any]] = []
    q_info = quality_info or {}
    freshness = q_info.get("freshness") or {}
    has_station = bool(q_info.get("has_physical_station"))
    fires = list(firms_fires or [])
    reports = list(nearby_reports or [])

    uncertainty_parts: List[str] = []
    if freshness.get("is_stale"):
        uncertainty_parts.append(f"Underlying telemetry is stale ({freshness.get('label', 'stale')}).")
    if not is_simulated and not has_station:
        uncertainty_parts.append("Derived from gridded modeled data without local ground station confirmation.")

    ver_status = (
        "verified_sensor"
        if has_station and not freshness.get("is_stale")
        else ("simulated_demo" if is_simulated else "unverified_preliminary")
    )
    base_source = (
        "EcoPulse Demo Simulator"
        if is_simulated
        else ("OpenAQ / CPCB Station + Open-Meteo" if has_station else "Open-Meteo Gridded Analysis")
    )

    cpcb_note = f" CPCB National AQI estimate: {round(cpcb_aqi)}." if cpcb_aqi is not None else ""

    # 1. Sudden AQI increase or threshold breach (US EPA AQI 0-500 clearly identified)
    if aqi is not None and (
        aqi >= settings.aqi_moderate_threshold or aqi_delta >= settings.aqi_spike_delta_threshold
    ):
        sev = (
            "CRITICAL"
            if aqi >= 201.0
            else ("HIGH" if aqi >= settings.aqi_alert_threshold or aqi_delta >= settings.aqi_spike_delta_threshold + 15.0 else "MODERATE")
        )
        spike_text = f" (ΔAQI {aqi_delta:+.1f} vs trailing baseline)" if abs(aqi_delta) >= 8.0 else ""
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"{'CRITICAL' if sev == 'CRITICAL' else 'WARNING'}: Air Quality Alert in {location_name} (AQI {round(aqi)})",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": sev,
                "category": "air_quality_spike",
                "alert_type": "current_condition",
                "explanation": (
                    f"{AQI_STANDARD_LABEL} reached {aqi:.0f}{spike_text}; threshold reference is "
                    f"{settings.aqi_alert_threshold:.0f}.{cpcb_note} Light wind ({wind_speed_kmh or 0:.1f} km/h) "
                    "and recent pollutant load increase respiratory exposure risk."
                ),
                "recommended_action": (
                    "Avoid strenuous outdoor activity and keep indoor air filtered."
                    if sev in ("HIGH", "CRITICAL")
                    else "Sensitive groups should limit prolonged outdoor exertion and monitor AQI trends."
                ),
                "source_type": "automated_threshold",
                "data_source": base_source,
                "risk_score": risk_score,
                "verification_status": ver_status,
                "is_uncertain": bool(uncertainty_parts),
                "uncertainty_reason": " ".join(uncertainty_parts) or None,
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "aqi_standard": AQI_STANDARD_LABEL,
                    "triggering_indicators": {
                        "aqi": round(aqi, 1),
                        "cpcb_aqi": round(cpcb_aqi, 1) if cpcb_aqi is not None else None,
                        "aqi_delta": round(aqi_delta, 1),
                        "pm25": round(pm25, 1) if pm25 is not None else None,
                        "threshold_aqi": settings.aqi_alert_threshold,
                    },
                },
            }
        )

    # 2. High PM2.5 / PM10 Particulate Alert
    if (pm25 is not None and (pm25 >= settings.pm25_moderate_threshold or pm25_delta >= settings.pm25_spike_delta_threshold)) or (
        pm10 is not None and pm10 >= settings.pm10_moderate_threshold
    ):
        pm_sev = (
            "CRITICAL"
            if (pm25 or 0) >= 150.0 or (pm10 or 0) >= 300.0
            else (
                "HIGH"
                if (pm25 or 0) >= settings.pm25_alert_threshold
                or (pm10 or 0) >= settings.pm10_alert_threshold
                or pm25_delta >= settings.pm25_spike_delta_threshold + 10.0
                else "MODERATE"
            )
        )
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"Particulate Alert: Elevated PM2.5 / PM10 in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": pm_sev,
                "category": "unusual_pm_levels",
                "alert_type": "current_condition",
                "explanation": (
                    f"PM2.5 is {pm25 or 0:.1f} µg/m³ (Δ {pm25_delta:+.1f} µg/m³) and PM10 is {pm10 or 0:.1f} µg/m³, "
                    f"exceeding EcoPulse advisory thresholds ({settings.pm25_moderate_threshold}/{settings.pm10_moderate_threshold} µg/m³)."
                ),
                "recommended_action": "Reduce prolonged outdoor exposure, close street-facing windows, and use N95/FFP2 protection outdoors during peaks.",
                "source_type": "automated_threshold",
                "data_source": base_source,
                "risk_score": risk_score,
                "verification_status": ver_status,
                "is_uncertain": bool(uncertainty_parts),
                "uncertainty_reason": " ".join(uncertainty_parts) or None,
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "aqi_standard": AQI_STANDARD_LABEL,
                    "triggering_indicators": {
                        "pm25": round(pm25, 1) if pm25 is not None else None,
                        "pm10": round(pm10, 1) if pm10 is not None else None,
                        "pm25_delta": round(pm25_delta, 1),
                    },
                },
            }
        )

    # 3. Unusual NO2, SO2, O3 Gas Pollutant Readings
    gas_breaches: List[str] = []
    gas_sev = "MODERATE"
    if no2 is not None and no2 >= 120.0:
        gas_breaches.append(f"NO2 {no2:.1f} µg/m³")
        if no2 >= settings.no2_alert_threshold:
            gas_sev = "HIGH"
    if so2 is not None and so2 >= 50.0:
        gas_breaches.append(f"SO2 {so2:.1f} µg/m³")
        if so2 >= settings.so2_alert_threshold:
            gas_sev = "HIGH"
    if o3 is not None and o3 >= settings.o3_alert_threshold:
        gas_breaches.append(f"O3 {o3:.1f} µg/m³")
        if o3 >= 180.0:
            gas_sev = "HIGH"

    if gas_breaches:
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"Unusual Gaseous Pollutants Detected in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": gas_sev,
                "category": "unusual_gas_pollutants",
                "alert_type": "current_condition",
                "explanation": (
                    f"Elevated reactive/combustion gases observed: {', '.join(gas_breaches)}. "
                    "Evaluated against WHO/CPCB reference concentration guidelines."
                ),
                "recommended_action": "Avoid high-traffic corridors and midday photochemical ozone peaks; ventilate spaces away from roadside exhaust.",
                "source_type": "automated_threshold",
                "data_source": base_source,
                "risk_score": risk_score,
                "verification_status": ver_status,
                "is_uncertain": bool(uncertainty_parts),
                "uncertainty_reason": " ".join(uncertainty_parts) or None,
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "no2": round(no2, 1) if no2 is not None else None,
                        "so2": round(so2, 1) if so2 is not None else None,
                        "o3": round(o3, 1) if o3 is not None else None,
                    },
                },
            }
        )

    # 4. Extreme Temperature & Heat Stress Risk
    eff_heat = max(
        [v for v in (temperature_c, apparent_temp_c) if v is not None],
        default=None,
    )
    if eff_heat is not None and eff_heat >= settings.heat_moderate_threshold_c:
        heat_sev = (
            "CRITICAL"
            if eff_heat >= 43.0
            else ("HIGH" if eff_heat >= settings.heat_alert_threshold_c else "MODERATE")
        )
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"{'EXTREME HEAT' if heat_sev in ('HIGH', 'CRITICAL') else 'Heat Stress'} Advisory in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": heat_sev,
                "category": "extreme_heat",
                "alert_type": "current_condition",
                "explanation": (
                    f"Ambient temperature {temperature_c or eff_heat:.1f}°C (apparent heat index {eff_heat:.1f}°C, "
                    f"RH {humidity_pct or 0:.0f}%) increases heat exhaustion and dehydration risk."
                ),
                "recommended_action": "Hydrate frequently, reschedule heavy outdoor labor to cool morning/evening windows, and check on heat-vulnerable individuals.",
                "source_type": "automated_threshold",
                "data_source": base_source,
                "risk_score": risk_score,
                "verification_status": ver_status,
                "is_uncertain": bool(freshness.get("is_stale")),
                "uncertainty_reason": " ".join(uncertainty_parts) if freshness.get("is_stale") else None,
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "temperature_c": round(temperature_c, 1) if temperature_c is not None else None,
                        "apparent_temp_c": round(apparent_temp_c, 1) if apparent_temp_c is not None else None,
                        "humidity_pct": round(humidity_pct, 1) if humidity_pct is not None else None,
                    },
                },
            }
        )

    # 5. Flood / Heavy Runoff Warning
    eff_rain = max(precip_24h_mm or 0.0, forecast_precip_24h_mm or 0.0)
    if eff_rain >= settings.rain_flood_threshold_mm:
        flood_sev = "CRITICAL" if eff_rain >= 90.0 else "HIGH"
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"WARNING: Flood & Heavy Runoff Hazard in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": flood_sev,
                "category": "flood_warning",
                "alert_type": "current_condition",
                "explanation": (
                    f"24h rainfall/forecast runoff ({eff_rain:.1f} mm) exceeds {settings.rain_flood_threshold_mm:.0f} mm "
                    "trigger threshold for urban waterlogging."
                ),
                "recommended_action": "Avoid flooded underpasses and standing floodwater; inspect local storm drainage bottlenecks.",
                "source_type": "automated_threshold",
                "data_source": base_source,
                "risk_score": risk_score,
                "verification_status": ver_status,
                "is_uncertain": bool(freshness.get("is_stale")),
                "uncertainty_reason": " ".join(uncertainty_parts) if freshness.get("is_stale") else None,
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "precip_24h_mm": round(precip_24h_mm or 0.0, 1),
                        "forecast_precip_24h_mm": round(forecast_precip_24h_mm or 0.0, 1),
                    },
                },
            }
        )

    # 6. NASA FIRMS Satellite Thermal Anomalies (NEVER treated as confirmed fire on its own)
    if fires:
        max_frp = max((float(f.get("frp") or f.get("frp_mw") or 0.0) for f in fires), default=0.0)
        fire_sev = (
            "CRITICAL"
            if (max_frp >= 25.0 and ((pm25 or 0.0) >= 55.5 or len(fires) >= 2))
            else ("HIGH" if len(fires) >= 2 or max_frp >= 15.0 else "MODERATE")
        )
        nearest_dist = min((float(f.get("distance_km") or 0.0) for f in fires), default=0.0)
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"Satellite Thermal Anomaly Near {location_name} ({len(fires)} FIRMS detection{'s' if len(fires) > 1 else ''})",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": fire_sev,
                "category": "nearby_fire_hotspot",
                "alert_type": "current_condition",
                "explanation": (
                    f"{len(fires)} NASA FIRMS thermal detection(s) detected within {round(radius_km, 1)} km "
                    f"(nearest {nearest_dist:.1f} km, peak FRP {max_frp:.1f} MW). "
                    "Satellite thermal anomalies indicate intense heat signatures and do NOT automatically confirm open fire or waste burning without ground verification."
                ),
                "recommended_action": "Monitor downwind smoke plume and PM2.5; dispatch ground verification before escalating as a confirmed fire incident.",
                "source_type": "satellite_detection",
                "data_source": "EcoPulse Demo Simulator" if is_simulated else "NASA FIRMS Satellite Thermal Feed",
                "risk_score": risk_score,
                "verification_status": "simulated_demo" if is_simulated else "satellite_thermal_anomaly",
                "is_uncertain": True,
                "uncertainty_reason": (
                    "Satellite thermal anomaly only — requires ground confirmation (could reflect industrial heat, flaring, or agricultural burn)."
                ),
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "firms_detections": len(fires),
                        "peak_frp_mw": round(max_frp, 1),
                        "nearest_distance_km": round(nearest_dist, 1),
                    },
                },
            }
        )

    # 7. Repeated Citizen Smoke Reports compound signal
    fire_reports = [r for r in reports if r.category in ("waste_burning", "smoke")]
    if len(fire_reports) >= 2:
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"WARNING: Repeated Localized Smoke / Burning Reports in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": "HIGH",
                "category": "repeated_smoke_reports",
                "alert_type": "community_report",
                "explanation": (
                    f"{len(fire_reports)} citizen smoke/waste-burning reports clustered within {round(radius_km, 1)} km "
                    f"(ambient PM2.5 {pm25 or 0:.1f} µg/m³)."
                ),
                "recommended_action": "Close nearby windows and notify local municipal responders to inspect suspected open burning.",
                "source_type": "citizen_report",
                "data_source": "EcoPulse Citizen Reporting Feed",
                "risk_score": risk_score,
                "verification_status": "corroborated" if any(r.verification_status == "verified" for r in fire_reports) else "unverified_preliminary",
                "is_uncertain": not any(r.verification_status == "verified" for r in fire_reports),
                "uncertainty_reason": (
                    None
                    if any(r.verification_status == "verified" for r in fire_reports)
                    else "Clustered unverified citizen reports awaiting responder verification."
                ),
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "nearby_smoke_reports": len(fire_reports),
                        "pm25": round(pm25, 1) if pm25 is not None else None,
                    },
                },
            }
        )

    return candidates


def evaluate_current_and_anomaly_alerts(
    db: Session,
    *,
    location_name: str,
    latitude: float,
    longitude: float,
    radius_km: float = 10.0,
    aqi: Optional[float] = None,
    cpcb_aqi: Optional[float] = None,
    pm25: Optional[float] = None,
    pm10: Optional[float] = None,
    no2: Optional[float] = None,
    so2: Optional[float] = None,
    o3: Optional[float] = None,
    temperature_c: Optional[float] = None,
    humidity_pct: Optional[float] = None,
    apparent_temp_c: Optional[float] = None,
    wind_speed_kmh: Optional[float] = None,
    precip_24h_mm: Optional[float] = None,
    forecast_precip_24h_mm: Optional[float] = None,
    aqi_delta: float = 0.0,
    pm25_delta: float = 0.0,
    firms_fires: Optional[List[Dict[str, Any]]] = None,
    nearby_reports: Optional[List[HazardReport]] = None,
    quality_info: Optional[Dict[str, Any]] = None,
    anomaly_detected: bool = False,
    anomaly_summary: Optional[str] = None,
    ml_output: Optional[Dict[str, Any]] = None,
    assessment_id: Optional[int] = None,
    risk_score: Optional[float] = None,
    recommended_action: Optional[str] = None,
    is_simulated: bool = False,
    demo_scenario: Optional[str] = None,
    now: Optional[datetime] = None,
) -> Dict[str, Any]:
    """Evaluate all threshold and AI anomaly alert rules, deduplicate cleanly, and return alerts."""
    settings = get_settings()
    ref_now = now or utc_now()
    expire_outdated_alerts(db, ref_now)

    candidates = _build_current_condition_candidates(
        location_name=location_name,
        latitude=latitude,
        longitude=longitude,
        radius_km=radius_km,
        aqi=aqi,
        cpcb_aqi=cpcb_aqi,
        pm25=pm25,
        pm10=pm10,
        no2=no2,
        so2=so2,
        o3=o3,
        temperature_c=temperature_c,
        humidity_pct=humidity_pct,
        apparent_temp_c=apparent_temp_c,
        wind_speed_kmh=wind_speed_kmh,
        precip_24h_mm=precip_24h_mm,
        forecast_precip_24h_mm=forecast_precip_24h_mm,
        aqi_delta=aqi_delta,
        pm25_delta=pm25_delta,
        firms_fires=firms_fires or [],
        nearby_reports=nearby_reports or [],
        quality_info=quality_info,
        assessment_id=assessment_id,
        risk_score=risk_score,
        is_simulated=is_simulated,
        demo_scenario=demo_scenario,
        settings=settings,
    )

    # AI Anomaly Alert candidate (explicitly separated as `ai_anomaly`)
    if anomaly_detected and (risk_score is None or risk_score >= 40.0):
        ml_info = ml_output or {}
        persistence = ml_info.get("persistence") or {}
        is_transient = bool(persistence.get("is_transient"))
        top_feats = [
            f"{f['feature']} ({f['z_score']:+.1f}σ)"
            for f in (ml_info.get("top_deviating_features") or [])[:3]
        ]
        anom_sev = (
            "CRITICAL"
            if (risk_score or 0.0) >= 81.0
            else ("HIGH" if (risk_score or 0.0) >= 58.0 or persistence.get("is_persistent") else "MODERATE")
        )
        candidates.append(
            {
                "assessment_id": assessment_id,
                "title": f"AI Anomaly Detected in {location_name}",
                "location_name": location_name,
                "latitude": latitude,
                "longitude": longitude,
                "severity": anom_sev,
                "category": "anomaly",
                "alert_type": "ai_anomaly",
                "explanation": (
                    f"{anomaly_summary or 'Unusual multivariate environmental deviation detected.'} "
                    + (f"Top deviating features: {', '.join(top_feats)}." if top_feats else "")
                ).strip(),
                "recommended_action": recommended_action
                or "Verify local conditions, limit prolonged outdoor exertion, and monitor subsequent telemetry intervals for persistence.",
                "source_type": "ai_anomaly_engine",
                "data_source": (
                    "EcoPulse Demo Simulator"
                    if is_simulated
                    else ("Experimental Isolation Forest + Statistical Rules" if ml_info.get("ml_active") else "Statistical Deviation Detector")
                ),
                "risk_score": risk_score,
                "verification_status": (
                    "simulated_demo"
                    if is_simulated
                    else ("corroborated" if persistence.get("is_persistent") else "unverified_preliminary")
                ),
                "is_uncertain": is_transient or not (quality_info or {}).get("has_physical_station"),
                "uncertainty_reason": (
                    "Single-point anomaly pending consecutive persistence check."
                    if is_transient
                    else (
                        "Evaluated on modeled telemetry without physical ground station confirmation."
                        if not is_simulated and not (quality_info or {}).get("has_physical_station")
                        else None
                    )
                ),
                "is_simulated": is_simulated,
                "demo_scenario": demo_scenario,
                "metadata": {
                    "triggering_indicators": {
                        "risk_score": risk_score,
                        "anomaly_score": ml_info.get("raw_decision_score"),
                        "persistence_status": persistence.get("persistence_status"),
                        "top_features": top_feats,
                    },
                },
            }
        )

    created_alerts: List[EnvironmentalAlert] = []
    updated_count = 0
    for spec in candidates:
        alert_obj, was_created = upsert_alert_with_dedup(
            db, spec, radius_km=radius_km, now=ref_now
        )
        if was_created and alert_obj is not None:
            created_alerts.append(alert_obj)
        else:
            updated_count += 1

    # Prioritize CRITICAL / HIGH / current_condition when selecting primary generated_alert
    created_alerts.sort(
        key=lambda a: (
            SEVERITY_RANK.get(a.severity, 0),
            1 if a.category == "nearby_fire_hotspot" else 0,
        ),
        reverse=True,
    )
    return {
        "created_alerts": created_alerts,
        "updated_existing_count": updated_count,
        "primary_alert": created_alerts[0] if created_alerts else None,
    }


def evaluate_predictive_early_warning(
    db: Session,
    *,
    predictive_result: Dict[str, Any],
    radius_km: float = 10.0,
    now: Optional[datetime] = None,
) -> Optional[EnvironmentalAlert]:
    """Generate a predictive early-warning alert when future risk deteriorates significantly."""
    settings = get_settings()
    if not predictive_result:
        return None

    ref_now = now or utc_now()
    warnings = predictive_result.get("warnings") or []
    # Never trigger predictive alerts when feeds are unavailable or stale
    if any(
        "unavailable" in str(w).lower() or "outdated" in str(w).lower()
        for w in warnings
    ):
        return None

    pred = predictive_result.get("predicted_risk") or {}
    cur = predictive_result.get("current_risk") or {}
    pred_score = pred.get("risk_score")
    cur_score = cur.get("risk_score")
    if pred_score is None:
        return None

    horizon = int(predictive_result.get("horizon_hours") or 6)
    trend = predictive_result.get("risk_trend") or "stable"
    score_jump = (
        float(pred_score) - float(cur_score)
        if cur_score is not None
        else 0.0
    )

    should_warn = (
        float(pred_score) >= settings.predictive_risk_alert_threshold
        or (
            score_jump >= settings.predictive_risk_delta_threshold
            and float(pred_score) >= 45.0
            and trend == "increasing"
        )
    )
    if not should_warn:
        return None

    loc = predictive_result.get("location") or {}
    loc_name = loc.get("name") or "Monitored Location"
    lat = float(loc.get("latitude", settings.default_latitude))
    lon = float(loc.get("longitude", settings.default_longitude))
    is_sim = bool(predictive_result.get("is_simulated", False))
    demo_sc = predictive_result.get("scenario")
    model_info = predictive_result.get("model_information") or {}
    factors = predictive_result.get("contributing_factors") or []
    recs = predictive_result.get("recommendations") or []

    severity = (
        "CRITICAL"
        if float(pred_score) >= 81.0
        else ("HIGH" if float(pred_score) >= 61.0 else "MODERATE")
    )

    reason_bits = "; ".join(str(f.get("detail") or f.get("factor")) for f in factors[:3] if f)
    uncertainty_flag = bool(
        model_info.get("is_baseline_fallback")
        or model_info.get("confidence") is None
        or float(model_info.get("confidence") or 1.0) < 0.55
    )
    uncertainty_msg = (
        model_info.get("status_notice")
        or "Forecast uncertainty reflects modeled horizon decay and limited local history."
        if uncertainty_flag
        else None
    )

    cur_label = f"{cur_score}/100" if cur_score is not None else "N/A"
    explanation = (
        f"Environmental risk is expected to {trend if trend in ('increasing', 'decreasing') else 'remain elevated'} "
        f"significantly in {loc_name} over the next {horizon} hours "
        f"(Current: {cur_label} → Predicted +{horizon}H: {pred_score}/100, {pred.get('risk_category')}). "
        + (f"Drivers: {reason_bits}. " if reason_bits else "")
        + "Monitor air quality and limit prolonged outdoor exposure if conditions deteriorate."
    )
    rec_action = (
        recs[0].get("action_text")
        if recs
        else "Monitor upcoming hourly air quality updates and reschedule prolonged outdoor exertion."
    )

    spec = {
        "title": f"EARLY WARNING (+{horizon}H): Environmental Risk Escalating in {loc_name}",
        "location_name": loc_name,
        "latitude": lat,
        "longitude": lon,
        "severity": severity,
        "category": "predictive_warning",
        "alert_type": "predictive_warning",
        "explanation": explanation,
        "recommended_action": rec_action,
        "source_type": "predictive_engine",
        "data_source": model_info.get("model_name") or "EcoPulse Predictive Engine",
        "risk_score": float(pred_score),
        "verification_status": "simulated_demo" if is_sim else "forecast_early_warning",
        "expires_at": ref_now + timedelta(hours=max(horizon + 2, 6)),
        "is_uncertain": uncertainty_flag,
        "uncertainty_reason": uncertainty_msg,
        "is_simulated": is_sim,
        "demo_scenario": demo_sc,
        "metadata": {
            "aqi_standard": AQI_STANDARD_LABEL,
            "horizon_hours": horizon,
            "prediction_timestamp": predictive_result.get("prediction_timestamp"),
            "target_timestamp": predictive_result.get("target_timestamp"),
            "risk_trend": trend,
            "current_risk_score": cur_score,
            "predicted_risk_score": pred_score,
            "confidence": model_info.get("confidence"),
            "data_quality": model_info.get("data_quality"),
            "ml_trained": model_info.get("ml_trained"),
            "triggering_indicators": {
                "predicted_aqi": pred.get("aqi"),
                "predicted_pm25": pred.get("pm25"),
                "predicted_temperature_c": pred.get("temperature_c"),
                "predicted_risk_score": pred_score,
                "current_risk_score": cur_score,
            },
        },
    }

    alert_obj, _created = upsert_alert_with_dedup(
        db, spec, radius_km=radius_km, now=ref_now
    )
    return alert_obj


def sync_alert_for_hazard_report(
    db: Session,
    report: HazardReport,
    *,
    is_new_submission: bool = False,
    trigger_verified_alert: bool = True,
) -> Optional[EnvironmentalAlert]:
    """Create, upgrade, or resolve community hazard alerts cleanly through moderation lifecycle."""
    settings = get_settings()
    now = utc_now()
    cat_label = REPORT_CATEGORY_LABELS.get(report.category, "Environmental Hazard")
    action_map = {
        "waste_burning": "Notify municipal fire and environmental enforcement teams to inspect and extinguish open burning.",
        "smoke": "Advise nearby residents to close windows and limit outdoor exposure until smoke dissipates.",
        "stagnant_water": "Dispatch sanitation/vector-control personnel for safe drainage inspection.",
        "flooding": "Avoid waterlogged lanes and coordinate stormwater drainage clearance.",
        "excessive_heat": "Verify public cooling shelters, hydration stations, and heat advisories for vulnerable groups.",
        "industrial_pollution": "Alert local environmental regulatory officers for emission compliance inspection.",
        "dust_pollution": "Require immediate dust suppression measures at the reported site.",
    }
    action = action_map.get(
        report.category,
        "Dispatch field inspection team and advise local residents to exercise caution.",
    )

    existing = (
        db.query(EnvironmentalAlert)
        .filter(
            EnvironmentalAlert.report_id == report.id,
            EnvironmentalAlert.status.in_(("active", "acknowledged")),
        )
        .first()
    )

    # Close alerts if report was rejected or resolved
    if report.verification_status in ("rejected", "resolved"):
        if existing is not None:
            existing.status = "resolved"
            existing.resolved_at = now
        return None

    # On verified report: upgrade existing or create verified alert
    if report.verification_status == "verified" and trigger_verified_alert:
        if report.severity not in ("moderate", "high", "critical"):
            return None
        sev = "CRITICAL" if report.severity == "critical" else "HIGH"
        title = f"VERIFIED REPORT: {cat_label} in {report.location_name}"
        explanation = f"Verified citizen report ({report.verified_by or 'Moderator'}): {report.description}"
        if existing is not None:
            existing.title = title[:200]
            existing.severity = sev
            existing.explanation = explanation
            existing.verification_status = "verified_citizen_report"
            existing.is_uncertain = False
            existing.uncertainty_reason = None
            existing.detected_at = now
            return existing

        alert = EnvironmentalAlert(
            report_id=report.id,
            title=title[:200],
            location_name=report.location_name,
            latitude=report.latitude,
            longitude=report.longitude,
            severity=sev,
            category=report.category,
            alert_type="community_report",
            explanation=explanation,
            recommended_action=action,
            status="active",
            source_type="citizen_report",
            data_source=f"Verified Citizen Report ({report.reporter_name})",
            metadata_json={"report_id": report.id, "verification_status": "verified"},
            verification_status="verified_citizen_report",
            expires_at=now + timedelta(hours=settings.alert_expiry_hours),
            is_uncertain=False,
            is_simulated=report.is_simulated,
            demo_scenario=report.demo_scenario,
            detected_at=now,
        )
        db.add(alert)
        db.flush()
        create_notification_for_alert(db, alert)
        return alert

    # On new non-duplicate citizen submission (never claim unverified report is confirmed!)
    if is_new_submission and not report.is_potential_duplicate and report.severity in (
        "moderate",
        "high",
        "critical",
    ):
        sev_map = {"critical": "HIGH", "high": "MODERATE", "moderate": "LOW"}
        mapped_sev = sev_map.get(report.severity, "LOW")
        title = f"[REPORTED - UNVERIFIED] {cat_label} near {report.location_name}"
        explanation = (
            f"Unverified community report ({report.severity} reported severity): {report.description}. "
            "Awaiting moderation inspection; not yet a confirmed environmental incident."
        )
        alert = EnvironmentalAlert(
            report_id=report.id,
            title=title[:200],
            location_name=report.location_name,
            latitude=report.latitude,
            longitude=report.longitude,
            severity=mapped_sev,
            category=report.category,
            alert_type="community_report",
            explanation=explanation,
            recommended_action=f"{action} Note: Unverified submission awaiting review.",
            status="active",
            source_type="citizen_report",
            data_source=f"Citizen Report ({report.reporter_name})",
            metadata_json={"report_id": report.id, "verification_status": report.verification_status},
            verification_status="unverified_preliminary",
            expires_at=now + timedelta(hours=settings.alert_expiry_hours),
            is_uncertain=True,
            uncertainty_reason="Unverified citizen report pending moderator review.",
            is_simulated=report.is_simulated,
            demo_scenario=report.demo_scenario,
            detected_at=now,
        )
        db.add(alert)
        db.flush()
        create_notification_for_alert(db, alert)
        return alert

    return existing
