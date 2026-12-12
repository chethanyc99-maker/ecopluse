"""Background environmental monitoring scheduler compatible with FastAPI lifespan.

Periodically fetches available telemetry for configured/default locations, runs anomaly
and predictive evaluations, and dispatches deduplicated early warnings without crashing on
API failures or generating alerts from stale/invalid data.
"""

from __future__ import annotations

import asyncio
import logging
import os
import sys
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import SessionLocal
from ..ml.predictive_engine import generate_predictive_risk_assessment
from ..ml.risk_engine import evaluate_environmental_risk
from ..utils import to_iso_utc, utc_now
from .alert_engine import (
    evaluate_predictive_early_warning,
    expire_outdated_alerts,
    get_or_create_preferences,
)
from .external_apis import fetch_live_environmental_data, persist_live_telemetry

logger = logging.getLogger("ecopulse.monitor")

_MONITOR_LOCK = threading.Lock()
_MONITOR_TASK: Optional[asyncio.Task] = None
_MONITOR_STATE: Dict[str, Any] = {
    "running": False,
    "cycles_completed": 0,
    "last_run_at": None,
    "last_status": "idle",
    "last_alerts_created": 0,
    "last_error": None,
}


def get_background_monitor_status() -> Dict[str, Any]:
    """Return non-secret telemetry about the periodic background alert monitor."""
    settings = get_settings()
    return {
        **dict(_MONITOR_STATE),
        "enabled": settings.monitoring_enabled,
        "interval_seconds": settings.monitoring_interval_seconds,
    }


def _collect_target_locations(
    db: Session,
    explicit_locations: Optional[List[Dict[str, Any]]] = None,
) -> List[Dict[str, Any]]:
    settings = get_settings()
    if explicit_locations:
        raw = list(explicit_locations)
    else:
        pref = get_or_create_preferences(db)
        raw = list(pref.monitored_locations_json or [])
        if not raw:
            raw = [
                {
                    "location_name": settings.default_location_name,
                    "latitude": settings.default_latitude,
                    "longitude": settings.default_longitude,
                    "radius_km": float(pref.notification_radius or 10.0),
                }
            ]

    deduped: List[Dict[str, Any]] = []
    seen_coords = set()
    for item in raw:
        try:
            lat = round(float(item["latitude"]), 4)
            lon = round(float(item["longitude"]), 4)
            rad = max(2.0, min(250.0, float(item.get("radius_km") or 10.0)))
        except (KeyError, TypeError, ValueError):
            continue
        if not (-90.0 <= lat <= 90.0 and -180.0 <= lon <= 180.0):
            continue
        key = (lat, lon)
        if key in seen_coords:
            continue
        seen_coords.add(key)
        deduped.append(
            {
                "location_name": str(item.get("location_name") or f"{lat:.3f}, {lon:.3f}").strip(),
                "latitude": lat,
                "longitude": lon,
                "radius_km": rad,
            }
        )
    return deduped[:8]


