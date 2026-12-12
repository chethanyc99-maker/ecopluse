"""Explicit Demo Mode service providing clearly labeled simulated environmental scenarios.

All data generated here is flagged `is_simulated=True`, `observation_type="simulated_demo"`,
and `data_quality="simulated"` so it is never confused with real-time observations.
"""

from datetime import timedelta
import threading
from typing import Any, Dict, List, Optional

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ..config import get_settings
from ..models import (
    EnvironmentalAlert,
    EnvironmentalMeasurement,
    HazardReport,
    MonitoringStation,
    RiskAssessment,
)
from ..utils import to_iso_utc, utc_now
from .cpcb_aqi import compute_cpcb_from_hourly_history

_DEMO_SYNC_LOCK = threading.RLock()

DEMO_SCENARIOS: Dict[str, Dict[str, Any]] = {
    "normal": {
        "id": "normal",
        "name": "Normal Environmental Conditions",
        "badge": "Baseline Safe",
        "description": (
            "Stable air dispersion, low particulate load, moderate temperature, "
            "minimal rainfall, and no active fire or smoke plumes."
        ),
        "current": {
            "aqi": 36.0,
            "pm25": 8.6,
            "pm10": 16.4,
            "no2": 18.0,
            "so2": 7.5,
            "co_mg_m3": 0.42,
            "o3": 38.0,
            "temperature_c": 23.4,
            "humidity_pct": 52.0,
            "wind_speed_kmh": 14.8,
            "apparent_temp_c": 23.8,
            "precipitation_mm": 0.0,
            "precip_24h_mm": 1.2,
            "forecast_precip_24h_mm": 2.0,
            "weather_condition": "Mainly clear",
        },
        "trend_profile": "stable",
        "fires": [],
        "reports": [
            {
                "category": "stagnant_water",
                "title": "Minor rainwater pooling near east drainage culvert",
                "description": "Routine community observation of standing stormwater near roadside drain after light rain.",
                "severity": "low",
                "verification_status": "verified",
                "lat_offset": 0.012,
                "lon_offset": 0.014,
            }
        ],
    },
    "pollution_spike": {
        "id": "pollution_spike",
        "name": "Sudden Pollution Spike",
        "badge": "PM2.5 Surge",
        "description": (
            "Abrupt particulate & NO2 accumulation under stagnant wind conditions, "
            "triggering CPCB Poor/Very Poor AQI, Isolation Forest anomaly detection, and alerts."
        ),
        "current": {
            "aqi": 182.0,
            "pm25": 108.5,
            "pm10": 166.2,
            "no2": 94.0,
            "so2": 34.0,
            "co_mg_m3": 2.4,
            "o3": 68.0,
            "temperature_c": 27.6,
            "humidity_pct": 68.0,
            "wind_speed_kmh": 3.4,
            "apparent_temp_c": 29.1,
            "precipitation_mm": 0.0,
            "precip_24h_mm": 0.0,
            "forecast_precip_24h_mm": 0.5,
            "weather_condition": "Haze / Low Dispersion",
        },
        "trend_profile": "spike",
        "fires": [],
        "reports": [
            {
                "category": "industrial_pollution",
                "title": "Dense particulate plume drifting from peri-urban industrial corridor",
                "description": "Residents report sharp visibility drop and acrid particulate haze moving southwest under calm winds.",
                "severity": "high",
                "verification_status": "verified",
                "lat_offset": 0.018,
                "lon_offset": -0.015,
            },
            {
                "category": "dust_pollution",
                "title": "Uncontrolled excavation dust plume along arterial road",
                "description": "Heavy haulage traffic raising sustained fine dust near residential blocks.",
                "severity": "moderate",
                "verification_status": "pending",
                "lat_offset": -0.011,
                "lon_offset": 0.019,
            },
        ],
    },
    "extreme_heat": {
        "id": "extreme_heat",
        "name": "Extreme Heat Stress Scenario",
        "badge": "Heat Emergency",
        "description": (
            "Severe thermal anomaly (43.4°C ambient, 47.6°C heat index) combined with elevated "
            "ozone and particulate load posing acute heat-stress risks."
        ),
        "current": {
            "aqi": 114.0,
            "pm25": 41.2,
            "pm10": 88.5,
            "no2": 46.0,
            "so2": 18.0,
            "co_mg_m3": 1.1,
            "o3": 124.0,
            "temperature_c": 43.4,
            "humidity_pct": 54.0,
            "wind_speed_kmh": 6.1,
            "apparent_temp_c": 47.6,
            "precipitation_mm": 0.0,
            "precip_24h_mm": 0.0,
            "forecast_precip_24h_mm": 0.0,
            "weather_condition": "Extreme Heat Advisory",
        },
        "trend_profile": "heatwave",
        "fires": [],
        "reports": [
            {
                "category": "other",
                "title": "Urban heat island hotspot at transit plaza pavement",
                "description": "Lack of shade canopy and dark asphalt radiating extreme surface heat during peak afternoon hours.",
                "severity": "high",
                "verification_status": "verified",
                "lat_offset": -0.008,
                "lon_offset": -0.012,
            }
        ],
    },
    "fire_hotspot_observation": {
        "id": "fire_hotspot_observation",
        "name": "Nearby Satellite Fire Hotspot Detection",
        "badge": "Fire Hotspot",
        "description": (
            "Simulated NASA FIRMS VIIRS thermal hotspots combined with combustion-ratio smoke drift. "
            "Explicitly distinguishes satellite heat detections from confirmed waste burning."
        ),
        "current": {
            "aqi": 158.0,
            "pm25": 76.5,
            "pm10": 112.0,
            "no2": 58.0,
            "so2": 22.0,
            "co_mg_m3": 3.2,
            "o3": 61.0,
            "temperature_c": 31.2,
            "humidity_pct": 44.0,
            "wind_speed_kmh": 9.4,
            "wind_direction_deg": 245.0,
            "apparent_temp_c": 32.0,
            "precipitation_mm": 0.0,
            "precip_24h_mm": 0.0,
            "forecast_precip_24h_mm": 0.0,
            "weather_condition": "Elevated Smoke Haze",
        },
        "trend_profile": "spike",
        "fires": [
            {
                "lat_offset": 0.015,
                "lon_offset": 0.018,
                "frp_mw": 41.2,
                "bright_ti4_k": 352.6,
                "confidence": "h",
            },
            {
                "lat_offset": 0.019,
                "lon_offset": 0.022,
                "frp_mw": 24.8,
                "bright_ti4_k": 340.1,
                "confidence": "n",
            },
        ],
        "reports": [
            {
                "category": "smoke",
                "title": "Unconfirmed haze & burning smell drifting from east ridge",
                "description": "Pending citizen observation reporting visible smoke plume downwind of thermal hotspot.",
                "severity": "high",
                "verification_status": "pending",
                "lat_offset": 0.011,
                "lon_offset": 0.014,
            }
        ],
    },
    "waste_burning": {
        "id": "waste_burning",
        "name": "Localized Waste-Burning & Fire Smoke",
        "badge": "Fire & Smoke",
        "description": (
            "Simulated thermal fire detection combined with verified waste-burning report "
            "and elevated CO/PM2.5 smoke plume."
        ),
        "current": {
            "aqi": 194.0,
            "pm25": 129.0,
            "pm10": 198.4,
            "no2": 72.0,
            "so2": 29.0,
            "co_mg_m3": 3.8,
            "o3": 54.0,
            "temperature_c": 29.8,
            "humidity_pct": 58.0,
            "wind_speed_kmh": 4.9,
            "apparent_temp_c": 31.4,
            "precipitation_mm": 0.0,
            "precip_24h_mm": 0.0,
            "forecast_precip_24h_mm": 0.0,
            "weather_condition": "Localized Smoke Plume",
        },
        "trend_profile": "spike",
        "fires": [
            {
                "lat_offset": 0.007,
                "lon_offset": 0.009,
                "frp_mw": 18.4,
                "bright_ti4_k": 338.2,
                "confidence": "h",
            }
        ],
        "reports": [
            {
                "category": "waste_burning",
                "title": "Open mixed plastic & municipal waste burning at vacant lot",
                "description": "Thick black-grey smoke rising from illegal open burning site 400m upwind of primary school.",
                "severity": "critical",
                "verification_status": "verified",
                "lat_offset": 0.007,
                "lon_offset": 0.009,
            },
            {
                "category": "smoke",
                "title": "Smoke odor penetrating residential apartments",
                "description": "Multiple residents reporting eye irritation and visible smoke drift at street level.",
                "severity": "high",
                "verification_status": "under_review",
                "lat_offset": 0.013,
                "lon_offset": 0.004,
            },
        ],
    },
    "high_risk_alert": {
        "id": "high_risk_alert",
        "name": "Compound Multi-Hazard & Flood Risk",
        "badge": "Critical Multi-Hazard",
        "description": (
            "Compound emergency combining severe particulate haze, thermal stress, active "
            "perimeter fire detections, and blocked drainage stagnation."
        ),
        "current": {
            "aqi": 248.0,
            "pm25": 176.5,
            "pm10": 268.0,
            "no2": 115.0,
            "so2": 48.0,
            "co_mg_m3": 4.6,
            "o3": 92.0,
            "temperature_c": 40.8,
            "humidity_pct": 76.0,
            "wind_speed_kmh": 2.6,
            "apparent_temp_c": 46.8,
            "precipitation_mm": 12.4,
            "precip_24h_mm": 64.5,
            "forecast_precip_24h_mm": 42.0,
            "weather_condition": "Compound Haze, Fire & Heavy Rain",
        },
        "trend_profile": "compound",
        "fires": [
            {
                "lat_offset": 0.011,
                "lon_offset": -0.014,
                "frp_mw": 27.9,
                "bright_ti4_k": 346.5,
                "confidence": "h",
            },
            {
                "lat_offset": -0.014,
                "lon_offset": 0.011,
                "frp_mw": 14.2,
                "bright_ti4_k": 331.0,
                "confidence": "n",
            },
        ],
        "reports": [
            {
                "category": "waste_burning",
                "title": "Active perimeter dump burning exacerbating regional haze",
                "description": "Sustained open waste fire releasing dense smoke under low-dispersion inversion.",
                "severity": "critical",
                "verification_status": "verified",
                "lat_offset": 0.011,
                "lon_offset": -0.014,
            },
            {
                "category": "smoke",
                "title": "Heavy smoke accumulation near community health clinic",
                "description": "Low-lying smoke trapped along valley corridor impacting clinic entrance.",
                "severity": "critical",
                "verification_status": "verified",
                "lat_offset": -0.014,
                "lon_offset": 0.011,
            },
            {
                "category": "stagnant_water",
                "title": "Flooded stormwater channel adjacent to residential block",
                "description": "Blocked culvert causing ankle-deep stagnant water overflow amid heavy rainfall.",
                "severity": "high",
                "verification_status": "pending",
                "lat_offset": 0.021,
                "lon_offset": 0.017,
            },
            {
                "category": "flooding",
                "title": "Underpass surface flooding impacting commuter corridor",
                "description": "Rapid runoff waterlogging reported with blocked road drains.",
                "severity": "critical",
                "verification_status": "verified",
                "lat_offset": -0.018,
                "lon_offset": -0.011,
            },
        ],
    },
    "stale_or_unavailable": {
        "id": "stale_or_unavailable",
        "name": "Data Source Unavailable / Stale Feed",
        "badge": "Stale / Offline",
        "description": (
            "Demonstrates EcoPulse behavior when upstream sensors timeout or publish stale observations: "
            "official CPCB AQI is withheld, data-quality warnings surface, and synthetic scores are never invented."
        ),
        "current": {
            "aqi": None,
            "pm25": None,
            "pm10": None,
            "no2": None,
            "so2": None,
            "co_mg_m3": None,
            "o3": None,
            "temperature_c": None,
            "humidity_pct": None,
            "wind_speed_kmh": None,
            "wind_direction_deg": None,
            "apparent_temp_c": None,
            "precipitation_mm": None,
            "precip_24h_mm": None,
            "forecast_precip_24h_mm": None,
            "weather_condition": "Telemetry Offline",
        },
        "trend_profile": "unavailable",
        "fires": [],
        "reports": [],
    },
}

