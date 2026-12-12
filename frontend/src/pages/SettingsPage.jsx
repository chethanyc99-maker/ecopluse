import React, { useEffect, useState } from "react";
import {
  Bell,
  BellOff,
  CheckCircle2,
  Database,
  Map,
  MapPin,
  Moon,
  Plus,
  RefreshCw,
  Send,
  Settings,
  ShieldAlert,
  Sliders,
  Smartphone,
  Sun,
  X,
} from "lucide-react";
import { api } from "../api/client";
import LiquidSwitch from "../components/LiquidSwitch";
import LiquidToggle from "../components/LiquidToggle";
import { ErrorState, LoadingState, SectionCard } from "../components/StatusViews";
import {
  getBrowserNotificationState,
  getExistingPushSubscription,
  hashEndpointPrefix,
  registerNotificationServiceWorker,
  requestBrowserNotificationPermission,
  subscribeToWebPush,
  unsubscribeFromWebPush,
} from "../utils/notifications";
import { formatTimestamp, PRESET_LOCATIONS, SEARCH_RADII_KM } from "../utils/formatters";

const ALERT_CATEGORY_OPTIONS = [
  { id: "air_pollution", label: "Air Pollution & Gases" },
  { id: "heat_stress", label: "Extreme Heat" },
  { id: "anomaly", label: "AI Anomalies" },
  { id: "fire_thermal", label: "Fire / FIRMS Thermal" },
  { id: "community_reports", label: "Community Reports" },
  { id: "predictive_warning", label: "Predictive Warnings" },
];

