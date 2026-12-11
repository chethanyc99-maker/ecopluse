import React, { useEffect, useState } from "react";
import {
  Bell,
  CheckCircle2,
  Database,
  Map,
  RefreshCw,
  Settings,
  ShieldAlert,
  Sliders,
} from "lucide-react";
import { api } from "../api/client";
import { ErrorState, LoadingState, SectionCard } from "../components/StatusViews";

export default function SettingsPage({
  mode,
  onChangeMode,
  scenario,
  scenarios,
  onChangeScenario,
  preferences,
  onUpdatePreferences,
  notify,
}) {
  const [sysConfig, setSysConfig] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadConfig = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getSystemSettings();
      setSysConfig(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadConfig();
  }, []);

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
            <button
              type="button"
              onClick={loadConfig}
              className="inline-flex items-center gap-1.5 rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-forest-850"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Re-check
            </button>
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
            <div className="flex items-center gap-2 rounded-xl border border-emerald-400/20 bg-forest-950 p-1.5">
              <button
                type="button"
                onClick={() => onChangeMode("live")}
                className={`flex-1 rounded-lg py-2 font-bold transition ${
                  mode === "live"
                    ? "bg-emerald-500 text-forest-950"
                    : "text-emerald-200/75 hover:text-white"
                }`}
              >
                Live API Telemetry
              </button>
              <button
                type="button"
                onClick={() => onChangeMode("demo")}
                className={`flex-1 rounded-lg py-2 font-bold transition ${
                  mode === "demo"
                    ? "bg-amber-400 text-forest-950"
                    : "text-emerald-200/75 hover:text-white"
                }`}
              >
                Simulated Demo Mode
              </button>
            </div>

            <div className="space-y-2">
              <div className="text-[11px] font-semibold uppercase tracking-wider text-emerald-200/70">
                Available Controlled Demo Scenarios ({scenarios?.length || 0})
              </div>
              <div className="grid grid-cols-1 gap-2 max-h-60 overflow-y-auto pr-1">
                {(scenarios || []).map((sc) => (
                  <button
                    key={sc.id}
                    type="button"
                    onClick={async () => {
                      if (mode !== "demo") await onChangeMode("demo");
                      await onChangeScenario(sc.id);
                    }}
                    className={`rounded-xl border p-3 text-left transition ${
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
            <div className="flex items-center justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5">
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

            <label className="flex items-center justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5 cursor-pointer">
              <div>
                <div className="font-semibold text-white">Enable Spatial Marker Clustering</div>
                <div className="text-[11px] text-emerald-200/65">
                  Groups dense stations and nearby citizen reports smoothly at zoomed-out scales
                </div>
              </div>
              <input
                type="checkbox"
                checked={preferences.enableClustering}
                onChange={(e) => {
                  onUpdatePreferences({ enableClustering: e.target.checked });
                  if (notify) notify("Updated marker clustering preference.");
                }}
                className="h-4 w-4 accent-emerald-500"
              />
            </label>

            <label className="flex items-center justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5 cursor-pointer">
              <div>
                <div className="font-semibold text-white">Surface Uncertain & Provisional Alerts</div>
                <div className="text-[11px] text-emerald-200/65">
                  Highlight early warnings triggered on modeled-only or unverified citizen data
                </div>
              </div>
              <input
                type="checkbox"
                checked={preferences.showUncertainAlerts}
                onChange={(e) => {
                  onUpdatePreferences({ showUncertainAlerts: e.target.checked });
                  if (notify) notify("Updated alert visibility preference.");
                }}
                className="h-4 w-4 accent-emerald-500"
              />
            </label>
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
              { label: "US AQI Alert", val: thresholds.aqi_alert_threshold ?? 150, unit: "AQI" },
              { label: "PM2.5 Threshold", val: thresholds.pm25_alert_threshold ?? 60, unit: "µg/m³" },
              { label: "PM10 Threshold", val: thresholds.pm10_alert_threshold ?? 150, unit: "µg/m³" },
              { label: "Extreme Heat", val: thresholds.heat_alert_threshold_c ?? 40, unit: "°C" },
              { label: "Rain / Flood 24h", val: thresholds.rain_flood_threshold_mm ?? 50, unit: "mm" },
              {
                label: "Cooldown / Expiry",
                val: `${thresholds.alert_cooldown_minutes ?? 60}m / ${thresholds.alert_expiry_hours ?? 12}h`,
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
              Alert thresholds are configurable via environment variables (`AQI_ALERT_THRESHOLD`,
              `PM25_ALERT_THRESHOLD`, `HEAT_ALERT_THRESHOLD_C`, `ALERT_EXPIRY_HOURS`) without code edits.
            </span>
          </div>
        </SectionCard>
      </div>
    </div>
  );
}