_ACTIVE_DEMO_SCENARIO: str = "pollution_spike"


def get_active_demo_scenario() -> str:
    return _ACTIVE_DEMO_SCENARIO


def set_active_demo_scenario(scenario_id: str) -> str:
    global _ACTIVE_DEMO_SCENARIO
    if scenario_id not in DEMO_SCENARIOS:
        raise ValueError(f"Unknown demo scenario: {scenario_id}")
    with _DEMO_SYNC_LOCK:
        _ACTIVE_DEMO_SCENARIO = scenario_id
    return _ACTIVE_DEMO_SCENARIO


def list_demo_scenarios() -> List[Dict[str, Any]]:
    with _DEMO_SYNC_LOCK:
        active = _ACTIVE_DEMO_SCENARIO
    return [
        {
            "id": cfg["id"],
            "name": cfg["name"],
            "badge": cfg["badge"],
            "description": cfg["description"],
            "summary": cfg["current"],
            "active": cfg["id"] == active,
        }
        for cfg in DEMO_SCENARIOS.values()
    ]


def _build_demo_hourly_series(scenario_id: str, now_utc: Any) -> List[Dict[str, Any]]:
    cfg = DEMO_SCENARIOS[scenario_id]
    cur = cfg["current"]
    profile = cfg["trend_profile"]
    if profile == "unavailable" or cur.get("aqi") is None:
        return []
    series = []
    for hours_ago in range(23, -1, -1):
        ts = now_utc - timedelta(hours=hours_ago)
        progress = (23 - hours_ago) / 23.0
        if profile == "stable":
            factor = 0.25 + 0.75 * ((hours_ago % 5) / 4.0)
            aqi = round(30.0 + 7.0 * factor, 1)
            pm25 = round(7.2 + 1.8 * factor, 1)
            pm10 = round(14.0 + 3.0 * factor, 1)
            temp = round(20.5 + 3.0 * progress, 1)
            hum = round(58.0 - 6.0 * progress, 1)
            wind = round(12.5 + 2.5 * factor, 1)
            precip = 0.0
        elif profile == "spike":
            spike_factor = 0.0 if progress < 0.65 else ((progress - 0.65) / 0.35) ** 1.4
            aqi = round(44.0 + (cur["aqi"] - 44.0) * spike_factor, 1)
            pm25 = round(14.0 + (cur["pm25"] - 14.0) * spike_factor, 1)
            pm10 = round(28.0 + (cur["pm10"] - 28.0) * spike_factor, 1)
            temp = round(22.0 + (cur["temperature_c"] - 22.0) * progress, 1)
            hum = round(54.0 + (cur["humidity_pct"] - 54.0) * spike_factor, 1)
            wind = round(13.0 - (13.0 - cur["wind_speed_kmh"]) * spike_factor, 1)
            precip = 0.0
        elif profile == "heatwave":
            heat_curve = max(0.0, 1.0 - abs(progress - 0.85) * 1.4)
            aqi = round(64.0 + (cur["aqi"] - 64.0) * heat_curve, 1)
            pm25 = round(21.0 + (cur["pm25"] - 21.0) * heat_curve, 1)
            pm10 = round(48.0 + (cur["pm10"] - 48.0) * heat_curve, 1)
            temp = round(29.0 + (cur["temperature_c"] - 29.0) * heat_curve, 1)
            hum = round(46.0 + (cur["humidity_pct"] - 46.0) * progress, 1)
            wind = round(10.5 - 4.4 * heat_curve, 1)
            precip = 0.0
        else:
            ramp = max(0.0, (progress - 0.35) / 0.65) ** 1.2
            aqi = round(56.0 + (cur["aqi"] - 56.0) * ramp, 1)
            pm25 = round(19.0 + (cur["pm25"] - 19.0) * ramp, 1)
            pm10 = round(39.0 + (cur["pm10"] - 39.0) * ramp, 1)
            temp = round(28.5 + (cur["temperature_c"] - 28.5) * ramp, 1)
            hum = round(52.0 + (cur["humidity_pct"] - 52.0) * ramp, 1)
            wind = round(11.0 - (11.0 - cur["wind_speed_kmh"]) * ramp, 1)
            precip = round(cur["precipitation_mm"] * ramp, 1)

        if hours_ago == 0:
            aqi = cur["aqi"]
            pm25 = cur["pm25"]
            pm10 = cur["pm10"]
            temp = cur["temperature_c"]
            hum = cur["humidity_pct"]
            wind = cur["wind_speed_kmh"]
            precip = cur["precipitation_mm"]

        no2 = round(cur["no2"] * (0.4 + 0.6 * (aqi / max(cur["aqi"], 1.0))), 1)
        so2 = round(cur["so2"] * (0.5 + 0.5 * (aqi / max(cur["aqi"], 1.0))), 1)
        co_mg = round(cur["co_mg_m3"] * (0.45 + 0.55 * (pm25 / max(cur["pm25"], 1.0))), 2)
        o3 = round(cur["o3"] * (0.6 + 0.4 * progress), 1)

        series.append(
            {
                "timestamp": to_iso_utc(ts),
                "aqi": aqi,
                "us_aqi": aqi,
                "pm25": pm25,
                "pm10": pm10,
                "no2": no2,
                "so2": so2,
                "co_mg_m3": co_mg,
                "o3": o3,
                "temperature_c": temp,
                "humidity_pct": hum,
                "wind_speed_kmh": wind,
                "precipitation_mm": precip,
                "observation_type": "simulated_demo",
            }
        )
    return series


