import React, { useEffect, useMemo, useRef, useState } from "react";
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
  Flame,
  Layers,
  MapPin,
  Maximize2,
  RefreshCw,
} from "lucide-react";
import { api } from "../api/client";
import {
  formatCategoryLabel,
  formatObservationType,
  formatTimestamp,
  LOCATION_SOURCE_META,
} from "../utils/formatters";
import { RiskBadge } from "./StatusViews";

const COMMAND_LAYERS = [
  { id: "monitoring_station", label: "AQ Stations" },
  { id: "fire_hotspot", label: "FIRMS Fires" },
  { id: "citizen_report", label: "Citizen Reports" },
  { id: "heat_zone", label: "Heat Zones (Est.)" },
  { id: "pollution_hotspot", label: "Air Estimates" },
  { id: "predictive_risk", label: "Predict +6H" },
  { id: "environmental_alert", label: "Early Alerts" },
];

function CommandMapRecenter({ center }) {
  const map = useMap();
  useEffect(() => {
    const container = map.getContainer();
    map.invalidateSize();
    const t1 = setTimeout(() => map.invalidateSize(), 160);
    const t2 = setTimeout(() => map.invalidateSize(), 400);
    let ro = null;
    if (typeof ResizeObserver !== "undefined" && container) {
      ro = new ResizeObserver(() => map.invalidateSize());
      ro.observe(container);
    }
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
      if (ro) ro.disconnect();
    };
  }, [map]);

  useEffect(() => {
    const lat = Number(center?.[0]);
    const lng = Number(center?.[1]);
    if (Number.isFinite(lat) && Number.isFinite(lng)) {
      map.setView([lat, lng], map.getZoom(), { animate: true });
    }
  }, [center?.[0], center?.[1], map]);
  return null;
}

function createTargetPin() {
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="position:relative;width:26px;height:26px;display:flex;align-items:center;justify-content:center;">
        <span style="position:absolute;inset:0;border-radius:9999px;border:2px solid #36BFC4;opacity:0.55;animation:ping 2.4s cubic-bezier(0,0,0.2,1) infinite;"></span>
        <span style="width:12px;height:12px;border-radius:9999px;background:#36BFC4;border:2px solid #ffffff;box-shadow:0 0 10px rgba(54,191,196,0.75);"></span>
      </div>
    `,
    iconSize: [26, 26],
    iconAnchor: [13, 13],
    popupAnchor: [0, -13],
  });
}

function createCommandMarkerIcon(colorKey, markerType, isVerified) {
  const colors = {
    green: "#18C995",
    yellow: "#F4B942",
    red: "#F06464",
    orange: "#FB923C",
  };
  const isFire = markerType === "fire_hotspot";
  const fill = isFire ? colors.orange : colors[colorKey] || colors.green;
  const badgeColor = isFire ? "#FB923C" : isVerified ? "#36BFC4" : "#F4B942";
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="position:relative;width:22px;height:22px;display:flex;align-items:center;justify-content:center;">
        <div style="width:16px;height:16px;border-radius:${isFire ? "4px" : "9999px"};background:${fill};border:2px solid #E8F5EF;box-shadow:0 2px 8px rgba(0,0,0,0.45);"></div>
        <span style="position:absolute;top:-3px;right:-3px;width:9px;height:9px;border-radius:9999px;background:${badgeColor};border:1.5px solid #071512;"></span>
      </div>
    `,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
    popupAnchor: [0, -12],
  });
}

