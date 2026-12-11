"""Official CPCB National Air Quality Index (NAQI) calculation and validation engine.

Implements India's Central Pollution Control Board (CPCB) NAQI standard:
- 8 criteria pollutants with official averaging windows and units:
  * PM2.5 (24-hr avg, µg/m³)
  * PM10  (24-hr avg, µg/m³)
  * NO2   (24-hr avg, µg/m³)
  * SO2   (24-hr avg, µg/m³)
  * CO    (8-hr avg, mg/m³)
  * O3    (8-hr avg, µg/m³)
  * NH3   (24-hr avg, µg/m³)
  * Pb    (24-hr avg, µg/m³)
- Minimum validity rules for publishing an official CPCB AQI:
  1. At least 3 pollutants must have valid concentrations meeting minimum data completeness
     (>= 16 of 24 hourly points for 24-hr metrics, >= 6 of 8 hourly points for 8-hr metrics).
  2. At least one of those valid pollutants MUST be PM2.5 or PM10.
  3. Overall AQI is strictly the maximum of valid pollutant sub-indices.
- Never fabricates an official AQI when criteria are not met.
"""

from typing import Any, Dict, List, Optional, Tuple

# CPCB Breakpoints: (B_lo, B_hi, I_lo, I_hi)
# Continuous segment lower bounds bridge discrete CPCB integer tables cleanly so fractional
# concentrations (e.g., 30.4 µg/m³ PM2.5 or 1.05 mg/m³ CO) interpolate smoothly without gaps.
CPCB_BREAKPOINTS: Dict[str, Dict[str, Any]] = {
    "pm10": {
        "display_name": "PM10",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 50.0, 0.0, 50.0),
            (50.0, 100.0, 51.0, 100.0),
            (100.0, 250.0, 101.0, 200.0),
            (250.0, 350.0, 201.0, 300.0),
            (350.0, 430.0, 301.0, 400.0),
            (430.0, 1000.0, 401.0, 500.0),
        ],
    },
    "pm25": {
        "display_name": "PM2.5",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 30.0, 0.0, 50.0),
            (30.0, 60.0, 51.0, 100.0),
            (60.0, 90.0, 101.0, 200.0),
            (90.0, 120.0, 201.0, 300.0),
            (120.0, 250.0, 301.0, 400.0),
            (250.0, 1000.0, 401.0, 500.0),
        ],
    },
    "no2": {
        "display_name": "NO2",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 40.0, 0.0, 50.0),
            (40.0, 80.0, 51.0, 100.0),
            (80.0, 180.0, 101.0, 200.0),
            (180.0, 280.0, 201.0, 300.0),
            (280.0, 400.0, 301.0, 400.0),
            (400.0, 1000.0, 401.0, 500.0),
        ],
    },
    "o3": {
        "display_name": "O3",
        "unit": "µg/m³",
        "averaging_hours": 8,
        "min_required_hours": 6,
        "segments": [
            (0.0, 50.0, 0.0, 50.0),
            (50.0, 100.0, 51.0, 100.0),
            (100.0, 168.0, 101.0, 200.0),
            (168.0, 208.0, 201.0, 300.0),
            (208.0, 748.0, 301.0, 400.0),
            (748.0, 1500.0, 401.0, 500.0),
        ],
    },
    "co": {
        "display_name": "CO",
        "unit": "mg/m³",
        "averaging_hours": 8,
        "min_required_hours": 6,
        "segments": [
            (0.0, 1.0, 0.0, 50.0),
            (1.0, 2.0, 51.0, 100.0),
            (2.0, 10.0, 101.0, 200.0),
            (10.0, 17.0, 201.0, 300.0),
            (17.0, 34.0, 301.0, 400.0),
            (34.0, 100.0, 401.0, 500.0),
        ],
    },
    "so2": {
        "display_name": "SO2",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 40.0, 0.0, 50.0),
            (40.0, 80.0, 51.0, 100.0),
            (80.0, 380.0, 101.0, 200.0),
            (380.0, 800.0, 201.0, 300.0),
            (800.0, 1600.0, 301.0, 400.0),
            (1600.0, 3000.0, 401.0, 500.0),
        ],
    },
    "nh3": {
        "display_name": "NH3",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 200.0, 0.0, 50.0),
            (200.0, 400.0, 51.0, 100.0),
            (400.0, 800.0, 101.0, 200.0),
            (800.0, 1200.0, 201.0, 300.0),
            (1200.0, 1800.0, 301.0, 400.0),
            (1800.0, 3000.0, 401.0, 500.0),
        ],
    },
    "pb": {
        "display_name": "Pb",
        "unit": "µg/m³",
        "averaging_hours": 24,
        "min_required_hours": 16,
        "segments": [
            (0.0, 0.5, 0.0, 50.0),
            (0.5, 1.0, 51.0, 100.0),
            (1.0, 2.0, 101.0, 200.0),
            (2.0, 3.0, 201.0, 300.0),
            (3.0, 3.5, 301.0, 400.0),
            (3.5, 10.0, 401.0, 500.0),
        ],
    },
}