def _build_demo_forecast_series(scenario_id: str, now_utc: Any) -> List[Dict[str, Any]]:
    cur = DEMO_SCENARIOS[scenario_id]["current"]
    if cur.get("aqi") is None:
        return []
    forecast = []
    for hrs_ahead in range(1, 13):
        ts = now_utc + timedelta(hours=hrs_ahead)
        decay = 1.0 - (hrs_ahead / 18.0) * 0.22
        forecast.append(
            {
                "timestamp": to_iso_utc(ts),
                "us_aqi": round(cur["aqi"] * decay, 1),
                "pm25": round(cur["pm25"] * decay, 1),
                "pm10": round(cur["pm10"] * decay, 1),
                "temperature_c": round(cur["temperature_c"] - (hrs_ahead % 4) * 0.4, 1),
                "precipitation_mm": round(cur["forecast_precip_24h_mm"] / 24.0, 2),
                "observation_type": "simulated_demo",
            }
        )
    return forecast


def sync_demo_scenario_records(
    db: Session,
    scenario_id: str,
    location_name: str,
    lat: float,
    lon: float,
    force_reset: bool = False,
) -> Dict[str, Any]:
    """Ensure simulated records exist in SQLite without wiping user actions on GET reads."""
    with _DEMO_SYNC_LOCK:
        return _sync_demo_scenario_records_locked(
            db=db,
            scenario_id=scenario_id,
            location_name=location_name,
            lat=lat,
            lon=lon,
            force_reset=force_reset,
        )


