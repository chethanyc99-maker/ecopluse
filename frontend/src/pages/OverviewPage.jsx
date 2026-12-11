import React, { useState } from "react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  ArrowRight,
  Bell,
  CheckCircle2,
  CloudFog,
  Cpu,
  Database,
  Droplets,
  Flame,
  Gauge,
  MapPin,
  Settings,
  ShieldCheck,
  Sparkles,
  Thermometer,
  Waves,
  Wind,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import RiskGauge from "../components/RiskGauge";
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
  formatCategoryLabel,
  formatObservationType,
  formatShortTime,
  formatTimestamp,
  getAqiDescriptor,
  getCpcbDescriptor,
  getVerificationStyles,
} from "../utils/formatters";

const DOMAIN_META = [
  { key: "air_pollution", label: "Air Pollution", icon: CloudFog },
  { key: "extreme_heat", label: "Extreme Heat", icon: Thermometer },
  { key: "fire_smoke", label: "Fire & Smoke", icon: Flame },
  { key: "water_stagnation", label: "Water Stagnation", icon: Droplets },
  { key: "flood_risk", label: "Flood Hazard", icon: Waves },
];

export default function OverviewPage({
  dashboard,
  loading,
  error,
  mode = "live",
  onRetry,
  onNavigate,
  onSwitchToDemo,
  onRunAiScan,
  scanningAi,
}) {
  const [chartView, setChartView] = useState("air");
  const [forecastMetric, setForecastMetric] = useState("aqi");

  if (loading && !dashboard) {
    return <LoadingState message="Loading EcoPulse Environmental Intelligence..." />;
  }
  if (error && !dashboard) {
    return <ErrorState title="Dashboard failed to load" message={error} onRetry={onRetry} />;
  }
  if (!dashboard) return null;

  const metrics = dashboard.current_metrics;
  const risk = dashboard.risk_assessment;
  const quality = dashboard.quality;
  const cpcb = dashboard.cpcb_naqi;
  const stations = dashboard.stations || [];
  const firmsFires = dashboard.firms_fires || [];
  const riskHistory = (dashboard.risk_history || []).map((pt) => ({
    ...pt,
    timeLabel: formatShortTime(pt.assessed_at),
    fullTime: formatTimestamp(pt.assessed_at),
  }));
  const forecastVsObserved = (dashboard.forecast_vs_observed || []).map((pt) => ({
    ...pt,
    timeLabel: formatShortTime(pt.timestamp),
    fullTime: formatTimestamp(pt.timestamp),
  }));
  const domainAssessments = risk?.domain_assessments || {};
  const dailyForecast = dashboard.daily_forecast || [];
  const trends = (dashboard.trends || []).map((pt) => ({
    ...pt,
    timeLabel: formatShortTime(pt.timestamp),
    fullTime: formatTimestamp(pt.timestamp),
  }));
  const hasAirTrendData = trends.some((pt) => pt.aqi !== null && pt.aqi !== undefined || pt.pm25 !== null && pt.pm25 !== undefined);
  const alerts = dashboard.active_alerts || [];
  const reports = dashboard.recent_reports || [];
  const recommendations = dashboard.recommendations || [];
  const aqiInfo = getAqiDescriptor(metrics?.aqi);
  const cpcbInfo = getCpcbDescriptor(cpcb?.official_aqi ?? cpcb?.preliminary_sub_index_estimate);
  const obsBadge = formatObservationType(
    dashboard.is_simulated
      ? "simulated_demo"
      : quality?.primary_observation_type || metrics?.observation_type || "modeled_analysis"
  );

  return (
    <div className="space-y-6 animate-fade-in">
      {error && (
        <ErrorState
          title="Latest Dashboard Refresh Failed"
          message={error}
          onRetry={onRetry}
        />
      )}
      {/* Hero Risk Intelligence Banner */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <div className="relative overflow-hidden xl:col-span-8 rounded-2xl border border-emerald-400/20 bg-gradient-to-br from-forest-900 via-forest-900/95 to-emerald-950/60 p-5 sm:p-6 shadow-glass">
          <div className="pointer-events-none absolute -right-24 -top-24 h-64 w-64 rounded-full bg-cyan-500/10 blur-3xl" />
          <div className="relative flex flex-col md:flex-row md:items-center justify-between gap-6">
            <div className="flex flex-col sm:flex-row items-center sm:items-start gap-5 sm:gap-6">
              <RiskGauge
                score={risk?.risk_score}
                category={risk?.risk_category ?? "INSUFFICIENT_DATA"}
                size="lg"
              />
              <div className="space-y-2.5 text-center sm:text-left">
                <div className="flex flex-wrap items-center justify-center sm:justify-start gap-2">
                  <RiskBadge level={risk?.risk_category ?? "LOW"} />
                  {risk?.anomaly_detected && (
                    <span className="inline-flex items-center gap-1 rounded-full border border-red-400/40 bg-red-500/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-red-200">
                      <AlertTriangle className="h-3 w-3" />
                      Anomaly Flagged
                    </span>
                  )}
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold tracking-wide ${obsBadge.badgeClass}`}
                  >
                    {obsBadge.label}
                  </span>
                  {quality && (
                    <span
                      className={`rounded-full border px-2.5 py-0.5 text-[10px] font-semibold tracking-wide ${
                        quality.freshness?.is_stale
                          ? "border-red-400/40 bg-red-500/15 text-red-200"
                          : "border-emerald-400/30 bg-emerald-500/10 text-emerald-200"
                      }`}
                    >
                      {quality.freshness?.label || "Freshness Unknown"} • Quality{" "}
                      {Math.round(quality.data_quality_score ?? 0)}/100
                    </span>
                  )}
                </div>

                <h2 className="text-xl sm:text-2xl font-extrabold tracking-tight text-white">
                  {dashboard.location?.name || "Monitored Region"} Risk Posture
                </h2>

                <p className="text-xs sm:text-[13px] text-emerald-100/80 max-w-xl leading-relaxed">
                  {risk?.anomaly_summary ||
                    (metrics
                      ? "Environmental risk profile synthesized from current particulate, meteorological, and citizen report context."
                      : "External telemetry is currently unavailable. Switch to Demo Mode or retry live sensors.")}
                </p>

                <div className="flex flex-wrap items-center justify-center sm:justify-start gap-3 pt-1 text-[11px] text-emerald-200/65">
                  <span className="inline-flex items-center gap-1.5 rounded-lg border border-emerald-500/15 bg-forest-950/60 px-2.5 py-1">
                    <Cpu className="h-3.5 w-3.5 text-cyan-300" />
                    {risk?.ml_trained
                      ? "Experimental Isolation Forest + Rules"
                      : "Rules Baseline (Experimental ML standby)"}
                  </span>
                  <span className="font-mono text-[11px]">
                    Updated {formatTimestamp(metrics?.measured_at || dashboard.generated_at)}
                  </span>
                </div>
              </div>
            </div>

            <div className="flex flex-row sm:flex-col gap-2.5 shrink-0 justify-center">
              <button
                type="button"
                onClick={onRunAiScan}
                disabled={scanningAi || !metrics}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2.5 text-xs font-bold text-forest-950 shadow-glow-emerald transition hover:brightness-110 disabled:opacity-50"
              >
                <Cpu className="h-4 w-4" />
                {scanningAi ? "Scanning..." : "Run AI Risk Scan"}
              </button>
              <button
                type="button"
                onClick={() => onNavigate("map")}
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-emerald-400/25 bg-forest-850/90 px-4 py-2.5 text-xs font-semibold text-emerald-100 transition hover:bg-forest-800 hover:border-emerald-400/40"
              >
                Risk Map
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
              <button
                type="button"
                onClick={() => onNavigate("reporting")}
                className="inline-flex items-center justify-center gap-2 rounded-xl border border-cyan-400/25 bg-cyan-500/10 px-4 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/20"
              >
                Report Hazard
              </button>
            </div>
          </div>
        </div>

        {/* Immediate Action Card */}
        <SectionCard
          title="Priority Action"
          icon={ShieldCheck}
          subtitle={
            risk?.evidence_quality
              ? `Evidence Quality (Heuristic, Uncalibrated): ${String(
                  risk.evidence_quality.tier
                ).toUpperCase()} (${Math.round(risk.evidence_quality.score ?? 0)}%)`
              : "Actionable response summary"
          }
          className="xl:col-span-4 flex flex-col justify-between"
          action={
            <button
              type="button"
              onClick={() => onNavigate("recommendations")}
              className="text-xs font-semibold text-cyan-300 hover:text-cyan-200 transition"
            >
              Advisories →
            </button>
          }
        >
          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 text-xs leading-relaxed text-emerald-50/90">
            {risk?.recommended_action ||
              "Monitor local stations and submit citizen hazard reports if localized smoke or waste burning occurs."}
          </div>
          <div className="mt-4 flex items-center justify-between text-[11px] text-emerald-200/60">
            <span className="inline-flex items-center gap-1.5">
              <Sparkles className="h-3.5 w-3.5 text-emerald-400" />
              Advisory only — supplements official health directives
            </span>
          </div>
        </SectionCard>
      </div>

      {/* 6 Core Environmental KPI Cards */}
      {!metrics ? (
        <ErrorState
          title="Real-Time Telemetry Unavailable"
          message={
            dashboard.sources?.air_quality?.error ||
            dashboard.sources?.weather?.error ||
            "Open-Meteo endpoints could not be reached. EcoPulse does not fabricate live readings. Check your connection or switch to Demo Mode."
          }
          onRetry={onRetry}
        />
      ) : (
        <div className="grid grid-cols-2 md:grid-cols-3 xl:grid-cols-6 gap-4">
          <StatCard
            label="Air Quality Index"
            value={metrics.aqi !== null && metrics.aqi !== undefined ? Math.round(metrics.aqi) : "—"}
            unit={metrics.aqi_scale || "US AQI"}
            sublabel={aqiInfo.label}
            icon={Gauge}
            accent={metrics.aqi >= 150 ? "red" : metrics.aqi >= 100 ? "amber" : "emerald"}
            thresholdPct={metrics.aqi ? (metrics.aqi / 300) * 100 : 0}
          />
          <StatCard
            label="PM2.5"
            value={
              metrics.pm25 !== null && metrics.pm25 !== undefined
                ? Number(metrics.pm25).toFixed(1)
                : "—"
            }
            unit="µg/m³"
            sublabel="WHO 24h ref: 15 µg/m³"
            icon={CloudFog}
            accent={metrics.pm25 >= 55.5 ? "red" : metrics.pm25 >= 25 ? "amber" : "cyan"}
            thresholdPct={metrics.pm25 ? (metrics.pm25 / 150) * 100 : 0}
          />
          <StatCard
            label="PM10"
            value={
              metrics.pm10 !== null && metrics.pm10 !== undefined
                ? Number(metrics.pm10).toFixed(1)
                : "—"
            }
            unit="µg/m³"
            sublabel="Coarse particulates"
            icon={Activity}
            accent={metrics.pm10 >= 150 ? "red" : metrics.pm10 >= 75 ? "amber" : "cyan"}
            thresholdPct={metrics.pm10 ? (metrics.pm10 / 250) * 100 : 0}
          />
          <StatCard
            label="Temperature"
            value={
              metrics.temperature_c !== null && metrics.temperature_c !== undefined
                ? Number(metrics.temperature_c).toFixed(1)
                : "—"
            }
            unit="°C"
            sublabel={
              metrics.apparent_temp_c !== null && metrics.apparent_temp_c !== undefined
                ? `Feels like ${Number(metrics.apparent_temp_c).toFixed(1)}°C`
                : "Ambient"
            }
            icon={Thermometer}
            accent={
              metrics.temperature_c >= 39
                ? "red"
                : metrics.temperature_c >= 33
                ? "amber"
                : "emerald"
            }
            thresholdPct={metrics.temperature_c ? (metrics.temperature_c / 50) * 100 : 0}
          />
          <StatCard
            label="Humidity"
            value={
              metrics.humidity_pct !== null && metrics.humidity_pct !== undefined
                ? Math.round(metrics.humidity_pct)
                : "—"
            }
            unit="%"
            sublabel={metrics.weather_condition || "Relative humidity"}
            icon={Droplets}
            accent="cyan"
            thresholdPct={metrics.humidity_pct ?? 0}
          />
          <StatCard
            label="Wind Speed"
            value={
              metrics.wind_speed_kmh !== null && metrics.wind_speed_kmh !== undefined
                ? Number(metrics.wind_speed_kmh).toFixed(1)
                : "—"
            }
            unit="km/h"
            sublabel={`${metrics.wind_direction_cardinal || "Variable"}${
              metrics.wind_direction_deg !== null && metrics.wind_direction_deg !== undefined
                ? ` (${Math.round(metrics.wind_direction_deg)}°)`
                : ""
            } • ${metrics.wind_speed_kmh < 5 ? "Low dispersion" : "Active dispersion"}`}
            icon={Wind}
            accent={metrics.wind_speed_kmh < 5 ? "amber" : "emerald"}
            thresholdPct={metrics.wind_speed_kmh ? (metrics.wind_speed_kmh / 30) * 100 : 0}
          />
        </div>
      )}

      {/* Official Indian CPCB NAQI & Pollutant Sub-Index Breakdown */}
      {cpcb && (
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
          <SectionCard
            title="Indian CPCB National AQI Engine"
            icon={Gauge}
            subtitle={cpcb.source_label || "24h/8h averaging completeness & 8-pollutant CPCB breakpoints"}
            className="xl:col-span-5"
            action={
              <span
                className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                  cpcb.official_aqi_available
                    ? "border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                    : "border-amber-400/35 bg-amber-500/15 text-amber-200"
                }`}
              >
                {cpcb.official_aqi_available ? "Official CPCB Valid" : "Requirements Not Met"}
              </span>
            }
          >
            <div className="space-y-3">
              <div className="flex items-end justify-between rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4">
                <div>
                  <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                    {cpcb.official_aqi_available
                      ? "Official CPCB NAQI"
                      : "Preliminary Sub-Index Estimate (Unverified)"}
                  </div>
                  <div className="mt-1 flex items-baseline gap-2.5">
                    <span className={`font-mono text-3xl font-extrabold ${cpcbInfo.colorClass}`}>
                      {cpcb.official_aqi ?? cpcb.preliminary_sub_index_estimate ?? "—"}
                    </span>
                    <span className="text-xs font-semibold text-emerald-100">
                      {cpcb.official_aqi_available ? cpcb.category : "Official AQI Withheld"}
                    </span>
                  </div>
                </div>
                <div className="text-right text-[11px] text-emerald-200/75">
                  <div>
                    Dominant:{" "}
                    <span className="font-bold text-cyan-200">
                      {cpcb.dominant_pollutant ? cpcb.dominant_pollutant.toUpperCase() : "—"}
                    </span>
                  </div>
                  <div>
                    Valid Pollutants: <span className="font-mono">{cpcb.valid_pollutant_count ?? 0}/8</span>
                  </div>
                </div>
              </div>

              <p className="text-[11px] leading-relaxed text-emerald-100/80">
                {cpcb.calculation_explanation}
              </p>

              {!cpcb.official_aqi_available && (cpcb.insufficiency_reasons || []).length > 0 && (
                <div className="rounded-xl border border-amber-400/25 bg-amber-500/10 p-3 text-[11px] text-amber-200 space-y-1">
                  <div className="font-semibold">Why Official CPCB NAQI Was Not Issued:</div>
                  <ul className="list-disc pl-4 space-y-0.5 text-amber-100/85">
                    {cpcb.insufficiency_reasons.map((reason, idx) => (
                      <li key={idx}>{reason}</li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </SectionCard>

          <SectionCard
            title="Criteria Pollutant Breakdown & Sub-Indices"
            icon={CloudFog}
            subtitle="Max valid sub-index determines official CPCB NAQI (>=3 pollutants incl. PM2.5 or PM10)"
            className="xl:col-span-7"
          >
            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5">
              {(cpcb.sub_indices || []).map((item) => (
                <div
                  key={item.pollutant}
                  className={`rounded-xl border p-3 ${
                    item.valid_for_official_aqi
                      ? "border-emerald-400/20 bg-forest-950/75"
                      : "border-emerald-500/10 bg-forest-950/40 opacity-80"
                  }`}
                >
                  <div className="flex items-center justify-between gap-1">
                    <span className="text-xs font-bold text-white">{item.display_name}</span>
                    <span className="font-mono text-[10px] text-emerald-200/60">
                      {item.averaging_hours}h
                    </span>
                  </div>
                  <div className="mt-1 font-mono text-sm font-bold text-cyan-200 tabular-nums">
                    {item.concentration !== null && item.concentration !== undefined
                      ? `${item.concentration} ${item.unit}`
                      : "N/A"}
                  </div>
                  <div className="mt-1 flex items-center justify-between text-[10px]">
                    <span className="text-emerald-200/70">
                      Sub-index:{" "}
                      <strong className="font-mono text-white">
                        {item.sub_index ?? "—"}
                      </strong>
                    </span>
                    {item.completeness_pct !== null && item.completeness_pct !== undefined && (
                      <span
                        className={`font-mono ${
                          item.valid_for_official_aqi ? "text-emerald-300" : "text-amber-300"
                        }`}
                      >
                        {Math.round(item.completeness_pct)}%
                      </span>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </SectionCard>
        </div>
      )}

      {/* 5-Domain Explainable Environmental Risk Breakdown */}
      {Object.keys(domainAssessments).length > 0 && (
        <SectionCard
          title="5-Domain Explainable Risk Intelligence"
          icon={ShieldCheck}
          subtitle="Independent assessments for air pollution, extreme heat, fire/smoke, water stagnation, and flood risk"
          action={
            <div className="flex flex-wrap items-center gap-2">
              {risk?.forecast_outlook?.available && (
                <span className="rounded-full border border-sky-400/30 bg-sky-500/10 px-3 py-1 text-[10px] font-semibold text-sky-200">
                  Modeled Outlook: {risk.forecast_outlook.trajectory?.replace(/_/g, " ")} (Forecast only)
                </span>
              )}
              <button
                type="button"
                onClick={() => onNavigate("ai-warning")}
                className="text-xs font-semibold text-cyan-300 hover:text-cyan-200 transition"
              >
                AI Early Warning →
              </button>
            </div>
          }
        >
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-3.5">
            {DOMAIN_META.map(({ key, label, icon: DomainIcon }) => {
              const dom = domainAssessments[key];
              if (!dom) return null;
              const noScore = dom.score === null || dom.score === undefined || dom.insufficient_evidence;
              return (
                <button
                  type="button"
                  key={key}
                  onClick={() => onNavigate("ai-warning")}
                  className="text-left rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 flex flex-col justify-between space-y-3 transition hover:border-cyan-400/35 hover:bg-forest-900/75"
                >
                  <div>
                    <div className="flex items-center justify-between gap-2">
                      <div className="flex items-center gap-1.5 min-w-0">
                        <DomainIcon className="h-4 w-4 text-cyan-300 shrink-0" />
                        <span className="text-xs font-bold text-white truncate">{dom.title || label}</span>
                      </div>
                      <RiskBadge level={dom.category || "LOW"} />
                    </div>
                    <div className="mt-2.5 flex items-baseline gap-2">
                      <span className="font-mono text-2xl font-extrabold text-white tabular-nums">
                        {noScore ? "—" : Math.round(dom.score)}
                      </span>
                      <span className="text-[11px] text-emerald-200/60">
                        {noScore ? "Insufficient" : "/ 100"}
                      </span>
                    </div>
                    <p className="mt-1 text-[11px] text-cyan-200/90 leading-snug">
                      Driver: {dom.primary_driver}
                    </p>
                  </div>

                  <div className="space-y-1.5 border-t border-emerald-500/15 pt-2.5">
                    {(dom.factors || []).slice(0, 2).map((f, idx) => (
                      <div key={idx} className="text-[11px] leading-snug text-emerald-100/75">
                        <span className="font-semibold text-emerald-200">{f.factor}:</span>{" "}
                        {f.explanation}
                      </div>
                    ))}
                  </div>
                </button>
              );
            })}
          </div>
          {dailyForecast.length > 0 && (
            <div className="mt-4 border-t border-emerald-500/15 pt-3.5">
              <div className="text-[11px] font-semibold text-sky-200 mb-2">
                5-Day Open-Meteo Modeled Weather Forecast (Modeled Forecast, Distinct from Observations)
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2 text-xs">
                {dailyForecast.map((d) => (
                  <div
                    key={d.date}
                    className="rounded-xl border border-sky-400/20 bg-forest-950/70 p-2.5"
                  >
                    <div className="font-mono text-[10px] text-sky-300">{d.date}</div>
                    <div className="mt-1 font-mono font-bold text-white">
                      {d.temp_min_c ?? "—"}° / {d.temp_max_c ?? "—"}°C
                    </div>
                    <div className="text-[10px] text-emerald-200/70">
                      Rain: {d.precipitation_sum_mm ?? 0} mm • {d.weather_condition}
                    </div>
                  </div>
                ))}
              </div>
            </div>
          )}
        </SectionCard>
      )}

      {/* Historical Trends + Active Alerts */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          title="Historical Environmental Trends"
          subtitle="24-hour trajectory for air quality, particulate load, and thermal conditions"
          className="xl:col-span-8"
          action={
            <div className="flex flex-wrap rounded-xl border border-emerald-400/20 bg-forest-950 p-1">
              {[
                { id: "air", label: "AQI & PM2.5" },
                { id: "particulates", label: "PM2.5 & PM10" },
                { id: "weather", label: "Temp & Humidity" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setChartView(tab.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                    chartView === tab.id
                      ? "bg-emerald-500/25 text-emerald-100"
                      : "text-emerald-200/60 hover:text-emerald-100"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          }
        >
          {trends.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="No trend series available"
              description="Trend history appears once Open-Meteo telemetry or Demo Mode is active."
            />
          ) : (
            <div className="space-y-2">
              {!hasAirTrendData && chartView !== "weather" && (
                <div className="rounded-lg border border-amber-400/25 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-200 flex items-center justify-between gap-2">
                  <span>Open-Meteo Air Quality hourly series unavailable; switch to Temp & Humidity or retry.</span>
                  <button
                    type="button"
                    onClick={() => setChartView("weather")}
                    className="font-semibold text-cyan-300 hover:text-cyan-200 shrink-0"
                  >
                    View Temp & Humidity →
                  </button>
                </div>
              )}
              <div className="h-72 w-full min-w-0">
                <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                  <AreaChart key={chartView} data={trends} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
                    <defs>
                      <linearGradient id="ecopulseEmeraldGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#10b981" stopOpacity={0.45} />
                        <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                      </linearGradient>
                      <linearGradient id="ecopulseCyanGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#06b6d4" stopOpacity={0.4} />
                        <stop offset="95%" stopColor="#06b6d4" stopOpacity={0.02} />
                      </linearGradient>
                      <linearGradient id="ecopulseAmberGrad" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#f59e0b" stopOpacity={0.4} />
                        <stop offset="95%" stopColor="#f59e0b" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                    <XAxis dataKey="timeLabel" stroke="#6ee7b7" fontSize={11} tickLine={false} />
                    <YAxis stroke="#6ee7b7" fontSize={11} tickLine={false} />
                    <Tooltip
                      content={
                        <CustomChartTooltip
                          unitMap={{
                            aqi: "AQI",
                            pm25: "µg/m³",
                            pm10: "µg/m³",
                            temperature_c: "°C",
                            humidity_pct: "%",
                          }}
                        />
                      }
                    />
                    {chartView === "air" && (
                      <>
                        <ReferenceLine
                          key="ref-mod"
                          y={100}
                          stroke="#f59e0b"
                          strokeDasharray="4 4"
                          strokeOpacity={0.55}
                        />
                        <ReferenceLine
                          key="ref-high"
                          y={150}
                          stroke="#ef4444"
                          strokeDasharray="4 4"
                          strokeOpacity={0.55}
                        />
                        <Area
                          key="area-air-aqi"
                          type="monotone"
                          dataKey="aqi"
                          name="US AQI"
                          stroke="#10b981"
                          strokeWidth={2.2}
                          fill="url(#ecopulseEmeraldGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                        <Area
                          key="area-air-pm25"
                          type="monotone"
                          dataKey="pm25"
                          name="PM2.5"
                          stroke="#22d3ee"
                          strokeWidth={2}
                          fill="url(#ecopulseCyanGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                      </>
                    )}
                    {chartView === "particulates" && (
                      <>
                        <Area
                          key="area-part-pm25"
                          type="monotone"
                          dataKey="pm25"
                          name="PM2.5"
                          stroke="#22d3ee"
                          strokeWidth={2.2}
                          fill="url(#ecopulseCyanGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                        <Area
                          key="area-part-pm10"
                          type="monotone"
                          dataKey="pm10"
                          name="PM10"
                          stroke="#10b981"
                          strokeWidth={2}
                          fill="url(#ecopulseEmeraldGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                      </>
                    )}
                    {chartView === "weather" && (
                      <>
                        <Area
                          key="area-w-temp"
                          type="monotone"
                          dataKey="temperature_c"
                          name="Temperature"
                          stroke="#f59e0b"
                          strokeWidth={2.2}
                          fill="url(#ecopulseAmberGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                        <Area
                          key="area-w-hum"
                          type="monotone"
                          dataKey="humidity_pct"
                          name="Humidity"
                          stroke="#22d3ee"
                          strokeWidth={2}
                          fill="url(#ecopulseCyanGrad)"
                          connectNulls
                          isAnimationActive={false}
                        />
                      </>
                    )}
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            </div>
          )}
        </SectionCard>

        {/* Active Alerts Panel */}
        <SectionCard
          title="Active Alerts"
          subtitle="Automated early warnings & escalations"
          className="xl:col-span-4"
          action={
            <button
              type="button"
              onClick={() => onNavigate("alerts")}
              className="text-xs font-semibold text-cyan-300 hover:text-cyan-200"
            >
              View All →
            </button>
          }
        >
          {alerts.length === 0 ? (
            <EmptyState
              icon={Bell}
              title="No active alerts"
              description="Threshold and anomaly detectors currently report normal conditions."
              action={
                mode === "live" && onSwitchToDemo ? (
                  <button
                    type="button"
                    onClick={onSwitchToDemo}
                    className="rounded-xl border border-amber-400/35 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold text-amber-200 hover:bg-amber-500/25 transition"
                  >
                    Preview Alerts in Demo Mode
                  </button>
                ) : null
              }
            />
          ) : (
            <div className="space-y-2.5 max-h-72 overflow-y-auto pr-1">
              {alerts.map((alert) => (
                <button
                  type="button"
                  key={alert.id}
                  onClick={() => onNavigate("alerts")}
                  className="w-full text-left rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5 space-y-1.5 transition hover:border-emerald-400/35"
                >
                  <div className="flex items-center justify-between gap-2">
                    <RiskBadge level={alert.severity} />
                    <span className="text-[11px] font-mono text-emerald-200/55">
                      {formatTimestamp(alert.detected_at)}
                    </span>
                  </div>
                  <div className="text-xs font-semibold text-white leading-snug">
                    {alert.title}
                  </div>
                  <p className="text-[11px] text-emerald-200/75 line-clamp-2 leading-relaxed">
                    {alert.explanation}
                  </p>
                </button>
              ))}
            </div>
          )}
        </SectionCard>
      </div>

      {/* Forecast vs. Observed Comparison + Risk Score History */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          title="Forecast vs. Observed Trajectory"
          subtitle="Distinguishes past/current readings from Open-Meteo forward forecast hours"
          className="xl:col-span-7"
          action={
            <div className="flex rounded-xl border border-emerald-400/20 bg-forest-950 p-1">
              {[
                { id: "aqi", label: "AQI" },
                { id: "temp", label: "Temp" },
              ].map((tab) => (
                <button
                  key={tab.id}
                  type="button"
                  onClick={() => setForecastMetric(tab.id)}
                  className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                    forecastMetric === tab.id
                      ? "bg-cyan-500/25 text-cyan-100"
                      : "text-emerald-200/60 hover:text-emerald-100"
                  }`}
                >
                  {tab.label}
                </button>
              ))}
            </div>
          }
        >
          {forecastVsObserved.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="No forecast overlap window"
              description="Live or Demo atmospheric series populate observed vs. forecast points automatically."
            />
          ) : (
            <div className="h-64 w-full min-w-0">
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <ComposedChart key={forecastMetric} data={forecastVsObserved} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                  <XAxis dataKey="timeLabel" stroke="#6ee7b7" fontSize={11} tickLine={false} />
                  <YAxis stroke="#6ee7b7" fontSize={11} tickLine={false} />
                  <Tooltip
                    content={
                      <CustomChartTooltip
                        unitMap={{
                          observed_aqi: "AQI",
                          forecast_aqi: "AQI (Forecast)",
                          observed_temp_c: "°C",
                          forecast_temp_c: "°C (Forecast)",
                        }}
                      />
                    }
                  />
                  {forecastMetric === "aqi" ? (
                    <>
                      <Bar
                        key="bar-obs-aqi"
                        dataKey="observed_aqi"
                        name="Observed/Recent AQI"
                        fill="#10b981"
                        radius={[4, 4, 0, 0]}
                        barSize={10}
                        isAnimationActive={false}
                      />
                      <Line
                        key="line-fcst-aqi"
                        type="monotone"
                        dataKey="forecast_aqi"
                        name="Forecast AQI"
                        stroke="#38bdf8"
                        strokeWidth={2.2}
                        strokeDasharray="5 4"
                        dot={false}
                        connectNulls
                        isAnimationActive={false}
                      />
                    </>
                  ) : (
                    <>
                      <Line
                        key="line-obs-temp"
                        type="monotone"
                        dataKey="observed_temp_c"
                        name="Observed Temp"
                        stroke="#f59e0b"
                        strokeWidth={2.2}
                        dot={false}
                        connectNulls
                        isAnimationActive={false}
                      />
                      <Line
                        key="line-fcst-temp"
                        type="monotone"
                        dataKey="forecast_temp_c"
                        name="Forecast Temp"
                        stroke="#38bdf8"
                        strokeWidth={2.2}
                        strokeDasharray="5 4"
                        dot={false}
                        connectNulls
                        isAnimationActive={false}
                      />
                    </>
                  )}
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Risk Assessment History"
          subtitle="Composite risk score evaluations persisted in SQLite"
          className="xl:col-span-5"
        >
          {riskHistory.length === 0 ? (
            <EmptyState
              icon={Cpu}
              title="No saved risk assessments yet"
              description="Run an AI Risk Scan to persist longitudinal risk evaluations."
              action={
                <button
                  type="button"
                  onClick={onRunAiScan}
                  disabled={scanningAi || !metrics}
                  className="rounded-xl bg-emerald-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 hover:bg-emerald-400 disabled:opacity-50"
                >
                  {scanningAi ? "Scanning..." : "Run AI Risk Scan"}
                </button>
              }
            />
          ) : (
            <div className="h-64 w-full min-w-0">
              <ResponsiveContainer width="100%" height="100%" minWidth={0}>
                <AreaChart data={riskHistory} margin={{ top: 10, right: 12, left: -12, bottom: 0 }}>
                  <defs>
                    <linearGradient id="ecopulseRiskHistGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.4} />
                      <stop offset="95%" stopColor="#22d3ee" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                  <XAxis dataKey="timeLabel" stroke="#6ee7b7" fontSize={11} tickLine={false} />
                  <YAxis domain={[0, 100]} stroke="#6ee7b7" fontSize={11} tickLine={false} />
                  <Tooltip content={<CustomChartTooltip unitMap={{ risk_score: "/100" }} />} />
                  <ReferenceLine y={75} stroke="#ef4444" strokeDasharray="4 4" strokeOpacity={0.5} />
                  <Area
                    type="monotone"
                    dataKey="risk_score"
                    name="Risk Score"
                    stroke="#22d3ee"
                    strokeWidth={2.2}
                    fill="url(#ecopulseRiskHistGrad)"
                    dot={{ r: 3.5, fill: "#22d3ee", stroke: "#020b08", strokeWidth: 1.5 }}
                    activeDot={{ r: 5.5 }}
                    connectNulls
                    isAnimationActive={false}
                  />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>
      </div>

      {/* Monitoring Station Details + Active Satellite Fire Detections + API Source Matrix */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          title="Nearby Ground Monitoring Stations"
          icon={MapPin}
          subtitle="Physical sensors from CPCB (India) and OpenAQ v3 alongside coordinates & freshness"
          className="xl:col-span-7"
          action={
            <button
              type="button"
              onClick={() => onNavigate("monitoring")}
              className="text-xs font-semibold text-cyan-300 hover:text-cyan-200"
            >
              Live Feeds →
            </button>
          }
        >
          {stations.length === 0 ? (
            <EmptyState
              icon={MapPin}
              title="No ground sensor stations matched nearby"
              description="Add optional OPENAQ_API_KEY or DATA_GOV_IN_API_KEY in server environment variables (Render Dashboard or backend/.env) to stream physical station sensors; Open-Meteo CAMS modeled telemetry remains active."
              action={
                <div className="flex flex-wrap items-center justify-center gap-2">
                  <button
                    type="button"
                    onClick={() => onNavigate("monitoring")}
                    className="rounded-xl border border-emerald-400/30 bg-emerald-500/15 px-3 py-1.5 text-xs font-semibold text-emerald-200 hover:bg-emerald-500/25"
                  >
                    Inspect Live Feeds
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate("settings")}
                    className="rounded-xl border border-cyan-400/30 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20"
                  >
                    API Settings
                  </button>
                </div>
              }
            />
          ) : (
            <div className="space-y-2.5 max-h-60 overflow-y-auto pr-1">
              {stations.map((st, idx) => {
                const stBadge = formatObservationType(st.observation_type);
                return (
                  <div
                    key={`${st.name}-${idx}`}
                    className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3 text-xs"
                  >
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="font-semibold text-white">{st.name}</span>
                        <span className={`rounded-full border px-2 py-0.5 text-[10px] ${stBadge.badgeClass}`}>
                          {stBadge.label}
                        </span>
                      </div>
                      <div className="mt-1 font-mono text-[10px] text-emerald-200/60">
                        {st.source} • {st.latitude?.toFixed(3)}, {st.longitude?.toFixed(3)} •{" "}
                        {st.distance_km ?? "—"} km • {formatTimestamp(st.measured_at)}
                      </div>
                    </div>
                    <div className="flex items-center gap-3 font-mono text-[11px]">
                      {st.pm25 !== null && st.pm25 !== undefined && (
                        <span className="text-cyan-200">PM2.5: {st.pm25}</span>
                      )}
                      {st.pm10 !== null && st.pm10 !== undefined && (
                        <span className="text-emerald-200">PM10: {st.pm10}</span>
                      )}
                      {st.aqi !== null && st.aqi !== undefined && (
                        <span className="rounded-md bg-emerald-500/15 border border-emerald-400/25 px-2 py-0.5 font-bold text-white">
                          AQI {st.aqi}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="API Sources & NASA FIRMS Feed"
          icon={Database}
          subtitle="Provenance, connectivity status, and satellite thermal detections"
          className="xl:col-span-5"
          action={
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => onNavigate("monitoring")}
                className="text-xs font-semibold text-cyan-300 hover:text-cyan-200"
              >
                Test Feeds →
              </button>
              <button
                type="button"
                onClick={() => onNavigate("settings")}
                className="rounded-lg border border-emerald-400/20 bg-forest-950 p-1.5 text-emerald-200/80 hover:text-white"
                title="View API settings"
                aria-label="Open API settings"
              >
                <Settings className="h-3.5 w-3.5" />
              </button>
            </div>
          }
        >
          <div className="space-y-2.5 text-xs">
            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2">
              {Object.entries(dashboard.sources || {}).map(([name, info]) => {
                const st = info?.status || "unknown";
                const ok = st === "available" || st === "simulated";
                const isErr = ["auth_error", "unavailable", "rate_limited"].includes(st);
                return (
                  <button
                    type="button"
                    key={name}
                    onClick={() => onNavigate(isErr || st === "unconfigured" ? "settings" : "monitoring")}
                    title={info?.error || info?.message || st}
                    className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-2.5 flex items-center justify-between gap-2 text-left transition hover:border-cyan-400/30"
                  >
                    <span className="font-semibold uppercase tracking-wide text-[10px] text-emerald-100">
                      {name.replace(/_/g, " ")}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[10px] font-bold ${
                        ok
                          ? "bg-emerald-500/15 text-emerald-300"
                          : isErr
                          ? "bg-red-500/15 text-red-300"
                          : "bg-amber-500/15 text-amber-300"
                      }`}
                    >
                      {ok ? (
                        <CheckCircle2 className="h-3 w-3" />
                      ) : isErr ? (
                        <AlertTriangle className="h-3 w-3" />
                      ) : (
                        <AlertCircle className="h-3 w-3" />
                      )}
                      {st}
                    </span>
                  </button>
                );
              })}
            </div>
            <div className="rounded-xl border border-orange-400/20 bg-forest-950/75 p-3">
              <div className="flex items-center justify-between text-[11px] font-semibold text-orange-200">
                <span className="inline-flex items-center gap-1.5">
                  <Flame className="h-3.5 w-3.5 text-orange-400" />
                  NASA FIRMS Active Fire Hotspots ({firmsFires.length})
                </span>
                <button
                  type="button"
                  onClick={() => onNavigate("monitoring")}
                  className="text-[10px] font-semibold text-cyan-300 hover:text-cyan-200"
                >
                  Open FIRMS →
                </button>
              </div>
              {firmsFires.length === 0 ? (
                <p className="mt-1 text-[11px] text-emerald-200/65">
                  {dashboard.sources?.firms?.error ||
                    dashboard.sources?.firms?.message ||
                    "No satellite thermal hotspots detected nearby (or key unconfigured)."}
                </p>
              ) : (
                <div className="mt-2 space-y-1 text-[11px] text-orange-100/85">
                  {firmsFires.slice(0, 3).map((fire) => (
                    <div key={fire.id} className="font-mono text-[10px]">
                      {fire.satellite} • {fire.distance_km} km away • FRP {fire.frp_mw ?? "—"} MW •{" "}
                      {formatTimestamp(fire.detected_at)}
                    </div>
                  ))}
                </div>
              )}
            </div>
          </div>
        </SectionCard>
      </div>

      {/* Recent Citizen Reports + Smart Recommendations */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          title="Recent Citizen Hazard Reports"
          subtitle="Community observations mapped with verification status"
          className="xl:col-span-6"
          action={
            <button
              type="button"
              onClick={() => onNavigate("reporting")}
              className="text-xs font-semibold text-cyan-300 hover:text-cyan-200"
            >
              Report Portal →
            </button>
          }
        >
          {reports.length === 0 ? (
            <EmptyState
              icon={MapPin}
              title="No recent hazard reports"
              description="Citizens can submit waste burning, smoke, dust, or stagnant water reports."
              action={
                <button
                  type="button"
                  onClick={() => onNavigate("reporting")}
                  className="rounded-xl bg-emerald-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 hover:bg-emerald-400"
                >
                  Submit Report
                </button>
              }
            />
          ) : (
            <div className="space-y-2.5">
              {reports.map((rep) => {
                const verStyle = getVerificationStyles(rep.verification_status);
                return (
                  <div
                    key={rep.id}
                    className="flex items-start justify-between gap-3 rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5 transition hover:border-emerald-400/30"
                  >
                    <div className="min-w-0">
                      <div className="flex flex-wrap items-center gap-2">
                        <span className="text-xs font-semibold text-white truncate">
                          {rep.title}
                        </span>
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${verStyle.badgeClass}`}
                        >
                          {verStyle.label}
                        </span>
                      </div>
                      <p className="mt-1 text-[11px] text-emerald-200/70 line-clamp-1">
                        {formatCategoryLabel(rep.category)} • {rep.location_name}
                      </p>
                    </div>
                    <span className="shrink-0 font-mono text-[10px] text-emerald-200/50">
                      {formatTimestamp(rep.created_at)}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Smart Community & Authority Actions"
          subtitle="Proportionate recommendations based on observed conditions"
          className="xl:col-span-6"
          action={
            <button
              type="button"
              onClick={() => onNavigate("recommendations")}
              className="text-xs font-semibold text-cyan-300 hover:text-cyan-200"
            >
              View All →
            </button>
          }
        >
          {recommendations.length === 0 ? (
            <EmptyState
              icon={Sparkles}
              title="No active advisories"
              description="Run an AI Risk Scan or refresh telemetry to generate proportionate recommendations."
              action={
                <div className="flex items-center gap-2">
                  <button
                    type="button"
                    onClick={onRunAiScan}
                    disabled={scanningAi || !metrics}
                    className="rounded-xl bg-emerald-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 hover:bg-emerald-400 disabled:opacity-50"
                  >
                    {scanningAi ? "Scanning..." : "Run AI Risk Scan"}
                  </button>
                  <button
                    type="button"
                    onClick={() => onNavigate("assistant")}
                    className="rounded-xl border border-cyan-400/30 bg-cyan-500/10 px-3 py-1.5 text-xs font-semibold text-cyan-200 hover:bg-cyan-500/20"
                  >
                    Ask AI Assistant
                  </button>
                </div>
              }
            />
          ) : (
            <div className="space-y-2.5">
              {recommendations.slice(0, 4).map((rec, idx) => (
                <div
                  key={rec.id || `${rec.title}-${idx}`}
                  className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5 transition hover:border-cyan-400/30"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-white">{rec.title}</span>
                    <span className="rounded-md bg-cyan-500/15 border border-cyan-400/25 px-2 py-0.5 text-[10px] font-semibold uppercase text-cyan-200 shrink-0">
                      {rec.target_audience.replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="mt-1.5 text-[11px] text-emerald-200/75 leading-relaxed">
                    {rec.action_text}
                  </p>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      </div>
    </div>
  );
}
