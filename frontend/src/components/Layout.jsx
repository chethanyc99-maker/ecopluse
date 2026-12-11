import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  Bell,
  Bot,
  ChevronRight,
  Compass,
  Cpu,
  LayoutDashboard,
  Leaf,
  Map,
  Menu,
  Radio,
  RefreshCw,
  Settings,
  ShieldAlert,
  Sparkles,
  X,
} from "lucide-react";
import { PRESET_LOCATIONS } from "../utils/formatters";

const NAV_GROUPS = [
  {
    title: "Intelligence",
    items: [
      { id: "overview", label: "Overview", icon: LayoutDashboard },
      { id: "monitoring", label: "Live Monitoring", icon: Radio },
      { id: "map", label: "Risk Map", icon: Map },
    ],
  },
  {
    title: "Early Warning",
    items: [
      { id: "ai-warning", label: "AI Early Warning", icon: Cpu },
      { id: "alerts", label: "Alert Center", icon: Bell },
      { id: "reporting", label: "Hazard Reporting", icon: ShieldAlert },
    ],
  },
  {
    title: "Insights & Action",
    items: [
      { id: "analytics", label: "Analytics", icon: BarChart3 },
      { id: "recommendations", label: "Smart Advisories", icon: Sparkles },
      { id: "assistant", label: "EcoPulse AI Assistant", icon: Bot },
      { id: "settings", label: "Settings", icon: Settings },
    ],
  },
];

const ALL_NAV_ITEMS = NAV_GROUPS.flatMap((g) => g.items);

