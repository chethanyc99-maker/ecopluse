import React, { useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  CheckCircle2,
  Compass,
  Crosshair,
  Globe,
  MapPin,
  Navigation,
  Search,
  SlidersHorizontal,
  X,
} from "lucide-react";
import { api } from "../api/client";
import {
  createLocationState,
  formatTimestamp,
  LOCATION_SOURCE_META,
  PRESET_LOCATIONS,
  SEARCH_RADII_KM,
} from "../utils/formatters";
import LiquidToggle from "./LiquidToggle";

/**
 * Global dynamic location selection bar and expandable Current GPS / Manual picker.
 *
 * Enforces:
 * - No geolocation permission prompts until explicit user click.
 * - Geolocation options `{ enableHighAccuracy: true, timeout: 10000, maximumAge: 60000 }`.
 * - Clear guidance instead of silently substituting an unrelated city when GPS is denied.
 * - Live search suggestions, manual coordinates, map click trigger, and 2..50 km radius selector.
 */
export default function LocationSelector({
  location,
  onSelectLocation,
  onChangeRadius,
  onStartMapSelection,
  mapPickActive = false,
  lastUpdated = null,
  notify,
}) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [locTab, setLocTab] = useState("manual");
  const [searchInput, setSearchInput] = useState("");
  const [suggestions, setSuggestions] = useState([]);
  const [searchAttribution, setSearchAttribution] = useState("");
  const [searching, setSearching] = useState(false);
  const [searchError, setSearchError] = useState(null);

  const [manualLat, setManualLat] = useState(String(location.latitude));
  const [manualLon, setManualLon] = useState(String(location.longitude));
  const [manualName, setManualName] = useState(location.displayName || location.name || "");
  const [gpsLoading, setGpsLoading] = useState(false);
  const [gpsError, setGpsError] = useState(null);

  const geocodeAbortRef = useRef(null);

  useEffect(() => {
    setManualLat(String(location.latitude));
    setManualLon(String(location.longitude));
    setManualName(location.displayName || location.name || "");
  }, [location.latitude, location.longitude, location.displayName, location.name]);

  // Debounced live forward geocoding via backend proxy (/api/location/geocode)
  useEffect(() => {
    const q = searchInput.trim();
    if (q.length < 2) {
      setSuggestions([]);
      setSearchError(null);
      setSearching(false);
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
        setSearchAttribution(res?.attribution || "");
        if (res?.status !== "available" && res?.error) {
          setSearchError(res.error);
        } else if ((res?.results || []).length === 0) {
          setSearchError(`No locations matched "${q}". Try another name, click on the map, or enter coordinates.`);
        }
      } catch (err) {
        if (err?.name !== "AbortError") {
          setSearchError(err.message || "Location search unavailable.");
        }
      } finally {
        setSearching(false);
      }
    }, 280);

    return () => {
      clearTimeout(timer);
      if (geocodeAbortRef.current) geocodeAbortRef.current.abort();
    };
  }, [searchInput]);

  const handleRequestCurrentGps = () => {
    setGpsError(null);

    if (typeof window !== "undefined" && window.isSecureContext === false) {
      const msg =
        "Browser geolocation requires HTTPS (or localhost). Please select your city manually or click on the map.";
      setGpsError(msg);
      setPickerOpen(true);
      setLocTab("manual");
      if (notify) notify(msg, "error");
      return;
    }

    if (typeof navigator === "undefined" || !navigator.geolocation) {
      const msg =
        "Browser geolocation is not supported on this device. Search or click on the map to choose your location.";
      setGpsError(msg);
      setPickerOpen(true);
      setLocTab("manual");
      if (notify) notify(msg, "error");
      return;
    }

    setGpsLoading(true);
    navigator.geolocation.getCurrentPosition(
      async (pos) => {
        const lat = Number(pos.coords.latitude.toFixed(5));
        const lon = Number(pos.coords.longitude.toFixed(5));
        const accMeters = Number.isFinite(pos.coords.accuracy)
          ? Math.round(pos.coords.accuracy)
          : null;

        let resolvedLabel = `Current GPS (${lat.toFixed(3)}, ${lon.toFixed(3)})`;
        try {
          const rev = await api.reverseGeocode(lat, lon);
          if (rev?.display_name || rev?.name) {
            resolvedLabel = rev.display_name || rev.name;
          }
        } catch {
          // Safe coordinate label fallback
        }

        setGpsLoading(false);
        setGpsError(null);
        setPickerOpen(false);
        onSelectLocation(
          createLocationState({
            latitude: lat,
            longitude: lon,
            displayName: resolvedLabel,
            source: "current_gps",
            accuracyMeters: accMeters,
            radiusKm: location.radiusKm || 10,
          })
        );
        if (notify) {
          notify(
            `Using current GPS: ${resolvedLabel}${accMeters ? ` (±${accMeters}m)` : ""}.`
          );
        }
      },
      (err) => {
        setGpsLoading(false);
        let msg = "Unable to detect your location. Please select a location manually.";
        if (err?.code === 1) {
          msg =
            "Location permission was denied. EcoPulse will not substitute an unrelated city—search for your area, enter coordinates, or click on the map.";
        } else if (err?.code === 2) {
          msg =
            "Device position is currently unavailable. Try searching for your city or clicking on the map.";
        } else if (err?.code === 3) {
          msg =
            "Location detection timed out (10s). Retry GPS or pick your location manually.";
        }
        setGpsError(msg);
        setPickerOpen(true);
        setLocTab("manual");
        if (notify) notify(msg, "error");
      },
      {
        enableHighAccuracy: true,
        timeout: 10000,
        maximumAge: 60000,
      }
    );
  };

  const handlePickSuggestion = (hit) => {
    setSearchError(null);
    setSearchInput("");
    setSuggestions([]);
    setPickerOpen(false);
    onSelectLocation(
      createLocationState({
        latitude: hit.latitude,
        longitude: hit.longitude,
        displayName: hit.display_name || hit.name,
        source: "manual_search",
        accuracyMeters: null,
        radiusKm: location.radiusKm || 10,
      })
    );
    if (notify) notify(`Selected ${hit.display_name || hit.name}`);
  };

  const handleApplyManualCoords = async (e) => {
    e.preventDefault();
    const latNum = parseFloat(manualLat);
    const lonNum = parseFloat(manualLon);
    if (
      !Number.isFinite(latNum) ||
      !Number.isFinite(lonNum) ||
      latNum < -90 ||
      latNum > 90 ||
      lonNum < -180 ||
      lonNum > 180
    ) {
      if (notify) {
        notify("Invalid coordinates. Latitude must be -90..90 and longitude -180..180.", "error");
      }
      return;
    }
    let chosenLabel = manualName.trim();
    if (
      !chosenLabel ||
      chosenLabel === (location.displayName || location.name)
    ) {
      try {
        const rev = await api.reverseGeocode(latNum, lonNum);
        chosenLabel = rev?.display_name || rev?.name || "";
      } catch {
        // fallback below
      }
    }
    if (!chosenLabel) {
      chosenLabel = `Custom (${latNum.toFixed(4)}, ${lonNum.toFixed(4)})`;
    }

    setPickerOpen(false);
    onSelectLocation(
      createLocationState({
        latitude: latNum,
        longitude: lonNum,
        displayName: chosenLabel,
        source: "manual_coordinates",
        accuracyMeters: null,
        radiusKm: location.radiusKm || 10,
      })
    );
    if (notify) notify(`Location updated to ${chosenLabel}`);
  };

  const sourceMeta =
    LOCATION_SOURCE_META[location.source] || LOCATION_SOURCE_META.manual_search;

  const radiusOptions = useMemo(
    () =>
      SEARCH_RADII_KM.map((km) => ({
        id: String(km),
        label: `${km} km`,
      })),
    []
  );

  const methodOptions = useMemo(
    () => [
      { id: "manual", label: "Manual Location", icon: Search },
      { id: "gps", label: "Current Location (GPS)", icon: Crosshair },
    ],
    []
  );

  return (
    <div className="relative flex flex-wrap items-center gap-2">
      {/* Compact Header Location Strip (Target + Inline Search + Current GPS + Change Location) */}
      <div className="liquid-glass-pill inline-flex items-center gap-2 px-2.5 py-1 text-xs">
        <MapPin className="h-3.5 w-3.5 text-[#18C995] shrink-0" />
        <span className="font-semibold text-[#E8F5EF] truncate max-w-[130px] sm:max-w-[175px]">
          {location.displayName || location.name}
        </span>
        <span className="hidden xl:inline font-mono text-[11px] text-[#91AAA0]">
          {Number(location.latitude).toFixed(2)}°, {Number(location.longitude).toFixed(2)}°
        </span>
        <span className="rounded-full border border-[#18C995]/25 bg-[#18C995]/10 px-1.5 py-0.5 font-mono text-[10px] font-semibold text-[#18C995]">
          {location.radiusKm || 10} km
        </span>
      </div>

      {/* Inline Search Input with Dropdown Suggestions */}
      <div className="relative hidden sm:block w-44 md:w-56">
        <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-[#91AAA0]" />
        <input
          type="text"
          value={searchInput}
          onChange={(e) => setSearchInput(e.target.value)}
          placeholder="Search city or area..."
          aria-label="Search location"
          className="liquid-glass-subcard w-full rounded-full pl-8 pr-7 py-1.5 text-xs text-[#E8F5EF] placeholder:text-[#91AAA0]/75 focus:border-[#36BFC4] focus:outline-none"
        />
        {searchInput && !searching && (
          <button
            type="button"
            aria-label="Clear search"
            onClick={() => {
              setSearchInput("");
              setSuggestions([]);
              setSearchError(null);
            }}
            className="absolute right-2 top-1.5 text-[#91AAA0] hover:text-[#E8F5EF]"
          >
            <X className="h-3.5 w-3.5" />
          </button>
        )}
        {!pickerOpen && (suggestions.length > 0 || (searching && searchInput.trim().length >= 2) || (searchError && searchInput.trim().length >= 2)) && (
          <div className="liquid-glass-card absolute left-0 top-full mt-1.5 w-72 rounded-xl overflow-hidden divide-y divide-emerald-500/10 max-h-64 overflow-y-auto z-50 shadow-2xl">
            {searching && (
              <div className="px-3 py-2 text-xs text-[#36BFC4]">Searching global places...</div>
            )}
            {searchError && !searching && suggestions.length === 0 && (
              <div className="px-3 py-2 text-xs text-[#F4B942]">{searchError}</div>
            )}
            {suggestions.map((hit, idx) => (
              <button
                key={`${hit.latitude}-${hit.longitude}-${idx}`}
                type="button"
                onClick={() => handlePickSuggestion(hit)}
                className="w-full px-3 py-2 text-left hover:bg-[#18C995]/12 transition flex items-center justify-between gap-2"
              >
                <div className="min-w-0">
                  <div className="text-xs font-semibold text-[#E8F5EF] truncate">{hit.name}</div>
                  <div className="text-[11px] text-[#91AAA0] truncate">
                    {[hit.admin_region, hit.country].filter(Boolean).join(", ") || hit.display_name}
                  </div>
                </div>
                <span className="font-mono text-[10px] text-[#36BFC4] shrink-0">
                  {Number(hit.latitude).toFixed(2)}, {Number(hit.longitude).toFixed(2)}
                </span>
              </button>
            ))}
          </div>
        )}
      </div>

      {/* Use Current Location Button */}
      <button
        type="button"
        onClick={handleRequestCurrentGps}
        disabled={gpsLoading}
        title="Use Current GPS Location"
        className="liquid-glass-pill inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-semibold text-[#36BFC4] disabled:opacity-55"
      >
        <Crosshair className={`h-3.5 w-3.5 ${gpsLoading ? "animate-spin" : ""}`} />
        <span className="hidden lg:inline">{gpsLoading ? "GPS..." : "GPS"}</span>
      </button>

      {/* Change Location (Radius / Manual Coords / Map Pick) Button */}
      <button
        type="button"
        onClick={() => setPickerOpen((v) => !v)}
        aria-expanded={pickerOpen}
        className={`liquid-glass-pill inline-flex items-center gap-1.5 px-2.5 py-1.5 text-xs font-semibold ${
          pickerOpen ? "border-[#18C995] text-[#18C995]" : "text-[#E8F5EF]"
        }`}
      >
        <SlidersHorizontal className="h-3.5 w-3.5" />
        <span className="hidden md:inline">Change</span>
      </button>

      {/* Expandable Floating Popover Panel (Never expands top header height when closed) */}
      {pickerOpen && (
        <div className="liquid-glass-card absolute right-0 top-full mt-2 w-[min(94vw,760px)] z-50 rounded-2xl p-4 sm:p-5 space-y-4 animate-fade-in shadow-2xl">
          <div className="flex flex-wrap items-center justify-between gap-3">
            <div className="flex flex-wrap items-center gap-3">
              <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-cyan-500/15 border border-cyan-400/30">
                <Globe className="h-4 w-4 text-cyan-300" />
              </div>
              <div>
                <h2 className="text-xs sm:text-sm font-bold text-white">
                  Hyperlocal Target &amp; Query Radius
                </h2>
                <p className="text-[11px] text-emerald-200/70">
                  Selected: <strong className="text-white">{location.displayName || location.name}</strong> (
                  <span className="font-mono">{Number(location.latitude).toFixed(4)}, {Number(location.longitude).toFixed(4)}</span>) •{" "}
                  {sourceMeta.label}
                  {location.accuracyMeters !== null ? ` (±${location.accuracyMeters}m)` : ""}
                </p>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <LiquidToggle
                ariaLabel="Location selection method"
                options={methodOptions}
                value={locTab}
                onChange={setLocTab}
                size="sm"
              />
              <button
                type="button"
                aria-label="Close location picker"
                onClick={() => setPickerOpen(false)}
                className="rounded-lg p-1.5 text-emerald-200/70 hover:bg-emerald-500/15 hover:text-white"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
          </div>

          {gpsError && (
            <div className="flex items-start gap-2 rounded-xl border border-amber-400/35 bg-amber-500/10 p-3 text-xs text-amber-200">
              <AlertTriangle className="h-4 w-4 shrink-0 mt-0.5 text-amber-300" />
              <div>
                <div className="font-semibold">Location Access Unavailable</div>
                <p className="text-[11px] text-amber-100/85 mt-0.5">{gpsError}</p>
              </div>
            </div>
          )}

          {locTab === "gps" ? (
            <div className="liquid-glass-subcard rounded-xl p-4 flex flex-wrap items-center justify-between gap-4">
              <div className="space-y-1 max-w-xl">
                <div className="text-xs font-bold text-white flex items-center gap-1.5">
                  <Navigation className="h-3.5 w-3.5 text-cyan-300" />
                  Browser High-Accuracy Geolocation
                </div>
                <p className="text-[11px] text-emerald-200/75 leading-relaxed">
                  Only requests browser GPS when you click below (`enableHighAccuracy`, 10s timeout).
                  Coordinates remain ephemeral for environmental queries and are not stored in browser storage.
                </p>
                {location.source === "current_gps" && (
                  <div className="inline-flex items-center gap-1.5 text-[11px] text-emerald-300 font-medium pt-1">
                    <CheckCircle2 className="h-3.5 w-3.5" />
                    Active GPS Lock: {Number(location.latitude).toFixed(5)},{" "}
                    {Number(location.longitude).toFixed(5)}
                    {location.accuracyMeters !== null ? ` (±${location.accuracyMeters}m accuracy)` : ""}
                  </div>
                )}
              </div>
              <button
                type="button"
                onClick={handleRequestCurrentGps}
                disabled={gpsLoading}
                className="inline-flex items-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2.5 text-xs font-bold text-forest-950 shadow-glow-emerald hover:brightness-110 transition active:scale-[0.97] disabled:opacity-60"
              >
                <Crosshair className={`h-4 w-4 ${gpsLoading ? "animate-spin" : ""}`} />
                {gpsLoading ? "Detecting Position..." : "Use My Current Location"}
              </button>
            </div>
          ) : (
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 text-xs">
              {/* City / Neighborhood / Landmark Autocomplete Search */}
              <div className="lg:col-span-6 space-y-2 relative">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-emerald-200/75">
                  Search Any City, Town, District, Address, or Landmark
                </label>
                <div className="relative">
                  <Search className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-emerald-300/60" />
                  <input
                    type="text"
                    value={searchInput}
                    onChange={(e) => setSearchInput(e.target.value)}
                    placeholder="e.g. Koramangala, Connaught Place, London, Kyoto, Sao Paulo..."
                    className="liquid-glass-subcard w-full rounded-xl pl-9 pr-3 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none"
                  />
                  {searching && (
                    <span className="absolute right-3 top-2.5 text-[10px] font-mono text-cyan-300">
                      Searching...
                    </span>
                  )}
                </div>

                {searchError && (
                  <p className="text-[11px] text-amber-300">{searchError}</p>
                )}

                {suggestions.length > 0 && (
                  <div className="liquid-glass-card rounded-xl border border-emerald-400/25 overflow-hidden divide-y divide-emerald-500/15 max-h-52 overflow-y-auto">
                    {suggestions.map((hit, idx) => (
                      <button
                        key={`${hit.latitude}-${hit.longitude}-${idx}`}
                        type="button"
                        onClick={() => handlePickSuggestion(hit)}
                        className="w-full px-3.5 py-2 text-left hover:bg-emerald-500/15 transition flex items-center justify-between gap-3"
                      >
                        <div>
                          <div className="font-semibold text-white">{hit.name}</div>
                          <div className="text-[10.5px] text-emerald-200/70">
                            {[hit.admin_region, hit.country].filter(Boolean).join(", ") || hit.display_name}
                          </div>
                        </div>
                        <span className="font-mono text-[10px] text-cyan-300 shrink-0">
                          {Number(hit.latitude).toFixed(3)}, {Number(hit.longitude).toFixed(3)}
                        </span>
                      </button>
                    ))}
                    {searchAttribution && (
                      <div className="px-3 py-1 text-[9.5px] text-emerald-200/55 bg-forest-950/60">
                        {searchAttribution}
                      </div>
                    )}
                  </div>
                )}

                <div className="flex flex-wrap items-center gap-1.5 pt-1">
                  <span className="text-[10px] uppercase tracking-wider text-emerald-200/55 mr-1">
                    Global Quick Cities:
                  </span>
                  {PRESET_LOCATIONS.map((preset) => (
                    <button
                      key={preset.name}
                      type="button"
                      onClick={() => {
                        setPickerOpen(false);
                        onSelectLocation(
                          createLocationState({
                            latitude: preset.latitude,
                            longitude: preset.longitude,
                            displayName: preset.displayName || preset.name,
                            source: "manual_search",
                            radiusKm: location.radiusKm || 10,
                          })
                        );
                      }}
                      className={`rounded-full px-2.5 py-0.5 text-[10.5px] border transition ${
                        (location.displayName || location.name) === preset.name
                          ? "border-cyan-400/50 bg-cyan-500/20 text-cyan-100 font-semibold"
                          : "border-emerald-400/20 bg-emerald-500/10 text-emerald-200/80 hover:text-white"
                      }`}
                    >
                      {preset.name}
                    </button>
                  ))}
                </div>
              </div>

              {/* Manual Coordinates + Map Click Trigger */}
              <div className="lg:col-span-6 space-y-2">
                <label className="block text-[11px] font-semibold uppercase tracking-wider text-emerald-200/75">
                  Manual Latitude / Longitude or Interactive Map Pick
                </label>
                <form
                  onSubmit={handleApplyManualCoords}
                  className="grid grid-cols-2 sm:grid-cols-4 gap-2 items-center"
                >
                  <input
                    type="text"
                    value={manualName}
                    onChange={(e) => setManualName(e.target.value)}
                    placeholder="Area Label"
                    aria-label="Custom location label"
                    className="liquid-glass-subcard col-span-2 sm:col-span-1 rounded-xl px-2.5 py-2 text-xs text-white focus:border-cyan-400 focus:outline-none"
                  />
                  <input
                    type="number"
                    step="0.0001"
                    value={manualLat}
                    onChange={(e) => setManualLat(e.target.value)}
                    placeholder="Latitude"
                    aria-label="Manual latitude"
                    className="liquid-glass-subcard rounded-xl px-2.5 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
                  />
                  <input
                    type="number"
                    step="0.0001"
                    value={manualLon}
                    onChange={(e) => setManualLon(e.target.value)}
                    placeholder="Longitude"
                    aria-label="Manual longitude"
                    className="liquid-glass-subcard rounded-xl px-2.5 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
                  />
                  <button
                    type="submit"
                    className="rounded-xl bg-emerald-500 px-3 py-2 text-xs font-bold text-forest-950 hover:bg-emerald-400 transition active:scale-[0.97]"
                  >
                    Select Location
                  </button>
                </form>

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1.5">
                  <button
                    type="button"
                    onClick={() => {
                      setPickerOpen(false);
                      onStartMapSelection?.();
                    }}
                    className={`inline-flex items-center gap-1.5 rounded-xl border px-3 py-1.5 text-xs font-semibold transition ${
                      mapPickActive
                        ? "border-cyan-300 bg-cyan-500/25 text-white"
                        : "border-cyan-400/35 bg-cyan-500/10 text-cyan-200 hover:bg-cyan-500/20"
                    }`}
                  >
                    <Compass className="h-3.5 w-3.5" />
                    Select on Map (Click Any Point)
                  </button>

                  <div className="flex items-center gap-2">
                    <span className="text-[11px] font-semibold text-emerald-200/75">
                      Query Radius:
                    </span>
                    <LiquidToggle
                      ariaLabel="Select search radius in kilometers"
                      options={radiusOptions}
                      value={String(location.radiusKm || 10)}
                      onChange={(val) => onChangeRadius(Number(val))}
                      size="sm"
                    />
                  </div>
                </div>
              </div>
            </div>
          )}
        </div>
      )}
    </div>
  );
}
