import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  Activity,
  AlertCircle,
  AlertTriangle,
  Bell,
  CloudFog,
  Cpu,
  Database,
  Droplets,
  Flame,
  Gauge,
  MapPin,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Thermometer,
  Waves,
  Wind,
} from "lucide-react";
import {
  Area,
  AreaChart,
  CartesianGrid,
  ComposedChart,
  Line,
  ReferenceLine,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import CommandMapWidget from "../components/CommandMapWidget";
import LiquidToggle from "../components/LiquidToggle";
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
  LOCATION_SOURCE_META,
} from "../utils/formatters";

const RISK_DOMAIN_ITEMS = [
  { key: "air_pollution", label: "Air Pollution Risk", icon: CloudFog },
  { key: "extreme_heat", label: "Extreme Heat Risk", icon: Thermometer },
  { key: "fire_smoke", label: "Fire & Smoke Risk", icon: Flame },
  { key: "water_stagnation", label: "Water Stagnation Risk", icon: Droplets },
  { key: "flood_risk", label: "Flood Hazard Risk", icon: Waves },
];

export default function OverviewPage({
  dashboard,
  loading,
  switchingMode = false,
  error,
  mode = "live",
  scenario = "normal",
  theme = "dark",
  location = { name: "Bengaluru", latitude: 12.9716, longitude: 77.5946, radiusKm: 10 },
  refreshKey = 0,
  onRetry,
  onNavigate,
  onSwitchToDemo,
  onSwitchToLive,
  onRunAiScan,
  scanningAi,
}) {
  const [trendMode, setTrendMode] = useState("air");
  const [rightChartMode, setRightChartMode] = useState("risk");
  const [firmsData, setFirmsData] = useState(null);
  const firmsAbortRef = useRef(null);

  const loadOverviewFirms = useCallback(
    async (forceRefresh = false) => {
      if (firmsAbortRef.current) firmsAbortRef.current.abort();
      const controller = new AbortController();
      firmsAbortRef.current = controller;
      try {
        const res = await api.getFirmsDetections(
          {
            latitude: location?.latitude,
            longitude: location?.longitude,
            radius_km: location?.radiusKm || 10,
            location: location?.displayName || location?.name,
            source: "VIIRS_NOAA20_NRT",
            days: 2,
            refresh: forceRefresh,
            mode,
            scenario: mode === "demo" ? scenario : undefined,
          },
          { signal: controller.signal }
        );
        if (!controller.signal.aborted) setFirmsData(res);
      } catch {
        // Handled cleanly via dashboard.sources?.firms fallback
      }
    },
    [
      location?.latitude,
      location?.longitude,
      location?.radiusKm,
      location?.displayName,
      location?.name,
      mode,
      scenario,
    ]
  );

  useEffect(() => {
    loadOverviewFirms(false);
    return () => {
      firmsAbortRef.current?.abort();
    };
  }, [loadOverviewFirms, refreshKey]);

  const isModeMismatch = Boolean(
    dashboard &&
      (dashboard.mode !== mode || (mode === "demo" && dashboard.scenario !== scenario))
  );

  if ((loading || switchingMode) && (!dashboard || isModeMismatch)) {
    return (
      <LoadingState
        message={
          mode === "demo"
            ? `Switching to Demo Mode (${scenario.replace(/_/g, " ")})...`
            : "Loading EcoPulse Environmental Command Center..."
        }
      />
    );
  }
  if (error && (!dashboard || isModeMismatch)) {
    return (
      <ErrorState
        title="Dashboard failed to load"
        message={error}
        onRetry={onRetry}
        secondaryAction={
          mode === "live" && onSwitchToDemo
            ? { label: "Switch to Demo Mode", onClick: onSwitchToDemo }
            : onSwitchToLive
            ? { label: "Back to Live Data", onClick: onSwitchToLive }
            : undefined
        }
      />
    );
  }
  if (!dashboard || isModeMismatch) {
    return <LoadingState message="Synchronizing environmental mode..." />;
  }

  const metrics = dashboard.current_metrics;
  const risk = dashboard.risk_assessment;
  const quality = dashboard.quality;
  const cpcb = dashboard.cpcb_naqi;
  const stations = dashboard.stations || [];
  const activeFirms = firmsData || dashboard.sources?.firms || {};
  const firmsFires = firmsData
    ? firmsData.detections || firmsData.fires || []
    : dashboard.firms_fires || [];
  const trends = (dashboard.trends || []).map((pt) => ({
    ...pt,
    timeLabel: formatShortTime(pt.timestamp),
    fullTime: formatTimestamp(pt.timestamp),
  }));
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
  const alerts = dashboard.active_alerts || [];
  const reports = dashboard.recent_reports || [];
  const recommendations = dashboard.recommendations || [];
  const factors = risk?.contributing_factors || [];

  const aqiInfo = getAqiDescriptor(metrics?.aqi);
  const cpcbInfo = getCpcbDescriptor(cpcb?.official_aqi ?? cpcb?.preliminary_sub_index_estimate);
  const obsBadge = formatObservationType(
    dashboard.is_simulated
      ? "simulated_demo"
      : quality?.primary_observation_type || metrics?.observation_type || "modeled_analysis"
  );
  const sourceMeta = LOCATION_SOURCE_META[location?.source] || LOCATION_SOURCE_META.manual_search;
  const hasAirTrendData = trends.some(
    (pt) =>
      (pt.aqi !== null && pt.aqi !== undefined) ||
      (pt.pm25 !== null && pt.pm25 !== undefined)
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

      {/* =====================================================================
       * A. LOCATION SUMMARY & ENVIRONMENTAL STATUS BAR
       * ===================================================================== */}
      <section className="liquid-glass-card rounded-2xl p-5 sm:p-6">
        <div className="flex flex-col xl:flex-row xl:items-center justify-between gap-5">
          <div className="flex flex-col sm:flex-row sm:items-center gap-5">
            <RiskGauge
              score={risk?.risk_score}
              category={risk?.risk_category ?? "INSUFFICIENT_DATA"}
              size="md"
            />
            <div className="space-y-2">
              <div className="flex flex-wrap items-center gap-2">
                <RiskBadge level={risk?.risk_category ?? "LOW"} />
                <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${obsBadge.badgeClass}`}>
                  {obsBadge.label}
                </span>
                <span className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${sourceMeta.badgeClass}`}>
                  {sourceMeta.label}
                </span>
                {quality && (
                  <span
                    className={`rounded-full border px-2.5 py-0.5 text-[11px] font-semibold ${
                      quality.freshness?.is_stale
                        ? "border-[#F06464]/40 bg-[#F06464]/15 text-[#F06464]"
                        : "border-[#18C995]/30 bg-[#18C995]/10 text-[#18C995]"
                    }`}
                  >
                    {quality.freshness?.label || "Fresh"} • Quality {Math.round(quality.data_quality_score ?? 0)}/100
                  </span>
                )}
              </div>

              <div className="flex flex-wrap items-baseline gap-2.5">
                <h2 className="text-xl sm:text-2xl font-bold tracking-tight text-[#E8F5EF]">
                  {location?.displayName || dashboard.location?.name || "Monitored Location"}
                </h2>
                <span className="font-mono text-xs text-[#91AAA0]">
                  ({Number(location?.latitude ?? dashboard.location?.latitude ?? 0).toFixed(4)}°,{" "}
                  {Number(location?.longitude ?? dashboard.location?.longitude ?? 0).toFixed(4)}° •{" "}
                  {location?.radiusKm || 10} km)
                </span>
              </div>

              <p className="text-sm text-[#91AAA0] max-w-2xl leading-relaxed">
                {risk?.anomaly_summary ||
                  (metrics
                    ? "Environmental intelligence synthesized across live atmospheric conditions, thermal indices, satellite thermal detections, and verified community reports."
                    : "External telemetry is currently unavailable. Switch to Demo Mode or retry polling.")}
              </p>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2.5 shrink-0">
            <div className="liquid-glass-subcard rounded-xl px-3.5 py-2 text-xs">
              <div className="text-[11px] text-[#91AAA0]">Updated</div>
              <div className="font-mono font-semibold text-[#E8F5EF]">
                {formatTimestamp(metrics?.measured_at || dashboard.generated_at)}
              </div>
            </div>
            <button
              type="button"
              onClick={() => onNavigate("predictive")}
              className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-3.5 py-2.5 text-xs font-bold text-[#36BFC4] hover:bg-[#36BFC4]/25 transition"
            >
              <Activity className="h-4 w-4" />
              Predictive Outlook
            </button>
            <button
              type="button"
              onClick={onRunAiScan}
              disabled={scanningAi || !metrics}
              className="inline-flex items-center gap-2 rounded-xl bg-[#18C995] hover:bg-[#15b586] px-4 py-2.5 text-xs font-bold text-[#071512] shadow-glow-emerald transition disabled:opacity-50"
            >
              <Cpu className={`h-4 w-4 ${scanningAi ? "animate-spin" : ""}`} />
              {scanningAi ? "Running AI Scan..." : "Run AI Risk Scan"}
            </button>
          </div>
        </div>
      </section>

      {/* =====================================================================
       * B. FOUR LARGE KPI CARDS (AQI, PM2.5, TEMPERATURE, HUMIDITY)
       *    + SECONDARY INDICATORS (WIND SPEED, PM10, CPCB STATUS)
       * ===================================================================== */}
      {!metrics ? (
        <ErrorState
          title={
            dashboard.is_simulated
              ? "Simulated Demo Scenario: Upstream Feeds Offline / Stale"
              : "Real-Time Telemetry Unavailable"
          }
          message={
            dashboard.is_simulated
              ? "This demo scenario intentionally simulates offline Open-Meteo feeds and stale ground sensors. Select another scenario above."
              : dashboard.sources?.air_quality?.error ||
                dashboard.sources?.weather?.error ||
                "Open-Meteo endpoints could not be reached. EcoPulse does not fabricate live values."
          }
          onRetry={onRetry}
          secondaryAction={
            !dashboard.is_simulated && onSwitchToDemo
              ? { label: "Switch to Demo Mode", onClick: onSwitchToDemo }
              : undefined
          }
        />
      ) : (
        <div className="space-y-3">
          <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-4">
            <StatCard
              size="lg"
              label="Air Quality Index"
              value={metrics.aqi !== null && metrics.aqi !== undefined ? Math.round(metrics.aqi) : "—"}
              unit={metrics.aqi_scale || "US AQI"}
              sublabel={aqiInfo.label}
              icon={Gauge}
              accent={metrics.aqi >= 150 ? "red" : metrics.aqi >= 100 ? "amber" : "emerald"}
              thresholdPct={metrics.aqi ? (metrics.aqi / 300) * 100 : 0}
            />
            <StatCard
              size="lg"
              label="PM2.5 Concentration"
              value={
                metrics.pm25 !== null && metrics.pm25 !== undefined
                  ? Number(metrics.pm25).toFixed(1)
                  : "—"
              }
              unit="µg/m³"
              sublabel="WHO 24h reference: 15 µg/m³"
              icon={CloudFog}
              accent={metrics.pm25 >= 55.5 ? "red" : metrics.pm25 >= 25 ? "amber" : "cyan"}
              thresholdPct={metrics.pm25 ? (metrics.pm25 / 150) * 100 : 0}
            />
            <StatCard
              size="lg"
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
                  : "Ambient temperature"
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
              size="lg"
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
          </div>

          {/* Secondary Environmental Indicators (Wind Speed, PM10, CPCB India Jurisdiction) */}
          <div className="liquid-glass-subcard rounded-2xl px-4 py-3 flex flex-wrap items-center justify-between gap-4 text-xs">
            <div className="flex flex-wrap items-center gap-6">
              <div className="flex items-center gap-2">
                <Wind className="h-4 w-4 text-[#18C995]" />
                <span className="text-[#91AAA0]">Wind Speed:</span>
                <strong className="font-mono text-sm text-[#E8F5EF]">
                  {metrics.wind_speed_kmh !== null && metrics.wind_speed_kmh !== undefined
                    ? `${Number(metrics.wind_speed_kmh).toFixed(1)} km/h`
                    : "—"}
                </strong>
                <span className="text-[#91AAA0]">
                  ({metrics.wind_direction_cardinal || "Variable"})
                </span>
              </div>

              <div className="flex items-center gap-2">
                <Activity className="h-4 w-4 text-[#36BFC4]" />
                <span className="text-[#91AAA0]">PM10:</span>
                <strong className="font-mono text-sm text-[#E8F5EF]">
                  {metrics.pm10 !== null && metrics.pm10 !== undefined
                    ? `${Number(metrics.pm10).toFixed(1)} µg/m³`
                    : "—"}
                </strong>
              </div>

              {cpcb && (
                <div className="flex items-center gap-2">
                  <ShieldCheck className="h-4 w-4 text-[#18C995]" />
                  <span className="text-[#91AAA0]">CPCB NAQI:</span>
                  <strong className={`font-mono text-sm ${cpcbInfo.colorClass}`}>
                    {cpcb.official_aqi ?? cpcb.preliminary_sub_index_estimate ?? "—"}
                  </strong>
                  <span className="text-[11px] text-[#91AAA0]">
                    (
                    {cpcb.is_local_india === false
                      ? "Outside India — Ref Only"
                      : cpcb.official_aqi_available
                      ? `Official • ${cpcb.category}`
                      : "Unverified Estimate"}
                    )
                  </span>
                </div>
              )}
            </div>

            <span className="font-mono text-[11px] text-[#91AAA0]">
              {stations.length} physical station(s) • {firmsFires.length} FIRMS anomaly hits
            </span>
          </div>
        </div>
      )}

      {/* =====================================================================
       * C + D. MAIN COMMAND CENTER SECTION (LARGE MAP + RIGHT RISK & ALERTS PANEL)
       * ===================================================================== */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5 items-stretch">
        <div className="xl:col-span-8">
          <CommandMapWidget
            location={location}
            mode={mode}
            scenario={scenario}
            theme={theme}
            refreshKey={refreshKey}
            firmsFires={firmsFires}
            onOpenFullMap={() => onNavigate("map")}
          />
        </div>

        {/* D. Right-Side Intelligence Panel: 5 Risk Scores + Active Alerts */}
        <div className="xl:col-span-4 flex flex-col gap-5">
          <SectionCard
            title="Hyperlocal Risk Breakdown"
            icon={ShieldCheck}
            subtitle="5 independent domain assessments"
            action={
              <button
                type="button"
                onClick={() => onNavigate("ai-warning")}
                className="text-xs font-semibold text-[#36BFC4] hover:underline"
              >
                Inspect AI →
              </button>
            }
          >
            <div className="space-y-3">
              {RISK_DOMAIN_ITEMS.map(({ key, label, icon: Icon }) => {
                const dom = domainAssessments[key];
                const score = dom?.score;
                const cat = dom?.category || "INSUFFICIENT_DATA";
                const missing = dom?.insufficient_evidence || score === null || score === undefined;
                return (
                  <button
                    key={key}
                    type="button"
                    onClick={() => onNavigate("ai-warning")}
                    className="liquid-glass-subcard w-full text-left rounded-xl p-3 hover:border-[#36BFC4]/40 transition"
                  >
                    <div className="flex items-center justify-between gap-2">
                      <span className="flex items-center gap-2 text-xs font-semibold text-[#E8F5EF]">
                        <Icon className="h-4 w-4 text-[#18C995]" />
                        {label}
                      </span>
                      <div className="flex items-center gap-2">
                        <span className="font-mono text-sm font-bold text-[#E8F5EF] tabular-nums">
                          {missing ? "—" : `${Math.round(score)}/100`}
                        </span>
                        <RiskBadge level={cat} />
                      </div>
                    </div>
                    <p className="mt-1.5 text-xs text-[#91AAA0] line-clamp-1">
                      {dom?.primary_driver || "Awaiting regional inputs"}
                    </p>
                  </button>
                );
              })}
            </div>
          </SectionCard>

          <SectionCard
            title={`Active Alerts (${alerts.length})`}
            icon={Bell}
            action={
              <button
                type="button"
                onClick={() => onNavigate("alerts")}
                className="text-xs font-semibold text-[#36BFC4] hover:underline"
              >
                Alert Center →
              </button>
            }
          >
            {alerts.length === 0 ? (
              <EmptyState
                icon={Bell}
                title="No active warnings in area"
                description="No threshold breaches detected inside this radius."
              />
            ) : (
              <div className="space-y-2.5 max-h-60 overflow-y-auto pr-1">
                {alerts.slice(0, 4).map((al) => (
                  <div
                    key={al.id}
                    className="liquid-glass-subcard rounded-xl p-3 space-y-1.5"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="text-xs font-semibold text-[#E8F5EF] line-clamp-1">
                        {al.title}
                      </span>
                      <RiskBadge level={al.severity} />
                    </div>
                    <p className="text-xs text-[#91AAA0] line-clamp-2">
                      {al.explanation}
                    </p>
                    <div className="flex items-center justify-between text-[11px] font-mono text-[#91AAA0]">
                      <span>{al.location_name}</span>
                      <span>{formatTimestamp(al.detected_at)}</span>
                    </div>
                  </div>
                ))}
              </div>
            )}
          </SectionCard>
        </div>
      </div>

      {/* =====================================================================
       * E. HISTORICAL ANALYTICS (AQI, PM2.5, TEMPERATURE, RISK TRENDS)
       * ===================================================================== */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <SectionCard
          title="Atmospheric & Meteorological Trends"
          icon={Activity}
          subtitle="Observed hourly progression for selected coordinates"
          className="lg:col-span-7"
          action={
            <LiquidToggle
              ariaLabel="Select atmospheric trend series"
              options={[
                { id: "air", label: "AQI & PM2.5" },
                { id: "particulates", label: "PM10" },
                { id: "weather", label: "Temp & RH" },
              ]}
              value={trendMode}
              onChange={setTrendMode}
              size="sm"
            />
          }
        >
          {trends.length === 0 || (trendMode !== "weather" && !hasAirTrendData) ? (
            <EmptyState
              icon={Activity}
              title="No hourly telemetry series"
              description="Wait for upstream polling or switch to Demo Mode."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={trends} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                  <defs>
                    <linearGradient id="cmdGreenGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#18C995" stopOpacity={0.35} />
                      <stop offset="95%" stopColor="#18C995" stopOpacity={0.02} />
                    </linearGradient>
                    <linearGradient id="cmdTealGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#36BFC4" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#36BFC4" stopOpacity={0.02} />
                    </linearGradient>
                    <linearGradient id="cmdWarnGrad" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#F4B942" stopOpacity={0.3} />
                      <stop offset="95%" stopColor="#F4B942" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                  <XAxis dataKey="timeLabel" stroke="#91AAA0" fontSize={11} tickLine={false} />
                  <YAxis stroke="#91AAA0" fontSize={11} tickLine={false} />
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
                  {trendMode === "air" && (
                    <>
                      <Area type="monotone" dataKey="aqi" name="US AQI" stroke="#18C995" strokeWidth={2.2} fill="url(#cmdGreenGrad)" connectNulls isAnimationActive={false} />
                      <Area type="monotone" dataKey="pm25" name="PM2.5" stroke="#36BFC4" strokeWidth={2} fill="url(#cmdTealGrad)" connectNulls isAnimationActive={false} />
                    </>
                  )}
                  {trendMode === "particulates" && (
                    <>
                      <Area type="monotone" dataKey="pm25" name="PM2.5" stroke="#36BFC4" strokeWidth={2.2} fill="url(#cmdTealGrad)" connectNulls isAnimationActive={false} />
                      <Area type="monotone" dataKey="pm10" name="PM10" stroke="#18C995" strokeWidth={2} fill="url(#cmdGreenGrad)" connectNulls isAnimationActive={false} />
                    </>
                  )}
                  {trendMode === "weather" && (
                    <>
                      <Area type="monotone" dataKey="temperature_c" name="Temperature" stroke="#F4B942" strokeWidth={2.2} fill="url(#cmdWarnGrad)" connectNulls isAnimationActive={false} />
                      <Area type="monotone" dataKey="humidity_pct" name="Humidity" stroke="#36BFC4" strokeWidth={2} fill="url(#cmdTealGrad)" connectNulls isAnimationActive={false} />
                    </>
                  )}
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Risk & Forecast Trajectory"
          icon={Gauge}
          subtitle="Composite risk timeline vs Open-Meteo model outlook"
          className="lg:col-span-5"
          action={
            <LiquidToggle
              ariaLabel="Switch risk history vs forecast comparison"
              options={[
                { id: "risk", label: "Risk Trend" },
                { id: "forecast", label: "Forecast" },
              ]}
              value={rightChartMode}
              onChange={setRightChartMode}
              size="sm"
            />
          }
        >
          {rightChartMode === "risk" ? (
            riskHistory.length === 0 ? (
              <EmptyState
                icon={Gauge}
                title="No risk snapshots yet"
                description="Click 'Run AI Risk Scan' to log an assessment."
              />
            ) : (
              <div className="h-64 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <AreaChart data={riskHistory} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                    <XAxis dataKey="timeLabel" stroke="#91AAA0" fontSize={11} tickLine={false} />
                    <YAxis domain={[0, 100]} stroke="#91AAA0" fontSize={11} tickLine={false} />
                    <Tooltip content={<CustomChartTooltip unitMap={{ risk_score: "/100" }} />} />
                    <ReferenceLine y={75} stroke="#F06464" strokeDasharray="4 4" strokeOpacity={0.55} />
                    <Area
                      type="monotone"
                      dataKey="risk_score"
                      name="Risk Score"
                      stroke="#36BFC4"
                      strokeWidth={2.2}
                      fill="url(#cmdTealGrad)"
                      connectNulls
                      isAnimationActive={false}
                    />
                  </AreaChart>
                </ResponsiveContainer>
              </div>
            )
          ) : forecastVsObserved.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="Forecast series unavailable"
              description="Forecast points populate with Open-Meteo telemetry."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={forecastVsObserved} margin={{ top: 8, right: 12, left: -14, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                  <XAxis dataKey="timeLabel" stroke="#91AAA0" fontSize={11} tickLine={false} />
                  <YAxis stroke="#91AAA0" fontSize={11} tickLine={false} />
                  <Tooltip content={<CustomChartTooltip unitMap={{ observed_aqi: "AQI", forecast_aqi: "AQI" }} />} />
                  <Line type="monotone" dataKey="observed_aqi" name="Observed AQI" stroke="#18C995" strokeWidth={2.2} dot={false} connectNulls isAnimationActive={false} />
                  <Line type="monotone" dataKey="forecast_aqi" name="Forecast AQI" stroke="#36BFC4" strokeDasharray="5 4" strokeWidth={2} dot={false} connectNulls isAnimationActive={false} />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>
      </div>

      {/* =====================================================================
       * F. AI EXPLANATIONS & SMART RECOMMENDATIONS
       * ===================================================================== */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <SectionCard
          title="AI Explanations & Contributing Factors"
          icon={Cpu}
          subtitle={
            risk?.ml_trained
              ? "Deterministic 5-domain rules + Experimental Isolation Forest signal"
              : "Transparent rules baseline (Experimental Isolation Forest standby)"
          }
          className="lg:col-span-6"
          action={
            <button
              type="button"
              onClick={() => onNavigate("ai-warning")}
              className="text-xs font-semibold text-[#36BFC4] hover:underline"
            >
              Full Breakdown →
            </button>
          }
        >
          {factors.length === 0 ? (
            <div className="liquid-glass-subcard rounded-xl p-4 text-sm text-[#91AAA0]">
              {risk?.recommended_action ||
                "Monitor atmospheric conditions. Run AI Risk Scan for detailed multi-factor attribution."}
            </div>
          ) : (
            <div className="space-y-2.5">
              {factors.slice(0, 4).map((f, i) => (
                <div key={i} className="liquid-glass-subcard rounded-xl p-3 text-xs space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-[#E8F5EF]">{f.factor}</span>
                    <span className="font-mono text-[#18C995]">+{f.contribution_points} pts</span>
                  </div>
                  <p className="text-[#91AAA0]">{f.explanation}</p>
                </div>
              ))}
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Actionable Recommendations"
          icon={Sparkles}
          subtitle="Proportionate guidance complementing official public advisories"
          className="lg:col-span-6"
          action={
            <div className="flex items-center gap-3">
              <button
                type="button"
                onClick={() => onNavigate("assistant")}
                className="text-xs font-semibold text-[#18C995] hover:underline"
              >
                Ask AI Assistant
              </button>
              <button
                type="button"
                onClick={() => onNavigate("recommendations")}
                className="text-xs font-semibold text-[#36BFC4] hover:underline"
              >
                All Advisories →
              </button>
            </div>
          }
        >
          {recommendations.length === 0 ? (
            <EmptyState
              icon={Sparkles}
              title="No urgent advisories"
              description="Conditions are within baseline thresholds or awaiting scan."
            />
          ) : (
            <div className="space-y-2.5">
              {recommendations.slice(0, 4).map((rec, idx) => (
                <div key={rec.id || idx} className="liquid-glass-subcard rounded-xl p-3 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="text-xs font-semibold text-[#E8F5EF]">{rec.title}</span>
                    <span className="rounded bg-[#36BFC4]/15 border border-[#36BFC4]/30 px-2 py-0.5 text-[10px] font-semibold uppercase text-[#36BFC4] shrink-0">
                      {(rec.target_audience || "community").replace(/_/g, " ")}
                    </span>
                  </div>
                  <p className="text-xs text-[#91AAA0] leading-relaxed">{rec.action_text}</p>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      </div>

      {/* =====================================================================
       * G. RECENT CITIZEN HAZARD REPORTS
       * ===================================================================== */}
      <SectionCard
        title="Recent Citizen Hazard Reports"
        icon={MapPin}
        subtitle={`Community submissions scoped near ${location?.displayName || location?.name} (unverified reports kept separate from confirmed incidents)`}
        action={
          <button
            type="button"
            onClick={() => onNavigate("reporting")}
            className="text-xs font-semibold text-[#36BFC4] hover:underline"
          >
            Submit / Manage Reports →
          </button>
        }
      >
        {reports.length === 0 ? (
          <EmptyState
            icon={MapPin}
            title="No recent citizen hazard reports"
            description="Citizens can report smoke, waste burning, dust, stagnant water, heat islands, or flooding."
            action={
              <button
                type="button"
                onClick={() => onNavigate("reporting")}
                className="rounded-xl bg-[#18C995] px-4 py-2 text-xs font-bold text-[#071512] hover:bg-[#15b586]"
              >
                Report Hazard
              </button>
            }
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-3 gap-3.5">
            {reports.slice(0, 6).map((rep) => {
              const verStyle = getVerificationStyles(rep.verification_status);
              return (
                <div key={rep.id} className="liquid-glass-subcard rounded-xl p-3.5 space-y-2">
                  <div className="flex items-start justify-between gap-2">
                    <span className="text-xs font-semibold text-[#E8F5EF] line-clamp-1">
                      {rep.title}
                    </span>
                    <span className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase shrink-0 ${verStyle.badgeClass}`}>
                      {verStyle.label}
                    </span>
                  </div>
                  <p className="text-xs text-[#91AAA0] line-clamp-1">
                    {formatCategoryLabel(rep.category)} • {rep.location_name}
                  </p>
                  <div className="font-mono text-[11px] text-[#91AAA0]">
                    {formatTimestamp(rep.created_at)}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </SectionCard>

      {/* =====================================================================
       * H. DATA-SOURCE STATUS SUMMARY
       * ===================================================================== */}
      <SectionCard
        title="Data Sources & Telemetry Provenance"
        icon={Database}
        subtitle="Real-time upstream API posture (API secrets never leave the backend)"
        action={
          <button
            type="button"
            onClick={() => onNavigate("data-sources")}
            className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25 transition"
          >
            Open Data Sources Page →
          </button>
        }
      >
        <div className="grid grid-cols-1 sm:grid-cols-2 xl:grid-cols-4 gap-3.5">
          {[
            {
              key: "open_meteo",
              label: "Open-Meteo",
              info: dashboard.sources?.weather || dashboard.sources?.air_quality,
              detail: "Global weather & modeled AQ forecast",
            },
            {
              key: "openaq",
              label: "OpenAQ v3",
              info: dashboard.sources?.openaq,
              detail: `${stations.length} ground station(s) in radius`,
            },
            {
              key: "cpcb",
              label: "CPCB India",
              info: dashboard.sources?.cpcb,
              detail: cpcb?.is_local_india === false ? "Outside India scope" : "Official CAAQMS India",
            },
            {
              key: "firms",
              label: "NASA FIRMS",
              info: activeFirms,
              detail: `${firmsFires.length} thermal anomaly observation(s)`,
            },
          ].map(({ key, label, info, detail }) => {
            const st = info?.status || "unknown";
            const ok = st === "available" || st === "simulated";
            const isErr = ["auth_error", "unavailable", "rate_limited", "timeout"].includes(st);
            return (
              <button
                key={key}
                type="button"
                onClick={() => onNavigate("data-sources")}
                className="liquid-glass-subcard rounded-xl p-3.5 text-left hover:border-[#18C995]/40 transition space-y-1.5"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-xs font-bold text-[#E8F5EF]">{label}</span>
                  <span
                    className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                      ok
                        ? "bg-[#18C995]/15 text-[#18C995]"
                        : isErr
                        ? "bg-[#F06464]/15 text-[#F06464]"
                        : "bg-[#F4B942]/15 text-[#F4B942]"
                    }`}
                  >
                    {st}
                  </span>
                </div>
                <p className="text-xs text-[#91AAA0] line-clamp-1">{detail}</p>
              </button>
            );
          })}
        </div>
      </SectionCard>
    </div>
  );
}
