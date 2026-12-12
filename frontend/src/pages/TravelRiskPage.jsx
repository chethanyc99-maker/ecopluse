import React, {
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import L from "leaflet";
import {
  CircleMarker,
  MapContainer,
  Marker,
  Polyline,
  Popup,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import {
  Area,
  CartesianGrid,
  ComposedChart,
  Line,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import {
  Activity,
  AlertTriangle,
  ArrowLeftRight,
  Bike,
  Bus,
  Car,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  Clock,
  CloudRain,
  Compass,
  Crosshair,
  Flame,
  Footprints,
  Gauge,
  Info,
  Layers,
  ListOrdered,
  MapPin,
  Maximize2,
  Minimize2,
  Minus,
  Navigation,
  PanelRightClose,
  PanelRightOpen,
  Play,
  Plus,
  Radio,
  Route,
  Search,
  ShieldAlert,
  Sparkles,
  Thermometer,
  Wind,
  X,
} from "lucide-react";
import { api } from "../api/client";
import LiquidToggle from "../components/LiquidToggle";
import {
  CustomChartTooltip,
  EmptyState,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
  StatCard,
} from "../components/StatusViews";
import {
  formatObservationType,
  formatTimestamp,
  getAqiDescriptor,
  getCpcbDescriptor,
  PRESET_LOCATIONS,
} from "../utils/formatters";

const TRAVEL_MODES = [
  { id: "driving", label: "Driving", icon: Car },
  { id: "walking", label: "Walking", icon: Footprints },
  { id: "cycling", label: "Cycling", icon: Bike },
  { id: "motorcycle", label: "Motorcycle", icon: Compass },
  { id: "public_transport", label: "Transit", icon: Bus },
];

const SAMPLE_INTERVAL_OPTIONS = [1, 2, 3];

function createEndpointIcon(kind) {
  const isOrigin = kind === "origin";
  const color = isOrigin ? "#18C995" : "#36BFC4";
  const tag = isOrigin ? "A" : "B";
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="display:flex;align-items:center;justify-content:center;width:28px;height:28px;border-radius:9999px;background:#071512;border:2.5px solid ${color};color:${color};font-weight:800;font-size:12px;box-shadow:0 3px 10px rgba(0,0,0,0.55);">
        ${tag}
      </div>
    `,
    iconSize: [28, 28],
    iconAnchor: [14, 14],
    popupAnchor: [0, -14],
  });
}

function createStationIcon() {
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="width:20px;height:20px;border-radius:6px;background:#0f766e;border:2px solid #99f6e4;display:flex;align-items:center;justify-content:center;box-shadow:0 2px 8px rgba(0,0,0,0.45);">
        <span style="width:6px;height:6px;border-radius:9999px;background:#ffffff;"></span>
      </div>
    `,
    iconSize: [20, 20],
    iconAnchor: [10, 10],
    popupAnchor: [0, -10],
  });
}

function createFirmsIcon() {
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="width:22px;height:22px;border-radius:9999px;background:#ea580c;border:2px solid #fed7aa;display:flex;align-items:center;justify-content:center;box-shadow:0 0 12px rgba(249,115,22,0.7);color:#fff;font-weight:800;font-size:11px;">
        !
      </div>
    `,
    iconSize: [22, 22],
    iconAnchor: [11, 11],
    popupAnchor: [0, -11],
  });
}

function createLivePositionIcon() {
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="position:relative;width:24px;height:24px;display:flex;align-items:center;justify-content:center;">
        <span style="position:absolute;inset:0;border-radius:9999px;background:rgba(54,191,196,0.28);border:2px solid #36BFC4;"></span>
        <span style="width:10px;height:10px;border-radius:9999px;background:#18C995;border:2px solid #ffffff;box-shadow:0 0 8px rgba(24,201,149,0.85);"></span>
      </div>
    `,
    iconSize: [24, 24],
    iconAnchor: [12, 12],
    popupAnchor: [0, -12],
  });
}

function haversineDistKm(lat1, lon1, lat2, lon2) {
  const toRad = (deg) => (Number(deg) * Math.PI) / 180;
  const dLat = toRad(lat2 - lat1);
  const dLon = toRad(lon2 - lon1);
  const a =
    Math.sin(dLat / 2) ** 2 +
    Math.cos(toRad(lat1)) * Math.cos(toRad(lat2)) * Math.sin(dLon / 2) ** 2;
  return 6371 * (2 * Math.atan2(Math.sqrt(a), Math.sqrt(1 - a)));
}

function classifyRouteAqiTier(usAqi) {
  if (usAqi === null || usAqi === undefined || usAqi === "" || !Number.isFinite(Number(usAqi)) || Number(usAqi) < 0) {
    return {
      colorHex: "#94a3b8",
      colorName: "grey",
      riskLabel: "Unavailable / Insufficient Data",
      aqiRange: "No valid data",
    };
  }
  const val = Number(usAqi);
  if (val <= 50) {
    return {
      colorHex: "#22c55e",
      colorName: "green",
      riskLabel: "Lower Pollution Risk (Good)",
      aqiRange: "0–50 US AQI",
    };
  }
  if (val <= 100) {
    return {
      colorHex: "#eab308",
      colorName: "yellow",
      riskLabel: "Moderate Pollution Risk (Moderate)",
      aqiRange: "51–100 US AQI",
    };
  }
  if (val <= 150) {
    return {
      colorHex: "#f97316",
      colorName: "orange",
      riskLabel: "High Pollution Risk (Sensitive Groups)",
      aqiRange: "101–150 US AQI",
    };
  }
  return {
    colorHex: "#ef4444",
    colorName: "red",
    riskLabel: "Very High Pollution Risk (Unhealthy+)",
    aqiRange: "151+ US AQI",
  };
}

function RouteMapController({ boundsCoords, fitVersion, resizeTrigger, focusPoint, mapRef }) {
  const map = useMap();

  useEffect(() => {
    if (mapRef) mapRef.current = map;
  }, [map, mapRef]);

  useEffect(() => {
    const container = map.getContainer();
    map.invalidateSize();
    const t1 = setTimeout(() => map.invalidateSize(), 160);
    const t2 = setTimeout(() => map.invalidateSize(), 380);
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
    map.invalidateSize();
    const t1 = setTimeout(() => map.invalidateSize(), 180);
    const t2 = setTimeout(() => map.invalidateSize(), 340);
    return () => {
      clearTimeout(t1);
      clearTimeout(t2);
    };
  }, [resizeTrigger, map]);

  useEffect(() => {
    if (
      focusPoint &&
      Number.isFinite(Number(focusPoint.latitude)) &&
      Number.isFinite(Number(focusPoint.longitude))
    ) {
      map.setView([Number(focusPoint.latitude), Number(focusPoint.longitude)], 15, {
        animate: true,
      });
    }
  }, [focusPoint, map]);

  useEffect(() => {
    const valid = (boundsCoords || []).filter(
      (c) => Array.isArray(c) && Number.isFinite(Number(c[0])) && Number.isFinite(Number(c[1]))
    );
    if (valid.length >= 2) {
      try {
        map.fitBounds(valid, { padding: [36, 36], maxZoom: 13, animate: true });
      } catch {
        map.setView(valid[0], 11, { animate: true });
      }
    } else if (valid.length === 1) {
      map.setView(valid[0], 12, { animate: true });
    }
    const t = setTimeout(() => map.invalidateSize(), 150);
    return () => clearTimeout(t);
  }, [fitVersion, map, boundsCoords]);

  return null;
}

function RouteMapClickListener({ pickTarget, onPickCoord }) {
  useMapEvents({
    click(e) {
      if (pickTarget && onPickCoord) {
        onPickCoord(pickTarget, e.latlng.lat, e.latlng.lng);
      }
    },
  });
  return null;
}

/**
 * Shared parameterized input widget for Origin & Destination:
 * supports geocoding autocomplete, optional Current GPS lock, manual lat/lon, and Map Pick toggle.
 */
