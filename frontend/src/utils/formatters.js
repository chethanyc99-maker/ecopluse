export const PRESET_LOCATIONS = [
  { name: "Bengaluru", displayName: "Bengaluru", latitude: 12.9716, longitude: 77.5946 },
  { name: "New Delhi", displayName: "New Delhi", latitude: 28.6139, longitude: 77.209 },
  { name: "Mumbai", displayName: "Mumbai", latitude: 19.076, longitude: 72.8777 },
  { name: "London", displayName: "London", latitude: 51.5072, longitude: -0.1276 },
  { name: "Los Angeles", displayName: "Los Angeles", latitude: 34.0522, longitude: -118.2437 },
  { name: "Tokyo", displayName: "Tokyo", latitude: 35.6762, longitude: 139.6503 },
  { name: "Sao Paulo", displayName: "Sao Paulo", latitude: -23.5505, longitude: -46.6333 },
];

export const SEARCH_RADII_KM = [2, 5, 10, 25, 50];

export const LOCATION_SOURCE_META = {
  current_gps: {
    label: "Current GPS",
    badgeClass: "border-cyan-400/40 bg-cyan-500/15 text-cyan-200",
  },
  manual_search: {
    label: "Manual Search",
    badgeClass: "border-emerald-400/35 bg-emerald-500/15 text-emerald-200",
  },
  map_selection: {
    label: "Map Click",
    badgeClass: "border-teal-400/40 bg-teal-500/15 text-teal-200",
  },
  manual_coordinates: {
    label: "Manual Coords",
    badgeClass: "border-indigo-400/35 bg-indigo-500/15 text-indigo-200",
  },
};

export function createLocationState({
  latitude = 12.9716,
  longitude = 77.5946,
  displayName = "Bengaluru",
  source = "manual_search",
  accuracyMeters = null,
  radiusKm = 10,
} = {}) {
  const cleanName = String(displayName || `${Number(latitude).toFixed(3)}, ${Number(longitude).toFixed(3)}`).trim();
  return {
    latitude: Number(Number(latitude).toFixed(5)),
    longitude: Number(Number(longitude).toFixed(5)),
    displayName: cleanName,
    name: cleanName,
    source,
    accuracyMeters:
      accuracyMeters !== null && accuracyMeters !== undefined && Number.isFinite(Number(accuracyMeters))
        ? Math.round(Number(accuracyMeters))
        : null,
    radiusKm: Number.isFinite(Number(radiusKm)) ? Number(radiusKm) : 10,
  };
}

export const HAZARD_CATEGORIES = [
  { value: "waste_burning", label: "Waste Burning" },
  { value: "smoke", label: "Smoke Incident" },
  { value: "dust_pollution", label: "Dust Pollution" },
  { value: "stagnant_water", label: "Stagnant Water" },
  { value: "flooding", label: "Flood Hazard" },
  { value: "excessive_heat", label: "Excessive Heat" },
  { value: "industrial_pollution", label: "Industrial Pollution" },
  { value: "other", label: "Other Hazard" },
];

export function formatCategoryLabel(category) {
  const map = {
    waste_burning: "Waste Burning",
    smoke: "Smoke Incident",
    dust_pollution: "Dust Pollution",
    stagnant_water: "Stagnant Water",
    flooding: "Flood Hazard",
    excessive_heat: "Excessive Heat",
    industrial_pollution: "Industrial Pollution",
    other: "Other Hazard",
    monitoring_station: "Monitoring Station",
    pm_measurement: "PM2.5 / PM10 Measurement",
    ground_station: "Ground Sensor (OpenAQ)",
    air_pollution_hotspot: "Air Pollution Hotspot",
    heat_risk_zone: "Heat-Risk Zone",
    air_quality_spike: "Air Quality Spike",
    unusual_pm_levels: "Elevated PM2.5 / PM10",
    unusual_gas_pollutants: "Gaseous Pollutants (NO2 / SO2 / O3)",
    extreme_heat: "Extreme Heat",
    heat_stress: "Heat Stress",
    nearby_fire_hotspot: "Nearby Fire Hotspot",
    fire_thermal: "Fire & Thermal Anomalies",
    repeated_smoke_reports: "Repeated Smoke Reports",
    water_stagnation_report: "Water Stagnation Risk",
    flood_warning: "Flood Hazard Warning",
    anomaly: "AI Anomaly",
    predictive_warning: "Predictive Early Warning",
    community_reports: "Community Reports",
    manual: "Manual Alert",
    fire_hotspot: "Fire Hotspot (NASA FIRMS)",
    predictive_environmental_risk: "Predictive Environmental Risk (Point-Scoped)",
    air_pollution: "Air Pollution",
    fire_smoke: "Fire & Smoke",
    water_stagnation: "Water Stagnation",
    flood_risk: "Flood Hazard Risk",
    flooding_stagnation: "Flooding & Stagnation",
    cpcb_station: "CPCB Monitoring Station",
  };
  return map[category] || String(category || "Unknown").replace(/_/g, " ");
}