export default function SettingsPage({
  location,
  mode,
  onChangeMode,
  switchingMode = false,
  scenario,
  scenarios,
  onChangeScenario,
  theme = "dark",
  onChangeTheme,
  preferences,
  onUpdatePreferences,
  onAlertPrefsChanged,
  deferredInstallPrompt = null,
  onTriggerPwaInstall,
  onNavigate,
  notify,
}) {
  const [sysConfig, setSysConfig] = useState(null);
  const [alertPrefs, setAlertPrefs] = useState(null);
  const [pushStatus, setPushStatus] = useState(null);
  const [localEndpoint, setLocalEndpoint] = useState(null);
  const [pushBusy, setPushBusy] = useState(false);
  const [testPushResult, setTestPushResult] = useState(null);
  const [browserState, setBrowserState] = useState(() => getBrowserNotificationState());
  const [savingPrefs, setSavingPrefs] = useState(false);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadConfig = async () => {
    setLoading(true);
    setError(null);
    try {
      const existingSub = await getExistingPushSubscription();
      const ep = existingSub?.endpoint || null;
      setLocalEndpoint(ep);
      const epHash = ep ? await hashEndpointPrefix(ep) : "";

      const [sysRes, prefRes, pushRes] = await Promise.all([
        api.getSystemSettings(),
        api.getAlertPreferences().catch(() => null),
        api.getPushStatus(epHash ? { endpoint_hash: epHash } : {}).catch(() => null),
      ]);
      setSysConfig(sysRes);
      if (prefRes) setAlertPrefs(prefRes);
      if (pushRes) setPushStatus(pushRes);
      setBrowserState(getBrowserNotificationState());
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConfig();
    registerNotificationServiceWorker();
  }, []);

  const handleEnablePhonePush = async () => {
    setPushBusy(true);
    setTestPushResult(null);
    try {
      const st = await api.getPushStatus();
      if (!st?.vapid_configured || !st?.vapid_public_key) {
        throw new Error(
          "Server VAPID keys are unconfigured. Run `python backend/scripts/setup_pwa_and_vapid.py` or set VAPID_PUBLIC_KEY / VAPID_PRIVATE_KEY / VAPID_SUBJECT in backend/.env."
        );
      }
      const subPayload = await subscribeToWebPush(st.vapid_public_key);
      await api.subscribePush({
        endpoint: subPayload.endpoint,
        keys: subPayload.keys,
        location_name: location?.displayName || location?.name,
        latitude: location?.latitude,
        longitude: location?.longitude,
        notification_radius: Number(alertPrefs?.notification_radius || location?.radiusKm || 10),
      });
      await persistAlertPrefs({ browser_notifications_enabled: true });
      await loadConfig();
      if (notify) {
        notify("Phone push notifications enabled and subscription stored on GreenPulse server.");
      }
    } catch (err) {
      setBrowserState(getBrowserNotificationState());
      if (notify) notify(err.message || "Could not enable phone notifications.", "error");
    } finally {
      setPushBusy(false);
    }
  };

  const handleDisablePhonePush = async () => {
    setPushBusy(true);
    try {
      const removedEp = await unsubscribeFromWebPush();
      const targetEp = removedEp || localEndpoint;
      if (targetEp) {
        await api.unsubscribePush({ endpoint: targetEp });
      }
      await persistAlertPrefs({ browser_notifications_enabled: false });
      setLocalEndpoint(null);
      await loadConfig();
      if (notify) notify("Unsubscribed this device from Web Push alerts.");
    } catch (err) {
      if (notify) notify(err.message || "Failed to unsubscribe device.", "error");
    } finally {
      setPushBusy(false);
    }
  };

  const handleSendTestPush = async () => {
    setPushBusy(true);
    setTestPushResult(null);
    try {
      const res = await api.sendTestPush(
        localEndpoint ? { endpoint: localEndpoint } : {}
      );
      setTestPushResult({
        ok: Boolean(res?.accepted_by_push_service),
        message: res?.message || "Push request completed.",
      });
      if (notify) {
        notify(
          res?.message || "Push gateway response received.",
          res?.accepted_by_push_service ? "success" : "error"
        );
      }
    } catch (err) {
      setTestPushResult({ ok: false, message: err.message });
      if (notify) notify(err.message || "Push test failed.", "error");
    } finally {
      setPushBusy(false);
    }
  };

  const persistAlertPrefs = async (patch, successMessage) => {
    setSavingPrefs(true);
    try {
      const updated = await api.updateAlertPreferences(patch);
      setAlertPrefs(updated);
      if (onAlertPrefsChanged) onAlertPrefsChanged(updated);
      if (notify && successMessage) notify(successMessage);
    } catch (err) {
      if (notify) notify(err.message || "Could not save alert preferences.", "error");
    } finally {
      setSavingPrefs(false);
    }
  };

  const handleEnableBrowserPermission = async () => {
    const res = await requestBrowserNotificationPermission();
    setBrowserState(getBrowserNotificationState());
    if (res.status === "granted") {
      await persistAlertPrefs(
        { browser_notifications_enabled: true },
        "Browser notifications authorized via Service Worker."
      );
    } else if (res.status === "denied") {
      if (notify) {
        notify(
          "Browser notification permission was denied. Enable notifications in your browser site settings if needed.",
          "error"
        );
      }
      await persistAlertPrefs({ browser_notifications_enabled: false });
    } else if (res.status === "unsupported") {
      if (notify) notify("Browser Notifications or Service Workers are not supported here.", "error");
    }
  };

  const handleToggleAlertCategory = async (catId) => {
    if (!alertPrefs) return;
    const current = alertPrefs.enabled_categories || [];
    const exists = current.includes(catId);
    const next = exists ? current.filter((c) => c !== catId) : [...current, catId];
    await persistAlertPrefs(
      { enabled_categories: next },
      "Updated monitored alert categories."
    );
  };

  const handleAddMonitoredLocation = async (locItem) => {
    if (!alertPrefs || !locItem) return;
    const list = alertPrefs.monitored_locations || [];
    const lat = Number(locItem.latitude);
    const lon = Number(locItem.longitude);
    if (!Number.isFinite(lat) || !Number.isFinite(lon)) return;
    const already = list.some(
      (x) => Math.abs(x.latitude - lat) < 0.01 && Math.abs(x.longitude - lon) < 0.01
    );
    if (already) {
      if (notify) notify("Location is already in your monitored list.");
      return;
    }
    const next = [
      ...list,
      {
        location_name: locItem.displayName || locItem.name || locItem.location_name,
        latitude: lat,
        longitude: lon,
        radius_km: Number(locItem.radiusKm || alertPrefs.notification_radius || 10),
      },
    ];
    await persistAlertPrefs(
      { monitored_locations: next },
      `Added ${locItem.displayName || locItem.name} to background monitored locations.`
    );
  };

  const handleRemoveMonitoredLocation = async (idx) => {
    if (!alertPrefs) return;
    const next = (alertPrefs.monitored_locations || []).filter((_, i) => i !== idx);
    await persistAlertPrefs({ monitored_locations: next }, "Removed monitored location.");
  };

  if (loading && !sysConfig) {
    return <LoadingState message="Loading EcoPulse data-source and threshold settings..." />;
  }
  if (error && !sysConfig) {
    return <ErrorState title="Could not load settings" message={error} onRetry={loadConfig} />;
  }

  const providers = sysConfig?.providers || {};
  const thresholds = sysConfig?.thresholds || {};

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Data Source & API Configuration Status (Secrets Never Exposed) */}
        <SectionCard
          title="Environmental APIs & Backend Configuration"
          icon={Database}
          subtitle="Live connectivity posture loaded securely from backend .env (keys remain server-side only)"
          className="xl:col-span-7"
          action={
            <div className="flex items-center gap-2">
              {onNavigate && (
                <button
                  type="button"
                  onClick={() => onNavigate("data-sources")}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25"
                >
                  Open Data Sources →
                </button>
              )}
              <button
                type="button"
                onClick={loadConfig}
                className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-forest-850"
              >
                <RefreshCw className="h-3.5 w-3.5" />
                Re-check
              </button>
            </div>
          }
        >
          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3 text-xs">
            {[
              {
                key: "open_meteo",
                label: "Open-Meteo Weather & Air Quality",
                note: "No API key required — active worldwide",
              },
              {
                key: "openaq_v3",
                label: "OpenAQ v3 Ground Stations",
                note: "Set OPENAQ_API_KEY in backend/.env",
              },
              {
                key: "cpcb_data_gov_in",
                label: "Official CPCB India (data.gov.in)",
                note: "Set DATA_GOV_IN_API_KEY in backend/.env",
              },
              {
                key: "nasa_firms",
                label: "NASA FIRMS VIIRS Fire Detections",
                note: "Set NASA_FIRMS_MAP_KEY in backend/.env",
              },
              {
                key: "ai_assistant_llm",
                label: "EcoPulse AI Assistant Engine",
                note:
                  providers.ai_assistant_llm?.mode === "grounded_rule_engine_no_key_required"
                    ? "Grounded deterministic rule engine active (optional GEMINI_API_KEY unconfigured)"
                    : `LLM synthesis + grounded fallback (${providers.ai_assistant_llm?.mode})`,
              },
            ].map((item) => {
              const info = providers[item.key] || {};
              const configured = item.key === "ai_assistant_llm" ? true : Boolean(info.configured);
              return (
                <div
                  key={item.key}
                  className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5 space-y-1.5"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-white">{item.label}</span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                        configured
                          ? "bg-emerald-500/20 text-emerald-200 border border-emerald-400/35"
                          : "bg-amber-500/15 text-amber-200 border border-amber-400/30"
                      }`}
                    >
                      <CheckCircle2 className="h-3 w-3" />
                      {configured ? "Configured" : "Key Unset"}
                    </span>
                  </div>
                  <p className="text-[11px] text-emerald-200/70">{item.note}</p>
                </div>
              );
            })}

            <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5 space-y-1.5">
              <div className="flex items-center justify-between gap-2">
                <span className="font-semibold text-white">Database Engine</span>
                <span className="rounded-full border border-cyan-400/30 bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] font-bold uppercase text-cyan-200">
                  {sysConfig?.database_backend || "sqlite"}
                </span>
              </div>
              <p className="text-[11px] text-emerald-200/70">
                Portable SQLAlchemy schema ready for PostgreSQL migration via DATABASE_URL. Stale threshold:{" "}
                {sysConfig?.stale_data_threshold_minutes || 180}m.
              </p>
            </div>
          </div>
        </SectionCard>

        {/* Operational Mode & Hackathon Demo Scenario Controller */}
        <SectionCard
          title="Telemetry Mode & Demo Scenarios"
          icon={Sliders}
          subtitle="Switch seamlessly between live environmental APIs and isolated synthetic hackathon scenarios"
          className="xl:col-span-5"
        >
          <div className="space-y-4 text-xs">
            <LiquidToggle
              ariaLabel="Settings telemetry mode toggle"
              value={mode}
              onChange={onChangeMode}
              disabled={switchingMode}
              size="md"
              fullWidth={true}
              options={[
                { id: "live", label: "Live API Telemetry" },
                {
                  id: "demo",
                  label: switchingMode ? "Activating Demo..." : "Simulated Demo Mode",
                  accent: "amber",
                },
              ]}
            />

            <div className="space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-emerald-200/70">
                Available Controlled Demo Scenarios ({scenarios?.length || 0})
              </div>
              <div className="grid grid-cols-1 gap-2 max-h-60 overflow-y-auto pr-1">
                {(scenarios || []).map((sc) => (
                  <button
                    key={sc.id}
                    type="button"
                    disabled={switchingMode}
                    onClick={() => onChangeScenario(sc.id)}
                    className={`rounded-xl border p-3 text-left transition disabled:opacity-60 ${
                      mode === "demo" && scenario === sc.id
                        ? "border-amber-400/60 bg-amber-500/15"
                        : "border-emerald-400/15 bg-forest-950/70 hover:border-emerald-400/35"
                    }`}
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="font-bold text-white">{sc.name}</span>
                      <span className="rounded-md border border-amber-400/30 bg-amber-500/10 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                        {sc.badge}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-emerald-200/70 leading-snug">
                      {sc.description}
                    </p>
                  </button>
                ))}
              </div>
            </div>
          </div>
        </SectionCard>
      </div>

      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        {/* Map & Polling UI Preferences */}
        <SectionCard
          title="Map & Notification Preferences"
          icon={Map}
          subtitle="Persisted locally in your browser across sessions"
          className="xl:col-span-6"
        >
          <div className="space-y-4 text-xs">
            <div className="liquid-glass-subcard flex flex-wrap items-center justify-between gap-3 rounded-xl p-3.5">
              <div>
                <div className="font-semibold text-white">Liquid Glass Appearance</div>
                <div className="text-[11px] text-emerald-200/65">
                  Switch between Dark Emerald Obsidian and Frosted Light Emerald Glass
                </div>
              </div>
              {onChangeTheme && (
                <LiquidToggle
                  ariaLabel="Dashboard dark or light mode"
                  value={theme}
                  onChange={onChangeTheme}
                  size="sm"
                  options={[
                    { id: "dark", label: "Dark Mode", icon: Moon },
                    { id: "light", label: "Light Mode", icon: Sun },
                  ]}
                />
              )}
            </div>

            <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
              <div>
                <div className="font-semibold text-white">Default Risk Map Basemap</div>
                <div className="text-[11px] text-emerald-200/65">
                  Choose OpenStreetMap high-contrast Dark theme or standard Day theme
                </div>
              </div>
              <select
                value={preferences.basemapStyle}
                onChange={(e) => {
                  onUpdatePreferences({ basemapStyle: e.target.value });
                  if (notify) notify("Updated default GIS basemap preference.");
                }}
                className="rounded-xl border border-emerald-400/25 bg-forest-900 px-3 py-1.5 text-emerald-100"
              >
                <option value="dark">Dark OSM</option>
                <option value="standard">Day OSM</option>
              </select>
            </div>

            <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
              <div>
                <div className="font-semibold text-white">Enable Spatial Marker Clustering</div>
                <div className="text-[11px] text-emerald-200/65">
                  Groups dense stations and nearby citizen reports smoothly at zoomed-out scales
                </div>
              </div>
              <LiquidSwitch
                ariaLabel="Enable spatial marker clustering"
                checked={preferences.enableClustering}
                onChange={(checked) => {
                  onUpdatePreferences({ enableClustering: checked });
                  if (notify) notify("Updated marker clustering preference.");
                }}
              />
            </div>

            <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
              <div>
                <div className="font-semibold text-white">Surface Uncertain & Provisional Alerts</div>
                <div className="text-[11px] text-emerald-200/65">
                  Highlight early warnings triggered on modeled-only or unverified citizen data
                </div>
              </div>
              <LiquidSwitch
                ariaLabel="Surface uncertain and provisional alerts"
                checked={preferences.showUncertainAlerts}
                onChange={(checked) => {
                  onUpdatePreferences({ showUncertainAlerts: checked });
                  if (notify) notify("Updated alert visibility preference.");
                }}
              />
            </div>
          </div>
        </SectionCard>

        {/* Active Early-Warning Alert Thresholds */}
        <SectionCard
          title="Configured Early-Warning Rules & Expiry"
          icon={Bell}
          subtitle="Transparent server-side trigger thresholds and spatial deduplication rules"
          className="xl:col-span-6"
        >
          <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 text-xs">
            {[
              { label: "US AQI Alert", val: thresholds.aqi_alert_threshold ?? 150, unit: "US AQI" },
              { label: "PM2.5 Threshold", val: thresholds.pm25_alert_threshold ?? 60, unit: "µg/m³" },
              { label: "NO2 / SO2 / O3", val: `${thresholds.no2_alert_threshold ?? 200}/${thresholds.so2_alert_threshold ?? 80}/${thresholds.o3_alert_threshold ?? 100}`, unit: "µg/m³" },
              { label: "Extreme Heat", val: thresholds.heat_alert_threshold_c ?? 40, unit: "°C" },
              { label: "Predictive Alert", val: `≥ ${thresholds.predictive_risk_alert_threshold ?? 61}`, unit: "/100" },
              {
                label: "Cooldown / Monitor",
                val: `${thresholds.alert_cooldown_minutes ?? 60}m / ${thresholds.monitoring_interval_seconds ?? 300}s`,
                unit: "",
              },
            ].map((item) => (
              <div
                key={item.label}
                className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5"
              >
                <div className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                  {item.label}
                </div>
                <div className="mt-1 font-mono text-lg font-bold text-cyan-200">
                  {item.val} <span className="text-[11px] font-normal">{item.unit}</span>
                </div>
              </div>
            ))}
          </div>
          <div className="mt-3.5 flex items-start gap-2 rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3 text-[11px] text-emerald-200/75">
            <ShieldAlert className="h-4 w-4 text-emerald-400 shrink-0 mt-0.5" />
            <span>
              Background monitor: {sysConfig?.background_monitor?.running ? "Running" : "On-demand / Standby"} •
              Last sweep: {sysConfig?.background_monitor?.last_run_at || "Awaiting first cycle"} •
              Threshold rules follow documented US EPA AQI (0–500) and CPCB/WHO benchmarks.
            </span>
          </div>
        </SectionCard>
      </div>

      {/* Real-Time Mobile Web Push (PWA + VAPID) Controls */}
      <SectionCard
        title="Mobile Push Notifications & Installed PWA (Android / iOS)"
        icon={Smartphone}
        subtitle="VAPID Web Push delivery via Service Worker (/sw.js) — delivers environmental alerts even when tabs are closed"
        action={
          <div className="flex flex-wrap items-center gap-2">
            {deferredInstallPrompt && onTriggerPwaInstall && (
              <button
                type="button"
                onClick={onTriggerPwaInstall}
                className="rounded-xl border border-[#36BFC4]/45 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25"
              >
                Install GreenPulse App (PWA)
              </button>
            )}
            <button
              type="button"
              onClick={loadConfig}
              className="rounded-xl border border-emerald-500/20 px-2.5 py-1.5 text-xs text-[#91AAA0] hover:text-[#E8F5EF]"
            >
              <RefreshCw className="h-3.5 w-3.5" />
            </button>
          </div>
        }
      >
        <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 text-xs">
          <div className="lg:col-span-6 space-y-3">
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2.5">
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">VAPID Keys</div>
                <div
                  className={`mt-1 font-mono font-bold ${
                    pushStatus?.vapid_configured ? "text-[#18C995]" : "text-[#F4B942]"
                  }`}
                >
                  {pushStatus?.vapid_configured ? "Configured" : "Not Set"}
                </div>
              </div>
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">OS Permission</div>
                <div className="mt-1 font-mono font-bold text-[#36BFC4] capitalize">
                  {browserState.permission}
                </div>
              </div>
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">Active Phones</div>
                <div className="mt-1 font-mono font-bold text-[#E8F5EF]">
                  {pushStatus?.active_subscriptions ?? 0} device(s)
                </div>
              </div>
            </div>

            {browserState.needsIosInstallFirst && (
              <div className="rounded-xl border border-[#F4B942]/45 bg-[#F4B942]/12 p-3 text-[#F4B942]">
                <strong>iPhone / iPad (iOS 16.4+) Requirement:</strong> Tap Safari&apos;s{" "}
                <strong>Share</strong> button → <strong>Add to Home Screen</strong>, then launch{" "}
                <strong>GreenPulse</strong> from your Home Screen before tapping Enable Phone Notifications.
              </div>
            )}

            <div className="flex flex-wrap items-center gap-2.5 pt-1">
              {localEndpoint && pushStatus?.device_subscribed ? (
                <button
                  type="button"
                  disabled={pushBusy}
                  onClick={handleDisablePhonePush}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#F06464]/45 bg-[#F06464]/15 px-4 py-2 font-semibold text-[#F06464] disabled:opacity-55"
                >
                  <BellOff className="h-3.5 w-3.5" />
                  {pushBusy ? "Updating..." : "Disable Phone Notifications"}
                </button>
              ) : (
                <button
                  type="button"
                  disabled={pushBusy || browserState.permission === "denied"}
                  onClick={handleEnablePhonePush}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-[#18C995] to-[#36BFC4] px-4 py-2 font-bold text-[#071512] shadow-sm disabled:opacity-55 hover:brightness-110"
                >
                  <Smartphone className="h-3.5 w-3.5" />
                  {pushBusy
                    ? "Subscribing..."
                    : browserState.permission === "denied"
                    ? "Permission Blocked in Browser"
                    : "Enable Phone Notifications"}
                </button>
              )}

              <button
                type="button"
                disabled={pushBusy || !pushStatus?.vapid_configured}
                onClick={handleSendTestPush}
                className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/45 bg-[#36BFC4]/15 px-4 py-2 font-semibold text-[#36BFC4] disabled:opacity-50 hover:bg-[#36BFC4]/25"
              >
                <Send className="h-3.5 w-3.5" />
                SEND TEST NOTIFICATION
              </button>
            </div>

            {testPushResult && (
              <div
                className={`rounded-xl border p-3 text-xs ${
                  testPushResult.ok
                    ? "border-[#18C995]/40 bg-[#18C995]/12 text-[#E8F5EF]"
                    : "border-[#F06464]/45 bg-[#F06464]/12 text-[#F06464]"
                }`}
              >
                {testPushResult.message}
              </div>
            )}

            <p className="text-[11px] text-[#91AAA0] leading-relaxed">
              Subscriptions store browser ECDH keys securely in SQLite (`push_subscriptions`) anchored to{" "}
              <strong className="text-[#E8F5EF]">{location?.displayName || "Bengaluru"}</strong>{" "}
              and only deliver alerts within your configured radius and severity preferences. Actual lock-screen
              display depends on device OS Focus/Do-Not-Disturb settings and push gateway reachability.
            </p>
          </div>

          <div className="lg:col-span-6 space-y-2.5">
            <div className="text-[11px] font-semibold uppercase tracking-wider text-[#91AAA0]">
              Subscribed Mobile &amp; Browser Devices ({pushStatus?.devices?.length || 0})
            </div>
            {!pushStatus?.devices || pushStatus.devices.length === 0 ? (
              <div className="rounded-xl border border-dashed border-emerald-500/20 p-4 text-[11px] text-[#91AAA0]">
                No phones or browsers are subscribed yet. Tap <strong>Enable Phone Notifications</strong> on your
                Android Chrome PWA or installed iOS Home Screen app.
              </div>
            ) : (
              <div className="space-y-2 max-h-52 overflow-y-auto">
                {pushStatus.devices.map((dev) => (
                  <div
                    key={dev.id}
                    className="liquid-glass-subcard rounded-xl p-3 flex items-center justify-between gap-2"
                  >
                    <div className="min-w-0 space-y-0.5">
                      <div className="font-bold text-[#E8F5EF] truncate">
                        {dev.device_label || `Device #${dev.id}`}
                      </div>
                      <div className="text-[10.5px] text-[#91AAA0] font-mono">
                        {dev.location_name || "Global"} • Radius {dev.notification_radius} km • Created{" "}
                        {formatTimestamp(dev.created_at)}
                      </div>
                    </div>
                    <span className="rounded-full border border-[#18C995]/40 bg-[#18C995]/15 px-2 py-0.5 text-[10px] font-bold text-[#18C995] shrink-0">
                      Active
                    </span>
                  </div>
                ))}
              </div>
            )}
          </div>
        </div>
      </SectionCard>

      {/* Persisted SQLite Alert & Smart Notification Preferences */}
      {alertPrefs && (
        <SectionCard
          title="Early-Warning Alert & Notification Preferences"
          icon={Bell}
          subtitle="Saved directly in SQLite (alert_preferences) for proximity filtering, alert channels, and background monitoring"
          action={
            <span className="rounded-full border border-emerald-500/25 px-2.5 py-0.5 font-mono text-[10px] text-[#18C995]">
              {savingPrefs ? "Saving..." : "Synced to SQLite"}
            </span>
          }
        >
          <div className="grid grid-cols-1 lg:grid-cols-12 gap-5 text-xs">
            <div className="lg:col-span-6 space-y-3">
              <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
                <div>
                  <div className="font-semibold text-white">Enable Smart Alert Notifications</div>
                  <div className="text-[11px] text-emerald-200/65">
                    Deliver matching alerts to your in-app Notification Bell & Center
                  </div>
                </div>
                <LiquidSwitch
                  ariaLabel="Enable smart alert notifications"
                  checked={Boolean(alertPrefs.enabled)}
                  onChange={(checked) =>
                    persistAlertPrefs(
                      { enabled: checked },
                      checked ? "Alert notifications enabled." : "Alert notifications paused."
                    )
                  }
                />
              </div>

              <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
                <div>
                  <div className="font-semibold text-white">Minimum Notification Severity</div>
                  <div className="text-[11px] text-emerald-200/65">
                    Only notify when alert reaches this threshold or higher
                  </div>
                </div>
                <select
                  aria-label="Minimum notification severity"
                  value={alertPrefs.preferred_severity}
                  onChange={(e) =>
                    persistAlertPrefs(
                      { preferred_severity: e.target.value },
                      `Minimum severity set to ${e.target.value}.`
                    )
                  }
                  className="rounded-xl border border-emerald-400/25 bg-forest-900 px-3 py-1.5 text-emerald-100"
                >
                  <option value="LOW">LOW (All Alerts)</option>
                  <option value="MODERATE">MODERATE (+Yellow/Orange/Red)</option>
                  <option value="HIGH">HIGH (+Orange/Red)</option>
                  <option value="CRITICAL">CRITICAL (Red Only)</option>
                </select>
              </div>

              <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
                <div>
                  <div className="font-semibold text-white">Nearby Proximity Radius</div>
                  <div className="text-[11px] text-emerald-200/65">
                    Geographic proximity boundary around monitored locations
                  </div>
                </div>
                <select
                  aria-label="Notification proximity radius"
                  value={Number(alertPrefs.notification_radius || 10)}
                  onChange={(e) =>
                    persistAlertPrefs(
                      { notification_radius: Number(e.target.value) },
                      `Notification radius updated to ${e.target.value} km.`
                    )
                  }
                  className="rounded-xl border border-emerald-400/25 bg-forest-900 px-3 py-1.5 text-emerald-100"
                >
                  {SEARCH_RADII_KM.map((r) => (
                    <option key={r} value={r}>
                      {r} km
                    </option>
                  ))}
                </select>
              </div>

              <div className="liquid-glass-subcard flex items-center justify-between gap-3 rounded-xl p-3.5">
                <div>
                  <div className="font-semibold text-white">Predictive Early Warnings (+1H–24H)</div>
                  <div className="text-[11px] text-emerald-200/65">
                    Receive advance warnings when forecast risk climbs sharply
                  </div>
                </div>
                <LiquidSwitch
                  ariaLabel="Enable predictive early warnings"
                  checked={Boolean(alertPrefs.predictive_alerts_enabled)}
                  onChange={(checked) =>
                    persistAlertPrefs(
                      { predictive_alerts_enabled: checked },
                      "Updated predictive warning preference."
                    )
                  }
                />
              </div>

              <div className="liquid-glass-subcard rounded-xl p-3.5 space-y-2.5">
                <div className="flex items-center justify-between gap-3">
                  <div>
                    <div className="font-semibold text-white">
                      Browser Service Worker Notifications
                    </div>
                    <div className="text-[11px] text-emerald-200/65">
                      Permission status: <span className="font-mono text-[#36BFC4]">{browserState.permission}</span>
                    </div>
                  </div>
                  {browserState.permission === "granted" ? (
                    <LiquidSwitch
                      ariaLabel="Toggle browser notifications"
                      checked={Boolean(alertPrefs.browser_notifications_enabled)}
                      onChange={(checked) =>
                        persistAlertPrefs(
                          { browser_notifications_enabled: checked },
                          "Updated browser notification delivery preference."
                        )
                      }
                    />
                  ) : (
                    <button
                      type="button"
                      onClick={handleEnableBrowserPermission}
                      disabled={browserState.permission === "denied" || !browserState.supported}
                      className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-3 py-1.5 text-[11px] font-semibold text-[#36BFC4] disabled:opacity-50"
                    >
                      {browserState.permission === "denied" ? (
                        <BellOff className="h-3.5 w-3.5" />
                      ) : (
                        <Bell className="h-3.5 w-3.5" />
                      )}
                      {browserState.permission === "denied" ? "Permission Denied" : "Enable Browser Alerts"}
                    </button>
                  )}
                </div>
                <div className="text-[10.5px] text-[#91AAA0] pt-1 border-t border-emerald-500/10">
                  Optional Email Delivery:{" "}
                  <strong className="text-[#E8F5EF]">
                    {alertPrefs.email_transport_configured
                      ? "SMTP Configured (Active)"
                      : "Unconfigured in backend .env"}
                  </strong>
                  {alertPrefs.email_transport_configured && (
                    <button
                      type="button"
                      onClick={() =>
                        persistAlertPrefs(
                          { email_notifications_enabled: !alertPrefs.email_notifications_enabled },
                          "Updated SMTP email alert toggle."
                        )
                      }
                      className="ml-2 text-[#36BFC4] underline"
                    >
                      {alertPrefs.email_notifications_enabled ? "Disable Email" : "Enable Email"}
                    </button>
                  )}
                </div>
              </div>
            </div>

            <div className="lg:col-span-6 space-y-4">
              <div className="liquid-glass-subcard rounded-xl p-4 space-y-2.5">
                <div className="font-semibold text-white">Enabled Environmental Categories</div>
                <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
                  {ALERT_CATEGORY_OPTIONS.map((cat) => {
                    const active = (alertPrefs.enabled_categories || []).includes(cat.id);
                    return (
                      <button
                        key={cat.id}
                        type="button"
                        onClick={() => handleToggleAlertCategory(cat.id)}
                        className={`flex items-center justify-between rounded-xl border px-3 py-2 text-left transition ${
                          active
                            ? "border-[#18C995]/50 bg-[#18C995]/15 text-[#E8F5EF]"
                            : "border-emerald-500/15 text-[#91AAA0] hover:text-[#E8F5EF]"
                        }`}
                      >
                        <span>{cat.label}</span>
                        {active && <CheckCircle2 className="h-3.5 w-3.5 text-[#18C995]" />}
                      </button>
                    );
                  })}
                </div>
              </div>

              <div className="liquid-glass-subcard rounded-xl p-4 space-y-3">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div>
                    <div className="font-semibold text-white">Monitored Locations (Background Sweep)</div>
                    <div className="text-[11px] text-emerald-200/65">
                      Leave empty to monitor only the active location ({location?.displayName || "Bengaluru"})
                    </div>
                  </div>
                  {location && (
                    <button
                      type="button"
                      onClick={() => handleAddMonitoredLocation(location)}
                      className="inline-flex items-center gap-1 rounded-xl border border-[#18C995]/40 bg-[#18C995]/15 px-2.5 py-1 text-[11px] font-semibold text-[#18C995]"
                    >
                      <Plus className="h-3 w-3" />
                      Add Current ({location.displayName || location.name})
                    </button>
                  )}
                </div>

                {(alertPrefs.monitored_locations || []).length === 0 ? (
                  <div className="rounded-xl border border-dashed border-emerald-500/20 p-3 text-[11px] text-[#91AAA0]">
                    No pinned watch locations saved yet. Click a quick-add city below or pin your active location.
                  </div>
                ) : (
                  <div className="space-y-2 max-h-36 overflow-y-auto">
                    {alertPrefs.monitored_locations.map((ml, idx) => (
                      <div
                        key={`${ml.location_name}-${idx}`}
                        className="flex items-center justify-between rounded-xl border border-emerald-500/15 px-3 py-2"
                      >
                        <div className="flex items-center gap-2 min-w-0">
                          <MapPin className="h-3.5 w-3.5 text-[#36BFC4] shrink-0" />
                          <span className="font-semibold text-[#E8F5EF] truncate">
                            {ml.location_name}
                          </span>
                          <span className="font-mono text-[10px] text-[#91AAA0]">
                            ({ml.radius_km || alertPrefs.notification_radius} km)
                          </span>
                        </div>
                        <button
                          type="button"
                          aria-label={`Remove ${ml.location_name}`}
                          onClick={() => handleRemoveMonitoredLocation(idx)}
                          className="rounded-lg p-1 text-[#91AAA0] hover:text-[#F06464]"
                        >
                          <X className="h-3.5 w-3.5" />
                        </button>
                      </div>
                    ))}
                  </div>
                )}

                <div className="flex flex-wrap gap-1.5 pt-1">
                  {PRESET_LOCATIONS.slice(0, 4).map((p) => (
                    <button
                      key={p.name}
                      type="button"
                      onClick={() => handleAddMonitoredLocation(p)}
                      className="rounded-full border border-emerald-500/20 px-2.5 py-1 text-[10.5px] text-[#91AAA0] hover:text-[#E8F5EF]"
                    >
                      + {p.name}
                    </button>
                  ))}
                </div>
              </div>
            </div>
          </div>
        </SectionCard>
      )}
    </div>
  );
}
