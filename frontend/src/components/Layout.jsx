import React, { useEffect, useMemo, useState } from "react";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  Bell,
  Bot,
  Cpu,
  Database,
  LayoutDashboard,
  Leaf,
  Map as MapIcon,
  Menu,
  Moon,
  Radio,
  RefreshCw,
  Route,
  Settings,
  ShieldAlert,
  Sparkles,
  Sun,
  TrendingUp,
  X,
} from "lucide-react";
import LiquidToggle from "./LiquidToggle";
import LocationSelector from "./LocationSelector";
import NotificationBell from "./NotificationBell";

const PRIMARY_NAV_ITEMS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "monitoring", label: "Live", fullLabel: "Live Monitoring", icon: Radio },
  { id: "map", label: "Risk Map", icon: MapIcon },
  { id: "travel", label: "Travel Risk", fullLabel: "Travel Risk Checker", icon: Route },
  { id: "analytics", label: "Analytics", fullLabel: "Environmental Analytics", icon: BarChart3 },
  { id: "ai-warning", label: "AI Risk", fullLabel: "AI Risk Intelligence", icon: Cpu },
  { id: "predictive", label: "Predict AI", fullLabel: "Predictive Environmental Risk Intelligence", icon: TrendingUp },
  { id: "alerts", label: "Alerts", icon: Bell, hasBadge: true },
  { id: "reporting", label: "Reports", fullLabel: "Citizen Reports", icon: ShieldAlert },
  { id: "data-sources", label: "Sources", fullLabel: "Data Sources", icon: Database },
  { id: "settings", label: "Settings", icon: Settings },
];

const SECONDARY_TOOL_ITEMS = [
  { id: "assistant", label: "AI Assistant", icon: Bot },
  { id: "recommendations", label: "Advisories", icon: Sparkles },
];

const ALL_NAV_ITEMS = [...PRIMARY_NAV_ITEMS, ...SECONDARY_TOOL_ITEMS];
const PRIMARY_IDS = new Set(PRIMARY_NAV_ITEMS.map((i) => i.id));

const MOBILE_BOTTOM_TABS = [
  { id: "overview", label: "Overview", icon: LayoutDashboard },
  { id: "monitoring", label: "Live", icon: Activity },
  { id: "map", label: "Map", icon: MapIcon },
  { id: "travel", label: "Travel", icon: Route },
  { id: "alerts", label: "Alerts", icon: Bell, hasBadge: true },
];

