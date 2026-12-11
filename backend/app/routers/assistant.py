"""Grounded EcoPulse AI Assistant router backed by live/demo telemetry, CPCB NAQI, alerts, and reports.

Guarantees:
- Never fabricates environmental readings or claims unverified reports are confirmed.
- Explicitly distinguishes station observations, modeled analyses, forecasts, spatial estimates, and simulated demo data.
- Cites sources and observation timestamps cleanly.
- Works 100% deterministically via rule-based environmental grounding when no external LLM API key is configured.
"""

from typing import Any, Dict, List, Optional

import httpx
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from ..config import get_settings
from ..database import get_db
from ..ml.risk_engine import evaluate_environmental_risk
from ..models import AnomalyRecord, EnvironmentalAlert, HazardReport
from ..schemas import AssistantQueryRequest
from ..security import enforce_write_rate_limit
from ..services.demo_service import (
    DEMO_SCENARIOS,
    build_demo_environmental_payload,
    get_active_demo_scenario,
    sync_demo_scenario_records,
)
from ..services.external_apis import fetch_live_environmental_data
from ..utils import haversine_km, to_iso_utc

router = APIRouter(prefix="/assistant", tags=["EcoPulse AI Assistant"])


def _build_grounded_context(
    db: Session, payload: AssistantQueryRequest
) -> Dict[str, Any]:
    settings = get_settings()
    target_lat = payload.latitude if payload.latitude is not None else settings.default_latitude
    target_lon = payload.longitude if payload.longitude is not None else settings.default_longitude
    target_loc = (payload.location_name or settings.default_location_name).strip()
    is_demo = payload.mode == "demo"
    chosen_scenario = (
        payload.scenario if payload.scenario in DEMO_SCENARIOS else get_active_demo_scenario()
    ) if is_demo else None

    if is_demo:
        sync_demo_scenario_records(db, chosen_scenario or "normal", target_loc, target_lat, target_lon)
        telemetry = build_demo_environmental_payload(
            chosen_scenario or "normal", target_loc, target_lat, target_lon
        )
    else:
        telemetry = None  # populated synchronously below via async helper caller

    return {
        "target_lat": target_lat,
        "target_lon": target_lon,
        "target_loc": target_loc,
        "is_demo": is_demo,
        "chosen_scenario": chosen_scenario,
        "demo_telemetry": telemetry,
    }


