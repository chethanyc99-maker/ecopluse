"""Smart, proportionate environmental recommendation engine across all 4 risk domains."""

from typing import Any, Dict, List

ADVISORY_DISCLAIMER = (
    "Recommendations are proportionate to currently observed data and local reports; "
    "they are advisory only and do not replace official public-health or emergency directives."
)


def generate_recommendations(
    risk_category: str,
    aqi: float,
    pm25: float,
    temperature_c: float,
    apparent_temp_c: float,
    wind_speed_kmh: float,
    hazard_categories: List[str],
    precip_24h_mm: float = 0.0,
    forecast_precip_24h_mm: float = 0.0,
    firms_fire_count: int = 0,
    is_simulated: bool = False,
) -> List[Dict[str, Any]]:
    """Produce context-aware recommendations across air, heat, fire/smoke, and flood domains."""
    recs: List[Dict[str, Any]] = []

    # 1. Air Quality / Particulate guidance
    if aqi >= 150 or pm25 >= 55.5:
        recs.append(
            {
                "target_audience": "community",
                "hazard_type": "pollution",
                "priority": "urgent" if aqi >= 200 else "high",
                "title": "Reduce Prolonged Outdoor Exposure",
                "action_text": (
                    f"Observed PM2.5 ({pm25:.1f} µg/m³) and AQI ({aqi:.0f}) indicate poor air quality. "
                    "Minimize strenuous outdoor exercise, keep windows closed during peak haze, and consider "
                    "well-fitted N95/KN95 masks if outdoor travel is necessary."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )
        recs.append(
            {
                "target_audience": "vulnerable_groups",
                "hazard_type": "pollution",
                "priority": "urgent",
                "title": "Protect Respiratory-Sensitive Residents",
                "action_text": (
                    "Children, older adults, and individuals with asthma or cardiovascular conditions "
                    "should remain indoors with filtered air where available and keep prescribed rescue "
                    "medications accessible."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )
    elif aqi >= 100 or pm25 >= 35.5:
        recs.append(
            {
                "target_audience": "vulnerable_groups",
                "hazard_type": "pollution",
                "priority": "moderate",
                "title": "Limit Heavy Outdoor Exertion for Sensitive Groups",
                "action_text": (
                    f"Elevated particulate concentration (PM2.5 {pm25:.1f} µg/m³) detected. "
                    "Sensitive individuals should shorten outdoor exertion and monitor local station updates."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    # 2. Extreme Heat guidance
    cat_set = set(hazard_categories)
    effective_temp = max(temperature_c, apparent_temp_c)
    if effective_temp >= 38.0 or "excessive_heat" in cat_set:
        recs.append(
            {
                "target_audience": "community",
                "hazard_type": "heat",
                "priority": "urgent" if effective_temp >= 42.0 else "high",
                "title": "Hydrate Frequently and Avoid Peak Midday Heat",
                "action_text": (
                    f"High thermal stress observed (ambient {temperature_c:.1f}°C, heat index {apparent_temp_c:.1f}°C). "
                    "Drink water regularly, schedule heavy outdoor work for early morning/evening, and check on elderly neighbors."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )
        recs.append(
            {
                "target_audience": "authorities",
                "hazard_type": "heat",
                "priority": "high",
                "title": "Activate Cooling Centers & Worker Heat Schedules",
                "action_text": (
                    "Verify neighborhood hydration stations and shaded rest zones remain accessible, and issue "
                    "proportionate work-rest heat advisories to municipal field crews."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )
    elif effective_temp >= 33.0:
        recs.append(
            {
                "target_audience": "community",
                "hazard_type": "heat",
                "priority": "moderate",
                "title": "Maintain Hydration During Warm Afternoon Hours",
                "action_text": (
                    f"Warm thermal conditions ({temperature_c:.1f}°C) increase dehydration risk during exertion. "
                    "Carry water and take shaded breaks."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    # 3. Fire & Smoke guidance
    if firms_fire_count > 0 or "waste_burning" in cat_set or "smoke" in cat_set:
        recs.append(
            {
                "target_audience": "authorities",
                "hazard_type": "waste_burning",
                "priority": "urgent" if firms_fire_count > 0 else "high",
                "title": "Investigate & Mitigate Active Fire / Smoke Sources",
                "action_text": (
                    (
                        f"{firms_fire_count} satellite thermal anomaly(ies) detected alongside localized smoke reports. "
                        if firms_fire_count > 0
                        else "Localized open burning or smoke incidents have been reported. "
                    )
                    + "Notify municipal fire-safety and environmental enforcement teams to verify and safely extinguish open burning."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    # 4. Water Stagnation vs. Flood Hazard guidance
    if "stagnant_water" in cat_set:
        recs.append(
            {
                "target_audience": "authorities",
                "hazard_type": "stagnant_water",
                "priority": "moderate",
                "title": "Inspect Reported Stagnant Water & Clear Blocked Culverts",
                "action_text": (
                    "Localized water stagnation reports elevate vector-breeding and sanitation risks. "
                    "Recommend safe drainage inspection and standing water removal by municipal crews."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    if precip_24h_mm >= 35.0 or forecast_precip_24h_mm >= 35.0 or "flooding" in cat_set:
        is_heavy_rain = precip_24h_mm >= 50.0 or forecast_precip_24h_mm >= 40.0 or "flooding" in cat_set
        recs.append(
            {
                "target_audience": "community",
                "hazard_type": "flooding",
                "priority": "urgent" if is_heavy_rain else "high",
                "title": "Avoid Flooded Underpasses & Monitor Official Runoff Alerts",
                "action_text": (
                    f"Cumulative rainfall ({precip_24h_mm:.1f} mm past 24h, {forecast_precip_24h_mm:.1f} mm forecast) "
                    "or active flooding reports elevate waterlogging risk. Do not walk or drive through submerged corridors "
                    "and follow municipal stormwater directives."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    if "industrial_pollution" in cat_set or "dust_pollution" in cat_set:
        recs.append(
            {
                "target_audience": "facility_operators",
                "hazard_type": "pollution",
                "priority": "high" if wind_speed_kmh < 6.0 else "moderate",
                "title": "Apply Dust Suppression and Emission Verification",
                "action_text": (
                    "Low dispersion winds or active dust/industrial reports warrant immediate water-mist dust "
                    "suppression on haul roads and stack emission compliance checks."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    if not recs or risk_category == "LOW":
        recs.append(
            {
                "target_audience": "community",
                "hazard_type": "general",
                "priority": "low",
                "title": "Conditions Within Normal Baseline — Continue Routine Monitoring",
                "action_text": (
                    "Current environmental indicators fall within normal operating bounds. Outdoor activities "
                    "may proceed normally while continuing community hazard reporting if smoke or waterlogging appears."
                ),
                "advisory_note": ADVISORY_DISCLAIMER,
                "is_simulated": is_simulated,
            }
        )

    return recs