export default function Layout({
  activeTab,
  onSelectTab,
  location,
  onChangeLocation,
  mode,
  onChangeMode,
  scenario,
  scenarios,
  onChangeScenario,
  activeAlertsCount,
  apiHealth,
  onRefresh,
  refreshing,
  notify,
  children,
}) {
  const [mobileOpen, setMobileOpen] = useState(false);
  const [customLat, setCustomLat] = useState(String(location.latitude));
  const [customLon, setCustomLon] = useState(String(location.longitude));
  const [customName, setCustomName] = useState(location.name);
  const [showCoordModal, setShowCoordModal] = useState(false);

  useEffect(() => {
    setCustomLat(String(location.latitude));
    setCustomLon(String(location.longitude));
    setCustomName(location.name);
  }, [location.name, location.latitude, location.longitude]);

  const handlePresetChange = (e) => {
    const picked = PRESET_LOCATIONS.find((p) => p.name === e.target.value);
    if (picked) {
      onChangeLocation(picked);
    }
  };

  const handleUseBrowserGps = () => {
    if (!navigator.geolocation) {
      if (notify) notify("Browser geolocation is not supported on this device.", "error");
      return;
    }
    navigator.geolocation.getCurrentPosition(
      (pos) => {
        const nextLoc = {
          name: "Current GPS Location",
          latitude: Number(pos.coords.latitude.toFixed(4)),
          longitude: Number(pos.coords.longitude.toFixed(4)),
        };
        onChangeLocation(nextLoc);
        if (notify) notify(`Centered telemetry on GPS (${nextLoc.latitude}, ${nextLoc.longitude}).`);
      },
      (geoErr) => {
        if (notify) {
          notify(
            geoErr?.message || "Location access denied. Select a preset city or enter coordinates.",
            "error"
          );
        }
      },
      { timeout: 8000 }
    );
  };

  const handleApplyCustom = (e) => {
    e.preventDefault();
    const latNum = parseFloat(customLat);
    const lonNum = parseFloat(customLon);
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
    onChangeLocation({
      name: customName.trim() || "Custom Coordinates",
      latitude: Number(latNum.toFixed(4)),
      longitude: Number(lonNum.toFixed(4)),
    });
    setShowCoordModal(false);
  };

  const renderNavList = (onPick) => (
    <div className="space-y-5">
      {NAV_GROUPS.map((group) => (
        <div key={group.title}>
          <div className="px-3 mb-2 text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-300/45">
            {group.title}
          </div>
          <div className="space-y-1">
            {group.items.map((item) => {
              const Icon = item.icon;
              const active = activeTab === item.id;
              return (
                <button
                  key={item.id}
                  type="button"
                  onClick={() => onPick(item.id)}
                  className={`group relative w-full flex items-center justify-between rounded-xl px-3.5 py-2.5 text-[13px] font-medium transition-all duration-150 ${
                    active
                      ? "bg-gradient-to-r from-emerald-500/20 via-emerald-500/10 to-cyan-500/10 text-white border border-emerald-400/30 shadow-sm"
                      : "text-emerald-100/65 hover:bg-forest-850/90 hover:text-emerald-50 border border-transparent"
                  }`}
                >
                  {active && (
                    <span className="absolute left-0 top-2 bottom-2 w-1 rounded-r-full bg-gradient-to-b from-emerald-400 to-cyan-400" />
                  )}
                  <span className="flex items-center gap-3">
                    <Icon
                      className={`h-4 w-4 transition-colors ${
                        active
                          ? "text-cyan-300"
                          : "text-emerald-400/65 group-hover:text-emerald-300"
                      }`}
                    />
                    {item.label}
                  </span>
                  {item.id === "alerts" && activeAlertsCount > 0 ? (
                    <span className="rounded-full bg-red-500/25 border border-red-400/45 px-2 py-0.5 font-mono text-[10px] font-bold text-red-200">
                      {activeAlertsCount}
                    </span>
                  ) : active ? (
                    <ChevronRight className="h-3.5 w-3.5 text-emerald-300/60" />
                  ) : null}
                </button>
              );
            })}
          </div>
        </div>
      ))}
    </div>
  );

  const currentNav = ALL_NAV_ITEMS.find((n) => n.id === activeTab);

  return (
    <div className="min-h-screen bg-[radial-gradient(ellipse_at_top_right,_rgba(6,182,212,0.11),_transparent_42%),radial-gradient(ellipse_at_bottom_left,_rgba(16,185,129,0.12),_transparent_48%)] bg-forest-950 bg-eco-grid text-emerald-50 flex">
      {/* Desktop Sidebar */}
      <aside className="hidden lg:flex lg:w-[272px] lg:flex-col lg:fixed lg:inset-y-0 border-r border-emerald-400/15 bg-forest-900/92 backdrop-blur-2xl z-30">
        <div className="flex items-center gap-3.5 px-5 py-5 border-b border-emerald-400/12">
          <div className="relative flex h-10 w-10 items-center justify-center rounded-xl bg-gradient-to-br from-emerald-400 via-emerald-500 to-cyan-500 text-forest-950 shadow-glow-emerald">
            <Leaf className="h-5 w-5 stroke-[2.4]" />
            <span className="absolute -bottom-0.5 -right-0.5 h-2.5 w-2.5 rounded-full bg-cyan-300 ring-2 ring-forest-900" />
          </div>
          <div>
            <div className="flex items-center gap-2">
              <span className="text-base font-extrabold tracking-tight text-white">
                EcoPulse
              </span>
              <span className="rounded-md border border-emerald-400/30 bg-emerald-500/15 px-1.5 py-0.5 font-mono text-[9px] font-semibold uppercase text-emerald-300">
                AI
              </span>
            </div>
            <div className="text-[11px] font-medium text-cyan-300/85">
              Know the Air. Protect Tomorrow.
            </div>
          </div>
        </div>

        <nav className="flex-1 overflow-y-auto px-3.5 py-5">
          {renderNavList(onSelectTab)}
        </nav>

        <div className="p-4 border-t border-emerald-400/12">
          <div className="rounded-2xl border border-emerald-400/15 bg-forest-950/80 p-3.5 space-y-2 text-xs">
            <div className="flex items-center justify-between">
              <span className="text-[11px] font-semibold text-emerald-200/70">
                Platform Telemetry
              </span>
              <span
                className={`inline-flex items-center gap-1.5 font-mono text-[11px] font-semibold ${
                  apiHealth?.database_connected ? "text-emerald-300" : "text-amber-300"
                }`}
              >
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    apiHealth?.database_connected
                      ? "bg-emerald-400 animate-pulse"
                      : "bg-amber-400"
                  }`}
                />
                {apiHealth?.database_connected ? "Online" : "Checking"}
              </span>
            </div>
            <div className="flex items-center justify-between text-[11px] text-emerald-200/55">
              <span>ML Engine</span>
              <span className="font-mono text-cyan-300">
                {apiHealth?.ml_engine?.ml_trained ? "IsoForest" : "Rules"}
              </span>
            </div>
            <div className="flex items-center justify-between text-[11px] text-emerald-200/55">
              <span>Mode</span>
              <span
                className={`font-mono font-semibold ${
                  mode === "demo" ? "text-amber-300" : "text-emerald-300"
                }`}
              >
                {mode === "demo" ? "DEMO" : "LIVE API"}
              </span>
            </div>
          </div>
        </div>
      </aside>

      {/* Mobile Drawer */}
      {mobileOpen && (
        <div className="fixed inset-0 z-50 lg:hidden flex">
          <div
            className="fixed inset-0 bg-black/75 backdrop-blur-sm"
            onClick={() => setMobileOpen(false)}
          />
          <div className="relative w-72 max-w-[85vw] bg-forest-900 border-r border-emerald-400/25 p-4 flex flex-col z-10">
            <div className="flex items-center justify-between pb-4 border-b border-emerald-400/15">
              <div className="flex items-center gap-2.5">
                <div className="flex h-8 w-8 items-center justify-center rounded-lg bg-gradient-to-br from-emerald-400 to-cyan-500 text-forest-950">
                  <Leaf className="h-4 w-4 stroke-[2.4]" />
                </div>
                <span className="font-bold text-white">EcoPulse</span>
              </div>
              <button
                type="button"
                onClick={() => setMobileOpen(false)}
                className="rounded-lg p-1.5 text-emerald-200 hover:bg-forest-800"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <nav className="mt-4 flex-1 overflow-y-auto">
              {renderNavList((id) => {
                onSelectTab(id);
                setMobileOpen(false);
              })}
            </nav>
          </div>
        </div>
      )}

      {/* Main Content Area */}
      <div className="flex-1 lg:pl-[272px] flex flex-col min-w-0">
        {/* Top Command Bar */}
        <header className="sticky top-0 z-20 border-b border-emerald-400/15 bg-forest-950/85 backdrop-blur-2xl px-4 sm:px-6 lg:px-8 py-3.5">
          <div className="flex flex-wrap items-center justify-between gap-3 max-w-[1440px] mx-auto">
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => setMobileOpen(true)}
                className="lg:hidden rounded-xl border border-emerald-500/25 bg-forest-900 p-2 text-emerald-200 hover:bg-forest-850"
              >
                <Menu className="h-5 w-5" />
              </button>
              <div>
                <div className="flex items-center gap-1.5 text-[10px] font-bold uppercase tracking-[0.14em] text-emerald-400/90">
                  <span>Smart Environmental Intelligence</span>
                  <span className="text-emerald-500/50">•</span>
                  <span className="font-mono text-cyan-300/80">
                    {location.latitude.toFixed(2)}°, {location.longitude.toFixed(2)}°
                  </span>
                </div>
                <h1 className="text-sm sm:text-base font-bold tracking-tight text-white">
                  {currentNav?.label || "Overview"}
                </h1>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              {/* Location Selector */}
              <div className="flex items-center gap-1.5 rounded-xl border border-emerald-400/20 bg-forest-900/90 px-2.5 py-1.5 shadow-inner">
                <Compass className="h-3.5 w-3.5 text-cyan-300 shrink-0" />
                <select
                  value={
                    PRESET_LOCATIONS.some((p) => p.name === location.name)
                      ? location.name
                      : "__custom__"
                  }
                  onChange={handlePresetChange}
                  className="bg-transparent text-xs font-semibold text-emerald-50 focus:outline-none cursor-pointer"
                >
                  {PRESET_LOCATIONS.map((loc) => (
                    <option
                      key={loc.name}
                      value={loc.name}
                      className="bg-forest-900 text-emerald-100"
                    >
                      {loc.name}
                    </option>
                  ))}
                  {!PRESET_LOCATIONS.some((p) => p.name === location.name) && (
                    <option value="__custom__" className="bg-forest-900 text-emerald-100">
                      {location.name}
                    </option>
                  )}
                </select>
                <button
                  type="button"
                  onClick={() => setShowCoordModal((v) => !v)}
                  className="rounded-md border border-emerald-500/25 bg-forest-950/70 px-1.5 py-0.5 text-[10px] font-medium text-emerald-300 transition hover:bg-emerald-500/20"
                  title="Enter custom coordinates"
                >
                  Coords
                </button>
                <button
                  type="button"
                  onClick={handleUseBrowserGps}
                  className="rounded-md border border-cyan-500/25 bg-cyan-500/10 px-1.5 py-0.5 text-[10px] font-semibold text-cyan-300 transition hover:bg-cyan-500/20"
                  title="Use browser GPS location"
                >
                  GPS
                </button>
              </div>

              {/* Live vs Demo Mode Segmented Control */}
              <div className="flex items-center rounded-xl border border-emerald-400/20 bg-forest-900/90 p-1">
                <button
                  type="button"
                  onClick={() => onChangeMode("live")}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-all ${
                    mode === "live"
                      ? "bg-gradient-to-r from-emerald-500 to-emerald-400 text-forest-950 shadow-sm"
                      : "text-emerald-200/70 hover:text-white"
                  }`}
                >
                  Live Data
                </button>
                <button
                  type="button"
                  onClick={() => onChangeMode("demo")}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition-all ${
                    mode === "demo"
                      ? "bg-amber-400 text-forest-950 shadow-sm"
                      : "text-emerald-200/70 hover:text-white"
                  }`}
                >
                  Demo Mode
                </button>
              </div>

              <button
                type="button"
                onClick={onRefresh}
                disabled={refreshing}
                className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/30 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/20 disabled:opacity-50"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                <span className="hidden sm:inline">Refresh</span>
              </button>
            </div>
          </div>

          {/* Custom Coordinate Bar */}
          {showCoordModal && (
            <form
              onSubmit={handleApplyCustom}
              className="mt-3 max-w-[1440px] mx-auto flex flex-wrap items-center gap-2 rounded-xl border border-emerald-400/25 bg-forest-900/95 p-3 animate-fade-in"
            >
              <input
                type="text"
                value={customName}
                onChange={(e) => setCustomName(e.target.value)}
                placeholder="Location Label"
                className="rounded-lg border border-emerald-500/25 bg-forest-950 px-3 py-1.5 text-xs text-emerald-50 focus:border-cyan-400 focus:outline-none"
              />
              <input
                type="number"
                step="0.0001"
                value={customLat}
                onChange={(e) => setCustomLat(e.target.value)}
                placeholder="Latitude"
                className="w-28 rounded-lg border border-emerald-500/25 bg-forest-950 px-3 py-1.5 font-mono text-xs text-emerald-50 focus:border-cyan-400 focus:outline-none"
              />
              <input
                type="number"
                step="0.0001"
                value={customLon}
                onChange={(e) => setCustomLon(e.target.value)}
                placeholder="Longitude"
                className="w-28 rounded-lg border border-emerald-500/25 bg-forest-950 px-3 py-1.5 font-mono text-xs text-emerald-50 focus:border-cyan-400 focus:outline-none"
              />
              <button
                type="submit"
                className="rounded-lg bg-emerald-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 hover:bg-emerald-400"
              >
                Apply Target
              </button>
              <button
                type="button"
                onClick={() => setShowCoordModal(false)}
                className="rounded-lg px-2.5 py-1.5 text-xs text-emerald-200/70 hover:text-white"
              >
                Cancel
              </button>
            </form>
          )}

          {/* Explicit Demo Mode Banner & Scenario Switcher */}
          {mode === "demo" && (
            <div className="mt-3 max-w-[1440px] mx-auto rounded-xl border border-amber-400/40 bg-forest-900/90 bg-demo-stripe px-3.5 py-2.5 flex flex-wrap items-center justify-between gap-3 animate-fade-in">
              <div className="flex items-center gap-2.5">
                <span className="flex h-7 w-7 items-center justify-center rounded-lg bg-amber-400/20 border border-amber-400/35 shrink-0">
                  <AlertTriangle className="h-4 w-4 text-amber-300" />
                </span>
                <div className="text-xs leading-snug">
                  <span className="font-bold uppercase tracking-wider text-amber-200">
                    Demo Mode — Simulated Telemetry
                  </span>
                  <span className="hidden md:inline ml-2 text-amber-100/75">
                    Synthetic scenario data for demonstration only (isolated from live records).
                  </span>
                </div>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {(scenarios || []).map((sc) => (
                  <button
                    key={sc.id}
                    type="button"
                    onClick={() => onChangeScenario(sc.id)}
                    className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition-all border ${
                      scenario === sc.id
                        ? "border-amber-300 bg-amber-400 text-forest-950 shadow-sm"
                        : "border-amber-400/25 bg-forest-950/70 text-amber-200 hover:bg-amber-400/20"
                    }`}
                    title={sc.description}
                  >
                    {sc.badge || sc.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </header>

        {/* Page Body */}
        <main className="flex-1 p-4 sm:p-6 lg:p-8 max-w-[1440px] w-full mx-auto">
          {children}
        </main>
      </div>
    </div>
  );
}