CPCB_CATEGORIES: List[Tuple[float, float, str, str]] = [
    (0.0, 50.0, "Good", "Minimal health impact"),
    (50.0, 100.0, "Satisfactory", "Minor breathing discomfort to sensitive people"),
    (100.0, 200.0, "Moderately Polluted", "Breathing discomfort to people with lung/heart disease"),
    (200.0, 300.0, "Poor", "Breathing discomfort to most people on prolonged exposure"),
    (300.0, 400.0, "Very Poor", "Respiratory illness on prolonged exposure"),
    (400.0, 500.0, "Severe", "Affects healthy people and seriously impacts existing patients"),
]


def get_cpcb_category(aqi: Optional[float]) -> Dict[str, str]:
    if aqi is None:
        return {"category": "Insufficient Data", "health_impact": "Minimum CPCB validity rules not met"}
    for lo, hi, cat, impact in CPCB_CATEGORIES:
        if aqi <= hi:
            return {"category": cat, "health_impact": impact}
    return {"category": "Severe", "health_impact": CPCB_CATEGORIES[-1][3]}


def compute_pollutant_sub_index(pollutant_key: str, concentration: Optional[float]) -> Optional[Dict[str, Any]]:
    """Compute CPCB sub-index using linear interpolation over official breakpoints."""
    key = pollutant_key.lower().strip()
    spec = CPCB_BREAKPOINTS.get(key)
    if spec is None or concentration is None:
        return None
    val = float(concentration)
    if val < 0:
        return None

    segments = spec["segments"]
    b_lo, b_hi, i_lo, i_hi = segments[-1]
    for seg in segments:
        if val <= seg[1]:
            b_lo, b_hi, i_lo, i_hi = seg
            break

    if val > segments[-1][1]:
        sub_index = 500.0
    elif b_hi == b_lo:
        sub_index = i_lo
    else:
        sub_index = ((i_hi - i_lo) / (b_hi - b_lo)) * (val - b_lo) + i_lo

    sub_index_rounded = round(min(500.0, max(0.0, sub_index)), 1)
    return {
        "pollutant": key,
        "display_name": spec["display_name"],
        "concentration": round(val, 3),
        "unit": spec["unit"],
        "averaging_hours": spec["averaging_hours"],
        "min_required_hours": spec["min_required_hours"],
        "sub_index": sub_index_rounded,
        "breakpoint_used": {
            "b_lo": b_lo,
            "b_hi": b_hi,
            "i_lo": i_lo,
            "i_hi": i_hi,
        },
        "formula": (
            f"[({i_hi:.0f} - {i_lo:.0f}) / ({b_hi:.1f} - {b_lo:.1f})] "
            f"× ({val:.2f} - {b_lo:.1f}) + {i_lo:.0f} = {sub_index_rounded:.1f}"
        ),
    }