def _build_deterministic_answer(
    question: str,
    loc_name: str,
    is_demo: bool,
    telemetry: Dict[str, Any],
    risk: Dict[str, Any],
    alerts: List[EnvironmentalAlert],
    reports: List[HazardReport],
    anomalies: List[AnomalyRecord],
) -> Dict[str, Any]:
    q = question.lower()
    summary = telemetry.get("summary") or {}
    quality = telemetry.get("quality") or {}
    cpcb = telemetry.get("cpcb_naqi") or {}
    aq_obj = telemetry.get("air_quality") or {}
    w_obj = telemetry.get("weather") or {}
    firms_obj = telemetry.get("firms") or {}

    provenance_prefix = (
        "[SIMULATED DEMO DATA] "
        if is_demo
        else (
            "[LIVE STATION + MODELED TELEMETRY] "
            if quality.get("has_physical_station")
            else "[MODELED ATMOSPHERIC ESTIMATE — NO NEARBY GROUND STATION] "
        )
    )

    ts_label = summary.get("measured_at") or quality.get("freshness", {}).get("label") or "Unavailable"
    missing = quality.get("missing_fields") or []
    sources_used: List[Dict[str, str]] = [
        {
            "name": w_obj.get("provider", "Open-Meteo Weather"),
            "type": "simulated_demo" if is_demo else "modeled_analysis",
            "timestamp": str(w_obj.get("measured_at") or "Unavailable"),
        },
        {
            "name": aq_obj.get("provider", "Open-Meteo Air Quality"),
            "type": "simulated_demo" if is_demo else "modeled_analysis",
            "timestamp": str(aq_obj.get("measured_at") or "Unavailable"),
        },
    ]
    for st in (telemetry.get("openaq") or {}).get("stations") or []:
        sources_used.append(
            {
                "name": st.get("name", "OpenAQ Station"),
                "type": "simulated_demo" if is_demo else "station_observation",
                "timestamp": str(st.get("measured_at") or "Unavailable"),
            }
        )
    for st in (telemetry.get("cpcb") or {}).get("stations") or []:
        sources_used.append(
            {
                "name": st.get("name", "CPCB Station"),
                "type": "station_observation",
                "timestamp": str(st.get("measured_at") or "Unavailable"),
            }
        )

    parts: List[str] = []
    caveats: List[str] = list(quality.get("warnings") or [])

    if telemetry.get("status") == "unavailable" or risk.get("insufficient_evidence"):
        parts.append(
            f"{provenance_prefix}Real-time measurements for {loc_name} are currently unavailable or stale "
            f"({quality.get('freshness', {}).get('label', 'offline')}). Missing fields: {', '.join(missing) or 'all core feeds'}."
        )
        parts.append(
            "EcoPulse cannot reliably assess air quality, heat stress, or issue pollutant dominance claims without valid readings."
        )
        return {
            "answer": "\n\n".join(parts),
            "mode_label": "grounded_rule_engine",
            "is_simulated": is_demo,
            "sources": sources_used,
            "caveats": caveats or ["Core environmental feeds unavailable; no metrics fabricated."],
            "observation_timestamp": ts_label,
        }

    aqi = summary.get("aqi")
    pm25 = summary.get("pm25")
    pm10 = summary.get("pm10")
    wind = summary.get("wind_speed_kmh")
    wind_dir = summary.get("wind_direction_cardinal") or "variable direction"
    temp = summary.get("temperature_c")
    hum = summary.get("humidity_pct")

    domains = risk.get("domain_assessments") or {}
    air_dom = domains.get("air_pollution") or {}
    heat_dom = domains.get("extreme_heat") or {}
    fire_dom = domains.get("fire_smoke") or {}
    stag_dom = domains.get("water_stagnation") or {}
    flood_dom = domains.get("flood_risk") or {}

    matched_intent = False

    # Intent 1: Why is air pollution high? / Causes
    if any(k in q for k in ("why", "high", "cause", "spike", "reason", "smoke", "pm2.5")):
        matched_intent = True
        factors_txt = "; ".join(
            f"{f['factor']}: {f['current_value']} ({f['explanation']})"
            for f in (air_dom.get("factors") or [])
            if (f.get("points") or 0) > 0
        )
        fires_cnt = len(firms_obj.get("fires") or [])
        fire_note = (
            f" NASA FIRMS also shows {fires_cnt} nearby thermal hotspot(s) (satellite detection only, not confirmed waste burning)."
            if fires_cnt > 0
            else ""
        )
        parts.append(
            f"{provenance_prefix}At {loc_name} (timestamp {ts_label}), US AQI is {aqi}, PM2.5 is {pm25} µg/m³, "
            f"and PM10 is {pm10} µg/m³ under {wind} km/h winds from {wind_dir}. "
            f"Air pollution risk is {air_dom.get('category', 'N/A')} ({air_dom.get('score', 'N/A')}/100). "
            f"Primary drivers: {factors_txt or 'ambient concentration vs trailing median'}.{fire_note}"
        )

    # Intent 2: Dominant pollutant / CPCB
    if any(k in q for k in ("dominant", "pollutant", "cpcb", "sub-index", "which")):
        matched_intent = True
        if cpcb.get("official_aqi_available"):
            parts.append(
                f"CPCB NAQI Evaluation ({ts_label}): Official Indian AQI is {cpcb.get('official_aqi')} "
                f"({cpcb.get('category')}), governed by dominant pollutant {cpcb.get('dominant_pollutant')}. "
                f"{cpcb.get('calculation_explanation')}"
            )
        else:
            parts.append(
                f"CPCB NAQI Evaluation ({ts_label}): Official CPCB AQI is WITHHELD because minimum CPCB "
                f"requirements were not satisfied ({'; '.join(cpcb.get('insufficiency_reasons') or ['incomplete data'])}). "
                + (
                    f"Based on available unvalidated concentrations, preliminary max sub-index estimate is "
                    f"{cpcb.get('preliminary_sub_index_estimate')} ({cpcb.get('dominant_pollutant')})."
                    if cpcb.get("preliminary_sub_index_estimate") is not None
                    else ""
                )
            )

    # Intent 3: Improving / trend / forecast
    if any(k in q for k in ("improv", "worsen", "trend", "forecast", "tomorrow", "next")):
        matched_intent = True
        fcst = risk.get("forecast_outlook") or {}
        if fcst.get("available"):
            parts.append(
                f"Modeled Forecast Outlook (NOT observed measurement or anomaly detection): Trajectory is "
                f"'{str(fcst.get('trajectory', 'stable')).replace('_', ' ')}' over the next {fcst.get('horizon_hours')}h — "
                f"{fcst.get('summary')}"
            )
        else:
            parts.append("Hourly forecast data is currently unavailable to project improvement or worsening.")

    # Intent 4: Current alerts explanation
    if any(k in q for k in ("alert", "warning", "mean")):
        matched_intent = True
        if alerts:
            top = alerts[0]
            uncertain_note = (
                f" Note: Flagged UNCERTAIN ({top.uncertainty_reason})."
                if top.is_uncertain
                else ""
            )
            parts.append(
                f"Active Alert '{top.title}' (Severity: {top.severity}, Status: {top.verification_status}, "
                f"Detected: {to_iso_utc(top.detected_at)}): {top.explanation}{uncertain_note}"
            )
        else:
            parts.append(f"There are currently no active environmental alerts triggered for {loc_name}.")

    # Intent 5: Precautions / Recommendations
    if any(k in q for k in ("precaution", "safe", "do", "action", "protect", "should")):
        matched_intent = True
        recs = risk.get("recommendations") or []
        rec_lines = " ".join(f"[{r['priority'].upper()}] {r['title']}: {r['action_text']}" for r in recs[:2])
        parts.append(
            f"Safety Guidance (advisory only, supplements official public-health advisories): "
            f"{rec_lines or risk.get('recommended_action', 'Continue standard precautions.')}"
        )

    # Intent 6: Nearby citizen hazard reports
    if any(k in q for k in ("area", "report", "nearby", "where", "citizen", "incident")):
        matched_intent = True
        if reports:
            ver_cnt = sum(1 for r in reports if r.verification_status == "verified")
            unver_cnt = sum(1 for r in reports if r.verification_status in ("pending", "under_review"))
            sample_list = "; ".join(
                f"{r.location_name}: {r.category} [{r.verification_status.upper()}]"
                for r in reports[:4]
            )
            parts.append(
                f"Nearby Citizen Reports ({len(reports)} total: {ver_cnt} verified, {unver_cnt} UNVERIFIED pending/under review): "
                f"{sample_list}. Unverified submissions are provisional and not confirmed incidents."
            )
        else:
            parts.append(f"No nearby active citizen hazard reports are currently stored near {loc_name}.")

    # General Risk Summary (always included if general query or not matched)
    if not matched_intent or any(k in q for k in ("risk", "status", "overall", "summary", "current")):
        parts.insert(
            0,
            f"{provenance_prefix}Current Environmental Risk at {loc_name} (as of {ts_label}): "
            f"Composite Risk Score {risk.get('risk_score')}/100 ({risk.get('risk_category')}). "
            f"Domain breakdown — Air Pollution: {air_dom.get('score')}/100 ({air_dom.get('category')}), "
            f"Extreme Heat: {heat_dom.get('score')}/100 ({heat_dom.get('category')}, {temp}°C / RH {hum}%), "
            f"Fire/Smoke: {fire_dom.get('score')}/100, Water Stagnation: {stag_dom.get('score')}/100, "
            f"Flood Hazard: {flood_dom.get('score')}/100. Data quality indicator: {quality.get('data_quality_score', 'N/A')}/100 ({quality.get('quality_tier', 'N/A')}, heuristic non-calibrated)."
        )

    if anomalies and not any("anomaly" in p.lower() for p in parts):
        latest_an = anomalies[0]
        parts.append(
            f"Latest Recorded Anomaly ({to_iso_utc(latest_an.detected_at)}): {latest_an.explanation}"
        )

    return {
        "answer": "\n\n".join(parts),
        "mode_label": "grounded_rule_engine",
        "is_simulated": is_demo,
        "sources": sources_used,
        "caveats": caveats,
        "observation_timestamp": ts_label,
    }