export default function CommandMapWidget({
  location,
  mode = "live",
  scenario = "normal",
  theme = "dark",
  refreshKey = 0,
  firmsFires = [],
  onOpenFullMap,
}) {
  const [markers, setMarkers] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [activeLayers, setActiveLayers] = useState(() =>
    COMMAND_LAYERS.map((l) => l.id)
  );
  const abortRef = useRef(null);

  const radiusKm = Number(location?.radiusKm || 10);
  const targetLat = Number(location?.latitude ?? 12.9716);
  const targetLon = Number(location?.longitude ?? 77.5946);

  const loadCommandMarkers = async () => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getRiskMap(
        {
          latitude: targetLat,
          longitude: targetLon,
          radius_km: radiusKm,
          location: location?.displayName || location?.name,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
        },
        { signal: ctrl.signal }
      );
      if (ctrl.signal.aborted) return;
      setMarkers(res?.markers || []);
    } catch (err) {
      if (err?.name === "AbortError" || ctrl.signal.aborted) return;
      setError(err.message || "Unable to fetch hyperlocal map layers.");
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    loadCommandMarkers();
    return () => {
      abortRef.current?.abort();
    };
  }, [targetLat, targetLon, radiusKm, mode, scenario, refreshKey]);

  const combinedMarkers = useMemo(() => {
    const base = markers.filter(
      (m) => m.marker_type !== "fire_hotspot" && m.layer_id !== "fire_hotspot"
    );
    const firePins = (firmsFires || [])
      .filter(
        (d) =>
          Number.isFinite(Number(d.latitude)) &&
          Number.isFinite(Number(d.longitude))
      )
      .map((d, idx) => ({
        id: d.id || `cmd-fire-${idx}-${d.latitude}-${d.longitude}`,
        marker_type: "fire_hotspot",
        layer_id: "fire_hotspot",
        latitude: Number(d.latitude),
        longitude: Number(d.longitude),
        title: d.is_simulated
          ? "[DEMO] Simulated Fire Hotspot"
          : `NASA FIRMS Anomaly (${d.satellite || "VIIRS"})`,
        description: `FRP: ${d.frp ?? d.frp_mw ?? "N/A"} MW • Confidence: ${
          d.confidence_label || d.confidence || "N/A"
        }`,
        hazard_category: "active_fire_detection",
        risk_level: Number(d.frp ?? d.frp_mw ?? 0) >= 25 ? "CRITICAL" : "HIGH",
        color: "orange",
        is_verified: false,
        observation_type: d.is_simulated ? "simulated_demo" : "satellite_detection",
        last_updated: d.acquired_at || d.detected_at,
      }));
    return [...base, ...firePins];
  }, [markers, firmsFires]);

  const visibleMarkers = useMemo(() => {
    return combinedMarkers.filter((m) => {
      if (!Number.isFinite(Number(m.latitude)) || !Number.isFinite(Number(m.longitude))) {
        return false;
      }
      const type = m.marker_type || m.layer_id;
      if (type === "fire_hotspot" || m.layer_id === "fire_hotspot") {
        return activeLayers.includes("fire_hotspot");
      }
      if (type === "monitoring_station" || m.layer_id === "pm_measurement") {
        return activeLayers.includes("monitoring_station");
      }
      if (type === "heat_zone" || m.hazard_category === "excessive_heat") {
        return activeLayers.includes("heat_zone");
      }
      if (type === "pollution_hotspot") {
        return activeLayers.includes("pollution_hotspot");
      }
      if (type === "predictive_risk" || m.layer_id === "predictive_risk") {
        return activeLayers.includes("predictive_risk");
      }
      if (
        type === "citizen_report" ||
        ["smoke_report", "waste_burning_report", "water_stagnation_report", "flood_report"].includes(
          m.layer_id
        )
      ) {
        return activeLayers.includes("citizen_report");
      }
      return true;
    });
  }, [combinedMarkers, activeLayers]);

  const toggleLayer = (id) => {
    setActiveLayers((prev) =>
      prev.includes(id) ? prev.filter((x) => x !== id) : [...prev, id]
    );
  };

  return (
    <div className="liquid-glass-card rounded-2xl p-4 sm:p-5 flex flex-col h-full">
      <div className="flex flex-wrap items-center justify-between gap-2.5 pb-3 border-b border-emerald-500/15">
        <div className="flex items-center gap-2.5">
          <div className="liquid-glass-subcard rounded-xl p-2 text-[#18C995]">
            <Layers className="h-4 w-4" />
          </div>
          <div>
            <h2 className="text-base font-semibold text-[#E8F5EF]">
              Hyperlocal Environmental Map
            </h2>
            <p className="text-xs text-[#91AAA0]">
              {location?.displayName || location?.name} • {radiusKm} km radius •{" "}
              {visibleMarkers.length} active layers/markers
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          <button
            type="button"
            onClick={loadCommandMarkers}
            disabled={loading}
            className="liquid-glass-pill inline-flex items-center gap-1.5 px-2.5 py-1 text-xs font-medium text-[#91AAA0] hover:text-[#E8F5EF]"
          >
            <RefreshCw className={`h-3 w-3 ${loading ? "animate-spin" : ""}`} />
            Sync
          </button>
          <button
            type="button"
            onClick={onOpenFullMap}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25 transition"
          >
            <Maximize2 className="h-3.5 w-3.5" />
            Full Map
          </button>
        </div>
      </div>

      {/* Layer Chips */}
      <div className="flex flex-wrap items-center gap-1.5 py-2.5">
        {COMMAND_LAYERS.map((lyr) => {
          const on = activeLayers.includes(lyr.id);
          return (
            <button
              key={lyr.id}
              type="button"
              onClick={() => toggleLayer(lyr.id)}
              className={`rounded-lg border px-2.5 py-1 text-xs font-medium transition ${
                on
                  ? "border-[#18C995]/45 bg-[#18C995]/15 text-[#E8F5EF]"
                  : "border-emerald-500/15 bg-[#0B1B17] text-[#91AAA0]"
              }`}
            >
              {on ? "✓ " : ""}
              {lyr.label}
            </button>
          );
        })}
      </div>

      {error && (
        <div className="mb-2.5 rounded-xl border border-[#F06464]/35 bg-[#F06464]/10 px-3 py-2 text-xs text-[#F06464]">
          {error}
        </div>
      )}

      {/* Prominent Leaflet Map Viewport */}
      <div className="relative h-[420px] lg:h-[460px] w-full overflow-hidden rounded-xl border border-emerald-500/20">
        <MapContainer
          center={[targetLat, targetLon]}
          zoom={11}
          scrollWheelZoom={true}
          style={{ height: "100%", width: "100%" }}
          className="h-full w-full"
        >
          <CommandMapRecenter center={[targetLat, targetLon]} />
          <TileLayer
            key={theme}
            className={theme === "dark" ? "ecopulse-dark-tiles" : ""}
            attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
            url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
          />
          <Circle
            center={[targetLat, targetLon]}
            radius={radiusKm * 1000}
            pathOptions={{
              color: "#36BFC4",
              weight: 1.5,
              dashArray: "5 5",
              fillColor: "#36BFC4",
              fillOpacity: 0.05,
            }}
          />
          <Marker position={[targetLat, targetLon]} icon={createTargetPin()}>
            <Popup maxWidth={240}>
              <div className="space-y-1 text-xs">
                <div className="font-bold text-[#36BFC4]">Selected Target Location</div>
                <div className="font-semibold text-[#E8F5EF]">
                  {location?.displayName || location?.name}
                </div>
                <div className="font-mono text-[11px] text-[#91AAA0]">
                  {targetLat.toFixed(4)}, {targetLon.toFixed(4)} • {radiusKm} km radius
                </div>
                <div className="text-[11px] text-[#91AAA0]">
                  Source: {LOCATION_SOURCE_META[location?.source]?.label || "Manual"}
                </div>
              </div>
            </Popup>
          </Marker>

          {visibleMarkers.map((m) => {
            const obs = formatObservationType(m.observation_type);
            return (
              <Marker
                key={m.id}
                position={[Number(m.latitude), Number(m.longitude)]}
                icon={createCommandMarkerIcon(m.color, m.marker_type, m.is_verified)}
              >
                <Popup maxWidth={260}>
                  <div className="space-y-1.5 text-xs">
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[#E8F5EF]">{m.title}</span>
                      <RiskBadge level={m.risk_level} />
                    </div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className={`rounded-full border px-2 py-0.5 text-[10px] ${obs.badgeClass}`}>
                        {obs.label}
                      </span>
                      <span className="text-[11px] text-[#91AAA0]">
                        {formatCategoryLabel(m.hazard_category)}
                      </span>
                    </div>
                    <p className="text-[11px] text-[#E8F5EF]/90 leading-relaxed">
                      {m.description}
                    </p>
                    <div className="font-mono text-[10px] text-[#91AAA0]">
                      {m.location_name || `${Number(m.latitude).toFixed(3)}, ${Number(m.longitude).toFixed(3)}`} •{" "}
                      {formatTimestamp(m.last_updated)}
                    </div>
                  </div>
                </Popup>
              </Marker>
            );
          })}
        </MapContainer>
      </div>

      {/* Concise Symbol Legend */}
      <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 text-xs text-[#91AAA0]">
        <div className="flex flex-wrap items-center gap-3">
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#18C995]" />
            Low Risk
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#F4B942]" />
            Moderate / Unverified
          </span>
          <span className="inline-flex items-center gap-1.5">
            <span className="h-2.5 w-2.5 rounded-full bg-[#F06464]" />
            High / Critical
          </span>
          <span className="inline-flex items-center gap-1.5">
            <Flame className="h-3.5 w-3.5 text-orange-400" />
            NASA FIRMS
          </span>
        </div>
        <span className="inline-flex items-center gap-1 font-mono text-[11px] text-[#36BFC4]">
          <MapPin className="h-3 w-3" />
          Dashed Ring = {radiusKm} km Scope
        </span>
      </div>
    </div>
  );
}