def compute_cpcb_aqi(
    pollutant_averages: Dict[str, Optional[float]],
    sample_counts: Optional[Dict[str, int]] = None,
    require_averaging_completeness: bool = True,
) -> Dict[str, Any]:
    """Compute official CPCB National AQI if validity requirements are satisfied.

    Args:
        pollutant_averages: Mapping of pollutant keys (pm25, pm10, no2, so2, co, o3, nh3, pb)
            to averaged concentrations in CPCB units (CO in mg/m³, all others in µg/m³).
        sample_counts: Optional count of hourly observations contributing to each average.
        require_averaging_completeness: When True and `sample_counts` is provided, rejects
            pollutants with fewer than min_required_hours (16/24h or 6/8h) from official AQI.
    """
    counts = sample_counts or {}
    valid_sub_indices: List[Dict[str, Any]] = []
    partial_sub_indices: List[Dict[str, Any]] = []
    rejected_pollutants: List[Dict[str, Any]] = []

    for key, spec in CPCB_BREAKPOINTS.items():
        val = pollutant_averages.get(key)
        if val is None:
            continue
        sub = compute_pollutant_sub_index(key, val)
        if sub is None:
            rejected_pollutants.append(
                {"pollutant": spec["display_name"], "reason": "Negative or invalid concentration"}
            )
            continue

        obs_hours = counts.get(key)
        required_hours = spec["min_required_hours"]
        completeness_pct = (
            round(min(100.0, (obs_hours / spec["averaging_hours"]) * 100.0), 1)
            if obs_hours is not None
            else None
        )
        sub["observed_hours"] = obs_hours
        sub["completeness_pct"] = completeness_pct

        if (
            require_averaging_completeness
            and obs_hours is not None
            and obs_hours < required_hours
        ):
            sub["valid_for_official_aqi"] = False
            sub["reason"] = (
                f"Insufficient averaging window ({obs_hours}/{spec['averaging_hours']}h; "
                f"needs >= {required_hours}h)"
            )
            partial_sub_indices.append(sub)
            rejected_pollutants.append(
                {"pollutant": spec["display_name"], "reason": sub["reason"]}
            )
        elif require_averaging_completeness and key not in counts and sample_counts is not None:
            # Explicit sample_counts passed without count for this pollutant -> treat as snapshot only
            sub["valid_for_official_aqi"] = False
            sub["reason"] = "Instantaneous/unknown averaging duration; unverified for official 8h/24h AQI"
            partial_sub_indices.append(sub)
            rejected_pollutants.append(
                {"pollutant": spec["display_name"], "reason": sub["reason"]}
            )
        else:
            sub["valid_for_official_aqi"] = True
            valid_sub_indices.append(sub)

    valid_keys = {item["pollutant"] for item in valid_sub_indices}
    has_pm = bool(valid_keys & {"pm25", "pm10"})
    has_min_three = len(valid_sub_indices) >= 3

    insufficiency_reasons: List[str] = []
    if not has_min_three:
        insufficiency_reasons.append(
            f"CPCB requires >= 3 valid criteria pollutants with complete averaging windows "
            f"(only {len(valid_sub_indices)} valid)."
        )
    if not has_pm:
        insufficiency_reasons.append(
            "CPCB requires at least one valid particulate measurement (PM2.5 or PM10)."
        )

    all_evaluated = sorted(
        valid_sub_indices + partial_sub_indices,
        key=lambda x: x["sub_index"],
        reverse=True,
    )

    if has_min_three and has_pm:
        dominant = max(valid_sub_indices, key=lambda x: x["sub_index"])
        overall_aqi = round(dominant["sub_index"])
        cat_info = get_cpcb_category(overall_aqi)
        return {
            "official_aqi_available": True,
            "official_aqi": overall_aqi,
            "category": cat_info["category"],
            "health_impact": cat_info["health_impact"],
            "dominant_pollutant": dominant["display_name"],
            "dominant_pollutant_key": dominant["pollutant"],
            "valid_pollutant_count": len(valid_sub_indices),
            "pm_requirement_met": True,
            "sub_indices": all_evaluated,
            "rejected_pollutants": rejected_pollutants,
            "insufficiency_reasons": [],
            "calculation_explanation": (
                f"Official CPCB NAQI = {overall_aqi} ({cat_info['category']}), governed by max "
                f"sub-index {dominant['display_name']} ({dominant['sub_index']:.1f}) across "
                f"{len(valid_sub_indices)} valid pollutants using CPCB 8h/24h breakpoints."
            ),
        }

    # Cannot issue an official CPCB AQI; optionally surface preliminary estimate clearly labeled
    preliminary_dominant = all_evaluated[0] if all_evaluated else None
    prelim_aqi = round(preliminary_dominant["sub_index"]) if preliminary_dominant else None
    return {
        "official_aqi_available": False,
        "official_aqi": None,
        "preliminary_sub_index_estimate": prelim_aqi,
        "category": "Insufficient Data (Official CPCB AQI Unavailable)",
        "health_impact": (
            preliminary_dominant
            and get_cpcb_category(prelim_aqi)["health_impact"]
            or "Minimum CPCB requirements unmet."
        ),
        "dominant_pollutant": (
            preliminary_dominant["display_name"] if preliminary_dominant else None
        ),
        "dominant_pollutant_key": (
            preliminary_dominant["pollutant"] if preliminary_dominant else None
        ),
        "valid_pollutant_count": len(valid_sub_indices),
        "pm_requirement_met": has_pm,
        "sub_indices": all_evaluated,
        "rejected_pollutants": rejected_pollutants,
        "insufficiency_reasons": insufficiency_reasons,
        "calculation_explanation": (
            "Official CPCB NAQI NOT generated: "
            + " ".join(insufficiency_reasons)
            + (
                f" Preliminary unvalidated max sub-index is {prelim_aqi} ({preliminary_dominant['display_name']})."
                if prelim_aqi is not None and preliminary_dominant is not None
                else ""
            )
        ),
    }