async def _try_optional_llm_synthesis(
    question: str,
    grounded_result: Dict[str, Any],
) -> Optional[str]:
    settings = get_settings()
    if not settings.gemini_api_key:
        return None
    prompt = (
        "You are EcoPulse Environmental Assistant. Answer concisely using ONLY the grounded facts below. "
        "Never invent numbers, preserve source/timestamp citations, keep Simulated vs Modeled vs Observed labels, "
        "and never claim unverified citizen reports are confirmed incidents.\n\n"
        f"Question: {question}\n\nGrounded Context:\n{grounded_result['answer']}"
    )
    url = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-2.0-flash:generateContent?key={settings.gemini_api_key}"
    try:
        async with httpx.AsyncClient(timeout=8.0) as client:
            resp = await client.post(
                url,
                json={"contents": [{"parts": [{"text": prompt}]}]},
            )
            if resp.status_code == 200:
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text")
                )
                if text:
                    return str(text).strip()
    except Exception:
        return None
    return None


@router.post("/ask", dependencies=[Depends(enforce_write_rate_limit)])
async def ask_environmental_assistant(
    payload: AssistantQueryRequest,
    db: Session = Depends(get_db),
) -> Dict[str, Any]:
    """Answer natural-language environmental intelligence questions grounded strictly in telemetry & DB records."""
    ctx = _build_grounded_context(db, payload)
    target_lat = ctx["target_lat"]
    target_lon = ctx["target_lon"]
    target_loc = ctx["target_loc"]
    is_demo = ctx["is_demo"]
    chosen_scenario = ctx["chosen_scenario"]

    if is_demo:
        telemetry = ctx["demo_telemetry"]
    else:
        telemetry = await fetch_live_environmental_data(
            lat=target_lat, lon=target_lon, location_name=target_loc, force_refresh=False
        )

    summary = telemetry.get("summary") or {}
    aq_obj = telemetry.get("air_quality") or {}
    w_obj = telemetry.get("weather") or {}
    firms_obj = telemetry.get("firms") or {}

    risk = evaluate_environmental_risk(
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
        quality_info=telemetry.get("quality") or {},
        aq_forecast=aq_obj.get("hourly_forecast") or [],
        weather_forecast=w_obj.get("hourly_forecast") or [],
        is_simulated=is_demo,
        demo_scenario=chosen_scenario,
        persist=False,
        auto_alert=False,
    )

    alert_q = db.query(EnvironmentalAlert).filter(
        EnvironmentalAlert.is_simulated.is_(is_demo),
        EnvironmentalAlert.status == "active",
    )
    if is_demo and chosen_scenario:
        alert_q = alert_q.filter(EnvironmentalAlert.demo_scenario == chosen_scenario)
    alerts = alert_q.order_by(EnvironmentalAlert.detected_at.desc()).limit(5).all()

    rep_q = db.query(HazardReport).filter(
        HazardReport.is_simulated.is_(is_demo),
        HazardReport.verification_status != "rejected",
    )
    if is_demo and chosen_scenario:
        rep_q = rep_q.filter(HazardReport.demo_scenario == chosen_scenario)
    nearby_reps = [
        r
        for r in rep_q.order_by(HazardReport.created_at.desc()).limit(50).all()
        if haversine_km(target_lat, target_lon, r.latitude, r.longitude) <= 25.0
    ]

    an_q = db.query(AnomalyRecord).filter(AnomalyRecord.is_simulated.is_(is_demo))
    if is_demo and chosen_scenario:
        an_q = an_q.filter(AnomalyRecord.demo_scenario == chosen_scenario)
    anomalies = an_q.order_by(AnomalyRecord.detected_at.desc()).limit(5).all()

    grounded = _build_deterministic_answer(
        question=payload.question,
        loc_name=target_loc,
        is_demo=is_demo,
        telemetry=telemetry,
        risk=risk,
        alerts=alerts,
        reports=nearby_reps,
        anomalies=anomalies,
    )

    llm_answer = await _try_optional_llm_synthesis(payload.question, grounded)
    if llm_answer:
        grounded["answer"] = llm_answer
        grounded["mode_label"] = "gemini_llm_grounded"

    return grounded
