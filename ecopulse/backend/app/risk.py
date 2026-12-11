from typing import Any

def clamp(value: float, low: float = 0, high: float = 100) -> float:
    return max(low, min(high, value))

def calculate_risk(aqi: float, temperature_c: float, pm25: float | None = None) -> dict[str, Any]:
    """
    Transparent heuristic score for a hackathon MVP.
    This is NOT an official AQI calculation or medical risk model.
    Inputs are normalized into simple risk bands and combined.
    """
    aqi_score = clamp((aqi / 300) * 100)
    heat_score = clamp(((temperature_c - 25) / 20) * 100)
    pm_score = clamp(((pm25 or 0) / 150) * 100)
    score = round(0.55 * aqi_score + 0.25 * heat_score + 0.20 * pm_score)
    if score >= 70:
        level, advice = "HIGH", "Reduce outdoor exposure; investigate the source and follow official advisories."
    elif score >= 40:
        level, advice = "MODERATE", "Limit prolonged strenuous outdoor activity and monitor conditions."
    else:
        level, advice = "LOW", "Conditions appear lower-risk in this sample; continue monitoring."
    return {
        "score": score,
        "level": level,
        "components": {
            "air_quality": round(aqi_score),
            "heat": round(heat_score),
            "particulate_matter": round(pm_score),
        },
        "recommendation": advice,
        "method": "transparent_heuristic_v1",
    }