function CorridorEndpointInput({
  kind,
  title,
  accentHex,
  value,
  onSelectPoint,
  allowGps = false,
  headerLocation = null,
  pickTarget,
  onToggleMapPick,
  notify,
}) {
  const [searchText, setSearchText] = useState(value?.name || "");
  const [suggestions, setSuggestions] = useState([]);
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState(null);
  const [dropdownOpen, setDropdownOpen] = useState(false);
  const [manualOpen, setManualOpen] = useState(false);
  const [latInput, setLatInput] = useState(value?.latitude != null ? String(value.latitude) : "");
  const [lonInput, setLonInput] = useState(value?.longitude != null ? String(value.longitude) : "");
  const [gpsLoading, setGpsLoading] = useState(false);
  const [gpsError, setGpsError] = useState(null);

  const wrapperRef = useRef(null);
  const geocodeAbortRef = useRef(null);
  const skipNextSearchRef = useRef(false);

  useEffect(() => {
    setSearchText(value?.name || "");
    setLatInput(value?.latitude != null ? String(value.latitude) : "");
    setLonInput(value?.longitude != null ? String(value.longitude) : "");
  }, [value?.name, value?.latitude, value?.longitude]);

  useEffect(() => {
    const onDocClick = (e) => {
      if (wrapperRef.current && !wrapperRef.current.contains(e.target)) {
        setDropdownOpen(false);
      }
    };
    document.addEventListener("mousedown", onDocClick);
    return () => document.removeEventListener("mousedown", onDocClick);
  }, []);

  useEffect(() => {
    if (skipNextSearchRef.current) {
      skipNextSearchRef.current = false;
      return undefined;
    }
    const q = searchText.trim();
    if (!dropdownOpen || q.length < 2) {
      if (q.length < 2) {
        setSuggestions([]);
        setSearchError(null);
      }
      return undefined;
    }

    const timer = setTimeout(async () => {
      if (geocodeAbortRef.current) geocodeAbortRef.current.abort();
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      geocodeAbortRef.current = ctrl;
      setSearching(true);
      setSearchError(null);
      try {
        const res = await api.geocodeLocation(q, 6, ctrl ? { signal: ctrl.signal } : {});
        setSuggestions(res?.results || []);
        if (res?.status !== "available" && res?.error) {
          setSearchError(res.error);
        } else if ((res?.results || []).length === 0) {
          setSearchError(`No results matched "${q}".`);
        }
      } catch (err) {
        if (err?.name !== "AbortError") {
          setSearchError(err.message || "Search unavailable.");
        }
      } finally {
        setSearching(false);
      }
    }, 260);

    return () => {
      clearTimeout(timer);
      if (geocodeAbortRef.current) geocodeAbortRef.current.abort();
    };
  }, [searchText, dropdownOpen]);

  const handleSelectSuggestion = (item) => {
    skipNextSearchRef.current = true;
    const label = item.display_name || item.name;
    setSearchText(label);
    setDropdownOpen(false);
    setSuggestions([]);
    onSelectPoint({
      name: label,
      latitude: Number(Number(item.latitude).toFixed(5)),
      longitude: Number(Number(item.longitude).toFixed(5)),
      source: "manual_search",
    });
  };

  const handleApplyManualCoords = () => {
    const lat = Number(latInput);
    const lon = Number(lonInput);
    if (!Number.isFinite(lat) || lat < -90 || lat > 90) {
      if (notify) notify("Latitude must be between -90 and 90.", "error");
      return;
    }
    if (!Number.isFinite(lon) || lon < -180 || lon > 180) {
      if (notify) notify("Longitude must be between -180 and 180.", "error");
      return;
    }
    skipNextSearchRef.current = true;
    const lbl = `${lat.toFixed(4)}, ${lon.toFixed(4)}`;
    setSearchText(lbl);
    setManualOpen(false);
    onSelectPoint({
      name: lbl,
      latitude: Number(lat.toFixed(5)),
      longitude: Number(lon.toFixed(5)),
      source: "manual_coordinates",
    });
  };

  const handleUseCurrentGps = () => {
    setGpsError(null);
    if (typeof window !== "undefined" && window.isSecureContext === false) {
      const msg = "Browser GPS requires HTTPS (or localhost). Search manually or click on the map.";
      setGpsError(msg);
      if (notify) notify(msg, "error");
      return;
    }
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      const msg = "Geolocation is not supported in this browser. Search or click on the map.";
      setGpsError(msg);
      if (notify) notify(msg, "error");
      return;
    }

    setGpsLoading(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        let label = `Current GPS (${lat.toFixed(3)}, ${lon.toFixed(3)})`;
        try {
          const rev = await api.reverseGeocode(lat, lon);
          if (rev?.display_name || rev?.name) label = rev.display_name || rev.name;
        } catch {
          // keep coordinate fallback
        }
        skipNextSearchRef.current = true;
        setGpsLoading(false);
        setSearchText(label);
        onSelectPoint({
          name: label,
          latitude: lat,
          longitude: lon,
          source: "current_gps",
          accuracyMeters: Number.isFinite(pos.coords.accuracy)
            ? Math.round(pos.coords.accuracy)
            : null,
        });
      },
      (err) => {
        setGpsLoading(false);
        let msg = "Unable to detect GPS location. Search manually or pick on map.";
        if (err.code === 1) {
          msg = "Location permission denied. Enter your starting location manually or click on the map.";
        } else if (err.code === 3) {
          msg = "GPS request timed out. Enter starting location manually.";
        }
        setGpsError(msg);
        if (notify) notify(msg, "error");
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }
    );
  };

  const isPickingThis = pickTarget === kind;

  return (
    <div ref={wrapperRef} className="liquid-glass-subcard rounded-2xl p-4 space-y-2.5 relative">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#E8F5EF]">
          <span
            className="h-2.5 w-2.5 rounded-full"
            style={{ backgroundColor: accentHex }}
          />
          {title}
        </span>

        <div className="flex flex-wrap items-center gap-1.5">
          {allowGps && (
            <button
              type="button"
              onClick={handleUseCurrentGps}
              disabled={gpsLoading}
              className="liquid-glass-pill inline-flex items-center gap-1 px-2.5 py-1 text-[11px] font-semibold text-[#18C995] hover:border-[#18C995]/50 disabled:opacity-50"
            >
              <Crosshair className={`h-3 w-3 ${gpsLoading ? "animate-spin" : ""}`} />
              {gpsLoading ? "Locating..." : "Use My Current Location"}
            </button>
          )}
          {allowGps && headerLocation?.latitude != null && (
            <button
              type="button"
              onClick={() => {
                skipNextSearchRef.current = true;
                const name = headerLocation.displayName || headerLocation.name;
                setSearchText(name);
                onSelectPoint({
                  name,
                  latitude: headerLocation.latitude,
                  longitude: headerLocation.longitude,
                  source: headerLocation.source || "manual_search",
                });
              }}
              className="liquid-glass-pill px-2 py-1 text-[11px] font-medium text-[#91AAA0] hover:text-[#E8F5EF]"
              title="Copy selected header monitoring location"
            >
              Use Active ({headerLocation.name})
            </button>
          )}
          <button
            type="button"
            onClick={() => onToggleMapPick(isPickingThis ? null : kind)}
            className={`liquid-glass-pill inline-flex items-center gap-1 px-2 py-1 text-[11px] font-semibold ${
              isPickingThis ? "border-[#F4B942] bg-[#F4B942]/15 text-[#F4B942]" : "text-[#36BFC4]"
            }`}
          >
            <MapPin className="h-3 w-3" />
            {isPickingThis ? "Click Map..." : "Pick on Map"}
          </button>
          <button
            type="button"
            onClick={() => setManualOpen((v) => !v)}
            className="liquid-glass-pill px-2 py-1 text-[11px] font-medium text-[#91AAA0] hover:text-[#E8F5EF]"
          >
            {manualOpen ? "Hide Coords" : "Coords"}
          </button>
        </div>
      </div>

      {/* Autocomplete Input */}
      <div className="relative">
        <Search className="pointer-events-none absolute left-3 top-1/2 -translate-y-1/2 h-4 w-4 text-[#91AAA0]" />
        <input
          type="text"
          value={searchText}
          onFocus={() => setDropdownOpen(true)}
          onChange={(e) => {
            setSearchText(e.target.value);
            setDropdownOpen(true);
          }}
          placeholder={
            kind === "origin"
              ? "Search starting city, landmark, or address..."
              : "Search destination city, landmark, or address..."
          }
          className="w-full rounded-xl border border-emerald-500/20 bg-[#071512]/90 pl-9 pr-8 py-2.5 text-xs sm:text-sm text-[#E8F5EF] placeholder:text-[#91AAA0]/70 focus:border-[#18C995] focus:outline-none"
        />
        {searchText && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={() => {
              skipNextSearchRef.current = true;
              setSearchText("");
              setSuggestions([]);
            }}
            className="absolute right-2.5 top-1/2 -translate-y-1/2 text-[#91AAA0] hover:text-[#E8F5EF]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}

        {/* Suggestions Dropdown */}
        {dropdownOpen && (searching || suggestions.length > 0 || searchError) && (
          <div className="absolute left-0 right-0 top-full mt-1.5 z-30 rounded-xl border border-emerald-500/25 bg-[#0A1A16] shadow-2xl max-h-60 overflow-y-auto divide-y divide-emerald-500/10">
            {searching && (
              <div className="px-3 py-2.5 text-xs text-[#91AAA0]">Searching places...</div>
            )}
            {!searching && searchError && (
              <div className="px-3 py-2.5 text-xs text-[#F4B942]">{searchError}</div>
            )}
            {!searching &&
              suggestions.map((item, idx) => (
                <button
                  key={`${item.latitude}-${item.longitude}-${idx}`}
                  type="button"
                  onClick={() => handleSelectSuggestion(item)}
                  className="w-full px-3 py-2 text-left hover:bg-[#18C995]/10 transition flex items-start justify-between gap-2"
                >
                  <div className="min-w-0">
                    <div className="text-xs font-semibold text-[#E8F5EF] truncate">
                      {item.name}
                    </div>
                    <div className="text-[11px] text-[#91AAA0] truncate">
                      {item.display_name}
                    </div>
                  </div>
                  <span className="shrink-0 font-mono text-[10px] text-[#36BFC4]">
                    {Number(item.latitude).toFixed(3)}, {Number(item.longitude).toFixed(3)}
                  </span>
                </button>
              ))}
          </div>
        )}
      </div>

      {/* Quick Preset Cities Strip */}
      <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
        <div className="font-mono text-[#91AAA0]">
          {value?.latitude != null && value?.longitude != null
            ? `${Number(value.latitude).toFixed(4)}°, ${Number(value.longitude).toFixed(4)}°`
            : "Coordinates not set"}
          {value?.accuracyMeters ? ` • GPS ±${value.accuracyMeters}m` : ""}
        </div>
        <div className="flex flex-wrap items-center gap-1">
          {PRESET_LOCATIONS.slice(0, 4).map((preset) => (
            <button
              key={preset.name}
              type="button"
              onClick={() => {
                skipNextSearchRef.current = true;
                setSearchText(preset.displayName);
                setDropdownOpen(false);
                onSelectPoint({
                  name: preset.displayName,
                  latitude: preset.latitude,
                  longitude: preset.longitude,
                  source: "manual_search",
                });
              }}
              className="rounded-md border border-emerald-500/15 bg-[#071512]/70 px-1.5 py-0.5 text-[10px] text-[#91AAA0] hover:text-[#E8F5EF] hover:border-[#18C995]/35"
            >
              {preset.name}
            </button>
          ))}
        </div>
      </div>

      {gpsError && (
        <div className="rounded-xl border border-[#F4B942]/35 bg-[#F4B942]/10 px-3 py-2 text-[11px] text-[#F4B942]">
          {gpsError}
        </div>
      )}

      {manualOpen && (
        <div className="grid grid-cols-1 sm:grid-cols-3 gap-2 pt-1.5 border-t border-emerald-500/15">
          <div>
            <label className="block text-[10px] uppercase tracking-wider text-[#91AAA0] mb-1">
              Latitude
            </label>
            <input
              type="number"
              step="any"
              value={latInput}
              onChange={(e) => setLatInput(e.target.value)}
              placeholder="e.g. 12.9716"
              className="w-full rounded-lg border border-emerald-500/20 bg-[#071512] px-2.5 py-1.5 font-mono text-xs text-[#E8F5EF] focus:border-[#18C995] focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[10px] uppercase tracking-wider text-[#91AAA0] mb-1">
              Longitude
            </label>
            <input
              type="number"
              step="any"
              value={lonInput}
              onChange={(e) => setLonInput(e.target.value)}
              placeholder="e.g. 77.5946"
              className="w-full rounded-lg border border-emerald-500/20 bg-[#071512] px-2.5 py-1.5 font-mono text-xs text-[#E8F5EF] focus:border-[#18C995] focus:outline-none"
            />
          </div>
          <div className="flex items-end">
            <button
              type="button"
              onClick={handleApplyManualCoords}
              className="w-full rounded-lg bg-[#18C995] px-3 py-1.5 text-xs font-bold text-[#071512] hover:brightness-110"
            >
              Set Coords
            </button>
          </div>
        </div>
      )}
    </div>
  );
}

function isValidCoordPoint(pt) {
  if (!pt) return false;
  if (
    pt.latitude === null ||
    pt.latitude === undefined ||
    pt.latitude === "" ||
    pt.longitude === null ||
    pt.longitude === undefined ||
    pt.longitude === ""
  ) {
    return false;
  }
  const lat = Number(pt.latitude);
  const lon = Number(pt.longitude);
  return Number.isFinite(lat) && Number.isFinite(lon) && lat >= -90 && lat <= 90 && lon >= -180 && lon <= 180;
}

