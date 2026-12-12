import React, { useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import {
  Circle,
  MapContainer,
  Marker,
  Popup,
  Rectangle,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Compass,
  Crosshair,
  Eye,
  Flame,
  Layers,
  Map as MapIcon,
  Maximize2,
  PanelRightClose,
  PanelRightOpen,
  RefreshCw,
  Search,
  ShieldAlert,
  ShieldCheck,
  X,
  XCircle,
} from "lucide-react";
import { api, resolveAssetUrl } from "../api/client";
import {
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
} from "../components/StatusViews";
import {
  createLocationState,
  formatCategoryLabel,
  formatObservationType,
  formatTimestamp,
  getVerificationStyles,
  LOCATION_SOURCE_META,
  SEARCH_RADII_KM,
} from "../utils/formatters";

function MapRecenter({ center, fitBoundsBox, fitTrigger, resizeTrigger, onZoomChange }) {
  const map = useMap();
  useEffect(() => {
    const handler = () => {
      if (onZoomChange) onZoomChange(map.getZoom());
    };
    map.on("zoomend", handler);
    return () => {
      map.off("zoomend", handler);
    };
  }, [map, onZoomChange]);

  useEffect(() => {
    const container = map.getContainer();
    map.invalidateSize();
    const timer = setTimeout(() => map.invalidateSize(), 180);
    let ro = null;
    if (typeof ResizeObserver !== "undefined" && container) {
      ro = new ResizeObserver(() => map.invalidateSize());
      ro.observe(container);
    }
    return () => {
      clearTimeout(timer);
      if (ro) ro.disconnect();
    };
  }, [map]);

  useEffect(() => {
    map.invalidateSize();
    const t1 = setTimeout(() => map.invalidateSize(), 180);
    const t2 = setTimeout(() => map.invalidateSize(), 350);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [resizeTrigger, map]);

  useEffect(() => {
    if (fitTrigger > 0 && Array.isArray(fitBoundsBox) && fitBoundsBox.length === 2) {
      map.fitBounds(fitBoundsBox, { padding: [26, 26], maxZoom: 12, animate: true });
      const timer = setTimeout(() => map.invalidateSize(), 140);
      return () => clearTimeout(timer);
    }
    const lat = Number(center?.[0]);
    const lng = Number(center?.[1]);
    if (Number.isFinite(lat) && Number.isFinite(lng)) {
      map.setView([lat, lng], map.getZoom(), { animate: true });
    }
    const timer = setTimeout(() => {
      map.invalidateSize();
    }, 120);
    return () => clearTimeout(timer);
  }, [center?.[0], center?.[1], fitTrigger, fitBoundsBox, map]);
  return null;
}

function MapClickSelector({ active, onPickPoint }) {
  const map = useMap();
  useEffect(() => {
    const el = map?.getContainer();
    if (!el) return;
    el.style.cursor = active ? "crosshair" : "";
    return () => {
      el.style.cursor = "";
    };
  }, [map, active]);

  useMapEvents({
    click(e) {
      if (active && onPickPoint && e?.latlng) {
        onPickPoint(e.latlng.lat, e.latlng.lng);
      }
    },
  });
  return null;
}

function createSelectedTargetIcon() {
  return L.divIcon({
    className: "ecopulse-selected-target-icon",
    html: `
      <div style="position:relative;width:30px;height:30px;display:flex;align-items:center;justify-content:center;">
        <span style="position:absolute;inset:-2px;border-radius:9999px;border:2px solid #22d3ee;opacity:0.65;animation:ping 2.2s cubic-bezier(0,0,0.2,1) infinite;"></span>
        <span style="width:14px;height:14px;border-radius:9999px;background:#22d3ee;border:2.5px solid #ffffff;box-shadow:0 0 14px rgba(34,211,238,0.95);"></span>
      </div>
    `,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    popupAnchor: [0, -15],
  });
}

function createClusterIcon(count, worstColor) {
  const colorMap = { red: "#ef4444", yellow: "#f59e0b", green: "#10b981" };
  const bg = colorMap[worstColor] || "#06b6d4";
  return L.divIcon({
    className: "ecopulse-cluster-icon",
    html: `<div style="width:34px;height:34px;border-radius:9999px;background:${bg};color:#020b08;font-weight:900;font-size:12px;display:flex;align-items:center;justify-content:center;border:3px solid #ecfdf5;box-shadow:0 0 18px ${bg}aa;">${count}</div>`,
    iconSize: [34, 34],
    iconAnchor: [17, 17],
  });
}

function createMarkerIcon(marker) {
  const colorMap = {
    green: "#10b981",
    yellow: "#f59e0b",
    red: "#ef4444",
  };
  const isFire = marker.marker_type === "fire_hotspot";
  const isAlert = marker.marker_type === "environmental_alert";
  const fill = isFire ? "#f97316" : colorMap[marker.color] || "#10b981";
  const isVerified = Boolean(marker.is_verified);
  const isEstimate = Boolean(marker.is_estimate);
  const isUrgent = marker.color === "red" || isFire;
  const borderStyle = isVerified
    ? isEstimate
      ? "2.5px dotted #67e8f9"
      : "2.5px solid #ecfdf5"
    : "2.5px dashed #fde68a";
  const shapeRadius =
    marker.marker_type === "monitoring_station"
      ? "7px"
      : isFire || isAlert
      ? "4px"
      : "9999px";
  const pingHtml = isUrgent
    ? `<div class="ecopulse-marker-ping" style="position:absolute;inset:-4px;border-radius:9999px;border:2px solid ${fill};"></div>`
    : "";
  const badgeChar = isFire ? "🔥" : isAlert ? "!" : isEstimate ? "~" : isVerified ? "✓" : "!";
  const badgeBg = isFire
    ? "#fb923c"
    : isAlert
    ? "#f43f5e"
    : isEstimate
    ? "#38bdf8"
    : isVerified
    ? "#06b6d4"
    : "#fbbf24";
  const badgeHtml = `<span style="position:absolute;top:-5px;right:-5px;width:13px;height:13px;border-radius:9999px;background:${badgeBg};color:#020b08;font-size:8px;font-weight:900;display:flex;align-items:center;justify-content:center;border:1.5px solid #020b08;">${badgeChar}</span>`;

  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="position:relative;width:26px;height:26px;display:flex;align-items:center;justify-content:center;">
        ${pingHtml}
        <div style="position:relative;width:20px;height:20px;border-radius:${shapeRadius};background:${fill};border:${borderStyle};box-shadow:0 0 14px ${fill}99;"></div>
        ${badgeHtml}
      </div>
    `,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    popupAnchor: [0, -14],
  });
}

const LAYER_OPTIONS = [
  { id: "monitoring_station", label: "AQ Stations" },
  { id: "pm_measurement", label: "PM2.5 / PM10" },
  { id: "fire_hotspot", label: "Fires (FIRMS)" },
  { id: "smoke_report", label: "Smoke Reports" },
  { id: "waste_burning_report", label: "Waste Burning" },
  { id: "heat_zone", label: "Temp & Heat Risk (Est.)" },
  { id: "water_stagnation_report", label: "Water Stagnation" },
  { id: "flood_report", label: "Flood Hazards" },
  { id: "pollution_hotspot", label: "Air Estimates" },
  { id: "predictive_risk", label: "Predictive (+6H)" },
  { id: "environmental_alert", label: "Early Alerts" },
];

const FIRMS_SOURCES = [
  { id: "VIIRS_NOAA20_NRT", label: "VIIRS NOAA-20 NRT" },
  { id: "VIIRS_NOAA21_NRT", label: "VIIRS NOAA-21 NRT" },
  { id: "VIIRS_SNPP_NRT", label: "VIIRS S-NPP NRT" },
  { id: "MODIS_NRT", label: "MODIS NRT" },
];

const TIME_WINDOWS = [
  { id: "all", label: "All Time" },
  { id: "1h", label: "Last 1h" },
  { id: "24h", label: "Last 24h" },
  { id: "7d", label: "Last 7d" },
];

export default function RiskMapPage({
  location,
  onChangeLocation,
  onChangeRadius,
  mapPickActive = false,
  onStartMapPick,
  onCancelMapPick,
  onCompleteMapPick,
  preferences,
  mode,
  scenario,
  refreshKey,
  onNavigate,
  onDataChanged,
  notify,
}) {
  const [mapData, setMapData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [firmsData, setFirmsData] = useState(null);
  const [firmsLoading, setFirmsLoading] = useState(true);
  const [firmsError, setFirmsError] = useState(null);
  const [firmsSource, setFirmsSource] = useState("VIIRS_NOAA20_NRT");
  const [firmsRegionMode, setFirmsRegionMode] = useState("selected_radius");
  const [firmsDays, setFirmsDays] = useState(2);
  const [firmsKeyStatus, setFirmsKeyStatus] = useState(null);
  const [firmsKeyLoading, setFirmsKeyLoading] = useState(false);
  const [fitTrigger, setFitTrigger] = useState(0);
  const [activeLayers, setActiveLayers] = useState(() =>
    LAYER_OPTIONS.map((l) => l.id)
  );
  const [verificationFilter, setVerificationFilter] = useState("all");
  const [timeWindow, setTimeWindow] = useState("all");
  const [basemapStyle, setBasemapStyle] = useState(
    preferences?.basemapStyle || "dark"
  );
  const [clusteringEnabled, setClusteringEnabled] = useState(
    preferences?.enableClustering ?? true
  );
  const [controlsOpen, setControlsOpen] = useState(true);
  const [panelDataTab, setPanelDataTab] = useState("firms");
  const [zoomLevel, setZoomLevel] = useState(12);
  const [searchText, setSearchText] = useState("");
  const [searchingLoc, setSearchingLoc] = useState(false);

  const mapAbortRef = useRef(null);
  const firmsAbortRef = useRef(null);

  useEffect(() => {
    if (preferences?.basemapStyle) setBasemapStyle(preferences.basemapStyle);
    if (preferences?.enableClustering !== undefined) {
      setClusteringEnabled(preferences.enableClustering);
    }
  }, [preferences?.basemapStyle, preferences?.enableClustering]);

  const activeRadiusKm = Number(location.radiusKm || 10);

  const loadFirmsDetections = async (
    forceRefresh = false,
    overrides = {}
  ) => {
    if (firmsAbortRef.current) firmsAbortRef.current.abort();
    const controller = new AbortController();
    firmsAbortRef.current = controller;

    const src = overrides.source ?? firmsSource;
    const region = overrides.region ?? firmsRegionMode;
    const days = overrides.days ?? firmsDays;
    const effectiveRadiusKm =
      region === "expanded_50km" ? 50 : activeRadiusKm;

    setFirmsLoading(true);
    setFirmsError(null);
    try {
      const res = await api.getFirmsDetections(
        {
          latitude: location.latitude,
          longitude: location.longitude,
          radius_km: effectiveRadiusKm,
          location: location.displayName || location.name,
          source: src,
          days,
          refresh: forceRefresh,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setFirmsData(res);
      if (overrides.fitAfterLoad && res?.bbox) {
        setFitTrigger((t) => t + 1);
      }
    } catch (err) {
      if (err?.name === "AbortError" || controller.signal.aborted) return;
      setFirmsError(err.message);
    } finally {
      if (!controller.signal.aborted) setFirmsLoading(false);
    }
  };

  const checkFirmsKeyStatus = async () => {
    setFirmsKeyLoading(true);
    try {
      const res = await api.getFirmsKeyStatus();
      setFirmsKeyStatus(res);
    } catch (err) {
      setFirmsKeyStatus({
        status: "unavailable",
        valid: false,
        message: err.message || "Unable to verify NASA_FIRMS_MAP_KEY.",
      });
    } finally {
      setFirmsKeyLoading(false);
    }
  };

  const loadMap = async () => {
    if (mapAbortRef.current) mapAbortRef.current.abort();
    const controller = new AbortController();
    mapAbortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getRiskMap(
        {
          latitude: location.latitude,
          longitude: location.longitude,
          radius_km: activeRadiusKm,
          location: location.displayName || location.name,
          time_window: timeWindow,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setMapData(res);
    } catch (err) {
      if (err?.name === "AbortError" || controller.signal.aborted) return;
      setError(err.message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    loadMap();
    loadFirmsDetections(false);
    return () => {
      mapAbortRef.current?.abort();
      firmsAbortRef.current?.abort();
    };
  }, [
    location.latitude,
    location.longitude,
    activeRadiusKm,
    location.displayName,
    location.name,
    timeWindow,
    mode,
    scenario,
    refreshKey,
  ]);

  const toggleLayer = (layerId) => {
    setActiveLayers((prev) =>
      prev.includes(layerId) ? prev.filter((id) => id !== layerId) : [...prev, layerId]
    );
  };

  const handleSearchLocation = async (e) => {
    e.preventDefault();
    const q = searchText.trim();
    if (!q || !onChangeLocation) return;
    setSearchingLoc(true);
    try {
      const data = await api.geocodeLocation(q, 1);
      const hit = data?.results?.[0];
      if (hit) {
        const nextLoc = createLocationState({
          latitude: hit.latitude,
          longitude: hit.longitude,
          displayName: hit.name || hit.display_name,
          source: "manual_search",
          radiusKm: activeRadiusKm,
        });
        onChangeLocation(nextLoc);
        if (notify) notify(`Map centered on ${nextLoc.displayName}`);
      } else {
        if (notify) notify(`No geographic match found for "${q}".`, "error");
      }
    } catch {
      if (notify) notify("Location search service unreachable right now.", "error");
    } finally {
      setSearchingLoc(false);
    }
  };

  const handleUseMyLocation = () => {
    if (typeof window !== "undefined" && !window.isSecureContext && window.location.hostname !== "localhost" && window.location.hostname !== "127.0.0.1") {
      if (notify) notify("GPS requires a secure HTTPS context. Use search or click on the map.", "error");
      return;
    }
    if (!navigator.geolocation) {
      if (notify) notify("Geolocation is unavailable in this browser. Search a city or pick on the map.", "error");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        const acc = Number.isFinite(pos.coords.accuracy) ? Math.round(pos.coords.accuracy) : null;
        let label = "Current GPS Location";
        try {
          const rev = await api.reverseGeocode(lat, lon);
          if (rev?.name) label = rev.name;
        } catch {
          // keep fallback
        }
        if (onChangeLocation) {
          onChangeLocation(
            createLocationState({
              latitude: lat,
              longitude: lon,
              displayName: label,
              source: "current_gps",
              accuracyMeters: acc,
              radiusKm: activeRadiusKm,
            })
          );
        }
        if (notify) notify(`Risk Map centered on GPS (${lat.toFixed(4)}, ${lon.toFixed(4)}).`);
      },
      (geoErr) => {
        if (notify) {
          notify(
            geoErr?.code === 1
              ? "Location permission denied. Search a city or click 'Pick on Map' instead."
              : geoErr?.message || "Location permission unavailable.",
            "error"
          );
        }
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
  };

  const handleMapPointClick = async (lat, lon) => {
    const roundedLat = Number(lat.toFixed(5));
    const roundedLon = Number(lon.toFixed(5));
    let label = `Selected Point (${roundedLat.toFixed(3)}, ${roundedLon.toFixed(3)})`;
    try {
      const rev = await api.reverseGeocode(roundedLat, roundedLon);
      if (rev?.name) label = rev.name;
    } catch {
      // use coordinate fallback
    }
    const picked = createLocationState({
      latitude: roundedLat,
      longitude: roundedLon,
      displayName: label,
      source: "map_selection",
      accuracyMeters: null,
      radiusKm: activeRadiusKm,
    });
    if (onCompleteMapPick) {
      onCompleteMapPick(picked);
    } else if (onChangeLocation) {
      onChangeLocation(picked);
    }
    if (notify) notify(`Selected on map: ${picked.displayName} (${roundedLat.toFixed(4)}, ${roundedLon.toFixed(4)})`);
  };

  const firmsHotspotMarkers = useMemo(() => {
    const detections = firmsData?.detections || firmsData?.fires || [];
    const isDemoFirms = mode === "demo" || Boolean(firmsData?.is_simulated);
    return detections
      .filter((d) => {
        if (
          d.latitude === null ||
          d.latitude === undefined ||
          d.latitude === "" ||
          d.longitude === null ||
          d.longitude === undefined ||
          d.longitude === ""
        ) {
          return false;
        }
        const dLat = Number(d.latitude);
        const dLon = Number(d.longitude);
        return Number.isFinite(dLat) && Number.isFinite(dLon);
      })
      .map((d) => {
        const frp = d.frp ?? d.frp_mw;
        const fLvl = Number(frp || 0) >= 25 ? "CRITICAL" : "HIGH";
        const isSim = isDemoFirms || Boolean(d.is_simulated);
        const acqTimeLabel = d.acq_date
          ? `${d.acq_date} ${d.acq_time_utc || d.acq_time || ""} UTC`.trim()
          : d.acquired_at || d.detected_at || "Unknown";
        return {
          id: d.id || `firms-${d.latitude}-${d.longitude}-${d.acq_date}-${d.acq_time}`,
          marker_type: "fire_hotspot",
          layer_id: "fire_hotspot",
          observation_type: isSim ? "simulated_demo" : "satellite_detection",
          is_estimate: false,
          location_name: `${location.name} (${Number(d.latitude).toFixed(4)}, ${Number(d.longitude).toFixed(4)})`,
          latitude: Number(d.latitude),
          longitude: Number(d.longitude),
          hazard_category: "active_fire_detection",
          risk_level: fLvl,
          color: "red",
          title: isSim
            ? "[DEMO] Simulated Thermal Hotspot"
            : `NASA Satellite Thermal Anomaly (${d.satellite || "NOAA-20"} / ${d.instrument || "VIIRS"})`,
          description: isSim
            ? "Simulated demo thermal hotspot for hackathon demonstration — separate from live NASA FIRMS."
            : "NASA satellite thermal anomaly observation — NOT a confirmed ground fire or waste burning.",
          acq_date: d.acq_date,
          acq_time: d.acq_time,
          acq_time_utc: d.acq_time_utc,
          acq_display: acqTimeLabel,
          satellite: d.satellite || "NOAA-20",
          instrument: d.instrument || "VIIRS",
          confidence: d.confidence_label || d.confidence || "N/A",
          bright_ti4: d.bright_ti4 ?? d.bright_ti4_k,
          bright_ti5: d.bright_ti5,
          scan: d.scan,
          track: d.track,
          version: d.version,
          frp,
          daynight: d.daynight,
          is_verified: false,
          is_simulated: isSim,
          source: isSim
            ? "EcoPulse Demo Simulator"
            : `NASA FIRMS (${firmsData?.source || firmsSource})`,
          last_updated: d.acquired_at || d.detected_at,
        };
      });
  }, [firmsData, mode, location.name]);

  const filteredMarkers = useMemo(() => {
    const baseMarkers = (mapData?.markers || []).filter(
      (m) => m.marker_type !== "fire_hotspot" && m.layer_id !== "fire_hotspot"
    );
    const raw = [...baseMarkers, ...firmsHotspotMarkers];
    return raw.filter((m) => {
      if (!Number.isFinite(Number(m.latitude)) || !Number.isFinite(Number(m.longitude))) {
        return false;
      }
      const lyr = m.layer_id || m.marker_type;
      if (
        !activeLayers.includes(lyr) &&
        !(m.marker_type === "citizen_report" && activeLayers.includes("smoke_report") && lyr === "citizen_report") &&
        !(m.hazard_category === "excessive_heat" && activeLayers.includes("heat_zone"))
      ) {
        return false;
      }
      if (verificationFilter === "verified" && !m.is_verified) return false;
      if (verificationFilter === "unverified" && m.is_verified) return false;
      return true;
    });
  }, [mapData, firmsHotspotMarkers, activeLayers, verificationFilter]);

  const clusteredDisplay = useMemo(() => {
    // Keep NASA FIRMS fire_hotspot markers unclustered so every orange fire icon remains directly visible.
    const fireMarkers = filteredMarkers.filter((m) => m.marker_type === "fire_hotspot");
    const nonFireMarkers = filteredMarkers.filter((m) => m.marker_type !== "fire_hotspot");
    if (!clusteringEnabled || zoomLevel >= 15 || nonFireMarkers.length <= 4) {
      return { clusters: [], singles: [...nonFireMarkers, ...fireMarkers] };
    }
    const cellDeg = zoomLevel <= 10 ? 0.04 : zoomLevel <= 12 ? 0.015 : 0.005;
    const buckets = new Map();
    for (const m of nonFireMarkers) {
      const key = `${Math.round(m.latitude / cellDeg)}:${Math.round(m.longitude / cellDeg)}`;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(m);
    }
    const clusters = [];
    const singles = [...fireMarkers];
    for (const [key, group] of buckets.entries()) {
      if (group.length <= 1) {
        singles.push(group[0]);
      } else {
        const avgLat = group.reduce((s, item) => s + Number(item.latitude), 0) / group.length;
        const avgLon = group.reduce((s, item) => s + Number(item.longitude), 0) / group.length;
        const worstColor = group.some((g) => g.color === "red")
          ? "red"
          : group.some((g) => g.color === "yellow")
          ? "yellow"
          : "green";
        clusters.push({
          id: `cluster-${key}`,
          latitude: avgLat,
          longitude: avgLon,
          worstColor,
          items: group,
        });
      }
    }
    return { clusters, singles };
  }, [filteredMarkers, clusteringEnabled, zoomLevel]);

  const handleQuickVerify = async (reportId, status) => {
    try {
      await api.verifyReport(reportId, {
        verification_status: status,
        verified_by: "Map Duty Reviewer",
        verification_notes: `Updated via Hyperlocal Risk Map (${status})`,
        trigger_alert_if_verified: true,
      });
      notify(`Citizen report marked as ${status}.`);
      await loadMap();
      if (onDataChanged) onDataChanged();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const stationItems = useMemo(
    () =>
      (mapData?.markers || []).filter((m) =>
        ["monitoring_station", "pm_measurement"].includes(m.marker_type || m.layer_id)
      ),
    [mapData]
  );

  const citizenReportItems = useMemo(
    () =>
      (mapData?.markers || []).filter(
        (m) => m.marker_type === "citizen_report"
      ),
    [mapData]
  );

  if (loading && !mapData) {
    return <LoadingState message="Rendering hyperlocal OpenStreetMap risk intelligence..." />;
  }
  if (error && !mapData) {
    return <ErrorState title="Unable to load risk map" message={error} onRetry={loadMap} />;
  }

  const rawLat = Number(mapData?.center?.latitude ?? location?.latitude);
  const rawLng = Number(mapData?.center?.longitude ?? location?.longitude);
  const center = [
    Number.isFinite(rawLat) ? rawLat : 12.9716,
    Number.isFinite(rawLng) ? rawLng : 77.5946,
  ];

  return (
    <div className="space-y-4 animate-fade-in">
      <SectionCard
        title="Hyperlocal Environmental Risk Map"
        icon={MapIcon}
        subtitle={`${location.displayName || location.name} (${activeRadiusKm} km) • ${filteredMarkers.length} active markers across real stations, FIRMS anomalies, and reports`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => (mapPickActive ? onCancelMapPick?.() : onStartMapPick?.())}
              className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                mapPickActive
                  ? "border-[#36BFC4] bg-[#36BFC4]/20 text-[#E8F5EF] animate-pulse"
                  : "border-emerald-500/20 bg-[#0B1B17] text-[#E8F5EF] hover:border-[#36BFC4]/50"
              }`}
              title="Click directly on the map to set target location"
            >
              <Crosshair className="h-3.5 w-3.5 text-[#36BFC4]" />
              {mapPickActive ? "Cancel Map Pick" : "Pick on Map"}
            </button>
            <button
              type="button"
              onClick={() =>
                setBasemapStyle((prev) => (prev === "dark" ? "standard" : "dark"))
              }
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-500/20 bg-[#0B1B17] px-3 py-1.5 text-xs font-semibold text-[#E8F5EF] hover:border-[#18C995]/40"
            >
              <Eye className="h-3.5 w-3.5 text-[#36BFC4]" />
              {basemapStyle === "dark" ? "Dark OSM" : "Day OSM"}
            </button>
            <button
              type="button"
              onClick={() => setControlsOpen((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25"
            >
              {controlsOpen ? (
                <>
                  <PanelRightClose className="h-3.5 w-3.5" />
                  Hide Controls
                </>
              ) : (
                <>
                  <PanelRightOpen className="h-3.5 w-3.5" />
                  Show Controls
                </>
              )}
            </button>
            <button
              type="button"
              onClick={() => onNavigate("reporting")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-[#18C995] hover:bg-[#15b586] px-3.5 py-1.5 text-xs font-bold text-[#071512]"
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              Report Hazard
            </button>
          </div>
        }
      >
        {mapPickActive && (
          <div className="mb-3 rounded-xl border border-[#36BFC4]/45 bg-[#36BFC4]/15 px-3.5 py-2 text-xs text-[#E8F5EF] flex flex-wrap items-center justify-between gap-2 animate-fade-in">
            <div className="flex items-center gap-2">
              <Crosshair className="h-4 w-4 text-[#36BFC4]" />
              <span>
                <strong>Map Selection Active:</strong> Click anywhere on the map below to set your new monitoring location.
              </span>
            </div>
            <button
              type="button"
              onClick={() => onCancelMapPick?.()}
              className="inline-flex items-center gap-1 rounded-lg border border-[#36BFC4]/40 px-2.5 py-1 text-xs font-semibold text-[#E8F5EF] hover:bg-[#36BFC4]/25"
            >
              <X className="h-3 w-3" />
              Cancel
            </button>
          </div>
        )}

        <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-start">
          {/* Map Area (~70% Desktop Content Width when controls panel open; 100% when collapsed) */}
          <div className={controlsOpen ? "xl:col-span-8 space-y-3" : "xl:col-span-12 space-y-3"}>
            <div className="h-[460px] sm:h-[560px] xl:h-[640px] w-full overflow-hidden rounded-2xl border border-emerald-500/20 shadow-glass">
              <MapContainer
                center={center}
                zoom={12}
                scrollWheelZoom={true}
                style={{ height: "100%", width: "100%" }}
                className="h-full w-full"
              >
                <MapClickSelector
                  active={mapPickActive}
                  onPickPoint={handleMapPointClick}
                />
                <MapRecenter
                  center={center}
                  fitBoundsBox={
                    firmsData?.bbox
                      ? [
                          [firmsData.bbox.south, firmsData.bbox.west],
                          [firmsData.bbox.north, firmsData.bbox.east],
                        ]
                      : null
                  }
                  fitTrigger={fitTrigger}
                  resizeTrigger={controlsOpen}
                  onZoomChange={setZoomLevel}
                />
                <TileLayer
                  key={basemapStyle}
                  className={basemapStyle === "dark" ? "ecopulse-dark-tiles" : ""}
                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                {/* Dynamic Search Radius Circle */}
                <Circle
                  center={center}
                  radius={(Number(activeRadiusKm) || 10) * 1000}
                  pathOptions={{
                    color: "#36BFC4",
                    weight: 1.5,
                    dashArray: "5 5",
                    fillColor: "#36BFC4",
                    fillOpacity: 0.05,
                  }}
                />
                {/* Selected Monitoring Location Marker */}
                <Marker
                  position={center}
                  icon={createSelectedTargetIcon()}
                >
                  <Popup maxWidth={260}>
                    <div className="space-y-1.5 text-xs">
                      <div className="font-bold text-[#36BFC4]">Selected Monitoring Target</div>
                      <div className="font-semibold text-[#E8F5EF]">
                        {location.displayName || location.name}
                      </div>
                      <div className="font-mono text-[11px] text-[#91AAA0]">
                        {Number(location.latitude).toFixed(5)}°, {Number(location.longitude).toFixed(5)}°
                      </div>
                      <div className="text-[11px] text-[#91AAA0]">
                        Source:{" "}
                        <strong className="text-[#E8F5EF]">
                          {LOCATION_SOURCE_META[location.source]?.label || "Selected Location"}
                        </strong>{" "}
                        • Query Radius: <strong className="text-[#E8F5EF]">{activeRadiusKm} km</strong>
                        {location.accuracyMeters !== null ? ` (±${location.accuracyMeters}m)` : ""}
                      </div>
                    </div>
                  </Popup>
                </Marker>
                {activeLayers.includes("fire_hotspot") &&
                  firmsData?.bbox &&
                  Number.isFinite(Number(firmsData.bbox.south)) &&
                  Number.isFinite(Number(firmsData.bbox.north)) && (
                    <Rectangle
                      bounds={[
                        [firmsData.bbox.south, firmsData.bbox.west],
                        [firmsData.bbox.north, firmsData.bbox.east],
                      ]}
                      pathOptions={{
                        color: "#fb923c",
                        weight: 1.5,
                        dashArray: "6 6",
                        fillOpacity: 0.03,
                      }}
                    />
                  )}

                {clusteredDisplay.clusters.map((cl) => (
                  <Marker
                    key={cl.id}
                    position={[cl.latitude, cl.longitude]}
                    icon={createClusterIcon(cl.items.length, cl.worstColor)}
                  >
                    <Popup maxWidth={280}>
                      <div className="space-y-1.5 text-xs">
                        <div className="font-bold text-[#E8F5EF]">
                          Clustered Group ({cl.items.length} markers)
                        </div>
                        <div className="text-[11px] text-[#91AAA0] space-y-1 max-h-36 overflow-y-auto">
                          {cl.items.map((item) => (
                            <div key={item.id} className="border-b border-emerald-500/15 pb-1">
                              <strong className="text-[#E8F5EF]">{item.title}</strong> ({formatCategoryLabel(item.hazard_category)})
                            </div>
                          ))}
                        </div>
                        <div className="text-[10px] text-[#36BFC4]">
                          Zoom in further (or toggle Cluster Off) to inspect individual pins.
                        </div>
                      </div>
                    </Popup>
                  </Marker>
                ))}

                {clusteredDisplay.singles.map((marker) => (
                  <React.Fragment key={marker.id}>
                    {marker.radius_m && (
                      <Circle
                        center={[marker.latitude, marker.longitude]}
                        radius={marker.radius_m}
                        pathOptions={{
                          color:
                            marker.color === "red"
                              ? "#F06464"
                              : marker.color === "yellow"
                              ? "#F4B942"
                              : "#18C995",
                          fillOpacity: marker.is_estimate ? 0.12 : 0.16,
                          weight: 1.5,
                          dashArray: marker.is_estimate ? "6 6" : undefined,
                        }}
                      />
                    )}
                    <Marker
                      position={[marker.latitude, marker.longitude]}
                      icon={createMarkerIcon(marker)}
                    >
                      <Popup maxWidth={320}>
                        <div className="space-y-2.5 text-xs min-w-[240px]">
                          <div className="flex flex-wrap items-center justify-between gap-1.5">
                            <RiskBadge level={marker.risk_level} />
                            {marker.marker_type === "citizen_report" ? (
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${
                                  getVerificationStyles(marker.verification_status).badgeClass
                                }`}
                              >
                                {marker.verification_label ||
                                  getVerificationStyles(marker.verification_status).label}
                              </span>
                            ) : (
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] font-semibold ${
                                  formatObservationType(marker.observation_type).badgeClass
                                }`}
                              >
                                {formatObservationType(marker.observation_type).label}
                              </span>
                            )}
                          </div>
                          {(marker.is_estimate || marker.is_potential_duplicate) && (
                            <div className="flex flex-wrap gap-1.5">
                              {marker.is_estimate && (
                                <span className="rounded-md border border-sky-400/35 bg-sky-500/15 px-2 py-0.5 text-[10px] font-semibold text-sky-200">
                                  Estimated Spatial Zone (Not a ground sensor)
                                </span>
                              )}
                              {marker.is_potential_duplicate && (
                                <span className="rounded-md border border-amber-400/35 bg-amber-500/15 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                                  Potential Duplicate Report
                                </span>
                              )}
                            </div>
                          )}
                          <div className="font-bold text-sm text-[#E8F5EF] leading-snug">
                            {marker.title}
                          </div>
                          {marker.marker_type === "fire_hotspot" && (
                            <div className="rounded-lg border border-orange-400/30 bg-orange-500/10 p-2 text-[11px] space-y-1 text-orange-100">
                              <div className="font-semibold text-[#F4B942]">
                                {marker.is_simulated
                                  ? "Simulated Demo Hotspot — Not Real NASA Data"
                                  : "NASA Satellite Thermal Anomaly Observation (Not a Confirmed Fire)"}
                              </div>
                              <div className="font-mono text-[10px]">
                                Coords: {Number(marker.latitude).toFixed(4)}, {Number(marker.longitude).toFixed(4)}
                              </div>
                              <div>
                                Satellite: <strong>{marker.satellite}</strong> ({marker.instrument || "VIIRS"})
                              </div>
                              <div>
                                Acquisition Time:{" "}
                                <strong className="font-mono">
                                  {marker.acq_display || formatTimestamp(marker.last_updated)}
                                </strong>
                              </div>
                              <div className="flex items-center justify-between gap-2">
                                <span>
                                  Confidence: <strong className="uppercase font-mono">{marker.confidence}</strong>
                                </span>
                                <span>
                                  FRP:{" "}
                                  <strong className="font-mono">
                                    {marker.frp !== null && marker.frp !== undefined ? `${marker.frp} MW` : "N/A"}
                                  </strong>
                                </span>
                              </div>
                              {(marker.bright_ti4 !== null && marker.bright_ti4 !== undefined) || marker.daynight ? (
                                <div className="flex items-center justify-between gap-2 text-[10px] text-orange-100/80">
                                  <span>
                                    TI4: <strong className="font-mono">{marker.bright_ti4 ?? "N/A"} K</strong>
                                  </span>
                                  <span>
                                    Pass: <strong className="font-mono">{marker.daynight || "N/A"}</strong>
                                  </span>
                                </div>
                              ) : null}
                            </div>
                          )}
                          <div className="text-[11px] text-[#36BFC4] space-y-0.5">
                            <div>
                              Location: {marker.location_name}
                              {marker.distance_km !== null && marker.distance_km !== undefined
                                ? ` (${marker.distance_km} km from selected point)`
                                : ""}
                            </div>
                            <div>Category: {formatCategoryLabel(marker.hazard_category)}</div>
                            {marker.alert_type && (
                              <div>Alert Type: {String(marker.alert_type).replace(/_/g, " ")}</div>
                            )}
                          </div>
                          <p className="text-[11px] text-[#E8F5EF]/90 leading-relaxed">
                            {marker.description}
                          </p>
                          {marker.recommended_action && (
                            <div className="rounded-lg border border-emerald-500/20 bg-[#0B1B17] p-2 text-[10.5px] text-[#E8F5EF]">
                              <strong className="text-[#18C995]">Action: </strong>
                              {marker.recommended_action}
                            </div>
                          )}
                          {marker.image_url && (
                            <img
                              src={resolveAssetUrl(marker.image_url)}
                              alt={marker.title}
                              className="w-full h-28 object-cover rounded-xl border border-emerald-500/25"
                            />
                          )}
                          <div className="border-t border-emerald-500/20 pt-2 text-[10px] text-[#91AAA0] font-mono">
                            Updated: {formatTimestamp(marker.last_updated)}
                            <br />
                            Source: {marker.source}
                          </div>
                          {marker.marker_type === "citizen_report" &&
                            !marker.is_verified &&
                            marker.report_id && (
                              <div className="flex flex-wrap gap-1.5 pt-1">
                                <button
                                  type="button"
                                  onClick={() => handleQuickVerify(marker.report_id, "verified")}
                                  className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg bg-[#18C995] px-2 py-1.5 text-[11px] font-bold text-[#071512] hover:bg-[#15b586]"
                                >
                                  <CheckCircle2 className="h-3 w-3" />
                                  Verify
                                </button>
                                {marker.verification_status !== "under_review" && (
                                  <button
                                    type="button"
                                    onClick={() => handleQuickVerify(marker.report_id, "under_review")}
                                    className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg border border-[#36BFC4]/40 bg-[#36BFC4]/20 px-2 py-1.5 text-[11px] font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/30"
                                  >
                                    <Clock className="h-3 w-3" />
                                    Review
                                  </button>
                                )}
                                <button
                                  type="button"
                                  onClick={() => handleQuickVerify(marker.report_id, "rejected")}
                                  className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg border border-[#F06464]/40 bg-[#F06464]/20 px-2 py-1.5 text-[11px] font-semibold text-[#F06464] hover:bg-[#F06464]/30"
                                >
                                  <XCircle className="h-3 w-3" />
                                  Reject
                                </button>
                              </div>
                            )}
                        </div>
                      </Popup>
                    </Marker>
                  </React.Fragment>
                ))}
              </MapContainer>
            </div>

            {/* Map Symbol Legend */}
            <div className="liquid-glass-subcard rounded-xl px-4 py-3 flex flex-wrap items-center justify-between gap-3 text-xs">
              <div className="flex flex-wrap items-center gap-4 text-[#E8F5EF]">
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-3 w-3 rounded-full bg-[#18C995] border border-white/70" />
                  Low Risk
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-3 w-3 rounded-full bg-[#F4B942] border border-white/70" />
                  Moderate
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="h-3 w-3 rounded-full bg-[#F06464] border border-white/70" />
                  High / Critical
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-[#36BFC4] text-[10px] font-bold text-[#071512]">
                    ✓
                  </span>
                  Verified Station
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-orange-400 text-[10px] font-bold text-[#071512]">
                    <Flame className="h-2.5 w-2.5" />
                  </span>
                  FIRMS Thermal
                </span>
                <span className="inline-flex items-center gap-1.5">
                  <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-[#F4B942] text-[10px] font-bold text-[#071512]">
                    !
                  </span>
                  Unverified Report
                </span>
              </div>
              <span className="font-mono text-[11px] text-[#91AAA0]">
                Center: {center[0].toFixed(4)}, {center[1].toFixed(4)}
              </span>
            </div>
          </div>

          {/* Collapsible Right Control Panel (~30% Desktop Width) */}
          {controlsOpen && (
            <div className="xl:col-span-4 space-y-4">
              {/* 1. Location Search & Query Radius */}
              <div className="liquid-glass-subcard rounded-2xl p-4 space-y-3 text-xs">
                <div className="font-bold text-[#E8F5EF] flex items-center justify-between">
                  <span>Location &amp; Search Radius</span>
                  <span className="font-mono text-[#36BFC4]">{activeRadiusKm} km</span>
                </div>
                <form onSubmit={handleSearchLocation} className="flex items-center gap-1.5">
                  <div className="relative flex-1">
                    <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#91AAA0]" />
                    <input
                      type="text"
                      value={searchText}
                      onChange={(e) => setSearchText(e.target.value)}
                      placeholder="Search city, district, landmark..."
                      className="w-full rounded-xl border border-emerald-500/20 bg-[#071512] pl-8 pr-2.5 py-1.5 text-xs text-[#E8F5EF] focus:border-[#36BFC4] focus:outline-none"
                    />
                  </div>
                  <button
                    type="submit"
                    disabled={searchingLoc}
                    className="rounded-xl bg-[#18C995] px-3 py-1.5 text-xs font-bold text-[#071512]"
                  >
                    {searchingLoc ? "..." : "Go"}
                  </button>
                  <button
                    type="button"
                    onClick={handleUseMyLocation}
                    className="rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 p-1.5 text-[#36BFC4]"
                    title="Use Current GPS"
                  >
                    <Compass className="h-4 w-4" />
                  </button>
                </form>
                <div className="flex flex-wrap items-center gap-1.5">
                  {onChangeRadius &&
                    SEARCH_RADII_KM.map((km) => (
                      <button
                        key={km}
                        type="button"
                        onClick={() => onChangeRadius(km)}
                        className={`rounded-lg border px-2.5 py-1 font-mono text-[11px] font-semibold transition ${
                          activeRadiusKm === km
                            ? "border-[#18C995] bg-[#18C995]/20 text-[#18C995]"
                            : "border-emerald-500/15 bg-[#071512] text-[#91AAA0] hover:text-[#E8F5EF]"
                        }`}
                      >
                        {km} km
                      </button>
                    ))}
                </div>
              </div>

              {/* 2. Layer Toggles & Time / Verification Filters */}
              <div className="liquid-glass-subcard rounded-2xl p-4 space-y-3 text-xs">
                <div className="flex items-center justify-between">
                  <span className="font-bold text-[#E8F5EF]">Environmental Layers</span>
                  <button
                    type="button"
                    onClick={() => setActiveLayers(LAYER_OPTIONS.map((l) => l.id))}
                    className="text-[11px] font-semibold text-[#36BFC4] hover:underline"
                  >
                    Select All
                  </button>
                </div>
                <div className="flex flex-wrap gap-1.5">
                  {LAYER_OPTIONS.map((opt) => {
                    const active = activeLayers.includes(opt.id);
                    return (
                      <button
                        key={opt.id}
                        type="button"
                        onClick={() => toggleLayer(opt.id)}
                        className={`rounded-lg border px-2 py-1 text-[11px] font-medium transition ${
                          active
                            ? "border-[#18C995]/45 bg-[#18C995]/15 text-[#E8F5EF]"
                            : "border-emerald-500/15 bg-[#071512] text-[#91AAA0]"
                        }`}
                      >
                        {active ? "✓ " : ""}{opt.label}
                      </button>
                    );
                  })}
                </div>
                <div className="grid grid-cols-3 gap-1.5 pt-1">
                  <select
                    value={timeWindow}
                    onChange={(e) => setTimeWindow(e.target.value)}
                    className="rounded-lg border border-emerald-500/20 bg-[#071512] px-2 py-1.5 text-[11px] text-[#E8F5EF]"
                    aria-label="Filter time window"
                  >
                    {TIME_WINDOWS.map((tw) => (
                      <option key={tw.id} value={tw.id}>
                        {tw.label}
                      </option>
                    ))}
                  </select>
                  <select
                    value={verificationFilter}
                    onChange={(e) => setVerificationFilter(e.target.value)}
                    className="rounded-lg border border-emerald-500/20 bg-[#071512] px-2 py-1.5 text-[11px] text-[#E8F5EF]"
                    aria-label="Filter source verification"
                  >
                    <option value="all">All Sources</option>
                    <option value="verified">Verified</option>
                    <option value="unverified">Unverified</option>
                  </select>
                  <button
                    type="button"
                    onClick={() => setClusteringEnabled((v) => !v)}
                    className={`rounded-lg border px-2 py-1.5 text-[11px] font-semibold ${
                      clusteringEnabled
                        ? "border-[#18C995]/40 bg-[#18C995]/15 text-[#18C995]"
                        : "border-emerald-500/20 bg-[#071512] text-[#91AAA0]"
                    }`}
                  >
                    {clusteringEnabled ? "Cluster On" : "Cluster Off"}
                  </button>
                </div>
              </div>

              {/* 3. Tabbed Data Panel: FIRMS Fires | Monitoring Stations | Citizen Reports */}
              <div className="liquid-glass-subcard rounded-2xl p-4 space-y-3 text-xs">
                <div className="flex items-center gap-1 rounded-xl bg-[#071512] p-1 border border-emerald-500/15">
                  {[
                    { id: "firms", label: `FIRMS (${firmsHotspotMarkers.length})` },
                    { id: "stations", label: `Stations (${stationItems.length})` },
                    { id: "reports", label: `Reports (${citizenReportItems.length})` },
                  ].map((t) => (
                    <button
                      key={t.id}
                      type="button"
                      onClick={() => setPanelDataTab(t.id)}
                      className={`flex-1 rounded-lg py-1.5 text-[11px] font-semibold transition ${
                        panelDataTab === t.id
                          ? "bg-[#10231E] text-[#18C995] border border-[#18C995]/30"
                          : "text-[#91AAA0] hover:text-[#E8F5EF]"
                      }`}
                    >
                      {t.label}
                    </button>
                  ))}
                </div>

                {panelDataTab === "firms" && (
                  <div className="space-y-2.5">
                    <div className="grid grid-cols-2 gap-1.5">
                      <select
                        aria-label="FIRMS Satellite Source"
                        value={firmsSource}
                        onChange={(e) => {
                          const nextSrc = e.target.value;
                          setFirmsSource(nextSrc);
                          loadFirmsDetections(true, { source: nextSrc });
                        }}
                        className="rounded-lg border border-emerald-500/20 bg-[#071512] px-2 py-1.5 text-[11px] text-[#E8F5EF]"
                      >
                        {FIRMS_SOURCES.map((s) => (
                          <option key={s.id} value={s.id}>{s.label}</option>
                        ))}
                      </select>
                      <select
                        aria-label="FIRMS Days"
                        value={firmsDays}
                        onChange={(e) => {
                          const nextDays = Number(e.target.value);
                          setFirmsDays(nextDays);
                          loadFirmsDetections(true, { days: nextDays });
                        }}
                        className="rounded-lg border border-emerald-500/20 bg-[#071512] px-2 py-1.5 text-[11px] text-[#E8F5EF]"
                      >
                        <option value={1}>1 day</option>
                        <option value={2}>2 days</option>
                        <option value={3}>3 days</option>
                        <option value={5}>5 days</option>
                      </select>
                    </div>
                    <div className="flex flex-wrap gap-1.5">
                      <button
                        type="button"
                        onClick={() => {
                          const nextReg =
                            firmsRegionMode === "selected_radius" ? "expanded_50km" : "selected_radius";
                          setFirmsRegionMode(nextReg);
                          loadFirmsDetections(true, { region: nextReg, fitAfterLoad: true });
                        }}
                        className="rounded-lg border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-2.5 py-1 text-[11px] font-semibold text-[#36BFC4]"
                      >
                        {firmsRegionMode === "expanded_50km" ? "Scope: 50 km" : `Scope: ${activeRadiusKm} km`}
                      </button>
                      <button
                        type="button"
                        onClick={checkFirmsKeyStatus}
                        disabled={firmsKeyLoading}
                        className="rounded-lg border border-emerald-500/25 bg-[#071512] px-2.5 py-1 text-[11px] text-[#E8F5EF]"
                      >
                        {firmsKeyLoading ? "Checking..." : "Verify Key"}
                      </button>
                      <button
                        type="button"
                        onClick={() => loadFirmsDetections(true)}
                        disabled={firmsLoading}
                        className="rounded-lg border border-orange-400/35 bg-orange-500/15 px-2.5 py-1 text-[11px] text-orange-200"
                      >
                        Refresh
                      </button>
                    </div>
                    {firmsKeyStatus && (
                      <div className="rounded-lg border border-emerald-500/20 bg-[#071512] px-2.5 py-1.5 text-[11px] text-[#91AAA0]">
                        {firmsKeyStatus.message}
                      </div>
                    )}
                    {firmsError || ["auth_error", "rate_limited", "unavailable"].includes(firmsData?.status) ? (
                      <div className="rounded-lg border border-[#F06464]/35 bg-[#F06464]/10 p-2.5 text-[11px] text-[#F06464]">
                        {firmsError || firmsData?.message || "Unable to retrieve FIRMS observations."}
                      </div>
                    ) : firmsData?.status === "unconfigured" ? (
                      <div className="rounded-lg border border-sky-400/30 bg-sky-500/10 p-2.5 text-[11px] text-sky-200">
                        {firmsData.message}
                      </div>
                    ) : firmsHotspotMarkers.length === 0 && !firmsLoading ? (
                      <div className="rounded-lg border border-emerald-500/15 bg-[#071512] p-2.5 text-[11px] text-[#91AAA0]">
                        No satellite thermal anomalies detected in the selected area and period.
                      </div>
                    ) : (
                      <div className="max-h-52 overflow-y-auto space-y-1.5 pr-1">
                        {firmsHotspotMarkers.map((f) => (
                          <div key={f.id} className="rounded-lg bg-[#071512] border border-orange-400/20 p-2 text-[11px]">
                            <div className="font-semibold text-[#E8F5EF]">{f.satellite} ({f.instrument})</div>
                            <div className="font-mono text-[#91AAA0]">
                              {f.latitude.toFixed(3)}, {f.longitude.toFixed(3)} • FRP {f.frp ?? "N/A"} MW • {f.confidence}
                            </div>
                          </div>
                        ))}
                      </div>
                    )}
                  </div>
                )}

                {panelDataTab === "stations" && (
                  <div className="max-h-60 overflow-y-auto space-y-2 pr-1">
                    {stationItems.length === 0 ? (
                      <div className="text-[11px] text-[#91AAA0] py-2">
                        No monitoring station markers inside current view filters.
                      </div>
                    ) : (
                      stationItems.map((st) => (
                        <div key={st.id} className="rounded-lg bg-[#071512] border border-emerald-500/15 p-2.5 space-y-1">
                          <div className="font-semibold text-[#E8F5EF]">{st.title}</div>
                          <div className="text-[11px] text-[#91AAA0]">{st.description}</div>
                          <div className="font-mono text-[10px] text-[#36BFC4]">
                            {formatTimestamp(st.last_updated)}
                          </div>
                        </div>
                      ))
                    )}
                  </div>
                )}

                {panelDataTab === "reports" && (
                  <div className="max-h-60 overflow-y-auto space-y-2 pr-1">
                    {citizenReportItems.length === 0 ? (
                      <div className="text-[11px] text-[#91AAA0] py-2">
                        No citizen reports inside selected radius &amp; time window.
                      </div>
                    ) : (
                      citizenReportItems.map((rep) => (
                        <div key={rep.id} className="rounded-lg bg-[#071512] border border-emerald-500/15 p-2.5 space-y-1.5">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-semibold text-[#E8F5EF] truncate">{rep.title}</span>
                            <RiskBadge level={rep.risk_level} />
                          </div>
                          <div className="text-[11px] text-[#91AAA0]">
                            {rep.location_name} • {formatTimestamp(rep.last_updated)}
                          </div>
                          {!rep.is_verified && rep.report_id && (
                            <div className="flex gap-1.5 pt-1">
                              <button
                                type="button"
                                onClick={() => handleQuickVerify(rep.report_id, "verified")}
                                className="flex-1 rounded bg-[#18C995] py-1 text-[10px] font-bold text-[#071512]"
                              >
                                Verify
                              </button>
                              <button
                                type="button"
                                onClick={() => handleQuickVerify(rep.report_id, "rejected")}
                                className="flex-1 rounded border border-[#F06464]/40 py-1 text-[10px] font-semibold text-[#F06464]"
                              >
                                Reject
                              </button>
                            </div>
                          )}
                        </div>
                      ))
                    )}
                  </div>
                )}
              </div>
            </div>
          )}
        </div>
      </SectionCard>
    </div>
  );
}