def compute_cpcb_from_hourly_history(
    hourly_records: List[Dict[str, Any]],
) -> Dict[str, Any]:
    """Aggregate trailing 24h (PM2.5, PM10, NO2, SO2) and 8h (CO, O3) averages for CPCB NAQI.

    Note: Open-Meteo `carbon_monoxide` is in µg/m³, whereas CPCB CO breakpoints require mg/m³.
    Records expecting unit conversion should provide `co_mg_m3` or `co_ug_m3` / `carbon_monoxide`.
    """
    if not hourly_records:
        return compute_cpcb_aqi({}, sample_counts={}, require_averaging_completeness=True)

    sorted_rows = sorted(hourly_records, key=lambda r: str(r.get("timestamp", "")))
    last_24 = sorted_rows[-24:]
    last_8 = sorted_rows[-8:]

    def _avg_and_count(rows: List[Dict[str, Any]], key: str, scale: float = 1.0) -> Tuple[Optional[float], int]:
        vals = [float(r[key]) * scale for r in rows if r.get(key) is not None]
        if not vals:
            return None, 0
        return sum(vals) / len(vals), len(vals)

    pm25_avg, pm25_n = _avg_and_count(last_24, "pm25")
    pm10_avg, pm10_n = _avg_and_count(last_24, "pm10")
    no2_avg, no2_n = _avg_and_count(last_24, "no2")
    so2_avg, so2_n = _avg_and_count(last_24, "so2")
    o3_avg, o3_n = _avg_and_count(last_8, "o3")

    if any(r.get("co_mg_m3") is not None for r in last_8):
        co_avg, co_n = _avg_and_count(last_8, "co_mg_m3")
    else:
        # Open-Meteo CO is in µg/m³ -> divide by 1000 to get mg/m³
        co_avg, co_n = _avg_and_count(last_8, "co_ug_m3", scale=0.001)

    averages = {
        "pm25": pm25_avg,
        "pm10": pm10_avg,
        "no2": no2_avg,
        "so2": so2_avg,
        "o3": o3_avg,
        "co": co_avg,
    }
    counts = {
        k: n
        for k, n in {
            "pm25": pm25_n,
            "pm10": pm10_n,
            "no2": no2_n,
            "so2": so2_n,
            "o3": o3_n,
            "co": co_n,
        }.items()
        if n > 0
    }
    return compute_cpcb_aqi(averages, sample_counts=counts, require_averaging_completeness=True)