export default function TravelRiskPage({
  location,
  theme = "dark",
  notify,
}) {
  const [origin, setOrigin] = useState(() => ({
    name: location?.displayName || location?.name || "Bengaluru",
    latitude: location?.latitude ?? 12.9716,
    longitude: location?.longitude ?? 77.5946,
    source: location?.source || "manual_search",
    accuracyMeters: location?.accuracyMeters || null,
  }));

  const [destination, setDestination] = useState({
    name: "",
    latitude: null,
    longitude: null,
    source: "manual_search",
  });

  const [travelMode, setTravelMode] = useState("driving");
  const [sampleIntervalKm, setSampleIntervalKm] = useState(2);
  const [departureLocal, setDepartureLocal] = useState("");
  const [pickTarget, setPickTarget] = useState(null);

  const [analysis, setAnalysis] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [selectedRouteIdx, setSelectedRouteIdx] = useState(0);
  const [fitVersion, setFitVersion] = useState(1);
  const [detailsPanelOpen, setDetailsPanelOpen] = useState(true);
  const [focusPoint, setFocusPoint] = useState(null);
  const [isFullscreenNav, setIsFullscreenNav] = useState(false);
  const [activeStepIdx, setActiveStepIdx] = useState(0);
  const [liveGps, setLiveGps] = useState(null);
  const [gpsWatchActive, setGpsWatchActive] = useState(false);

  const [visibleLayers, setVisibleLayers] = useState({
    segments: true,
    samples: true,
    stations: true,
    firms: true,
    alternatives: true,
  });

  const abortRef = useRef(null);
  const reqSeqRef = useRef(0);
  const hasAnalyzedRef = useRef(false);
  const mapInstanceRef = useRef(null);
  const fullscreenHostRef = useRef(null);
  const gpsWatchIdRef = useRef(null);
  const wasNativeFullscreenRef = useRef(false);

  const stopGpsWatch = useCallback(() => {
    if (gpsWatchIdRef.current !== null && typeof navigator !== "undefined" && navigator.geolocation) {
      navigator.geolocation.clearWatch(gpsWatchIdRef.current);
      gpsWatchIdRef.current = null;
    }
    setGpsWatchActive(false);
  }, []);

  const startGpsWatch = useCallback(() => {
    if (typeof window !== "undefined" && window.isSecureContext === false) {
      if (notify) notify("Live GPS tracking requires HTTPS or localhost.", "error");
      return;
    }
    if (typeof navigator === "undefined" || !navigator.geolocation) {
      if (notify) notify("Browser geolocation is not supported on this device.", "error");
      return;
    }
    if (gpsWatchIdRef.current !== null) {
      navigator.geolocation.clearWatch(gpsWatchIdRef.current);
    }
    setGpsWatchActive(true);
    gpsWatchIdRef.current = navigator.geolocation.watchPosition(
      (pos) => {
        setLiveGps({
          latitude: Number(pos.coords.latitude.toFixed(5)),
          longitude: Number(pos.coords.longitude.toFixed(5)),
          accuracyMeters: Number.isFinite(pos.coords.accuracy)
            ? Math.round(pos.coords.accuracy)
            : null,
          updatedAt: new Date().toISOString(),
        });
      },
      (err) => {
        setGpsWatchActive(false);
        if (err.code === 1 && notify) {
          notify("Live GPS permission denied. Showing route anchored on Start Point.", "error");
        }
      },
      { enableHighAccuracy: true, timeout: 10000, maximumAge: 5000 }
    );
  }, [notify]);

  const handleExitFullscreenNav = useCallback(async () => {
    wasNativeFullscreenRef.current = false;
    setIsFullscreenNav(false);
    stopGpsWatch();
    try {
      if (typeof document !== "undefined" && document.fullscreenElement) {
        await document.exitFullscreen();
      }
    } catch {
      // fallback CSS fullscreen already cleared
    }
  }, [stopGpsWatch]);

  useEffect(() => {
    if (!isFullscreenNav) return undefined;
    const onKeyDown = (e) => {
      if (e.key === "Escape") {
        handleExitFullscreenNav();
      }
    };
    const onFsChange = () => {
      if (typeof document !== "undefined" && !document.fullscreenElement && wasNativeFullscreenRef.current) {
        wasNativeFullscreenRef.current = false;
        setIsFullscreenNav(false);
        stopGpsWatch();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    document.addEventListener("fullscreenchange", onFsChange);
    return () => {
      window.removeEventListener("keydown", onKeyDown);
      document.removeEventListener("fullscreenchange", onFsChange);
    };
  }, [isFullscreenNav, handleExitFullscreenNav, stopGpsWatch]);

  useEffect(() => () => stopGpsWatch(), [stopGpsWatch]);

  const runAnalysis = useCallback(
    async ({
      orig = origin,
      dest = destination,
      tMode = travelMode,
      interval = sampleIntervalKm,
      depLocal = departureLocal,
      forceRefresh = false,
    } = {}) => {
      if (!isValidCoordPoint(orig) || !isValidCoordPoint(dest)) {
        setError("Provide valid coordinates for both starting location and destination.");
        return;
      }

      if (abortRef.current) abortRef.current.abort();
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      abortRef.current = ctrl;
      const mySeq = ++reqSeqRef.current;
      hasAnalyzedRef.current = true;

      setLoading(true);
      setError(null);
      setSelectedRouteIdx(0);

      let depIso = undefined;
      if (depLocal) {
        const dt = new Date(depLocal);
        if (!Number.isNaN(dt.getTime())) {
          depIso = dt.toISOString();
        }
      }

      try {
        const res = await api.analyzeTravelRisk(
          {
            origin_lat: Number(orig.latitude),
            origin_lon: Number(orig.longitude),
            origin_name: orig.name,
            dest_lat: Number(dest.latitude),
            dest_lon: Number(dest.longitude),
            dest_name: dest.name,
            travel_mode: tMode,
            departure_time: depIso,
            sample_interval_km: Number(interval) || 2,
            corridor_buffer_km: 15,
            include_alternatives: true,
            firms_days: 2,
            force_refresh: forceRefresh,
          },
          ctrl ? { signal: ctrl.signal } : {}
        );
        if (ctrl?.signal?.aborted || mySeq !== reqSeqRef.current) return;
        setAnalysis(res);
        setSelectedRouteIdx(0);
        setFitVersion((v) => v + 1);
      } catch (err) {
        if (err?.name === "AbortError" || ctrl?.signal?.aborted || mySeq !== reqSeqRef.current) {
          return;
        }
        setAnalysis(null);
        setError(err.message || "Unable to analyze journey conditions.");
      } finally {
        if (!ctrl?.signal?.aborted && mySeq === reqSeqRef.current) {
          setLoading(false);
        }
      }
    },
    [origin, destination, travelMode, sampleIntervalKm, departureLocal]
  );

  // Immediately clear stale trip analysis whenever origin, destination, or travel mode changes
  const invalidateAndMaybeRefresh = useCallback(
    (nextOrigin, nextDest, nextMode = travelMode, nextInterval = sampleIntervalKm, nextDep = departureLocal) => {
      if (abortRef.current) abortRef.current.abort();
      reqSeqRef.current += 1;
      setAnalysis(null);
      setError(null);
      setSelectedRouteIdx(0);
      setFocusPoint(null);
      setFitVersion((v) => v + 1);
      if (hasAnalyzedRef.current && isValidCoordPoint(nextOrigin) && isValidCoordPoint(nextDest)) {
        runAnalysis({
          orig: nextOrigin,
          dest: nextDest,
          tMode: nextMode,
          interval: nextInterval,
          depLocal: nextDep,
        });
      }
    },
    [travelMode, sampleIntervalKm, departureLocal, runAnalysis]
  );

  const handleSelectOrigin = (pt) => {
    setOrigin(pt);
    invalidateAndMaybeRefresh(pt, destination);
  };

  const handleSelectDestination = (pt) => {
    setDestination(pt);
    invalidateAndMaybeRefresh(origin, pt);
  };

  const handleSwapEndpoints = () => {
    const nextO = { ...destination };
    const nextD = { ...origin };
    setOrigin(nextO);
    setDestination(nextD);
    invalidateAndMaybeRefresh(nextO, nextD);
  };

  const handleSelectMode = (nextMode) => {
    setTravelMode(nextMode);
    invalidateAndMaybeRefresh(origin, destination, nextMode);
  };

  const handleStartFullscreenNav = async () => {
    if (!isValidCoordPoint(origin) || !isValidCoordPoint(destination)) {
      const msg = "Select both a Start Point and Destination before tapping Start.";
      setError(msg);
      if (notify) notify(msg, "error");
      return;
    }

    setActiveStepIdx(0);
    setIsFullscreenNav(true);
    setFitVersion((v) => v + 1);

    try {
      if (fullscreenHostRef.current?.requestFullscreen && !document.fullscreenElement) {
        await fullscreenHostRef.current.requestFullscreen();
        wasNativeFullscreenRef.current = true;
      }
    } catch {
      wasNativeFullscreenRef.current = false;
      // Browser/iframe fullscreen declined; fixed inset-0 overlay remains active seamlessly
    }

    setTimeout(() => setFitVersion((v) => v + 1), 180);

    if (origin.source === "current_gps") {
      startGpsWatch();
    }

    if (!activeRoute && !loading) {
      await runAnalysis({ forceRefresh: false });
    }
  };

  const handleMapClickPick = async (targetKind, lat, lon) => {
    const rLat = Number(lat.toFixed(5));
    const rLon = Number(lon.toFixed(5));
    let lbl = `Map Pin (${rLat.toFixed(3)}, ${rLon.toFixed(3)})`;
    try {
      const rev = await api.reverseGeocode(rLat, rLon);
      if (rev?.display_name || rev?.name) lbl = rev.display_name || rev.name;
    } catch {
      // keep coord fallback
    }
    const point = { name: lbl, latitude: rLat, longitude: rLon, source: "map_selection" };
    setPickTarget(null);
    if (targetKind === "origin") {
      handleSelectOrigin(point);
      if (notify) notify(`Origin updated from map: ${lbl}`);
    } else {
      handleSelectDestination(point);
      if (notify) notify(`Destination updated from map: ${lbl}`);
    }
  };

  useEffect(() => () => abortRef.current?.abort(), []);

  const routes = analysis?.routes || [];
  const activeRoute = routes[selectedRouteIdx] || routes[0] || null;
  const assessment = activeRoute?.assessment || null;
  const routeComparison = analysis?.route_comparison || null;
  const avgExp = assessment?.average_exposure || null;
  const peakSec = assessment?.peak_section || null;
  const weatherSum = assessment?.weather_summary || null;
  const stationsInfo = analysis?.nearby_stations || null;
  const firmsInfo = analysis?.firms_anomalies || null;
  const confidence = assessment?.data_confidence || null;
  const corridorPoints = activeRoute?.corridor_points || [];
  const routeSegments = activeRoute?.route_segments || [];
  const routeSteps = activeRoute?.steps || [];

  const activeStep = routeSteps[activeStepIdx] || routeSteps[0] || null;

  // Nearest corridor section telemetry anchored to Live GPS (if tracking) or Start Point
  const nearestSectionContext = useMemo(() => {
    if (!corridorPoints.length) return null;
    const refLat =
      liveGps?.latitude ?? (isValidCoordPoint(origin) ? Number(origin.latitude) : null);
    const refLon =
      liveGps?.longitude ?? (isValidCoordPoint(origin) ? Number(origin.longitude) : null);
    if (refLat === null || refLon === null) return corridorPoints[0];

    let bestPt = corridorPoints[0];
    let bestDist = Infinity;
    for (const pt of corridorPoints) {
      const d = haversineDistKm(refLat, refLon, pt.latitude, pt.longitude);
      if (d < bestDist) {
        bestDist = d;
        bestPt = pt;
      }
    }
    return {
      ...bestPt,
      distance_from_user_km: Number(bestDist.toFixed(2)),
      reference_label: liveGps ? "Live GPS Position" : "Start Point (A)",
    };
  }, [corridorPoints, liveGps, origin]);

  const boundsCoords = useMemo(() => {
    if (activeRoute?.geometry?.length) return activeRoute.geometry;
    const pts = [];
    if (isValidCoordPoint(origin)) {
      pts.push([Number(origin.latitude), Number(origin.longitude)]);
    }
    if (isValidCoordPoint(destination)) {
      pts.push([Number(destination.latitude), Number(destination.longitude)]);
    }
    return pts;
  }, [activeRoute, origin, destination]);

  const profileChartData = useMemo(
    () =>
      corridorPoints.map((pt) => ({
        distanceLabel: `${pt.distance_km} km`,
        distance_km: pt.distance_km,
        pm25: pt.pm25,
        pm10: pt.pm10,
        us_aqi: pt.us_aqi,
        temp: pt.temperature_c,
      })),
    [corridorPoints]
  );

  const toggleLayer = (key) => {
    setVisibleLayers((prev) => ({ ...prev, [key]: !prev[key] }));
  };

  const pollutantRows = useMemo(() => {
    if (!avgExp) return [];
    const peaks = assessment?.pollutant_peaks || {};
    const peakTs = peakSec?.aq_timestamp;
    const obsType = formatObservationType(
      peakSec?.observation_type || avgExp.observation_type || "modeled_analysis"
    );
    return [
      {
        key: "PM2.5",
        avg: avgExp.pm25,
        peak: peaks.pm25,
        unit: "µg/m³",
        source: "Open-Meteo CAMS Modeled",
        obsLabel: obsType.label,
        timestamp: peakTs,
      },
      {
        key: "PM10",
        avg: avgExp.pm10,
        peak: peaks.pm10,
        unit: "µg/m³",
        source: "Open-Meteo CAMS Modeled",
        obsLabel: obsType.label,
        timestamp: peakTs,
      },
      {
        key: "NO2",
        avg: avgExp.no2,
        peak: peaks.no2,
        unit: "µg/m³",
        source: "Open-Meteo CAMS Modeled",
        obsLabel: obsType.label,
        timestamp: peakTs,
      },
      {
        key: "SO2",
        avg: avgExp.so2,
        peak: peaks.so2,
        unit: "µg/m³",
        source: "Open-Meteo CAMS Modeled",
        obsLabel: obsType.label,
        timestamp: peakTs,
      },
      {
        key: "O3",
        avg: avgExp.o3,
        peak: peaks.o3,
        unit: "µg/m³",
        source: "Open-Meteo CAMS Modeled",
        obsLabel: obsType.label,
        timestamp: peakTs,
      },
    ];
  }, [avgExp, assessment, peakSec]);

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header Controls Card */}
      <SectionCard
        icon={Route}
        title="Pollution Before You Go — Travel Risk Checker"
        subtitle="Evaluate real route geometry, modeled air-quality exposure, nearby monitoring stations, weather conditions, and NASA FIRMS thermal anomalies before starting a trip."
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={handleSwapEndpoints}
              className="liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-[#36BFC4]"
            >
              <ArrowLeftRight className="h-3.5 w-3.5" />
              Swap A ↔ B
            </button>
          </div>
        }
      >
        <div className="space-y-4">
          {/* Origin & Destination Inputs */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-4">
            <CorridorEndpointInput
              kind="origin"
              title="Start Point (Point A)"
              accentHex="#18C995"
              value={origin}
              onSelectPoint={handleSelectOrigin}
              allowGps={true}
              headerLocation={location}
              pickTarget={pickTarget}
              onToggleMapPick={setPickTarget}
              notify={notify}
            />
            <CorridorEndpointInput
              kind="destination"
              title="Destination (Point B)"
              accentHex="#36BFC4"
              value={destination}
              onSelectPoint={handleSelectDestination}
              allowGps={false}
              pickTarget={pickTarget}
              onToggleMapPick={setPickTarget}
              notify={notify}
            />
          </div>

          {/* Mode, Departure Time, Sample Interval & Analyze Action */}
          <div className="flex flex-wrap items-end justify-between gap-4 pt-2 border-t border-emerald-500/15">
            <div className="space-y-1.5">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-[#91AAA0]">
                Travel Mode
              </div>
              <LiquidToggle
                ariaLabel="Select travel mode"
                options={TRAVEL_MODES}
                value={travelMode}
                onChange={handleSelectMode}
                size="sm"
              />
            </div>

            <div className="flex flex-wrap items-end gap-3">
              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#91AAA0] mb-1">
                  Departure (Optional)
                </label>
                <div className="flex items-center gap-1.5">
                  <input
                    type="datetime-local"
                    value={departureLocal}
                    onChange={(e) => {
                      const val = e.target.value;
                      setDepartureLocal(val);
                      invalidateAndMaybeRefresh(origin, destination, travelMode, sampleIntervalKm, val);
                    }}
                    className="rounded-xl border border-emerald-500/20 bg-[#071512]/90 px-3 py-1.5 text-xs text-[#E8F5EF] focus:border-[#18C995] focus:outline-none"
                  />
                  {departureLocal && (
                    <button
                      type="button"
                      onClick={() => {
                        setDepartureLocal("");
                        invalidateAndMaybeRefresh(origin, destination, travelMode, sampleIntervalKm, "");
                      }}
                      className="rounded-lg border border-emerald-500/20 px-2 py-1.5 text-[11px] text-[#91AAA0] hover:text-[#E8F5EF]"
                    >
                      Now
                    </button>
                  )}
                </div>
              </div>

              <div>
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-[#91AAA0] mb-1">
                  Sample Spacing
                </label>
                <select
                  value={sampleIntervalKm}
                  onChange={(e) => {
                    const nextInt = Number(e.target.value);
                    setSampleIntervalKm(nextInt);
                    invalidateAndMaybeRefresh(origin, destination, travelMode, nextInt, departureLocal);
                  }}
                  className="rounded-xl border border-emerald-500/20 bg-[#071512]/90 px-3 py-1.5 text-xs text-[#E8F5EF] focus:border-[#18C995] focus:outline-none"
                >
                  {SAMPLE_INTERVAL_OPTIONS.map((km) => (
                    <option key={km} value={km} className="bg-[#0A1A16]">
                      Every {km} km
                    </option>
                  ))}
                </select>
              </div>

              <div className="flex flex-wrap items-center gap-2">
                <button
                  type="button"
                  onClick={() => runAnalysis({ forceRefresh: true })}
                  disabled={loading || !isValidCoordPoint(origin) || !isValidCoordPoint(destination)}
                  className="inline-flex items-center gap-2 rounded-xl border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-4 py-2.5 text-xs sm:text-sm font-bold text-[#36BFC4] hover:bg-[#36BFC4]/25 transition disabled:opacity-55"
                >
                  <Navigation className={`h-4 w-4 ${loading ? "animate-spin" : ""}`} />
                  {loading ? "Finding Route & Analyzing..." : "Find Route & Check Pollution"}
                </button>
                <button
                  type="button"
                  onClick={handleStartFullscreenNav}
                  disabled={!isValidCoordPoint(origin) || !isValidCoordPoint(destination)}
                  className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-[#18C995] to-[#36BFC4] px-5 py-2.5 text-xs sm:text-sm font-bold text-[#071512] shadow-glow-emerald hover:brightness-110 transition disabled:opacity-55"
                >
                  <Play className="h-4 w-4 fill-current" />
                  Start
                </button>
              </div>
            </div>
          </div>

          {pickTarget && (
            <div className="rounded-xl border border-[#F4B942]/40 bg-[#F4B942]/10 px-3.5 py-2 text-xs text-[#F4B942] flex items-center justify-between gap-2">
              <span>
                Click anywhere on the route map below to place{" "}
                <strong>{pickTarget === "origin" ? "Starting Point (A)" : "Destination (B)"}</strong>.
              </span>
              <button
                type="button"
                onClick={() => setPickTarget(null)}
                className="font-bold underline"
              >
                Cancel
              </button>
            </div>
          )}
        </div>
      </SectionCard>

      {/* Full-Width Interactive Route Map + Collapsible Route Details & Directions Panel */}
      <SectionCard
        icon={Layers}
        title={
          activeRoute
            ? `Interactive Route Map — ${analysis.origin.name} → ${analysis.destination.name}`
            : "Interactive Route Corridor Map"
        }
        subtitle={
          activeRoute
            ? `${activeRoute.distance_km} km • ~${activeRoute.duration_min} min (${analysis.travel_mode_label}) via ${analysis.routing_provider}${analysis.cached ? " (Cached)" : ""}`
            : "Choose Starting Location & Destination above or pick points on the map, then click Find Route & Check Pollution."
        }
        action={
          <div className="flex flex-wrap items-center gap-1.5">
            {[
              { id: "segments", label: "Color Route" },
              { id: "samples", label: "Waypoints" },
              { id: "stations", label: `Stations (${stationsInfo?.count ?? 0})` },
              { id: "firms", label: `NASA FIRMS (${firmsInfo?.count ?? 0})` },
              { id: "alternatives", label: `Alternatives (${(analysis?.alternatives || []).length})` },
            ].map((lyr) => {
              const on = visibleLayers[lyr.id];
              return (
                <button
                  key={lyr.id}
                  type="button"
                  onClick={() => toggleLayer(lyr.id)}
                  className={`rounded-lg border px-2.5 py-1 text-[11px] font-medium transition ${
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
            <button
              type="button"
              onClick={handleStartFullscreenNav}
              disabled={!isValidCoordPoint(origin) || !isValidCoordPoint(destination)}
              className="inline-flex items-center gap-1 rounded-lg bg-gradient-to-r from-[#18C995] to-[#36BFC4] px-3 py-1 text-[11px] font-bold text-[#071512] hover:brightness-110 disabled:opacity-50"
            >
              <Play className="h-3 w-3 fill-current" />
              Start Full Screen
            </button>
            <button
              type="button"
              onClick={() => setDetailsPanelOpen((v) => !v)}
              className="inline-flex items-center gap-1 rounded-lg border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-2.5 py-1 text-[11px] font-semibold text-[#36BFC4]"
            >
              {detailsPanelOpen ? (
                <>
                  <PanelRightClose className="h-3.5 w-3.5" />
                  Hide Route Panel
                </>
              ) : (
                <>
                  <PanelRightOpen className="h-3.5 w-3.5" />
                  Route Details
                </>
              )}
            </button>
          </div>
        }
      >
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4 items-start">
          {/* Interactive Map Area (Seamless Switch to Full-Screen Route & Live Risk HUD) */}
          <div
            ref={fullscreenHostRef}
            className={
              isFullscreenNav
                ? `fixed inset-0 z-[120] h-screen w-screen flex flex-col ${
                    theme === "light" ? "bg-[#F1F7F4]" : "bg-[#071512]"
                  }`
                : detailsPanelOpen
                ? "xl:col-span-8 relative"
                : "xl:col-span-12 relative"
            }
          >
            <div
              className={`relative w-full overflow-hidden ${
                isFullscreenNav
                  ? "h-full w-full flex-1"
                  : "h-[500px] sm:h-[560px] xl:h-[620px] rounded-xl border border-emerald-500/20"
              } ${pickTarget ? "cursor-crosshair" : ""}`}
            >
              {/* Full-Screen Mode Top HUD Overlay */}
              {isFullscreenNav && (
                <div className="pointer-events-none absolute top-3 inset-x-3 z-[450] flex flex-wrap items-start justify-between gap-2.5 pr-12">
                  <div className="pointer-events-auto liquid-glass-card rounded-2xl border border-emerald-500/30 px-4 py-2.5 shadow-2xl max-w-2xl">
                    <div className="flex flex-wrap items-center gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs font-bold text-[#18C995]">
                        <Play className="h-3.5 w-3.5 fill-current" />
                        ACTIVE ROUTE &amp; RISK VIEW
                      </span>
                      {assessment && <RiskBadge level={assessment.exposure_category} />}
                      {activeRoute && (
                        <span className="font-mono text-xs text-[#E8F5EF]">
                          {activeRoute.distance_km} km • {activeRoute.duration_min} min ({analysis?.travel_mode_label})
                        </span>
                      )}
                    </div>
                    <div className="mt-1 text-xs text-[#91AAA0] truncate">
                      <strong className="text-[#E8F5EF]">{origin.name}</strong> →{" "}
                      <strong className="text-[#E8F5EF]">{destination.name}</strong>
                    </div>
                  </div>

                  <div className="pointer-events-auto flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      onClick={() => (gpsWatchActive ? stopGpsWatch() : startGpsWatch())}
                      className={`liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-2 text-xs font-semibold ${
                        gpsWatchActive
                          ? "border-[#18C995] bg-[#18C995]/20 text-[#18C995]"
                          : "text-[#36BFC4]"
                      }`}
                    >
                      <Crosshair className={`h-3.5 w-3.5 ${gpsWatchActive ? "animate-pulse" : ""}`} />
                      {gpsWatchActive ? "Live GPS Active" : "Track Live GPS"}
                    </button>
                    <button
                      type="button"
                      onClick={handleExitFullscreenNav}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-[#F06464]/45 bg-[#071512]/90 px-3.5 py-2 text-xs font-bold text-[#F06464] hover:bg-[#F06464]/15 shadow-lg"
                    >
                      <Minimize2 className="h-3.5 w-3.5" />
                      Exit Full Screen
                    </button>
                  </div>
                </div>
              )}

              {/* Floating Zoom & Route Fit Controls */}
              <div className="absolute top-3 right-3 z-[460] flex flex-col gap-1.5">
                <button
                  type="button"
                  title="Zoom In"
                  onClick={() => mapInstanceRef.current?.zoomIn()}
                  className="liquid-glass-pill flex h-8 w-8 items-center justify-center rounded-lg text-[#E8F5EF] hover:border-[#18C995]"
                >
                  <Plus className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  title="Zoom Out"
                  onClick={() => mapInstanceRef.current?.zoomOut()}
                  className="liquid-glass-pill flex h-8 w-8 items-center justify-center rounded-lg text-[#E8F5EF] hover:border-[#18C995]"
                >
                  <Minus className="h-4 w-4" />
                </button>
                <button
                  type="button"
                  title="Fit Route Bounds"
                  onClick={() => setFitVersion((v) => v + 1)}
                  className="liquid-glass-pill flex h-8 w-8 items-center justify-center rounded-lg text-[#36BFC4] hover:border-[#36BFC4]"
                >
                  <Maximize2 className="h-3.5 w-3.5" />
                </button>
              </div>

              <MapContainer
                center={[
                  Number.isFinite(Number(origin.latitude)) ? Number(origin.latitude) : 12.9716,
                  Number.isFinite(Number(origin.longitude)) ? Number(origin.longitude) : 77.5946,
                ]}
                zoom={11}
                scrollWheelZoom={true}
                zoomControl={true}
                style={{ height: "100%", width: "100%" }}
                className="h-full w-full"
              >
                <RouteMapController
                  boundsCoords={boundsCoords}
                  fitVersion={fitVersion}
                  resizeTrigger={`${detailsPanelOpen}-${isFullscreenNav}`}
                  focusPoint={focusPoint}
                  mapRef={mapInstanceRef}
                />
                <RouteMapClickListener pickTarget={pickTarget} onPickCoord={handleMapClickPick} />
                <TileLayer
                  key={theme}
                  className={theme === "dark" ? "ecopulse-dark-tiles" : ""}
                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />

                {/* Unselected Alternative Polylines (Clickable to Switch Route) */}
                {visibleLayers.alternatives &&
                  routes.map((rt, idx) => {
                    if (idx === selectedRouteIdx || !rt.geometry?.length) return null;
                    const isLower =
                      routeComparison?.lower_exposure_supported &&
                      routeComparison?.lower_exposure_route_index === rt.route_index;
                    return (
                      <Polyline
                        key={`alt-line-${idx}`}
                        positions={rt.geometry}
                        pathOptions={{
                          color: isLower ? "#18C995" : "#94a3b8",
                          weight: isLower ? 4.5 : 4,
                          opacity: isLower ? 0.72 : 0.52,
                          dashArray: "7 7",
                        }}
                        eventHandlers={{
                          click: () => setSelectedRouteIdx(idx),
                        }}
                      >
                        <Popup maxWidth={250}>
                          <div className="space-y-1 text-xs">
                            <div className="font-bold text-[#E8F5EF]">{rt.label}</div>
                            <div className="font-mono text-[11px] text-[#91AAA0]">
                              {rt.distance_km} km • {rt.duration_min} min
                            </div>
                            <div className="text-[11px] text-[#36BFC4]">
                              Click route or card below to inspect pollution segments.
                            </div>
                          </div>
                        </Popup>
                      </Polyline>
                    );
                  })}

                {/* Highlighted Selected Route — Color-Coded by Documented US EPA AQI Tiers */}
                {activeRoute?.geometry?.length >= 2 && (
                  <Polyline
                    positions={activeRoute.geometry}
                    pathOptions={{ color: "#071512", weight: 9.5, opacity: 0.72 }}
                  />
                )}

                {visibleLayers.segments && routeSegments.length > 0 ? (
                  routeSegments.map((seg) => {
                    const segObs = formatObservationType(seg.observation_type);
                    return (
                      <Polyline
                        key={`route-seg-${selectedRouteIdx}-${seg.segment_index}`}
                        positions={seg.coords}
                        pathOptions={{
                          color: seg.color_hex || "#94a3b8",
                          weight: 5.5,
                          opacity: 0.96,
                        }}
                      >
                        <Popup maxWidth={290}>
                          <div className="space-y-1.5 text-xs min-w-[230px]">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-bold text-[#E8F5EF]">{seg.label}</span>
                              <span
                                className={`rounded-full border px-2 py-0.5 text-[10px] ${segObs.badgeClass}`}
                              >
                                {segObs.label}
                              </span>
                            </div>
                            <div
                              className="rounded-md px-2 py-1 text-[11px] font-semibold"
                              style={{
                                backgroundColor: `${seg.color_hex}22`,
                                color: seg.color_hex,
                                border: `1px solid ${seg.color_hex}55`,
                              }}
                            >
                              {seg.risk_label} ({seg.aqi_range})
                            </div>
                            <div className="grid grid-cols-2 gap-1 font-mono text-[11px]">
                              <div>
                                US AQI:{" "}
                                <strong>{seg.us_aqi !== null ? seg.us_aqi : "Unavailable"}</strong>
                              </div>
                              <div>
                                PM2.5:{" "}
                                <strong>{seg.pm25 !== null ? `${seg.pm25} µg/m³` : "Unavailable"}</strong>
                              </div>
                              <div>
                                PM10:{" "}
                                <strong>{seg.pm10 !== null ? `${seg.pm10} µg/m³` : "Unavailable"}</strong>
                              </div>
                              <div>
                                NO2:{" "}
                                <strong>{seg.no2 !== null ? `${seg.no2} µg/m³` : "Unavailable"}</strong>
                              </div>
                            </div>
                            <div className="text-[10px] text-[#91AAA0]">
                              {seg.aq_source} • {formatTimestamp(seg.aq_timestamp)}
                            </div>
                          </div>
                        </Popup>
                      </Polyline>
                    );
                  })
                ) : activeRoute?.geometry?.length >= 2 ? (
                  <Polyline
                    positions={activeRoute.geometry}
                    pathOptions={{ color: "#94a3b8", weight: 5, opacity: 0.9 }}
                  />
                ) : null}

                {/* Origin & Destination Markers */}
                {isValidCoordPoint(origin) && (
                  <Marker
                    position={[Number(origin.latitude), Number(origin.longitude)]}
                    icon={createEndpointIcon("origin")}
                  >
                    <Popup maxWidth={250}>
                      <div className="space-y-1 text-xs">
                        <div className="font-bold text-[#18C995]">Starting Location (A)</div>
                        <div className="font-semibold text-[#E8F5EF]">{origin.name}</div>
                        <div className="font-mono text-[10px] text-[#91AAA0]">
                          {Number(origin.latitude).toFixed(4)}°, {Number(origin.longitude).toFixed(4)}°
                        </div>
                      </div>
                    </Popup>
                  </Marker>
                )}

                {isValidCoordPoint(destination) && (
                  <Marker
                    position={[Number(destination.latitude), Number(destination.longitude)]}
                    icon={createEndpointIcon("destination")}
                  >
                    <Popup maxWidth={250}>
                      <div className="space-y-1 text-xs">
                        <div className="font-bold text-[#36BFC4]">Destination (B)</div>
                        <div className="font-semibold text-[#E8F5EF]">{destination.name}</div>
                        <div className="font-mono text-[10px] text-[#91AAA0]">
                          {Number(destination.latitude).toFixed(4)}°, {Number(destination.longitude).toFixed(4)}°
                        </div>
                      </div>
                    </Popup>
                  </Marker>
                )}

                {/* Corridor Sample & Hotspot Points (Consistent EPA Colors; Grey if Unavailable) */}
                {visibleLayers.samples &&
                  corridorPoints.map((pt) => {
                    const isPeak =
                      peakSec && peakSec.distance_km === pt.distance_km && peakSec.latitude === pt.latitude;
                    const tier = classifyRouteAqiTier(pt.us_aqi);
                    const fillHex = pt.color_hex || tier.colorHex;
                    const obsMeta = formatObservationType(pt.observation_type);
                    return (
                      <CircleMarker
                        key={`corridor-pt-${pt.sample_index}`}
                        center={[pt.latitude, pt.longitude]}
                        radius={isPeak ? 9 : 6}
                        pathOptions={{
                          color: isPeak ? "#ffffff" : "#071512",
                          weight: isPeak ? 2.5 : 1.5,
                          fillColor: fillHex,
                          fillOpacity: 0.92,
                        }}
                      >
                        <Popup maxWidth={290}>
                          <div className="space-y-1.5 text-xs min-w-[230px]">
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-bold text-[#E8F5EF]">
                                {isPeak ? `Worst Section: ${pt.label}` : pt.label}
                              </span>
                              <span className={`rounded-full border px-2 py-0.5 text-[10px] ${obsMeta.badgeClass}`}>
                                {obsMeta.label}
                              </span>
                            </div>
                            <div
                              className="rounded px-2 py-0.5 text-[10px] font-semibold"
                              style={{ backgroundColor: `${fillHex}22`, color: fillHex }}
                            >
                              {pt.risk_label || tier.riskLabel} ({pt.aqi_range || tier.aqiRange})
                            </div>
                            <div className="grid grid-cols-2 gap-1.5 font-mono text-[11px]">
                              <div>
                                US AQI: <strong>{pt.us_aqi !== null ? pt.us_aqi : "Unavailable"}</strong>
                              </div>
                              <div>
                                PM2.5:{" "}
                                <strong>{pt.pm25 !== null ? `${pt.pm25} µg/m³` : "Unavailable"}</strong>
                              </div>
                              <div>
                                PM10:{" "}
                                <strong>{pt.pm10 !== null ? `${pt.pm10} µg/m³` : "Unavailable"}</strong>
                              </div>
                              <div>
                                NO2:{" "}
                                <strong>{pt.no2 !== null ? `${pt.no2} µg/m³` : "Unavailable"}</strong>
                              </div>
                              <div>
                                Temp:{" "}
                                <strong>{pt.temperature_c !== null ? `${pt.temperature_c}°C` : "N/A"}</strong>
                              </div>
                              <div>
                                Wind:{" "}
                                <strong>{pt.wind_speed_kmh !== null ? `${pt.wind_speed_kmh} km/h` : "N/A"}</strong>
                              </div>
                            </div>
                            {pt.cpcb_applicable && pt.cpcb_aqi_modeled_ref !== null && (
                              <div className="text-[10px] text-[#18C995]">
                                India CPCB Modeled Ref (24h/8h): <strong>{pt.cpcb_aqi_modeled_ref}</strong> ({pt.cpcb_category_ref})
                              </div>
                            )}
                            <div className="text-[10px] text-[#91AAA0]">
                              {pt.aq_source} • {formatTimestamp(pt.aq_timestamp)}
                            </div>
                          </div>
                        </Popup>
                      </CircleMarker>
                    );
                  })}

                {/* Nearby Physical Monitoring Stations */}
                {visibleLayers.stations &&
                  (stationsInfo?.stations || []).map((st) => (
                    <Marker
                      key={st.external_id || st.name}
                      position={[Number(st.latitude), Number(st.longitude)]}
                      icon={createStationIcon()}
                    >
                      <Popup maxWidth={270}>
                        <div className="space-y-1.5 text-xs">
                          <div className="flex items-center justify-between gap-2">
                            <span className="font-bold text-[#36BFC4]">{st.name}</span>
                            <span className="rounded-full border border-[#18C995]/40 bg-[#18C995]/15 px-2 py-0.5 text-[10px] text-[#18C995]">
                              Live Station Observation
                            </span>
                          </div>
                          <div className="text-[11px] text-[#91AAA0]">
                            {st.provider_name} • <strong>{st.distance_from_route_km} km</strong> from route (near {st.closest_route_km} km mark)
                          </div>
                          <div className="grid grid-cols-2 gap-1 font-mono text-[11px]">
                            <div>PM2.5: <strong>{st.pm25 ?? "Unavailable"} µg/m³</strong></div>
                            <div>PM10: <strong>{st.pm10 ?? "Unavailable"} µg/m³</strong></div>
                            <div>NO2: <strong>{st.no2 ?? "Unavailable"} µg/m³</strong></div>
                            <div>O3: <strong>{st.o3 ?? "Unavailable"} µg/m³</strong></div>
                          </div>
                          <div className="text-[10px] text-[#91AAA0]">
                            Measured: {formatTimestamp(st.measured_at)} ({st.freshness?.label || "Unknown freshness"})
                          </div>
                        </div>
                      </Popup>
                    </Marker>
                  ))}

                {/* Live GPS Cursor Marker when Tracking is Active */}
                {liveGps && (
                  <Marker
                    position={[liveGps.latitude, liveGps.longitude]}
                    icon={createLivePositionIcon()}
                  >
                    <Popup maxWidth={240}>
                      <div className="space-y-1 text-xs">
                        <div className="font-bold text-[#18C995]">Live GPS Position</div>
                        <div className="font-mono text-[10px] text-[#91AAA0]">
                          {liveGps.latitude.toFixed(4)}°, {liveGps.longitude.toFixed(4)}°
                          {liveGps.accuracyMeters ? ` (±${liveGps.accuracyMeters}m)` : ""}
                        </div>
                      </div>
                    </Popup>
                  </Marker>
                )}

                {/* NASA FIRMS Satellite Thermal Anomalies */}
                {visibleLayers.firms &&
                  (firmsInfo?.detections || []).map((det, idx) => (
                    <Marker
                      key={det.id || `firms-${idx}`}
                      position={[Number(det.latitude), Number(det.longitude)]}
                      icon={createFirmsIcon()}
                    >
                      <Popup maxWidth={280}>
                        <div className="space-y-1.5 text-xs">
                          <div className="font-bold text-[#F4B942]">
                            NASA Satellite Thermal Anomaly (Not a Confirmed Fire or AQI Reading)
                          </div>
                          <div className="text-[11px] text-[#91AAA0]">
                            <strong>{det.distance_from_route_km} km</strong> from route (near {det.closest_route_km} km mark)
                          </div>
                          <div className="font-mono text-[11px]">
                            Satellite: <strong>{det.satellite}</strong> ({det.instrument})<br />
                            FRP: <strong>{det.frp != null ? `${det.frp} MW` : "N/A"}</strong> • Conf: <strong>{det.confidence}</strong><br />
                            Acquired: {det.acq_date} {det.acq_time_utc || det.acq_time || ""} UTC
                          </div>
                        </div>
                      </Popup>
                    </Marker>
                  ))}
              </MapContainer>

              {/* Full-Screen Bottom Turn-by-Turn & Real-Time Corridor Risk HUD */}
              {isFullscreenNav && (
                <div className="pointer-events-none absolute bottom-3 inset-x-3 z-[450] grid grid-cols-1 lg:grid-cols-12 gap-3 items-end">
                  {/* Next Turn & Step Controls */}
                  <div className="pointer-events-auto lg:col-span-5 liquid-glass-card rounded-2xl border border-emerald-500/25 p-3.5 shadow-2xl space-y-2">
                    <div className="flex items-center justify-between gap-2 text-xs">
                      <span className="inline-flex items-center gap-1.5 font-bold uppercase tracking-wider text-[#18C995]">
                        <ListOrdered className="h-3.5 w-3.5" />
                        Navigation Step
                      </span>
                      <span className="font-mono text-[11px] text-[#91AAA0]">
                        {routeSteps.length > 0 ? `${activeStepIdx + 1} / ${routeSteps.length}` : "—"}
                      </span>
                    </div>

                    {loading ? (
                      <div className="flex items-center gap-2 text-xs text-[#36BFC4] py-2">
                        <Navigation className="h-4 w-4 animate-spin" />
                        Loading live route geometry &amp; corridor air-quality exposure...
                      </div>
                    ) : error ? (
                      <div className="text-xs text-[#F06464]">
                        {error}
                      </div>
                    ) : !activeRoute ? (
                      <div className="text-xs text-[#91AAA0]">Route not loaded yet.</div>
                    ) : routeSteps.length === 0 ? (
                      <div className="text-xs text-[#91AAA0]">
                        Follow the color-coded corridor from Start Point (A) to Destination (B). Turn-by-turn steps unavailable for this route.
                      </div>
                    ) : (
                      <div className="space-y-2">
                        <div className="text-sm font-bold text-[#E8F5EF] leading-snug">
                          {activeStep?.instruction}
                        </div>
                        <div className="flex items-center justify-between gap-2">
                          <span className="font-mono text-[11px] text-[#91AAA0]">
                            {activeStep?.distance_km >= 0.1
                              ? `${activeStep.distance_km} km`
                              : `${Math.round(activeStep?.distance_m || 0)} m`}{" "}
                            • {activeStep?.duration_min ?? 0} min
                          </span>
                          <div className="flex items-center gap-1.5">
                            <button
                              type="button"
                              disabled={activeStepIdx <= 0}
                              onClick={() => {
                                const prevIdx = Math.max(0, activeStepIdx - 1);
                                setActiveStepIdx(prevIdx);
                                const st = routeSteps[prevIdx];
                                if (st?.latitude != null && st?.longitude != null) {
                                  setFocusPoint({ latitude: st.latitude, longitude: st.longitude, ts: Date.now() });
                                }
                              }}
                              className="liquid-glass-pill p-1.5 text-[#E8F5EF] disabled:opacity-40"
                              title="Previous step"
                            >
                              <ChevronLeft className="h-4 w-4" />
                            </button>
                            <button
                              type="button"
                              disabled={activeStepIdx >= routeSteps.length - 1}
                              onClick={() => {
                                const nextIdx = Math.min(routeSteps.length - 1, activeStepIdx + 1);
                                setActiveStepIdx(nextIdx);
                                const st = routeSteps[nextIdx];
                                if (st?.latitude != null && st?.longitude != null) {
                                  setFocusPoint({ latitude: st.latitude, longitude: st.longitude, ts: Date.now() });
                                }
                              }}
                              className="liquid-glass-pill p-1.5 text-[#E8F5EF] disabled:opacity-40"
                              title="Next step"
                            >
                              <ChevronRight className="h-4 w-4" />
                            </button>
                          </div>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Live Environmental Risk Summary Card */}
                  <div className="pointer-events-auto lg:col-span-7 liquid-glass-card rounded-2xl border border-[#36BFC4]/30 p-3.5 shadow-2xl space-y-2">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#36BFC4]">
                        <ShieldAlert className="h-3.5 w-3.5" />
                        Corridor Risk Telemetry ({nearestSectionContext?.reference_label || "Start Point A"})
                      </span>
                      <div className="flex flex-wrap items-center gap-2 text-[10px] font-mono text-[#91AAA0]">
                        <span>Stations: <strong className="text-[#E8F5EF]">{stationsInfo?.count ?? 0}</strong></span>
                        <span>FIRMS: <strong className="text-[#F4B942]">{firmsInfo?.status === "available" ? firmsInfo.count : firmsInfo?.status || "—"}</strong></span>
                      </div>
                    </div>

                    {assessment ? (
                      <>
                        <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 text-xs">
                          <div className="rounded-xl border border-emerald-500/15 bg-[#071512]/80 px-2.5 py-1.5">
                            <div className="text-[10px] text-[#91AAA0]">Exposure Index</div>
                            <div className="font-mono font-bold text-[#E8F5EF]">
                              {assessment.exposure_score !== null ? `${assessment.exposure_score}/100` : "Unavailable"}
                            </div>
                          </div>
                          <div className="rounded-xl border border-emerald-500/15 bg-[#071512]/80 px-2.5 py-1.5">
                            <div className="text-[10px] text-[#91AAA0]">Route Avg AQI</div>
                            <div className="font-mono font-bold text-[#E8F5EF]">
                              {avgExp?.us_aqi ?? "Unavailable"}{" "}
                              <span className="text-[10px] font-normal text-[#91AAA0]">US</span>
                            </div>
                          </div>
                          <div className="rounded-xl border border-emerald-500/15 bg-[#071512]/80 px-2.5 py-1.5">
                            <div className="text-[10px] text-[#91AAA0]">Peak Section</div>
                            <div className="font-mono font-bold text-[#F4B942]">
                              {peakSec?.us_aqi ?? "Unavailable"}{" "}
                              <span className="text-[10px] font-normal text-[#91AAA0]">
                                {peakSec ? `@ ${peakSec.distance_km} km` : ""}
                              </span>
                            </div>
                          </div>
                          <div className="rounded-xl border border-emerald-500/15 bg-[#071512]/80 px-2.5 py-1.5">
                            <div className="text-[10px] text-[#91AAA0]">Local Section PM2.5</div>
                            <div className="font-mono font-bold text-[#36BFC4]">
                              {nearestSectionContext?.pm25 !== null && nearestSectionContext?.pm25 !== undefined
                                ? `${nearestSectionContext.pm25} µg/m³`
                                : "Unavailable"}
                            </div>
                          </div>
                        </div>

                        <div className="flex flex-wrap items-center justify-between gap-2 text-[11px]">
                          <span className="text-[#E8F5EF]">
                            <strong>Advisory:</strong>{" "}
                            {assessment.precautions?.[0]?.title} — {assessment.precautions?.[0]?.detail}
                          </span>
                        </div>
                      </>
                    ) : (
                      <div className="text-xs text-[#91AAA0]">
                        Environmental risk metrics appear once corridor feeds finish loading.
                      </div>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>

          {/* Collapsible Route Details & Turn-by-Turn Directions Panel */}
          {detailsPanelOpen && (
            <aside className="xl:col-span-4 space-y-3 h-[500px] sm:h-[560px] xl:h-[620px] flex flex-col">
              <div className="liquid-glass-subcard rounded-xl p-3.5 space-y-2 shrink-0">
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold uppercase tracking-wider text-[#36BFC4]">
                    Route Details
                  </span>
                  <div className="flex items-center gap-1.5">
                    {assessment && <RiskBadge level={assessment.exposure_category} />}
                    <button
                      type="button"
                      onClick={handleStartFullscreenNav}
                      disabled={!isValidCoordPoint(origin) || !isValidCoordPoint(destination)}
                      className="inline-flex items-center gap-1 rounded-lg bg-[#18C995] px-2.5 py-1 text-[10px] font-bold text-[#071512] hover:brightness-110 disabled:opacity-50"
                    >
                      <Play className="h-3 w-3 fill-current" />
                      Start
                    </button>
                  </div>
                </div>
                {!activeRoute ? (
                  <p className="text-xs text-[#91AAA0]">
                    Select origin and destination and press <strong>Find Route & Check Pollution</strong> to inspect corridor metrics and directions.
                  </p>
                ) : (
                  <div className="space-y-2 text-xs">
                    <div className="font-semibold text-[#E8F5EF]">{activeRoute.label}</div>
                    <div className="grid grid-cols-2 gap-2 font-mono text-[11px] text-[#91AAA0]">
                      <div>Distance: <strong className="text-[#E8F5EF]">{activeRoute.distance_km} km</strong></div>
                      <div>Est. Time: <strong className="text-[#E8F5EF]">{activeRoute.duration_min} min</strong></div>
                      <div>Avg US AQI: <strong className="text-[#E8F5EF]">{avgExp?.us_aqi ?? "Unavailable"}</strong></div>
                      <div>Peak US AQI: <strong className="text-[#36BFC4]">{peakSec?.us_aqi ?? "Unavailable"}</strong></div>
                    </div>
                    {routeComparison?.lower_exposure_supported &&
                      routeComparison.lower_exposure_route_index === activeRoute.route_index && (
                        <div className="rounded-lg border border-[#22c55e]/40 bg-[#22c55e]/15 px-2.5 py-1 text-[11px] font-semibold text-[#22c55e]">
                          ✓ Lower Estimated Pollution Exposure Route
                        </div>
                      )}
                  </div>
                )}
              </div>

              {/* Turn-by-Turn Directions Box */}
              <div className="liquid-glass-subcard rounded-xl p-3.5 flex-1 min-h-0 flex flex-col">
                <div className="flex items-center justify-between gap-2 pb-2 mb-2 border-b border-emerald-500/15 shrink-0">
                  <span className="inline-flex items-center gap-1.5 text-xs font-bold uppercase tracking-wider text-[#E8F5EF]">
                    <ListOrdered className="h-3.5 w-3.5 text-[#18C995]" />
                    Turn-by-Turn Directions
                  </span>
                  <span className="font-mono text-[10px] text-[#91AAA0]">
                    {routeSteps.length > 0 ? `${routeSteps.length} steps` : "—"}
                  </span>
                </div>

                {!activeRoute ? (
                  <p className="text-xs text-[#91AAA0]">Directions appear after computing a route.</p>
                ) : routeSteps.length === 0 ? (
                  <p className="text-xs text-[#91AAA0]">
                    Turn-by-turn directions unavailable from the routing provider for this corridor.
                  </p>
                ) : (
                  <div className="flex-1 overflow-y-auto space-y-1.5 pr-1">
                    {routeSteps.map((st) => (
                      <button
                        key={`step-${st.step_index}`}
                        type="button"
                        onClick={() => {
                          if (st.latitude != null && st.longitude != null) {
                            setFocusPoint({
                              latitude: st.latitude,
                              longitude: st.longitude,
                              ts: Date.now(),
                            });
                          }
                        }}
                        className="w-full text-left rounded-lg border border-emerald-500/10 bg-[#071512]/70 px-2.5 py-2 hover:border-[#18C995]/40 transition text-xs space-y-0.5"
                      >
                        <div className="font-medium text-[#E8F5EF] leading-snug">
                          <span className="font-mono text-[#18C995] mr-1.5">{st.step_index}.</span>
                          {st.instruction}
                        </div>
                        <div className="font-mono text-[10px] text-[#91AAA0]">
                          {st.distance_km >= 0.1 ? `${st.distance_km} km` : `${Math.round(st.distance_m)} m`} • {st.duration_min} min
                        </div>
                      </button>
                    ))}
                  </div>
                )}
              </div>
            </aside>
          )}
        </div>

        {/* Documented US EPA Route Color Legend */}
        <div className="mt-3 pt-2.5 border-t border-emerald-500/10 flex flex-wrap items-center justify-between gap-2 text-xs text-[#91AAA0]">
          <div className="flex flex-wrap items-center gap-3">
            <span className="font-semibold text-[#E8F5EF]">US EPA AQI Route Legend:</span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm bg-[#22c55e]" />
              Green: Lower Risk (0–50)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm bg-[#eab308]" />
              Yellow: Moderate (51–100)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm bg-[#f97316]" />
              Orange: High (101–150)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm bg-[#ef4444]" />
              Red: Very High (151+)
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-4 rounded-sm bg-[#94a3b8]" />
              Grey: Unavailable Data
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded bg-teal-600 border border-teal-200" />
              Station
            </span>
            <span className="inline-flex items-center gap-1.5">
              <span className="h-2.5 w-2.5 rounded-full bg-orange-600" />
              FIRMS (Unconfirmed Fire)
            </span>
          </div>
          {analysis?.mode_note && (
            <span className="text-[11px] text-[#36BFC4]">{analysis.mode_note}</span>
          )}
        </div>
      </SectionCard>

      {/* Loading / Error / Unsupported Mode States */}
      {loading && (
        <LoadingState message="Fetching route polyline, sampling corridor points, Open-Meteo models, ground stations, and NASA FIRMS..." />
      )}

      {!loading && error && (
        <ErrorState
          title="Travel corridor analysis failed"
          message={error}
          onRetry={() => runAnalysis({ forceRefresh: true })}
        />
      )}

      {!loading && analysis && analysis.status !== "available" && (
        <SectionCard
          icon={AlertTriangle}
          title={
            analysis.status === "mode_unsupported"
              ? "Travel Mode Requires Additional Routing Configuration"
              : "Route Could Not Be Computed"
          }
          subtitle={analysis.routing_provider || "Routing Engine"}
        >
          <div className="space-y-2 text-xs sm:text-sm text-[#E8F5EF]">
            <p className="text-[#F4B942] font-medium">{analysis.error}</p>
            {analysis.mode_note && <p className="text-[#91AAA0]">{analysis.mode_note}</p>}
          </div>
        </SectionCard>
      )}

      {/* Results Dashboard when Route Analysis Available */}
      {!loading && activeRoute && assessment && (
        <>
          {/* Data Confidence & Limitations Banner */}
          <div className="liquid-glass-card rounded-2xl p-4 border border-[#36BFC4]/25 flex flex-wrap items-start justify-between gap-3">
            <div className="space-y-1 text-xs">
              <div className="flex flex-wrap items-center gap-2">
                <span className="font-bold uppercase tracking-wider text-[#36BFC4]">
                  Evidence & Coverage: {confidence?.label}
                </span>
                <span className="rounded-full border border-emerald-500/25 px-2 py-0.5 text-[10px] text-[#91AAA0]">
                  Analyzed {formatTimestamp(analysis.analyzed_at)}
                </span>
                {analysis.departure_time && (
                  <span className="rounded-full border border-[#36BFC4]/30 px-2 py-0.5 text-[10px] text-[#36BFC4]">
                    Scheduled ETA Forecast: {formatTimestamp(analysis.departure_time)}
                  </span>
                )}
              </div>
              <ul className="list-disc list-inside text-[11px] text-[#91AAA0] space-y-0.5">
                {(confidence?.limitations || []).map((lim, i) => (
                  <li key={i}>{lim}</li>
                ))}
              </ul>
            </div>
            <RiskBadge level={assessment.exposure_category} />
          </div>

          {/* Primary KPI Row (Separating Route Avg vs Worst Section!) */}
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <StatCard
              size="lg"
              label="Overall Route Exposure"
              value={assessment.exposure_score !== null ? assessment.exposure_score : "Unavailable"}
              unit={assessment.exposure_score !== null ? "/ 100 Index" : ""}
              sublabel={`${activeRoute.distance_km} km • ${activeRoute.duration_min} min (${analysis.travel_mode_label})`}
              icon={Gauge}
              accent={
                assessment.exposure_category === "CRITICAL" || assessment.exposure_category === "HIGH"
                  ? "red"
                  : assessment.exposure_category === "MODERATE"
                  ? "amber"
                  : "emerald"
              }
              badge={<RiskBadge level={assessment.exposure_category} />}
              thresholdPct={assessment.exposure_score || 0}
            />

            <StatCard
              size="lg"
              label="Route Average Estimate"
              value={avgExp?.us_aqi !== null && avgExp?.us_aqi !== undefined ? avgExp.us_aqi : "Data unavailable"}
              unit={avgExp?.us_aqi !== null ? "US AQI (Modeled)" : ""}
              sublabel={
                avgExp?.pm25 !== null
                  ? `Avg PM2.5: ${avgExp.pm25} µg/m³ • ${avgExp.valid_samples}/${avgExp.total_samples} points`
                  : "Air-quality model unavailable"
              }
              icon={Activity}
              accent="cyan"
              thresholdPct={avgExp?.us_aqi ? (avgExp.us_aqi / 300) * 100 : 0}
            />

            <StatCard
              size="lg"
              label="Worst Modeled Section"
              value={peakSec?.us_aqi !== null && peakSec?.us_aqi !== undefined ? peakSec.us_aqi : "Data unavailable"}
              unit={peakSec?.us_aqi !== null ? "US AQI (Peak)" : ""}
              sublabel={
                peakSec
                  ? `At ${peakSec.distance_km} km • PM2.5 ${peakSec.pm25 ?? "N/A"} µg/m³`
                  : "No peak section identified"
              }
              icon={ShieldAlert}
              accent={
                (peakSec?.us_aqi ?? 0) >= 150
                  ? "red"
                  : (peakSec?.us_aqi ?? 0) >= 75
                  ? "amber"
                  : "emerald"
              }
              thresholdPct={peakSec?.us_aqi ? (peakSec.us_aqi / 300) * 100 : 0}
            />

            <StatCard
              size="lg"
              label="Corridor Weather"
              value={
                weatherSum?.available && weatherSum.temp_avg_c !== null
                  ? `${weatherSum.temp_avg_c}`
                  : "Data unavailable"
              }
              unit={weatherSum?.available ? "°C Avg" : ""}
              sublabel={
                weatherSum?.available
                  ? `Range ${weatherSum.temp_min_c}°–${weatherSum.temp_max_c}°C • Wind ${weatherSum.wind_speed_avg_kmh ?? "—"} km/h • Hum ${weatherSum.humidity_avg_pct ?? "—"}%`
                  : "Open-Meteo Weather unavailable"
              }
              icon={Thermometer}
              accent="amber"
            />
          </div>

          {/* Secondary Summary Cards: Stations, FIRMS, Weather Rain/Heat */}
          <div className="grid grid-cols-1 md:grid-cols-3 gap-4">
            <div className="liquid-glass-card rounded-2xl p-4 space-y-1.5">
              <div className="flex items-center justify-between text-xs font-semibold text-[#91AAA0]">
                <span className="inline-flex items-center gap-1.5">
                  <Radio className="h-4 w-4 text-[#36BFC4]" />
                  Nearby Physical Stations
                </span>
                <span className="font-mono text-[#E8F5EF]">{stationsInfo?.count ?? 0}</span>
              </div>
              <p className="text-xs text-[#E8F5EF]">
                {stationsInfo?.count > 0
                  ? `Nearest station "${stationsInfo.stations[0].name}" is ${stationsInfo.stations[0].distance_from_route_km} km from the route.`
                  : stationsInfo?.message || "Insufficient local monitoring within route buffer."}
              </p>
            </div>

            <div className="liquid-glass-card rounded-2xl p-4 space-y-1.5">
              <div className="flex items-center justify-between text-xs font-semibold text-[#91AAA0]">
                <span className="inline-flex items-center gap-1.5">
                  <Flame className="h-4 w-4 text-orange-400" />
                  NASA FIRMS Thermal Anomalies
                </span>
                <span className="font-mono text-[#E8F5EF]">
                  {firmsInfo?.status === "available" ? firmsInfo.count : firmsInfo?.status}
                </span>
              </div>
              <p className="text-xs text-[#E8F5EF]">
                {firmsInfo?.message || "NASA FIRMS thermal anomaly scan unavailable."}
              </p>
            </div>

            <div className="liquid-glass-card rounded-2xl p-4 space-y-1.5">
              <div className="flex items-center justify-between text-xs font-semibold text-[#91AAA0]">
                <span className="inline-flex items-center gap-1.5">
                  <CloudRain className="h-4 w-4 text-[#36BFC4]" />
                  Weather Conditions & Rain
                </span>
                <span className="font-mono text-[#E8F5EF]">
                  {weatherSum?.precipitation_max_mm != null
                    ? `${weatherSum.precipitation_max_mm} mm/h peak`
                    : "—"}
                </span>
              </div>
              <p className="text-xs text-[#E8F5EF]">
                {(weatherSum?.conditions || []).length > 0
                  ? `Conditions: ${weatherSum.conditions.join(", ")} (Open-Meteo Weather ${weatherSum.observation_type === "modeled_forecast" ? "Forecast" : "Analysis"}).`
                  : "Weather condition labels unavailable."}
              </p>
            </div>
          </div>

          {/* Alternative Routes Comparison (Evidence-Backed Lower-Exposure Highlighting) */}
          <SectionCard
            icon={Route}
            title="Route & Alternative Corridor Comparison"
            subtitle={analysis.alternatives_note}
          >
            {routeComparison?.shortest_vs_exposure_principle && (
              <div className="mb-3 rounded-xl border border-[#36BFC4]/25 bg-[#36BFC4]/10 px-3.5 py-2 text-xs text-[#E8F5EF]">
                <strong className="text-[#36BFC4]">Route Trade-off Insight:</strong>{" "}
                {routeComparison.shortest_vs_exposure_principle}
              </div>
            )}

            <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3">
              {routes.map((rt, idx) => {
                const isSel = idx === selectedRouteIdx;
                const rtAvg = rt.assessment?.average_exposure || {};
                const rtPeak = rt.assessment?.peak_section || {};
                const summaryRow = (routeComparison?.routes_summary || []).find(
                  (r) => r.route_index === rt.route_index
                );
                const isLowerExp = Boolean(summaryRow?.is_lower_exposure);
                const isShortest = Boolean(summaryRow?.is_shortest);
                const isFastest = Boolean(summaryRow?.is_fastest);

                return (
                  <button
                    key={`route-card-${idx}`}
                    type="button"
                    onClick={() => {
                      setSelectedRouteIdx(idx);
                      setFitVersion((v) => v + 1);
                    }}
                    className={`text-left rounded-xl border p-3.5 transition space-y-2 ${
                      isSel
                        ? "border-[#36BFC4] bg-[#36BFC4]/12 shadow-glass"
                        : isLowerExp
                        ? "border-[#22c55e]/55 bg-[#22c55e]/8 hover:border-[#22c55e]"
                        : "border-emerald-500/15 bg-[#0B1B17]/80 hover:border-[#18C995]/40"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-xs font-bold text-[#E8F5EF] truncate">
                        {rt.label}
                      </span>
                      <RiskBadge level={rt.assessment?.exposure_category} />
                    </div>

                    <div className="flex flex-wrap gap-1.5">
                      {isLowerExp && (
                        <span className="rounded-full border border-[#22c55e]/45 bg-[#22c55e]/15 px-2 py-0.5 text-[10px] font-bold text-[#22c55e]">
                          Lower Est. Exposure
                        </span>
                      )}
                      {isShortest && (
                        <span className="rounded-full border border-emerald-500/25 bg-[#071512]/80 px-2 py-0.5 text-[10px] text-[#91AAA0]">
                          Shortest
                        </span>
                      )}
                      {isFastest && (
                        <span className="rounded-full border border-cyan-500/25 bg-[#071512]/80 px-2 py-0.5 text-[10px] text-[#36BFC4]">
                          Fastest
                        </span>
                      )}
                    </div>

                    <div className="grid grid-cols-2 gap-1.5 text-[11px] font-mono text-[#91AAA0]">
                      <div>Distance: <strong className="text-[#E8F5EF]">{rt.distance_km} km</strong></div>
                      <div>Duration: <strong className="text-[#E8F5EF]">{rt.duration_min} min</strong></div>
                      <div>Exposure Idx: <strong className="text-[#E8F5EF]">{rt.assessment?.exposure_score ?? "N/A"}</strong></div>
                      <div>Avg PM2.5: <strong className="text-[#E8F5EF]">{rtAvg.pm25 != null ? `${rtAvg.pm25} µg/m³` : "N/A"}</strong></div>
                      <div>Avg US AQI: <strong className="text-[#E8F5EF]">{rtAvg.us_aqi ?? "N/A"}</strong></div>
                      <div>Peak US AQI: <strong className="text-[#36BFC4]">{rtPeak?.us_aqi ?? "N/A"}</strong></div>
                    </div>
                  </button>
                );
              })}
            </div>
          </SectionCard>

          {/* Corridor Profile Chart + Pollutant Breakdown */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
            <SectionCard
              className="xl:col-span-7"
              icon={Activity}
              title="Pollution Profile Along Route Distance"
              subtitle={`Sampled every ~${activeRoute.effective_sample_interval_km} km (${corridorPoints.length} corridor waypoints) • Gridded Open-Meteo CAMS`}
            >
              {profileChartData.every((d) => d.pm25 === null && d.us_aqi === null) ? (
                <EmptyState
                  icon={Activity}
                  title="Air-Quality Profile Data Unavailable"
                  description={activeRoute.aq_error || "Modeled air-quality data could not be loaded for this corridor."}
                />
              ) : (
                <div className="h-72 w-full">
                  <ResponsiveContainer width="100%" height="100%">
                    <ComposedChart data={profileChartData} margin={{ top: 10, right: 16, left: -12, bottom: 5 }}>
                      <defs>
                        <linearGradient id="travelPm25Fill" x1="0" y1="0" x2="0" y2="1">
                          <stop offset="5%" stopColor="#18C995" stopOpacity={0.38} />
                          <stop offset="95%" stopColor="#18C995" stopOpacity={0.02} />
                        </linearGradient>
                      </defs>
                      <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                      <XAxis dataKey="distanceLabel" tick={{ fill: "#91AAA0", fontSize: 11 }} />
                      <YAxis tick={{ fill: "#91AAA0", fontSize: 11 }} />
                      <Tooltip
                        content={
                          <CustomChartTooltip
                            unitMap={{
                              pm25: "µg/m³",
                              pm10: "µg/m³",
                              us_aqi: "US AQI",
                            }}
                          />
                        }
                      />
                      <Area
                        type="monotone"
                        dataKey="pm25"
                        name="PM2.5"
                        stroke="#18C995"
                        strokeWidth={2}
                        fill="url(#travelPm25Fill)"
                      />
                      <Line
                        type="monotone"
                        dataKey="pm10"
                        name="PM10"
                        stroke="#36BFC4"
                        strokeWidth={2}
                        dot={false}
                      />
                      <Line
                        type="monotone"
                        dataKey="us_aqi"
                        name="US AQI"
                        stroke="#F4B942"
                        strokeWidth={2}
                        dot={{ r: 2.5 }}
                      />
                    </ComposedChart>
                  </ResponsiveContainer>
                </div>
              )}
            </SectionCard>

            <SectionCard
              className="xl:col-span-5"
              icon={Wind}
              title="Pollutant Breakdown (Average vs Worst Section)"
              subtitle="Separate US AQI & Indian CPCB NAQI provenance — missing values remain Unavailable"
            >
              <div className="overflow-x-auto">
                <table className="w-full text-xs text-left">
                  <thead>
                    <tr className="border-b border-emerald-500/15 text-[#91AAA0]">
                      <th className="py-2 pr-2 font-semibold">Pollutant</th>
                      <th className="py-2 px-2 font-semibold">Route Avg</th>
                      <th className="py-2 px-2 font-semibold">Peak Sec</th>
                      <th className="py-2 pl-2 font-semibold">Type / Time</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-emerald-500/10">
                    {pollutantRows.map((row) => (
                      <tr key={row.key}>
                        <td className="py-2.5 pr-2 font-bold text-[#E8F5EF]">{row.key}</td>
                        <td className="py-2.5 px-2 font-mono text-[#E8F5EF]">
                          {row.avg !== null && row.avg !== undefined
                            ? `${row.avg} ${row.unit}`
                            : "Data unavailable"}
                        </td>
                        <td className="py-2.5 px-2 font-mono text-[#36BFC4]">
                          {row.peak !== null && row.peak !== undefined
                            ? `${row.peak} ${row.unit}`
                            : "Unavailable"}
                        </td>
                        <td className="py-2.5 pl-2 text-[11px] text-[#91AAA0]">
                          <div>{row.obsLabel}</div>
                          <div>{row.timestamp ? formatTimestamp(row.timestamp) : "—"}</div>
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>

              <div className="mt-3 rounded-xl border border-emerald-500/15 bg-[#071512]/70 p-3 text-[11px] text-[#91AAA0] space-y-1">
                <div>
                  <strong className="text-[#E8F5EF]">US AQI Scale (Modeled):</strong>{" "}
                  Avg {avgExp?.us_aqi ?? "Unavailable"} • Peak {peakSec?.us_aqi ?? "Unavailable"} ({getAqiDescriptor(peakSec?.us_aqi).label})
                </div>
                <div>
                  <strong className="text-[#18C995]">India CPCB National AQI:</strong>{" "}
                  {peakSec?.cpcb_applicable
                    ? peakSec?.cpcb_aqi_modeled_ref !== null
                      ? `Modeled 24h/8h reference at Peak Section = ${peakSec.cpcb_aqi_modeled_ref} (${getCpcbDescriptor(peakSec.cpcb_aqi_modeled_ref).label}) — kept separate from US AQI.`
                      : `${peakSec.cpcb_category_ref}`
                    : "Outside Indian CPCB jurisdiction (local US EPA AQI / pollutant units apply)."}
                </div>
              </div>
            </SectionCard>
          </div>

          {/* Nearby Ground Stations + NASA FIRMS Detections */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <SectionCard
              icon={Radio}
              title="Nearby Air-Quality Monitoring Stations"
              subtitle={`Physical OpenAQ v3 & CPCB stations within ${analysis.corridor_buffer_km} km of the route corridor`}
            >
              {(stationsInfo?.stations || []).length === 0 ? (
                <EmptyState
                  icon={Radio}
                  title="Insufficient Local Ground Monitoring"
                  description={stationsInfo?.message || "No ground monitoring stations returned along this corridor."}
                />
              ) : (
                <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                  {stationsInfo.stations.map((st, idx) => (
                    <div
                      key={st.external_id || idx}
                      className="liquid-glass-subcard rounded-xl p-3 text-xs space-y-1.5"
                    >
                      <div className="flex flex-wrap items-center justify-between gap-2">
                        <span className="font-bold text-[#E8F5EF]">{st.name}</span>
                        <span className="rounded-full border border-[#18C995]/35 bg-[#18C995]/15 px-2 py-0.5 text-[10px] font-semibold text-[#18C995]">
                          Live Station Observation
                        </span>
                      </div>
                      <div className="text-[11px] text-[#91AAA0] flex flex-wrap gap-3">
                        <span>Provider: <strong className="text-[#E8F5EF]">{st.provider_name}</strong></span>
                        <span>Dist from route: <strong className="text-[#36BFC4]">{st.distance_from_route_km} km</strong></span>
                        <span>Near {st.closest_route_km} km mark</span>
                      </div>
                      <div className="font-mono text-[11px] text-[#E8F5EF] flex flex-wrap gap-3">
                        <span>PM2.5: {st.pm25 ?? "N/A"} µg/m³</span>
                        <span>PM10: {st.pm10 ?? "N/A"} µg/m³</span>
                        <span>NO2: {st.no2 ?? "N/A"} µg/m³</span>
                        <span>O3: {st.o3 ?? "N/A"} µg/m³</span>
                      </div>
                      <div className="text-[10px] text-[#91AAA0]">
                        Coords: {st.latitude}, {st.longitude} • Timestamp: {formatTimestamp(st.measured_at)} ({st.freshness?.label || "Unknown"})
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </SectionCard>

            <SectionCard
              icon={Flame}
              title="NASA FIRMS Corridor Thermal Anomalies"
              subtitle="Satellite infrared observations near the route (never automatically assumed to be confirmed fires)"
            >
              {(firmsInfo?.detections || []).length === 0 ? (
                <EmptyState
                  icon={Flame}
                  title={
                    firmsInfo?.status === "available"
                      ? "No Satellite Thermal Anomalies Returned"
                      : `NASA FIRMS Status: ${firmsInfo?.status || "Unavailable"}`
                  }
                  description={firmsInfo?.message || "No thermal anomaly observations within the corridor bounding box."}
                />
              ) : (
                <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
                  <div className="rounded-lg border border-orange-400/30 bg-orange-500/10 px-3 py-2 text-[11px] text-orange-200">
                    {firmsInfo.limitations}
                  </div>
                  {firmsInfo.detections.map((det, idx) => (
                    <div
                      key={det.id || idx}
                      className="liquid-glass-subcard rounded-xl p-3 text-xs space-y-1"
                    >
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-[#F4B942]">
                          Satellite {det.satellite} ({det.instrument})
                        </span>
                        <span className="font-mono text-[11px] text-[#36BFC4]">
                          {det.distance_from_route_km} km from route
                        </span>
                      </div>
                      <div className="font-mono text-[11px] text-[#E8F5EF] flex flex-wrap gap-3">
                        <span>FRP: {det.frp != null ? `${det.frp} MW` : "N/A"}</span>
                        <span>Conf: {det.confidence}</span>
                        <span>Near {det.closest_route_km} km mark</span>
                      </div>
                      <div className="text-[10px] text-[#91AAA0]">
                        {Number(det.latitude).toFixed(4)}, {Number(det.longitude).toFixed(4)} • Acquired {det.acq_date} {det.acq_time_utc || det.acq_time || ""} UTC
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </SectionCard>
          </div>

          {/* Explainable Factors + Travel Precautions */}
          <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
            <SectionCard
              icon={Info}
              title="How Route Risk Was Evaluated"
              subtitle="Transparent factor breakdown separating average corridor exposure from peak hotspots"
            >
              <div className="space-y-2.5">
                {(assessment.contributing_factors || []).map((f, idx) => (
                  <div
                    key={idx}
                    className="liquid-glass-subcard rounded-xl p-3 text-xs space-y-1"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-semibold text-[#E8F5EF]">{f.factor}</span>
                      <span className="font-mono text-[#36BFC4] font-bold">
                        +{f.impact_points} pts
                      </span>
                    </div>
                    <p className="text-[11px] text-[#91AAA0]">{f.detail}</p>
                  </div>
                ))}
              </div>
            </SectionCard>

            <SectionCard
              icon={Sparkles}
              title="Practical Travel Precautions"
              subtitle="Proportionate recommendations tailored to retrieved air, thermal, rain, and travel-mode context"
            >
              <div className="space-y-2.5">
                {(assessment.precautions || []).map((rec, idx) => (
                  <div
                    key={idx}
                    className="liquid-glass-subcard rounded-xl p-3 text-xs space-y-1"
                  >
                    <div className="flex items-center gap-2">
                      <CheckCircle2 className="h-4 w-4 text-[#18C995] shrink-0" />
                      <span className="font-bold text-[#E8F5EF]">{rec.title}</span>
                    </div>
                    <p className="text-[11px] text-[#91AAA0] leading-relaxed">{rec.detail}</p>
                  </div>
                ))}
                <p className="pt-1 text-[10px] text-[#91AAA0]/80 italic">
                  {assessment.advisory_disclaimer}
                </p>
              </div>
            </SectionCard>
          </div>
        </>
      )}
    </div>
  );
}