def _sync_demo_scenario_records_locked(
    db: Session,
    scenario_id: str,
    location_name: str,
    lat: float,
    lon: float,
    force_reset: bool = False,
) -> Dict[str, Any]:
    if scenario_id not in DEMO_SCENARIOS:
        scenario_id = "normal"
    set_active_demo_scenario(scenario_id)
    cfg = DEMO_SCENARIOS[scenario_id]
    now = utc_now()

    ext_id = f"demo-station-{scenario_id}"
    existing_station = (
        db.query(MonitoringStation)
        .filter(MonitoringStation.external_id == ext_id)
        .first()
    )
    existing_measurements_count = (
        db.query(EnvironmentalMeasurement.id)
        .filter(
            EnvironmentalMeasurement.is_simulated.is_(True),
            EnvironmentalMeasurement.demo_scenario == scenario_id,
        )
        .count()
    )
    same_location = (
        existing_station is not None
        and existing_station.city == location_name
        and abs(existing_station.latitude - lat) < 0.01
        and abs(existing_station.longitude - lon) < 0.01
    )
    is_unavailable = scenario_id == "stale_or_unavailable" or cfg["current"].get("aqi") is None
    already_synced = (
        same_location and (is_unavailable or existing_measurements_count >= 20)
    )

    if not force_reset and already_synced:
        latest_m = (
            db.query(EnvironmentalMeasurement)
            .filter(
                EnvironmentalMeasurement.is_simulated.is_(True),
                EnvironmentalMeasurement.demo_scenario == scenario_id,
            )
            .order_by(EnvironmentalMeasurement.measured_at.desc())
            .first()
        )
        existing_reports = (
            db.query(HazardReport)
            .filter(
                HazardReport.is_simulated.is_(True),
                HazardReport.demo_scenario == scenario_id,
            )
            .all()
        )
        return {
            "scenario": cfg,
            "station": existing_station,
            "latest_measurement": latest_m,
            "series": _build_demo_hourly_series(scenario_id, now),
            "reports": existing_reports,
        }

    db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.is_simulated.is_(True),
        EnvironmentalAlert.demo_scenario == scenario_id,
    ).delete(synchronize_session=False)
    db.query(HazardReport).filter(
        HazardReport.is_simulated.is_(True),
        HazardReport.demo_scenario == scenario_id,
    ).delete(synchronize_session=False)
    db.query(EnvironmentalMeasurement).filter(
        EnvironmentalMeasurement.is_simulated.is_(True),
        EnvironmentalMeasurement.demo_scenario == scenario_id,
    ).delete(synchronize_session=False)

    station = existing_station
    if not station:
        station = MonitoringStation(
            external_id=ext_id,
            name=f"[DEMO] {location_name} Primary Sensor Node",
            source="demo-simulated",
            latitude=lat,
            longitude=lon,
            city=location_name,
            is_active=True,
            is_simulated=True,
            metadata_json={"scenario": scenario_id, "observation_type": "simulated_demo"},
            last_seen_at=now,
        )
        try:
            db.add(station)
            db.flush()
        except IntegrityError:
            db.rollback()
            station = (
                db.query(MonitoringStation)
                .filter(MonitoringStation.external_id == ext_id)
                .first()
            )
            if not station:
                raise
            station.latitude = lat
            station.longitude = lon
            station.city = location_name
            station.name = f"[DEMO] {location_name} Primary Sensor Node"
            station.last_seen_at = now
    else:
        station.latitude = lat
        station.longitude = lon
        station.city = location_name
        station.name = f"[DEMO] {location_name} Primary Sensor Node"
        station.last_seen_at = now

    series = _build_demo_hourly_series(scenario_id, now)
    cpcb_eval = compute_cpcb_from_hourly_history(series)
    latest_measurement: Optional[EnvironmentalMeasurement] = None
    for idx, pt in enumerate(series):
        row = EnvironmentalMeasurement(
            station_id=station.id,
            location_name=location_name,
            latitude=lat,
            longitude=lon,
            aqi=pt["aqi"],
            cpcb_aqi=cpcb_eval.get("official_aqi") if idx == len(series) - 1 else None,
            aqi_scale="CPCB NAQI (Simulated)" if idx == len(series) - 1 else "US AQI (Simulated)",
            pm25=pt["pm25"],
            pm10=pt["pm10"],
            no2=pt["no2"],
            so2=pt["so2"],
            co_mg_m3=pt["co_mg_m3"],
            o3=pt["o3"],
            precipitation_mm=pt["precipitation_mm"],
            temperature_c=pt["temperature_c"],
            humidity_pct=pt["humidity_pct"],
            wind_speed_kmh=pt["wind_speed_kmh"],
            apparent_temp_c=(
                cfg["current"]["apparent_temp_c"]
                if idx == len(series) - 1
                else pt["temperature_c"] + 1.4
            ),
            source="demo-simulated",
            observation_type="simulated_demo",
            is_simulated=True,
            demo_scenario=scenario_id,
            data_quality="simulated",
            measured_at=now - timedelta(hours=len(series) - 1 - idx),
        )
        db.add(row)
        latest_measurement = row

    created_reports: List[HazardReport] = []
    for rep_idx, rep in enumerate(cfg["reports"]):
        ts_rep = now - timedelta(minutes=25 * (rep_idx + 1))
        r = HazardReport(
            reporter_name=f"Demo Citizen Observer #{rep_idx + 1}",
            category=rep["category"],
            title=f"[DEMO] {rep['title']}",
            description=rep["description"],
            location_name=f"{location_name} Sector {rep_idx + 1}",
            latitude=round(lat + rep["lat_offset"], 5),
            longitude=round(lon + rep["lon_offset"], 5),
            severity=rep["severity"],
            verification_status=rep["verification_status"],
            verified_by=(
                "EcoPulse Demo Verifier" if rep["verification_status"] == "verified" else None
            ),
            verified_at=now if rep["verification_status"] == "verified" else None,
            observed_at=ts_rep,
            is_simulated=True,
            demo_scenario=scenario_id,
            created_at=ts_rep,
            updated_at=now,
        )
        db.add(r)
        created_reports.append(r)

    db.commit()
    if latest_measurement:
        db.refresh(latest_measurement)
    return {
        "scenario": cfg,
        "station": station,
        "latest_measurement": latest_measurement,
        "series": series,
        "reports": created_reports,
    }