async def run_monitoring_cycle(
    db: Session,
    *,
    locations: Optional[List[Dict[str, Any]]] = None,
    force_refresh: bool = False,
) -> Dict[str, Any]:
    """Execute one resilient environmental monitoring & early-warning cycle."""
    now = utc_now()
    expired_count = expire_outdated_alerts(db, now)
    targets = _collect_target_locations(db, explicit_locations=locations)

    alerts_created = 0
    skipped_stale = 0
    skipped_unavailable = 0
    checked = 0
    errors: List[str] = []

    for target in targets:
        loc_name = target["location_name"]
        lat = target["latitude"]
        lon = target["longitude"]
        radius_km = target["radius_km"]
        checked += 1

        try:
            telemetry = await fetch_live_environmental_data(
                lat=lat,
                lon=lon,
                location_name=loc_name,
                force_refresh=force_refresh,
                radius_km=radius_km,
            )
        except Exception as exc:
            logger.warning("Background monitor fetch failed for %s: %s", loc_name, exc)
            errors.append(f"{loc_name}: {exc}")
            skipped_unavailable += 1
            continue

        if telemetry.get("status") != "available":
            skipped_unavailable += 1
            continue

        freshness = (telemetry.get("quality") or {}).get("freshness") or {}
        summary = telemetry.get("summary") or {}
        has_valid_metrics = any(
            summary.get(k) is not None
            for k in ("aqi", "pm25", "pm10", "temperature_c", "no2", "so2", "o3")
        )

        # Requirement: never generate automatic alerts from stale or invalid data
        if freshness.get("is_stale") or not has_valid_metrics:
            skipped_stale += 1
            continue

        try:
            persisted_meas = persist_live_telemetry(db, loc_name, lat, lon, telemetry)
        except Exception:
            db.rollback()
            persisted_meas = None

        aq_obj = telemetry.get("air_quality") or {}
        w_obj = telemetry.get("weather") or {}
        firms_obj = telemetry.get("firms") or {}

        risk = evaluate_environmental_risk(
            db=db,
            location_name=loc_name,
            latitude=lat,
            longitude=lon,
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
            firms_fires=firms_obj.get("fires") or [],
            quality_info=telemetry.get("quality"),
            aq_forecast=aq_obj.get("hourly_forecast") or [],
            weather_forecast=w_obj.get("hourly_forecast") or [],
            is_simulated=False,
            measurement_id=persisted_meas.id if persisted_meas else None,
            station_id=persisted_meas.station_id if persisted_meas else None,
            radius_km=radius_km,
            persist=True,
            auto_alert=True,
        )
        alerts_created += int(risk.get("alerts_created_count") or (1 if risk.get("generated_alert") else 0))

        try:
            pred = generate_predictive_risk_assessment(
                db=db,
                telemetry=telemetry,
                location_name=loc_name,
                latitude=lat,
                longitude=lon,
                horizon_hours=6,
                mode="live",
                persist=False,
            )
            pred_alert = evaluate_predictive_early_warning(
                db,
                predictive_result=pred,
                radius_km=radius_km,
                now=now,
            )
            if pred_alert is not None:
                db.commit()
                alerts_created += 1
        except Exception as exc:
            db.rollback()
            logger.warning("Background predictive check skipped for %s: %s", loc_name, exc)

    _MONITOR_STATE["cycles_completed"] = int(_MONITOR_STATE.get("cycles_completed", 0)) + 1
    _MONITOR_STATE["last_run_at"] = to_iso_utc(now)
    _MONITOR_STATE["last_status"] = "completed_with_warnings" if errors else "completed"
    _MONITOR_STATE["last_alerts_created"] = alerts_created
    _MONITOR_STATE["last_error"] = "; ".join(errors[:2]) if errors else None

    return {
        "checked_locations": checked,
        "alerts_created": alerts_created,
        "expired_alerts": expired_count,
        "skipped_stale": skipped_stale,
        "skipped_unavailable": skipped_unavailable,
        "errors": errors,
        "run_at": _MONITOR_STATE["last_run_at"],
    }


async def _monitor_loop() -> None:
    settings = get_settings()
    interval = max(30, int(settings.monitoring_interval_seconds or 300))
    # Brief startup delay so FastAPI completes boot before first upstream HTTP sweep
    await asyncio.sleep(3.0)
    while True:
        db = SessionLocal()
        try:
            await run_monitoring_cycle(db, force_refresh=False)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.exception("Unhandled error inside environmental background monitor loop: %s", exc)
            _MONITOR_STATE["last_status"] = "error_recovered"
            _MONITOR_STATE["last_error"] = str(exc)
        finally:
            db.close()
        await asyncio.sleep(interval)


def start_background_monitor() -> Optional[asyncio.Task]:
    """Start at most one background monitoring task per process (skipped under pytest)."""
    global _MONITOR_TASK
    settings = get_settings()
    if (
        not settings.monitoring_enabled
        or settings.app_env.lower() == "test"
        or "PYTEST_CURRENT_TEST" in os.environ
        or "pytest" in sys.modules
    ):
        return None

    with _MONITOR_LOCK:
        if _MONITOR_TASK is not None and not _MONITOR_TASK.done():
            return _MONITOR_TASK
        _MONITOR_TASK = asyncio.create_task(_monitor_loop(), name="ecopulse-alert-monitor")
        _MONITOR_STATE["running"] = True
        return _MONITOR_TASK


async def stop_background_monitor() -> None:
    """Gracefully cancel the background monitor task on application shutdown."""
    global _MONITOR_TASK
    with _MONITOR_LOCK:
        task = _MONITOR_TASK
        _MONITOR_TASK = None
        _MONITOR_STATE["running"] = False

    if task is not None and not task.done():
        task.cancel()
        try:
            await task
        except asyncio.CancelledError:
            pass
