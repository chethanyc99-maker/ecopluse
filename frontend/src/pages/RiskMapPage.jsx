import React, { useEffect, useMemo, useState } from "react";
import L from "leaflet";
import {
  Circle,
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  useMap,
} from "react-leaflet";
import {
  CheckCircle2,
  Clock,
  Compass,
  Eye,
  Flame,
  Layers,
  Map as MapIcon,
  Search,
  ShieldAlert,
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
  formatCategoryLabel,
  formatObservationType,
  formatTimestamp,
  getVerificationStyles,
} from "../utils/formatters";

function MapRecenter({ center, onZoomChange }) {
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
    if (
      center &&
      Number.isFinite(Number(center[0])) &&
      Number.isFinite(Number(center[1]))
    ) {
      map.setView(center, map.getZoom(), { animate: true });
    }
    const timer = setTimeout(() => {
      map.invalidateSize();
    }, 120);
    return () => clearTimeout(timer);
  }, [center[0], center[1], map]);
  return null;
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
      : isFire
      ? "4px"
      : "9999px";
  const pingHtml = isUrgent
    ? `<div class="ecopulse-marker-ping" style="position:absolute;inset:-4px;border-radius:9999px;border:2px solid ${fill};"></div>`
    : "";
  const badgeChar = isFire ? "🔥" : isEstimate ? "~" : isVerified ? "✓" : "!";
  const badgeBg = isFire
    ? "#fb923c"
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
  { id: "heat_zone", label: "Heat Zones (Est.)" },
  { id: "water_stagnation_report", label: "Water Stagnation" },
  { id: "flood_report", label: "Flood Reports" },
  { id: "pollution_hotspot", label: "Air Estimates" },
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
  const [zoomLevel, setZoomLevel] = useState(12);
  const [searchText, setSearchText] = useState("");
  const [searchingLoc, setSearchingLoc] = useState(false);

  useEffect(() => {
    if (preferences?.basemapStyle) setBasemapStyle(preferences.basemapStyle);
    if (preferences?.enableClustering !== undefined) {
      setClusteringEnabled(preferences.enableClustering);
    }
  }, [preferences?.basemapStyle, preferences?.enableClustering]);

  const loadMap = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getRiskMap({
        lat: location.latitude,
        lon: location.longitude,
        location: location.name,
        time_window: timeWindow,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setMapData(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadMap();
  }, [location.latitude, location.longitude, location.name, timeWindow, mode, scenario, refreshKey]);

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
      const resp = await fetch(
        `https://nominatim.openstreetmap.org/search?format=json&limit=1&q=${encodeURIComponent(q)}`
      );
      if (resp.ok) {
        const hits = await resp.json();
        if (hits && hits.length > 0) {
          const hit = hits[0];
          const nextLoc = {
            name: String(hit.display_name || q).split(",")[0].trim(),
            latitude: Number(parseFloat(hit.lat).toFixed(4)),
            longitude: Number(parseFloat(hit.lon).toFixed(4)),
          };
          onChangeLocation(nextLoc);
          if (notify) notify(`Map centered on ${nextLoc.name}`);
          setSearchingLoc(false);
          return;
        }
      }
      if (notify) notify(`No geographic match found for "${q}".`, "error");
    } catch {
      if (notify) notify("Location search service unreachable right now.", "error");
    } finally {
      setSearchingLoc(false);
    }
  };

  const handleUseMyLocation = () => {
    if (!navigator.geolocation) {
      if (notify) notify("Geolocation is unavailable in this browser.", "error");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        if (onChangeLocation) {
          onChangeLocation({
            name: "Current GPS Location",
            latitude: Number(pos.coords.latitude.toFixed(4)),
            longitude: Number(pos.coords.longitude.toFixed(4)),
          });
        }
        if (notify) notify("Risk Map centered on browser GPS location.");
      },
      (geoErr) => {
        if (notify) notify(geoErr?.message || "Location permission denied.", "error");
      },
      { timeout: 8000 }
    );
  };

  const filteredMarkers = useMemo(() => {
    const raw = mapData?.markers || [];
    return raw.filter((m) => {
      if (!Number.isFinite(Number(m.latitude)) || !Number.isFinite(Number(m.longitude))) {
        return false;
      }
      const lyr = m.layer_id || m.marker_type;
      if (
        !activeLayers.includes(lyr) &&
        !(m.marker_type === "citizen_report" && activeLayers.includes("smoke_report") && lyr === "citizen_report")
      ) {
        return false;
      }
      if (verificationFilter === "verified" && !m.is_verified) return false;
      if (verificationFilter === "unverified" && m.is_verified) return false;
      return true;
    });
  }, [mapData, activeLayers, verificationFilter]);

  const clusteredDisplay = useMemo(() => {
    if (!clusteringEnabled || zoomLevel >= 15 || filteredMarkers.length <= 4) {
      return { clusters: [], singles: filteredMarkers };
    }
    const cellDeg = zoomLevel <= 10 ? 0.04 : zoomLevel <= 12 ? 0.015 : 0.005;
    const buckets = new Map();
    for (const m of filteredMarkers) {
      const key = `${Math.round(m.latitude / cellDeg)}:${Math.round(m.longitude / cellDeg)}`;
      if (!buckets.has(key)) buckets.set(key, []);
      buckets.get(key).push(m);
    }
    const clusters = [];
    const singles = [];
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

  if (loading && !mapData) {
    return <LoadingState message="Rendering hyperlocal OpenStreetMap risk intelligence..." />;
  }
  if (error && !mapData) {
    return <ErrorState title="Unable to load risk map" message={error} onRetry={loadMap} />;
  }

  const center = [
    mapData?.center?.latitude ?? location.latitude,
    mapData?.center?.longitude ?? location.longitude,
  ];

  return (
    <div className="space-y-5 animate-fade-in">
      <SectionCard
        title="Hyperlocal Environmental Risk Map"
        icon={MapIcon}
        subtitle="OpenStreetMap spatial view distinguishing verified station measurements from unverified citizen reports"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <form onSubmit={handleSearchLocation} className="flex items-center gap-1.5">
              <div className="relative">
                <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-emerald-300/60" />
                <input
                  type="text"
                  value={searchText}
                  onChange={(e) => setSearchText(e.target.value)}
                  placeholder="Search city or area..."
                  className="w-36 sm:w-44 rounded-xl border border-emerald-400/20 bg-forest-950 pl-8 pr-2.5 py-1.5 text-xs text-white focus:border-cyan-400 focus:outline-none"
                />
              </div>
              <button
                type="submit"
                disabled={searchingLoc}
                className="rounded-xl border border-emerald-400/25 bg-forest-950 px-2.5 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-forest-850"
              >
                {searchingLoc ? "..." : "Go"}
              </button>
            </form>
            <button
              type="button"
              onClick={handleUseMyLocation}
              className="inline-flex items-center gap-1 rounded-xl border border-cyan-400/25 bg-cyan-500/10 px-2.5 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20"
              title="Use my current GPS location"
            >
              <Compass className="h-3.5 w-3.5" />
              GPS
            </button>
            <select
              value={timeWindow}
              onChange={(e) => setTimeWindow(e.target.value)}
              className="rounded-xl border border-emerald-400/20 bg-forest-950 px-2.5 py-1.5 text-xs font-medium text-emerald-100 focus:outline-none"
              title="Filter citizen reports by time window"
            >
              {TIME_WINDOWS.map((tw) => (
                <option key={tw.id} value={tw.id} className="bg-forest-900">
                  {tw.label}
                </option>
              ))}
            </select>
            <select
              value={verificationFilter}
              onChange={(e) => setVerificationFilter(e.target.value)}
              className="rounded-xl border border-emerald-400/20 bg-forest-950 px-2.5 py-1.5 text-xs font-medium text-emerald-100 focus:outline-none"
            >
              <option value="all" className="bg-forest-900">All Sources</option>
              <option value="verified" className="bg-forest-900">Verified Only</option>
              <option value="unverified" className="bg-forest-900">Unverified Reports</option>
            </select>
            <button
              type="button"
              onClick={() => setClusteringEnabled((v) => !v)}
              className={`rounded-xl border px-2.5 py-1.5 text-xs font-semibold ${
                clusteringEnabled
                  ? "border-emerald-400/40 bg-emerald-500/20 text-emerald-200"
                  : "border-emerald-400/20 bg-forest-950 text-emerald-200/70"
              }`}
            >
              {clusteringEnabled ? "Cluster On" : "Cluster Off"}
            </button>
            <button
              type="button"
              onClick={() =>
                setBasemapStyle((prev) => (prev === "dark" ? "standard" : "dark"))
              }
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-forest-850"
              title="Switch OpenStreetMap basemap contrast"
            >
              <Eye className="h-3.5 w-3.5 text-cyan-300" />
              {basemapStyle === "dark" ? "Dark OSM" : "Day OSM"}
            </button>
            <button
              type="button"
              onClick={() => onNavigate("reporting")}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 shadow-sm hover:brightness-110"
            >
              <ShieldAlert className="h-3.5 w-3.5" />
              Report Hazard
            </button>
          </div>
        }
      >
        {/* Multi-Layer GIS Controls */}
        <div className="mb-3 flex flex-wrap items-center gap-1.5 rounded-xl border border-emerald-400/15 bg-forest-950/80 p-2 text-[11px]">
          <button
            type="button"
            onClick={() => setActiveLayers(LAYER_OPTIONS.map((l) => l.id))}
            className="rounded-lg border border-cyan-400/30 bg-cyan-500/10 px-2.5 py-1 font-semibold text-cyan-200 hover:bg-cyan-500/20"
          >
            All Layers
          </button>
          {LAYER_OPTIONS.map((opt) => {
            const active = activeLayers.includes(opt.id);
            return (
              <button
                key={opt.id}
                type="button"
                onClick={() => toggleLayer(opt.id)}
                className={`rounded-lg border px-2.5 py-1 font-semibold transition ${
                  active
                    ? "border-emerald-400/45 bg-emerald-500/25 text-white"
                    : "border-emerald-500/15 bg-forest-900/60 text-emerald-200/50 hover:text-white"
                }`}
              >
                {active ? "✓ " : ""}{opt.label}
              </button>
            );
          })}
        </div>
        {/* Legend */}
        <div className="mb-3.5 flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/80 px-4 py-2.5 text-[11px]">
          <div className="flex flex-wrap items-center gap-4">
            <span className="inline-flex items-center gap-1.5 text-emerald-200 font-medium">
              <span className="h-3 w-3 rounded-full bg-emerald-500 border border-white/80 shadow-[0_0_8px_#10b981]" />
              Green: Low Risk
            </span>
            <span className="inline-flex items-center gap-1.5 text-amber-200 font-medium">
              <span className="h-3 w-3 rounded-full bg-amber-500 border border-white/80 shadow-[0_0_8px_#f59e0b]" />
              Yellow: Moderate Risk
            </span>
            <span className="inline-flex items-center gap-1.5 text-red-200 font-medium">
              <span className="h-3 w-3 rounded-full bg-red-500 border border-white/80 shadow-[0_0_8px_#ef4444]" />
              Red: High / Critical Risk
            </span>
          </div>
          <div className="flex flex-wrap items-center gap-4 text-emerald-200/80">
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-cyan-400 text-[9px] font-black text-forest-950">
                ✓
              </span>
              Verified Station
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-sky-400 text-[10px] font-black text-forest-950">
                ~
              </span>
              Interpolated Estimate
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-orange-400 text-[9px] font-black text-forest-950">
                <Flame className="h-2.5 w-2.5" />
              </span>
              Satellite Fire (FIRMS)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="inline-flex h-4 w-4 items-center justify-center rounded-full bg-amber-400 text-[9px] font-black text-forest-950">
                !
              </span>
              Unverified Report
            </span>
          </div>
        </div>

        {/* Leaflet Map Container */}
        <div className="h-[540px] w-full overflow-hidden rounded-2xl border border-emerald-400/25 shadow-2xl">
          <MapContainer
            center={center}
            zoom={12}
            scrollWheelZoom={true}
            className="h-full w-full"
          >
            <MapRecenter center={center} onZoomChange={setZoomLevel} />
            <TileLayer
              key={basemapStyle}
              className={basemapStyle === "dark" ? "ecopulse-dark-tiles" : ""}
              attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a> contributors'
              url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
            />

            {clusteredDisplay.clusters.map((cl) => (
              <Marker
                key={cl.id}
                position={[cl.latitude, cl.longitude]}
                icon={createClusterIcon(cl.items.length, cl.worstColor)}
              >
                <Popup maxWidth={280}>
                  <div className="space-y-1.5 text-xs text-emerald-50">
                    <div className="font-bold text-white">
                      Clustered Group ({cl.items.length} markers)
                    </div>
                    <div className="text-[11px] text-emerald-200/80 space-y-1 max-h-36 overflow-y-auto">
                      {cl.items.map((item) => (
                        <div key={item.id} className="border-b border-emerald-500/15 pb-1">
                          <strong>{item.title}</strong> ({formatCategoryLabel(item.hazard_category)})
                        </div>
                      ))}
                    </div>
                    <div className="text-[10px] text-cyan-300">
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
                          ? "#ef4444"
                          : marker.color === "yellow"
                          ? "#f59e0b"
                          : "#10b981",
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
                    <div className="space-y-2.5 text-xs text-emerald-50 min-w-[240px]">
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
                      <div className="font-bold text-sm text-white leading-snug">
                        {marker.title}
                      </div>
                      <div className="text-[11px] text-emerald-300 space-y-0.5">
                        <div>Location: {marker.location_name}</div>
                        <div>Category: {formatCategoryLabel(marker.hazard_category)}</div>
                      </div>
                      <p className="text-[11px] text-emerald-100/85 leading-relaxed">
                        {marker.description}
                      </p>
                      {marker.image_url && (
                        <img
                          src={resolveAssetUrl(marker.image_url)}
                          alt={marker.title}
                          className="w-full h-28 object-cover rounded-xl border border-emerald-500/25"
                        />
                      )}
                      <div className="border-t border-emerald-500/20 pt-2 text-[10px] text-emerald-200/65 font-mono">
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
                              className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg bg-emerald-500 px-2 py-1.5 text-[11px] font-bold text-forest-950 hover:bg-emerald-400"
                            >
                              <CheckCircle2 className="h-3 w-3" />
                              Verify
                            </button>
                            {marker.verification_status !== "under_review" && (
                              <button
                                type="button"
                                onClick={() => handleQuickVerify(marker.report_id, "under_review")}
                                className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg border border-cyan-400/40 bg-cyan-500/20 px-2 py-1.5 text-[11px] font-semibold text-cyan-200 hover:bg-cyan-500/30"
                              >
                                <Clock className="h-3 w-3" />
                                Review
                              </button>
                            )}
                            <button
                              type="button"
                              onClick={() => handleQuickVerify(marker.report_id, "rejected")}
                              className="flex-1 inline-flex items-center justify-center gap-1 rounded-lg border border-red-400/40 bg-red-500/20 px-2 py-1.5 text-[11px] font-semibold text-red-200 hover:bg-red-500/30"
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

        <div className="mt-3 flex flex-wrap items-center justify-between gap-2 text-xs text-emerald-200/70">
          <span className="inline-flex items-center gap-1.5">
            <Layers className="h-3.5 w-3.5 text-cyan-300" />
            Showing <strong className="text-white font-mono">{filteredMarkers.length}</strong> of{" "}
            <strong className="text-white font-mono">{mapData?.total_markers || 0}</strong> markers
          </span>
          <span className="inline-flex items-center gap-1.5 font-mono">
            <MapIcon className="h-3.5 w-3.5 text-emerald-400" />
            Center: {center[0].toFixed(4)}, {center[1].toFixed(4)}
          </span>
        </div>
      </SectionCard>
    </div>
  );
}