export function formatAlertType(alertType) {
  const key = String(alertType || "current_condition").toLowerCase();
  const map = {
    current_condition: {
      label: "Current Condition",
      badgeClass: "border-emerald-400/35 bg-emerald-500/15 text-emerald-200",
    },
    ai_anomaly: {
      label: "AI Anomaly",
      badgeClass: "border-purple-400/35 bg-purple-500/15 text-purple-200",
    },
    predictive_warning: {
      label: "Predictive Early Warning",
      badgeClass: "border-cyan-400/40 bg-cyan-500/15 text-cyan-200",
    },
    community_report: {
      label: "Community Report",
      badgeClass: "border-amber-400/35 bg-amber-500/15 text-amber-200",
    },
  };
  return (
    map[key] || {
      label: String(alertType || "Alert").replace(/_/g, " "),
      badgeClass: "border-emerald-500/25 bg-forest-900 text-[#91AAA0]",
    }
  );
}

export function formatTimestamp(isoString) {
  if (!isoString) return "—";
  try {
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) return isoString;
    return dt.toLocaleString(undefined, {
      month: "short",
      day: "numeric",
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return isoString;
  }
}

export function formatShortTime(isoString) {
  if (!isoString) return "";
  try {
    const dt = new Date(isoString);
    if (Number.isNaN(dt.getTime())) return "";
    return dt.toLocaleTimeString(undefined, {
      hour: "2-digit",
      minute: "2-digit",
    });
  } catch {
    return "";
  }
}

export function getRiskStyles(level) {
  const upper = String(level || "LOW").toUpperCase();
  if (upper === "INSUFFICIENT_DATA") {
    return {
      text: "text-slate-300",
      bg: "bg-slate-500/15",
      border: "border-slate-400/35",
      dot: "bg-slate-400",
      hex: "#94a3b8",
    };
  }
  if (upper === "CRITICAL") {
    return {
      text: "text-red-300",
      bg: "bg-red-500/15",
      border: "border-red-500/40",
      dot: "bg-red-400",
      hex: "#ef4444",
    };
  }
  if (upper === "HIGH") {
    return {
      text: "text-orange-300",
      bg: "bg-orange-500/15",
      border: "border-orange-500/40",
      dot: "bg-orange-400",
      hex: "#f97316",
    };
  }
  if (upper === "MODERATE") {
    return {
      text: "text-amber-300",
      bg: "bg-amber-500/15",
      border: "border-amber-500/40",
      dot: "bg-amber-400",
      hex: "#f59e0b",
    };
  }
  return {
    text: "text-emerald-300",
    bg: "bg-emerald-500/15",
    border: "border-emerald-500/35",
    dot: "bg-emerald-400",
    hex: "#10b981",
  };
}

export function getAqiDescriptor(aqi) {
  if (aqi === null || aqi === undefined) {
    return { label: "Unavailable", colorClass: "text-emerald-200/60" };
  }
  if (aqi <= 50) return { label: "Good", colorClass: "text-emerald-300" };
  if (aqi <= 100) return { label: "Moderate", colorClass: "text-amber-300" };
  if (aqi <= 150) return { label: "Sensitive Risk", colorClass: "text-orange-300" };
  if (aqi <= 200) return { label: "Unhealthy", colorClass: "text-red-300" };
  return { label: "Very Unhealthy", colorClass: "text-red-400" };
}

export function getCpcbDescriptor(aqi) {
  if (aqi === null || aqi === undefined) {
    return { label: "Unavailable", colorClass: "text-emerald-200/60" };
  }
  if (aqi <= 50) return { label: "Good", colorClass: "text-emerald-300" };
  if (aqi <= 100) return { label: "Satisfactory", colorClass: "text-lime-300" };
  if (aqi <= 200) return { label: "Moderate", colorClass: "text-amber-300" };
  if (aqi <= 300) return { label: "Poor", colorClass: "text-orange-300" };
  if (aqi <= 400) return { label: "Very Poor", colorClass: "text-red-300" };
  return { label: "Severe", colorClass: "text-red-400" };
}

export function formatObservationType(obsType) {
  const key = String(obsType || "").toLowerCase();
  const map = {
    station_observation: {
      label: "Live Station Observation",
      badgeClass: "border-emerald-400/35 bg-emerald-500/15 text-emerald-200",
    },
    delayed_observation: {
      label: "Delayed Observation",
      badgeClass: "border-amber-400/35 bg-amber-500/15 text-amber-200",
    },
    unavailable: {
      label: "Feed Unavailable",
      badgeClass: "border-red-400/35 bg-red-500/15 text-red-200",
    },
    physical_station: {
      label: "Station Observation",
      badgeClass: "border-emerald-400/35 bg-emerald-500/15 text-emerald-200",
    },
    modeled_analysis: {
      label: "Modeled Analysis",
      badgeClass: "border-cyan-400/35 bg-cyan-500/15 text-cyan-200",
    },
    modeled_forecast: {
      label: "Modeled Forecast",
      badgeClass: "border-sky-400/35 bg-sky-500/15 text-sky-200",
    },
    model_prediction: {
      label: "Model Prediction",
      badgeClass: "border-cyan-400/40 bg-cyan-500/15 text-cyan-200",
    },
    satellite_detection: {
      label: "Satellite Detection",
      badgeClass: "border-orange-400/35 bg-orange-500/15 text-orange-200",
    },
    spatial_estimate: {
      label: "Interpolated Estimate",
      badgeClass: "border-amber-400/35 bg-amber-500/15 text-amber-200",
    },
    interpolated_estimate: {
      label: "Interpolated Estimate",
      badgeClass: "border-amber-400/35 bg-amber-500/15 text-amber-200",
    },
    citizen_report: {
      label: "Citizen Report",
      badgeClass: "border-yellow-400/35 bg-yellow-500/15 text-yellow-200",
    },
    simulated_demo: {
      label: "Simulated Demo",
      badgeClass: "border-purple-400/35 bg-purple-500/15 text-purple-200",
    },
  };
  return (
    map[key] || {
      label: String(obsType || "Data Source").replace(/_/g, " "),
      badgeClass: "border-emerald-500/25 bg-emerald-950/50 text-emerald-200/80",
    }
  );
}

export function getVerificationStyles(status) {
  const key = String(status || "pending").toLowerCase();
  if (key === "verified") {
    return {
      label: "Verified",
      badgeClass: "border-emerald-500/40 bg-emerald-500/15 text-emerald-200",
    };
  }
  if (key === "under_review") {
    return {
      label: "Under Review",
      badgeClass: "border-cyan-400/40 bg-cyan-500/15 text-cyan-200",
    };
  }
  if (key === "resolved") {
    return {
      label: "Resolved",
      badgeClass: "border-sky-400/40 bg-sky-500/15 text-sky-200",
    };
  }
  if (key === "rejected") {
    return {
      label: "Rejected",
      badgeClass: "border-red-500/40 bg-red-500/15 text-red-200",
    };
  }
  return {
    label: "Submitted (Pending)",
    badgeClass: "border-amber-500/40 bg-amber-500/15 text-amber-200",
  };
}