def ensure_demo_scenario_seeded(
    db: Session,
    scenario_id: str,
    include_risk: bool = False,
) -> None:
    """Ensure a demo scenario has initial simulated measurements/reports (and alerts/recs when requested)."""
    chosen = scenario_id if scenario_id in DEMO_SCENARIOS else get_active_demo_scenario()
    settings = get_settings()
    with _DEMO_SYNC_LOCK:
        has_station = (
            db.query(MonitoringStation.id)
            .filter(MonitoringStation.external_id == f"demo-station-{chosen}")
            .first()
        )
        has_meas = (
            db.query(EnvironmentalMeasurement.id)
            .filter(
                EnvironmentalMeasurement.is_simulated.is_(True),
                EnvironmentalMeasurement.demo_scenario == chosen,
            )
            .first()
        )
        loc_name = settings.default_location_name
        lat = settings.default_latitude
        lon = settings.default_longitude
        synced = None
        if not has_station or (chosen != "stale_or_unavailable" and not has_meas):
            synced = sync_demo_scenario_records(
                db, chosen, loc_name, lat, lon, force_reset=False
            )

        if include_risk and chosen != "stale_or_unavailable":
            has_risk = (
                db.query(RiskAssessment.id)
                .filter(
                    RiskAssessment.is_simulated.is_(True),
                    RiskAssessment.demo_scenario == chosen,
                )
                .first()
            )
            if not has_risk:
                from ..ml.risk_engine import evaluate_environmental_risk

                if synced is None:
                    synced = sync_demo_scenario_records(
                        db, chosen, loc_name, lat, lon, force_reset=False
                    )
                telemetry = build_demo_environmental_payload(chosen, loc_name, lat, lon)
                summary = telemetry.get("summary") or {}
                evaluate_environmental_risk(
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
                    firms_fires=(telemetry.get("firms") or {}).get("fires") or [],
                    quality_info=telemetry.get("quality"),
                    aq_forecast=(telemetry.get("air_quality") or {}).get("hourly_forecast") or [],
                    weather_forecast=(telemetry.get("weather") or {}).get("hourly_forecast") or [],
                    is_simulated=True,
                    demo_scenario=chosen,
                    measurement_id=synced["latest_measurement"].id if synced.get("latest_measurement") else None,
                    station_id=synced["station"].id if synced.get("station") else None,
                    persist=True,
                    auto_alert=True,
                )