export default function Layout({
  activeTab,
  onSelectTab,
  location,
  onChangeLocation,
  onChangeRadius,
  onStartMapSelection,
  mapPickActive = false,
  lastUpdated = null,
  mode,
  onChangeMode,
  switchingMode = false,
  scenario,
  scenarios,
  onChangeScenario,
  theme = "dark",
  onChangeTheme,
  activeAlertsCount = 0,
  notifications = [],
  unreadNotifications = 0,
  onMarkNotificationRead,
  onMarkAllNotificationsRead,
  onInspectAlertNotification,
  apiHealth,
  onRefresh,
  refreshing,
  notify,
  children,
}) {
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);

  useEffect(() => {
    if (!mobileMenuOpen) return undefined;
    const onKey = (e) => {
      if (e.key === "Escape") setMobileMenuOpen(false);
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [mobileMenuOpen]);

  const navToggleOptions = useMemo(
    () =>
      PRIMARY_NAV_ITEMS.map((item) => ({
        id: item.id,
        label: item.label,
        icon: item.icon,
        badge: item.hasBadge ? activeAlertsCount : 0,
      })),
    [activeAlertsCount]
  );

  const modeToggleOptions = useMemo(
    () => [
      { id: "live", label: "Live" },
      {
        id: "demo",
        label: switchingMode ? "..." : "Demo",
        accent: "amber",
      },
    ],
    [switchingMode]
  );

  const themeToggleOptions = useMemo(
    () => [
      { id: "dark", label: "Dark", icon: Moon },
      { id: "light", label: "Light", icon: Sun },
    ],
    []
  );

  const currentNav = ALL_NAV_ITEMS.find((n) => n.id === activeTab);

  return (
    <div className="ecopulse-canvas min-h-screen flex flex-col text-[#E8F5EF]">
      {/* Compact Sticky Command Header + Segmented Navigation Toggle */}
      <header className="liquid-glass-header sticky top-0 z-40 px-4 sm:px-6 lg:px-8 py-2.5">
        <div className="max-w-[1440px] mx-auto space-y-2">
          {/* Top Bar: Brand + Location Selector + Mode/Theme/Refresh Controls */}
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex items-center gap-3 min-w-0">
              <button
                type="button"
                aria-label="Open navigation menu"
                onClick={() => setMobileMenuOpen(true)}
                className="xl:hidden liquid-glass-pill p-2 text-[#E8F5EF]"
              >
                <Menu className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={() => onSelectTab("overview")}
                className="flex items-center gap-2.5 text-left shrink-0"
              >
                <div className="flex h-8 w-8 items-center justify-center rounded-xl bg-gradient-to-br from-[#18C995] to-[#36BFC4] text-[#071512] shadow-glow-emerald">
                  <Leaf className="h-4 w-4 stroke-[2.4]" />
                </div>
                <div>
                  <div className="flex items-center gap-1.5">
                    <span className="font-extrabold text-sm tracking-tight text-[#E8F5EF]">
                      EcoPulse
                    </span>
                    <span className="rounded border border-[#18C995]/30 bg-[#18C995]/15 px-1 py-0.5 font-mono text-[9px] font-bold uppercase text-[#18C995]">
                      AI
                    </span>
                  </div>
                  <div className="hidden sm:block text-[10.5px] text-[#91AAA0] leading-none">
                    {currentNav?.fullLabel || currentNav?.label || "Command Center"}
                  </div>
                </div>
              </button>

              {/* Compact Backend Status Pill */}
              <div className="hidden xl:flex items-center gap-2 rounded-full border border-emerald-500/15 bg-[#0B1B17]/80 px-2.5 py-1 text-[11px] text-[#91AAA0]">
                <span
                  className={`h-1.5 w-1.5 rounded-full ${
                    apiHealth?.database_connected ? "bg-[#18C995]" : "bg-[#F4B942]"
                  }`}
                />
                <span>{apiHealth?.database_connected ? "API Online" : "Syncing"}</span>
                <span>•</span>
                <span className="font-mono text-[#36BFC4]">
                  {apiHealth?.ml_engine?.ml_trained ? "IsoForest" : "Rules"}
                </span>
              </div>
            </div>

            <div className="flex flex-wrap items-center gap-2">
              <LocationSelector
                location={location}
                onSelectLocation={onChangeLocation}
                onChangeRadius={onChangeRadius}
                onStartMapSelection={onStartMapSelection}
                mapPickActive={mapPickActive}
                lastUpdated={lastUpdated}
                notify={notify}
              />

              <LiquidToggle
                ariaLabel="Telemetry mode: Live or Demo"
                options={modeToggleOptions}
                value={mode}
                onChange={(nextMode) => onChangeMode(nextMode)}
                disabled={switchingMode}
                size="sm"
              />

              {onChangeTheme && (
                <LiquidToggle
                  ariaLabel="Color theme: Dark or Light mode"
                  options={themeToggleOptions}
                  value={theme}
                  onChange={onChangeTheme}
                  size="sm"
                />
              )}

              <NotificationBell
                notifications={notifications}
                unreadCount={unreadNotifications}
                onMarkRead={onMarkNotificationRead}
                onMarkAllRead={onMarkAllNotificationsRead}
                onInspectAlert={onInspectAlertNotification}
                onOpenAlertCenter={() => onSelectTab("alerts")}
              />

              <button
                type="button"
                onClick={onRefresh}
                disabled={refreshing}
                aria-label="Refresh telemetry"
                className="liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] disabled:opacity-55"
              >
                <RefreshCw className={`h-3.5 w-3.5 ${refreshing ? "animate-spin" : ""}`} />
                <span className="hidden lg:inline">Refresh</span>
              </button>
            </div>
          </div>

          {/* Primary Segmented Navigation Toggle (Replaces Desktop/Tablet Sidebar) */}
          <div className="hidden md:flex items-center justify-between gap-2.5 pt-1 border-t border-emerald-500/10">
            <div className="flex-1 min-w-0 overflow-x-auto py-2 -my-1.5">
              <LiquidToggle
                ariaLabel="Primary section navigation toggle"
                options={navToggleOptions}
                value={PRIMARY_IDS.has(activeTab) ? activeTab : "__none__"}
                onChange={onSelectTab}
                size="sm"
              />
            </div>

            <div className="flex items-center gap-1.5 shrink-0">
              {SECONDARY_TOOL_ITEMS.map((tool) => {
                const Icon = tool.icon;
                const active = activeTab === tool.id;
                return (
                  <button
                    key={tool.id}
                    type="button"
                    onClick={() => onSelectTab(tool.id)}
                    className={`liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1 text-xs font-semibold transition ${
                      active
                        ? "border-[#36BFC4] bg-[#36BFC4]/15 text-[#E8F5EF]"
                        : "text-[#91AAA0] hover:text-[#E8F5EF]"
                    }`}
                  >
                    <Icon className="h-3.5 w-3.5 text-[#36BFC4]" />
                    <span>{tool.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Explicit Demo Mode Banner */}
          {mode === "demo" && (
            <div className="liquid-glass-subcard bg-demo-stripe rounded-xl border border-[#F4B942]/35 px-3 py-2 flex flex-wrap items-center justify-between gap-2 animate-fade-in">
              <div className="flex items-center gap-2 text-xs">
                <AlertTriangle className="h-4 w-4 text-[#F4B942] shrink-0" />
                <span className="font-bold uppercase tracking-wider text-[#F4B942]">
                  Demo Mode — Simulated Data
                </span>
                <span className="hidden lg:inline text-[#91AAA0]">
                  Isolated from live telemetry feeds.
                </span>
              </div>
              <div className="flex flex-wrap items-center gap-1.5">
                {(scenarios || []).map((sc) => (
                  <button
                    key={sc.id}
                    type="button"
                    disabled={switchingMode}
                    onClick={() => onChangeScenario(sc.id)}
                    className={`rounded-full px-2.5 py-1 text-[11px] font-semibold transition border ${
                      scenario === sc.id
                        ? "border-[#F4B942] bg-[#F4B942] text-[#071512]"
                        : "border-[#F4B942]/30 bg-[#10231E]/80 text-[#E8F5EF] hover:border-[#F4B942]/60"
                    }`}
                    title={sc.description}
                  >
                    {sc.badge || sc.name}
                  </button>
                ))}
              </div>
            </div>
          )}
        </div>
      </header>

      {/* Main Content Area (Full Centered Width Without Left Sidebar) */}
      <main className="flex-1 w-full max-w-[1440px] mx-auto px-4 sm:px-6 lg:px-8 pt-5 pb-24 md:pb-10">
        {children}
      </main>

      {/* Slide-out Navigation Drawer for Mobile & Compact Desktop Viewports */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-[70] flex xl:hidden">
          <div
            className="fixed inset-0 bg-black/65 backdrop-blur-sm"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="liquid-glass-sidebar relative w-72 max-w-[85vw] h-full p-4 flex flex-col z-10 animate-fade-in">
            <div className="flex items-center justify-between pb-3 border-b border-emerald-500/15">
              <span className="font-bold text-sm text-[#E8F5EF]">EcoPulse Sections</span>
              <button
                type="button"
                aria-label="Close navigation menu"
                onClick={() => setMobileMenuOpen(false)}
                className="rounded-lg p-1.5 text-[#91AAA0] hover:text-[#E8F5EF]"
              >
                <X className="h-5 w-5" />
              </button>
            </div>
            <div className="mt-3 flex-1 overflow-y-auto space-y-1">
              {ALL_NAV_ITEMS.map((item) => {
                const Icon = item.icon;
                const active = activeTab === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => {
                      onSelectTab(item.id);
                      setMobileMenuOpen(false);
                    }}
                    className={`w-full flex items-center justify-between gap-2.5 rounded-xl px-3 py-2.5 text-xs font-semibold transition ${
                      active
                        ? "bg-[#18C995]/15 border border-[#18C995]/35 text-[#E8F5EF]"
                        : "text-[#91AAA0] hover:text-[#E8F5EF]"
                    }`}
                  >
                    <span className="flex items-center gap-2.5">
                      <Icon className={`h-4 w-4 ${active ? "text-[#18C995]" : "text-[#91AAA0]"}`} />
                      {item.fullLabel || item.label}
                    </span>
                    {item.hasBadge && activeAlertsCount > 0 && (
                      <span className="rounded-full bg-[#F06464]/20 px-2 py-0.5 font-mono text-[10px] text-[#F06464]">
                        {activeAlertsCount}
                      </span>
                    )}
                  </button>
                );
              })}
            </div>
          </div>
        </div>
      )}

      {/* Mobile-Only Bottom Navigation Bar */}
      <nav
        aria-label="Mobile navigation"
        className="md:hidden fixed bottom-0 inset-x-0 z-50 border-t border-emerald-500/20 bg-[#0A1A16]/95 backdrop-blur-md px-2 py-1.5 flex items-center justify-around shadow-2xl"
      >
        {MOBILE_BOTTOM_TABS.map((tab) => {
          const Icon = tab.icon;
          const active = activeTab === tab.id;
          return (
            <button
              key={tab.id}
              type="button"
              onClick={() => onSelectTab(tab.id)}
              className={`relative flex flex-col items-center justify-center gap-0.5 rounded-xl px-3 py-1.5 text-[11px] font-semibold transition ${
                active ? "text-[#18C995]" : "text-[#91AAA0]"
              }`}
            >
              <Icon className="h-4 w-4" />
              <span>{tab.label}</span>
              {tab.hasBadge && activeAlertsCount > 0 && (
                <span className="absolute top-1 right-2 h-2 w-2 rounded-full bg-[#F06464]" />
              )}
            </button>
          );
        })}
        <button
          type="button"
          onClick={() => setMobileMenuOpen(true)}
          className="flex flex-col items-center justify-center gap-0.5 rounded-xl px-3 py-1.5 text-[11px] font-semibold text-[#91AAA0]"
        >
          <Menu className="h-4 w-4" />
          <span>More</span>
        </button>
      </nav>
    </div>
  );
}