def build_demo_environmental_payload(
    scenario_id: str,
    location_name: str,
    lat: float,
    lon: float,
) -> Dict[str, Any]:
    """Return explicitly labeled simulated telemetry matching the live payload schema."""
    if scenario_id not in DEMO_SCENARIOS:
        scenario_id = "normal"
    cfg = DEMO_SCENARIOS[scenario_id]
    cur = cfg["current"]
    now = utc_now()
    stale_time = now - timedelta(hours=6)
    now_iso = to_iso_utc(now)
    is_unavailable = scenario_id == "stale_or_unavailable" or cur.get("aqi") is None
    series = _build_demo_hourly_series(scenario_id, now)
    forecast_series = _build_demo_forecast_series(scenario_id, now)
    cpcb_demo = compute_cpcb_from_hourly_history(series)
    cpcb_demo["source_label"] = (
        "Telemetry Unavailable / Stale Demo Scenario"
        if is_unavailable
        else "Simulated Demo Scenario (24h/8h Synthetic Series)"
    )
    cpcb_demo["observation_type"] = "simulated_demo"

    demo_fires = [
        {
            "id": f"demo-fire-{scenario_id}-{idx}",
            "latitude": round(lat + f["lat_offset"], 5),
            "longitude": round(lon + f["lon_offset"], 5),
            "distance_km": 1.4 + idx * 0.7,
            "bright_ti4_k": f["bright_ti4_k"],
            "frp_mw": f["frp_mw"],
            "confidence": f["confidence"],
            "satellite": "Demo VIIRS Simulator",
            "instrument": "VIIRS",
            "daynight": "D",
            "detected_at": now_iso,
            "observation_type": "simulated_demo",
            "is_simulated": True,
        }
        for idx, f in enumerate(cfg.get("fires") or [])
    ]

    if is_unavailable:
        return {
            "mode": "demo",
            "scenario": scenario_id,
            "scenario_name": cfg["name"],
            "scenario_description": cfg["description"],
            "is_simulated": True,
            "disclaimer": (
                "DEMO MODE (STALE / OFFLINE SCENARIO): Simulates upstream API outage and stale ground feeds."
            ),
            "cached": False,
            "location_name": location_name,
            "latitude": lat,
            "longitude": lon,
            "fetched_at": now_iso,
            "status": "unavailable",
            "quality": {
                "data_quality_score": 12.0,
                "quality_tier": "insufficient",
                "is_heuristic_indicator": True,
                "methodology_note": "Heuristic data-quality indicator (NOT a calibrated statistical confidence).",
                "completeness_pct": 0.0,
                "historical_completeness_pct": 0.0,
                "missing_fields": ["aqi", "pm25", "pm10", "no2", "so2", "co_mg_m3", "o3", "temperature_c", "humidity_pct", "wind_speed_kmh"],
                "validity_issues": [],
                "warnings": [
                    "Open-Meteo Weather and Air Quality endpoints simulated offline.",
                    "OpenAQ station feed stale (>6h ago). Official CPCB AQI withheld.",
                ],
                "has_physical_station": False,
                "has_satellite_fire_feed": False,
                "primary_observation_type": "simulated_demo",
                "freshness": {
                    "status": "stale",
                    "age_minutes": 360,
                    "is_stale": True,
                    "is_delayed": True,
                    "label": "Stale (360m ago > 180m)",
                },
            },
            "cpcb_naqi": cpcb_demo,
            "summary": None,
            "weather": {
                "status": "unavailable",
                "provider": "EcoPulse Demo Simulator (Weather Offline)",
                "observation_type": "simulated_demo",
                "is_simulated": True,
                "measured_at": to_iso_utc(stale_time),
                "current": None,
                "units": {"temperature": "°C", "humidity": "%", "precipitation": "mm", "wind_speed": "km/h", "wind_direction": "°"},
                "hourly_history": [],
                "hourly_forecast": [],
                "daily_forecast": [],
                "error": "Simulated HTTP 503 / API Timeout (Weather Feed Offline).",
            },
            "air_quality": {
                "status": "unavailable",
                "provider": "EcoPulse Demo Simulator (Air Quality Offline)",
                "observation_type": "simulated_demo",
                "is_simulated": True,
                "measured_at": to_iso_utc(stale_time),
                "current": None,
                "cpcb_naqi": cpcb_demo,
                "units": {"pm25": "µg/m³", "pm10": "µg/m³", "us_aqi": "US AQI"},
                "hourly_history": [],
                "hourly_forecast": [],
                "error": "Simulated API Timeout (Air Quality Feed Unavailable).",
            },
            "openaq": {
                "status": "unavailable",
                "provider": "EcoPulse Demo Simulator (Stale Station)",
                "observation_type": "simulated_demo",
                "is_simulated": True,
                "stations": [],
                "message": "Simulated OpenAQ station offline / stale (>6h old).",
                "error": "Last reading exceeded freshness threshold (360 minutes old).",
            },
            "cpcb": {
                "status": "unavailable",
                "provider": "EcoPulse Demo Simulator (CPCB)",
                "observation_type": "simulated_demo",
                "is_simulated": True,
                "stations": [],
                "message": "CPCB station telemetry unavailable; official NAQI withheld.",
                "error": "Insufficient pollutant coverage.",
            },
            "firms": {
                "status": "unavailable",
                "provider": "EcoPulse Demo Simulator (FIRMS)",
                "observation_type": "simulated_demo",
                "is_simulated": True,
                "fires": [],
                "count": 0,
                "message": "NASA FIRMS simulated offline in this scenario.",
                "error": "Satellite overpass telemetry paused.",
            },
        }

    return {
        "mode": "demo",
        "scenario": scenario_id,
        "scenario_name": cfg["name"],
        "scenario_description": cfg["description"],
        "is_simulated": True,
        "disclaimer": (
            "DEMO MODE: Synthetic simulation data for hackathon demonstration — "
            "NOT real-time observations."
        ),
        "cached": False,
        "location_name": location_name,
        "latitude": lat,
        "longitude": lon,
        "fetched_at": now_iso,
        "status": "simulated",
        "quality": {
            "data_quality_score": 100.0,
            "quality_tier": "simulated",
            "completeness_pct": 100.0,
            "has_physical_station": False,
            "has_satellite_fire_feed": bool(demo_fires),
            "primary_observation_type": "simulated_demo",
            "freshness": {
                "status": "fresh",
                "age_minutes": 0,
                "is_stale": False,
                "label": "Simulated (Live Scenario)",
            },
        },
        "cpcb_naqi": cpcb_demo,
        "summary": {
            "aqi": cur["aqi"],
            "aqi_scale": "US AQI (Simulated)",
            "cpcb_aqi": cpcb_demo.get("official_aqi"),
            "cpcb_category": cpcb_demo.get("category"),
            "european_aqi": round(cur["aqi"] * 0.48, 1),
            "pm25": cur["pm25"],
            "pm10": cur["pm10"],
            "no2": cur["no2"],
            "so2": cur["so2"],
            "co_mg_m3": cur["co_mg_m3"],
            "o3": cur["o3"],
            "temperature_c": cur["temperature_c"],
            "humidity_pct": cur["humidity_pct"],
            "wind_speed_kmh": cur["wind_speed_kmh"],
            "apparent_temp_c": cur["apparent_temp_c"],
            "precipitation_mm": cur["precipitation_mm"],
            "precip_24h_mm": cur["precip_24h_mm"],
            "forecast_precip_24h_mm": cur["forecast_precip_24h_mm"],
            "weather_condition": f"[DEMO] {cur['weather_condition']}",
            "measured_at": now_iso,
            "observation_type": "simulated_demo",
        },
        "weather": {
            "status": "simulated",
            "provider": "EcoPulse Demo Simulator (Weather)",
            "observation_type": "simulated_demo",
            "is_simulated": True,
            "measured_at": now_iso,
            "timezone": "UTC",
            "current": {
                "temperature_c": cur["temperature_c"],
                "humidity_pct": cur["humidity_pct"],
                "apparent_temp_c": cur["apparent_temp_c"],
                "precipitation_mm": cur["precipitation_mm"],
                "precip_24h_mm": cur["precip_24h_mm"],
                "forecast_precip_24h_mm": cur["forecast_precip_24h_mm"],
                "wind_speed_kmh": cur["wind_speed_kmh"],
                "weather_condition": f"[DEMO] {cur['weather_condition']}",
            },
            "units": {
                "temperature": "°C",
                "humidity": "%",
                "precipitation": "mm",
                "wind_speed": "km/h",
            },
            "hourly_history": [
                {
                    "timestamp": p["timestamp"],
                    "temperature_c": p["temperature_c"],
                    "humidity_pct": p["humidity_pct"],
                    "precipitation_mm": p["precipitation_mm"],
                    "wind_speed_kmh": p["wind_speed_kmh"],
                    "observation_type": "simulated_demo",
                }
                for p in series
            ],
            "hourly_forecast": forecast_series,
            "error": None,
        },
        "air_quality": {
            "status": "simulated",
            "provider": "EcoPulse Demo Simulator (Air Quality)",
            "observation_type": "simulated_demo",
            "is_simulated": True,
            "measured_at": now_iso,
            "timezone": "UTC",
            "current": {
                "pm25": cur["pm25"],
                "pm10": cur["pm10"],
                "no2": cur["no2"],
                "so2": cur["so2"],
                "co_mg_m3": cur["co_mg_m3"],
                "o3": cur["o3"],
                "us_aqi": cur["aqi"],
                "cpcb_aqi": cpcb_demo.get("official_aqi"),
                "european_aqi": round(cur["aqi"] * 0.48, 1),
            },
            "cpcb_naqi": cpcb_demo,
            "units": {
                "pm25": "µg/m³",
                "pm10": "µg/m³",
                "no2": "µg/m³",
                "so2": "µg/m³",
                "co": "mg/m³",
                "o3": "µg/m³",
                "us_aqi": "US AQI",
            },
            "hourly_history": series,
            "hourly_forecast": forecast_series,
            "error": None,
        },
        "openaq": {
            "status": "simulated",
            "provider": "EcoPulse Demo Simulator (Virtual Ground Station)",
            "observation_type": "simulated_demo",
            "is_simulated": True,
            "stations": [
                {
                    "external_id": f"demo-ground-{scenario_id}-1",
                    "openaq_id": 99001,
                    "name": f"[DEMO] {location_name} Municipal Reference Node",
                    "source": "demo-simulated",
                    "observation_type": "simulated_demo",
                    "provider_name": "Simulated Reference Station",
                    "country": "Demo",
                    "latitude": round(lat + 0.009, 5),
                    "longitude": round(lon - 0.008, 5),
                    "distance_km": 1.3,
                    "is_monitor": True,
                    "is_simulated": True,
                    "pm25": round(cur["pm25"] * 1.04, 1),
                    "pm10": round(cur["pm10"] * 1.03, 1),
                    "no2": cur["no2"],
                    "so2": cur["so2"],
                    "co_mg_m3": cur["co_mg_m3"],
                    "o3": cur["o3"],
                    "us_aqi": cur["aqi"],
                    "freshness": {"status": "fresh", "age_minutes": 0, "is_stale": False, "label": "Simulated"},
                    "measured_at": now_iso,
                }
            ],
            "message": "Simulated demo ground station active (not live OpenAQ data).",
            "error": None,
        },
        "cpcb": {
            "status": "simulated",
            "provider": "EcoPulse Demo Simulator (Virtual CPCB Node)",
            "observation_type": "simulated_demo",
            "is_simulated": True,
            "stations": [],
            "message": "Simulated CPCB NAQI calculated from 24h/8h demo series.",
            "error": None,
        },
        "firms": {
            "status": "simulated",
            "provider": "EcoPulse Demo Simulator (Virtual FIRMS Hotspots)",
            "observation_type": "simulated_demo",
            "is_simulated": True,
            "fires": demo_fires,
            "count": len(demo_fires),
            "message": (
                f"{len(demo_fires)} simulated thermal hotspot(s) active in demo scenario."
                if demo_fires
                else "No simulated fires in this scenario."
            ),
            "error": None,
        },
    }
