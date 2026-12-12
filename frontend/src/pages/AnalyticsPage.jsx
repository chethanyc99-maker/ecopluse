import React, { useEffect, useRef, useState } from "react";
import {
  Activity,
  BarChart3,
  Droplets,
  Filter,
  MapPin,
  ShieldAlert,
  Thermometer,
  TrendingUp,
} from "lucide-react";
import {
  Area,
  AreaChart,
  Bar,
  BarChart,
  CartesianGrid,
  ComposedChart,
  Legend,
  Line,
  LineChart,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import {
  CustomChartTooltip,
  EmptyState,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
  StatCard,
} from "../components/StatusViews";
import { formatShortTime, formatTimestamp, HAZARD_CATEGORIES } from "../utils/formatters";

export default function AnalyticsPage({ location, mode, scenario, refreshKey }) {
  const [data, setData] = useState(null);
  const [dashOverview, setDashOverview] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const abortRef = useRef(null);

  const [filters, setFilters] = useState({
    start_date: "",
    end_date: "",
    location: "",
    category: "all",
  });

  const loadAnalytics = async (activeFilters = filters) => {
    if (abortRef.current) abortRef.current.abort();
    const ctrl = new AbortController();
    abortRef.current = ctrl;
    setLoading(true);
    setError(null);
    try {
      const [anaRes, ovRes] = await Promise.all([
        api.getAnalytics(
          {
            ...activeFilters,
            mode,
            scenario: mode === "demo" ? scenario : undefined,
          },
          { signal: ctrl.signal }
        ),
        api
          .getDashboard(
            {
              latitude: location?.latitude,
              longitude: location?.longitude,
              radius_km: location?.radiusKm || 10,
              location: location?.displayName || location?.name,
              mode,
              scenario: mode === "demo" ? scenario : undefined,
            },
            { signal: ctrl.signal }
          )
          .catch(() => null),
      ]);
      if (ctrl.signal.aborted) return;
      setData(anaRes);
      if (ovRes) setDashOverview(ovRes);
    } catch (err) {
      if (err?.name === "AbortError" || ctrl.signal.aborted) return;
      setError(err.message);
    } finally {
      if (!ctrl.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    loadAnalytics(filters);
    return () => abortRef.current?.abort();
  }, [
    location?.latitude,
    location?.longitude,
    location?.radiusKm,
    mode,
    scenario,
    refreshKey,
  ]);

  const handleApplyFilters = (e) => {
    e.preventDefault();
    if (filters.start_date && filters.end_date && filters.start_date > filters.end_date) {
      setError("Start date cannot be after end date.");
      return;
    }
    loadAnalytics(filters);
  };

  const handleResetFilters = () => {
    const clean = { start_date: "", end_date: "", location: "", category: "all" };
    setFilters(clean);
    loadAnalytics(clean);
  };

  if (loading && !data) {
    return <LoadingState message="Computing environmental analytics and historical trends..." />;
  }
  if (error && !data) {
    return <ErrorState title="Analytics unavailable" message={error} onRetry={() => loadAnalytics(filters)} />;
  }
  if (!data) return null;

  const stats = data.summary_stats || {};
  const aqiSeries = (data.aqi_history || []).map((pt) => ({
    ...pt,
    label: formatShortTime(pt.timestamp) || pt.timestamp,
    fullTime: formatTimestamp(pt.timestamp),
  }));
  const tempSeries = (data.temperature_history || []).map((pt) => ({
    ...pt,
    label: formatShortTime(pt.timestamp) || pt.timestamp,
    fullTime: formatTimestamp(pt.timestamp),
  }));
  const liveWeatherHumiditySeries = (dashOverview?.trends || []).map((pt) => ({
    label: formatShortTime(pt.timestamp) || pt.timestamp,
    fullTime: formatTimestamp(pt.timestamp),
    temperature_c: pt.temperature_c,
    humidity_pct: pt.humidity_pct,
    pm25: pt.pm25,
    pm10: pt.pm10,
  }));
  const forecastSeries = (dashOverview?.forecast_vs_observed || []).map((pt) => ({
    ...pt,
    label: formatShortTime(pt.timestamp) || pt.timestamp,
    fullTime: formatTimestamp(pt.timestamp),
  }));
  const catCounts = data.hazard_category_counts || [];
  const highRiskAreas = data.high_risk_areas || [];
  const anomalyCounts = data.anomaly_counts_history || [];
  const locationComp = data.location_comparison || [];
  const reportLocDist = data.report_location_distribution || [];
  const comp = data.weekly_vs_monthly_comparison || {};
  const comparisonChart = [
    {
      window: "Last 7 Days",
      avg_aqi: comp.weekly_7d?.avg_aqi ?? 0,
      avg_pm25: comp.weekly_7d?.avg_pm25 ?? 0,
      reports: comp.weekly_7d?.reports_count ?? 0,
    },
    {
      window: "Last 30 Days",
      avg_aqi: comp.monthly_30d?.avg_aqi ?? 0,
      avg_pm25: comp.monthly_30d?.avg_pm25 ?? 0,
      reports: comp.monthly_30d?.reports_count ?? 0,
    },
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Filters Bar */}
      <SectionCard
        title="Environmental Analytics & Historical Insights"
        icon={BarChart3}
        subtitle="Filter stored measurements and hazard reports by date range, location, and hazard category"
      >
        <form
          onSubmit={handleApplyFilters}
          className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-6 gap-3 items-end text-xs"
        >
          <div>
            <label className="block text-emerald-200/70 mb-1">Start Date</label>
            <input
              type="date"
              value={filters.start_date}
              onChange={(e) => setFilters({ ...filters, start_date: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-emerald-200/70 mb-1">End Date</label>
            <input
              type="date"
              value={filters.end_date}
              onChange={(e) => setFilters({ ...filters, end_date: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-emerald-200/70 mb-1">Location Filter</label>
            <input
              type="text"
              value={filters.location}
              onChange={(e) => setFilters({ ...filters, location: e.target.value })}
              placeholder="e.g., New Delhi"
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-emerald-200/70 mb-1">Hazard Category</label>
            <select
              value={filters.category}
              onChange={(e) => setFilters({ ...filters, category: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
            >
              <option value="all" className="bg-forest-900">All Categories</option>
              {HAZARD_CATEGORIES.map((c) => (
                <option key={c.value} value={c.value} className="bg-forest-900">
                  {c.label}
                </option>
              ))}
            </select>
          </div>
          <button
            type="submit"
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2 font-bold text-forest-950 shadow-sm hover:brightness-110"
          >
            <Filter className="h-3.5 w-3.5" />
            Apply
          </button>
          <button
            type="button"
            onClick={handleResetFilters}
            className="rounded-xl border border-emerald-400/25 bg-forest-950 px-4 py-2 font-semibold text-emerald-200 hover:bg-forest-850"
          >
            Reset
          </button>
        </form>
      </SectionCard>

      {/* KPI Row */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Active Hazards"
          value={stats.active_hazards_count ?? 0}
          sublabel={`${stats.active_alerts ?? 0} alerts • ${stats.total_reports ?? 0} reports`}
          icon={ShieldAlert}
          accent="red"
        />
        <StatCard
          label="Average AQI"
          value={stats.avg_aqi ?? "—"}
          unit="US AQI"
          sublabel={`Peak observed: ${stats.max_aqi ?? "—"}`}
          icon={TrendingUp}
          accent="emerald"
          thresholdPct={stats.avg_aqi ? (stats.avg_aqi / 300) * 100 : 0}
        />
        <StatCard
          label="Average Temperature"
          value={stats.avg_temperature_c ?? "—"}
          unit="°C"
          sublabel={`${stats.total_measurements ?? 0} stored readings`}
          icon={Thermometer}
          accent="amber"
          thresholdPct={stats.avg_temperature_c ? (stats.avg_temperature_c / 50) * 100 : 0}
        />
        <StatCard
          label="Verified Citizen Reports"
          value={stats.verified_reports ?? 0}
          sublabel={`Out of ${stats.total_reports ?? 0} matching reports`}
          icon={BarChart3}
          accent="cyan"
        />
      </div>

      {/* AQI History + Temperature History */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <SectionCard title="AQI & Particulate History" subtitle="Observed US AQI and PM2.5 concentrations">
          {aqiSeries.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="No AQI history in selected range"
              description="Refresh live telemetry or switch to Demo Mode to inspect time-series pollution data."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <AreaChart data={aqiSeries} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                  <defs>
                    <linearGradient id="anaAqi" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#10b981" stopOpacity={0.4} />
                      <stop offset="95%" stopColor="#10b981" stopOpacity={0.02} />
                    </linearGradient>
                    <linearGradient id="anaPm25" x1="0" y1="0" x2="0" y2="1">
                      <stop offset="5%" stopColor="#22d3ee" stopOpacity={0.35} />
                      <stop offset="95%" stopColor="#22d3ee" stopOpacity={0.02} />
                    </linearGradient>
                  </defs>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                  <XAxis dataKey="label" stroke="#6ee7b7" fontSize={10} />
                  <YAxis stroke="#6ee7b7" fontSize={10} />
                  <Tooltip content={<CustomChartTooltip unitMap={{ aqi: "AQI", pm25: "µg/m³" }} />} />
                  <Legend />
                  <Area type="monotone" dataKey="aqi" name="US AQI" stroke="#10b981" strokeWidth={2} fill="url(#anaAqi)" />
                  <Area type="monotone" dataKey="pm25" name="PM2.5" stroke="#22d3ee" strokeWidth={2} fill="url(#anaPm25)" />
                </AreaChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard title="Temperature, Humidity & Wind Trends" subtitle="Thermal progression, relative humidity, and atmospheric dispersion">
          {tempSeries.length === 0 && liveWeatherHumiditySeries.length === 0 ? (
            <EmptyState
              icon={Thermometer}
              title="No temperature or humidity history in selected range"
              description="Weather telemetry populates automatically as measurements are recorded."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <LineChart
                  data={liveWeatherHumiditySeries.length > 0 ? liveWeatherHumiditySeries : tempSeries}
                  margin={{ top: 6, right: 12, left: -12, bottom: 0 }}
                >
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                  <XAxis dataKey="label" stroke="#91AAA0" fontSize={11} />
                  <YAxis stroke="#91AAA0" fontSize={11} />
                  <Tooltip
                    content={
                      <CustomChartTooltip
                        unitMap={{ temperature_c: "°C", humidity_pct: "%", wind_speed_kmh: "km/h" }}
                      />
                    }
                  />
                  <Legend />
                  <Line type="monotone" dataKey="temperature_c" name="Temperature" stroke="#F4B942" dot={false} strokeWidth={2.2} connectNulls />
                  <Line type="monotone" dataKey="humidity_pct" name="Humidity (%)" stroke="#36BFC4" dot={false} strokeWidth={2.2} connectNulls />
                  {tempSeries.length > 0 && liveWeatherHumiditySeries.length === 0 && (
                    <Line type="monotone" dataKey="wind_speed_kmh" name="Wind" stroke="#18C995" dot={false} strokeWidth={2} connectNulls />
                  )}
                </LineChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>
      </div>

      {/* Pollutant Comparisons + Forecast vs Observation */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <SectionCard
          title="Pollutant Comparisons (PM2.5 vs PM10)"
          subtitle={`Hourly fine vs coarse particulate trends near ${location?.displayName || location?.name || "selected location"}`}
        >
          {liveWeatherHumiditySeries.length === 0 ? (
            <EmptyState
              icon={Droplets}
              title="No multi-pollutant series in selected view"
              description="Pollutant comparison renders when Open-Meteo or station particulate series load."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={liveWeatherHumiditySeries.slice(-12)} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                  <XAxis dataKey="label" stroke="#91AAA0" fontSize={11} />
                  <YAxis stroke="#91AAA0" fontSize={11} />
                  <Tooltip content={<CustomChartTooltip unitMap={{ pm25: "µg/m³", pm10: "µg/m³" }} />} />
                  <Legend />
                  <Bar dataKey="pm25" name="PM2.5" fill="#36BFC4" radius={[5, 5, 0, 0]} />
                  <Bar dataKey="pm10" name="PM10" fill="#18C995" radius={[5, 5, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Forecast vs. Observation Comparison"
          subtitle="Observed measurements aligned with Open-Meteo modeled trajectory"
        >
          {forecastSeries.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="Forecast comparison unavailable"
              description="Observed vs modeled timeline populates when live or demo telemetry streams are active."
            />
          ) : (
            <div className="h-64 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <ComposedChart data={forecastSeries} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                  <XAxis dataKey="label" stroke="#91AAA0" fontSize={11} />
                  <YAxis stroke="#91AAA0" fontSize={11} />
                  <Tooltip
                    content={
                      <CustomChartTooltip
                        unitMap={{
                          observed_aqi: "AQI",
                          forecast_aqi: "AQI",
                          observed_temp_c: "°C",
                          forecast_temp_c: "°C",
                        }}
                      />
                    }
                  />
                  <Legend />
                  <Line type="monotone" dataKey="observed_aqi" name="Observed AQI" stroke="#18C995" strokeWidth={2.2} dot={false} connectNulls />
                  <Line type="monotone" dataKey="forecast_aqi" name="Forecast AQI" stroke="#36BFC4" strokeDasharray="5 4" strokeWidth={2} dot={false} connectNulls />
                  <Line type="monotone" dataKey="observed_temp_c" name="Obs Temp" stroke="#F4B942" strokeWidth={1.8} dot={false} connectNulls />
                  <Line type="monotone" dataKey="forecast_temp_c" name="Fcst Temp" stroke="#F06464" strokeDasharray="4 4" strokeWidth={1.8} dot={false} connectNulls />
                </ComposedChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>
      </div>

      {/* Hazard Categories + Weekly vs Monthly Comparison */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <SectionCard
          title="Most Frequently Reported Hazard Types"
          subtitle="Breakdown of total and verified citizen reports by category"
        >
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={catCounts} margin={{ top: 6, right: 12, left: -12, bottom: 8 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                <XAxis
                  dataKey="label"
                  stroke="#6ee7b7"
                  fontSize={10}
                  interval={0}
                  angle={-15}
                  textAnchor="end"
                  height={52}
                />
                <YAxis stroke="#6ee7b7" fontSize={10} allowDecimals={false} />
                <Tooltip content={<CustomChartTooltip />} />
                <Legend />
                <Bar dataKey="count" name="Total Reports" fill="#10b981" radius={[6, 6, 0, 0]} />
                <Bar dataKey="verified_count" name="Verified" fill="#22d3ee" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>

        <SectionCard
          title="Weekly vs. Monthly Comparisons"
          subtitle={comp.note || "Rolling 7-day vs 30-day aggregates"}
        >
          <div className="h-64 w-full">
            <ResponsiveContainer width="100%" height="100%">
              <BarChart data={comparisonChart} margin={{ top: 6, right: 12, left: -12, bottom: 0 }}>
                <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                <XAxis dataKey="window" stroke="#6ee7b7" fontSize={11} />
                <YAxis stroke="#6ee7b7" fontSize={10} />
                <Tooltip content={<CustomChartTooltip />} />
                <Legend />
                <Bar dataKey="avg_aqi" name="Avg US AQI" fill="#10b981" radius={[6, 6, 0, 0]} />
                <Bar dataKey="avg_pm25" name="Avg PM2.5" fill="#06b6d4" radius={[6, 6, 0, 0]} />
                <Bar dataKey="reports" name="Reports" fill="#f59e0b" radius={[6, 6, 0, 0]} />
              </BarChart>
            </ResponsiveContainer>
          </div>
        </SectionCard>
      </div>

      {/* Historical Anomaly Counts + Location Comparison + Report Location Distribution */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          title="Historical Anomaly Counts"
          subtitle="Structured spike, thermal, and Isolation Forest anomalies logged over time"
          className="xl:col-span-4"
        >
          {anomalyCounts.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="No anomalies logged in selected filter"
              description="Run AI Risk Scans during elevated conditions to log longitudinal anomaly counts."
            />
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={anomalyCounts} margin={{ top: 6, right: 12, left: -12, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                  <XAxis dataKey="period" stroke="#6ee7b7" fontSize={10} />
                  <YAxis stroke="#6ee7b7" fontSize={10} allowDecimals={false} />
                  <Tooltip content={<CustomChartTooltip />} />
                  <Bar dataKey="count" name="Anomalies" fill="#f97316" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Location Comparison"
          subtitle="Mean US AQI and PM2.5 across persisted locations"
          className="xl:col-span-5"
        >
          {locationComp.length === 0 ? (
            <EmptyState
              icon={MapPin}
              title="No multi-location telemetry stored"
              description="Switch between cities in Live or Demo mode to compare regional exposure."
            />
          ) : (
            <div className="h-60 w-full">
              <ResponsiveContainer width="100%" height="100%">
                <BarChart data={locationComp} margin={{ top: 6, right: 12, left: -12, bottom: 8 }}>
                  <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                  <XAxis dataKey="location_name" stroke="#6ee7b7" fontSize={10} />
                  <YAxis stroke="#6ee7b7" fontSize={10} />
                  <Tooltip content={<CustomChartTooltip />} />
                  <Legend />
                  <Bar dataKey="avg_aqi" name="Avg US AQI" fill="#10b981" radius={[6, 6, 0, 0]} />
                  <Bar dataKey="avg_pm25" name="Avg PM2.5" fill="#22d3ee" radius={[6, 6, 0, 0]} />
                </BarChart>
              </ResponsiveContainer>
            </div>
          )}
        </SectionCard>

        <SectionCard
          title="Citizen Report Distribution"
          subtitle="Top neighborhoods by active submission count"
          className="xl:col-span-3"
        >
          {reportLocDist.length === 0 ? (
            <EmptyState
              icon={ShieldAlert}
              title="No reports submitted"
              description="Citizen hazard report counts by location appear here."
            />
          ) : (
            <div className="space-y-2.5 text-xs max-h-60 overflow-y-auto pr-1">
              {reportLocDist.map((item) => (
                <div
                  key={item.location_name}
                  className="flex items-center justify-between rounded-xl border border-emerald-400/15 bg-forest-950/75 px-3 py-2"
                >
                  <span className="truncate font-medium text-emerald-100">{item.location_name}</span>
                  <span className="rounded-md bg-cyan-500/15 border border-cyan-400/30 px-2 py-0.5 font-mono font-bold text-cyan-200">
                    {item.reports}
                  </span>
                </div>
              ))}
            </div>
          )}
        </SectionCard>
      </div>

      {/* High-Risk Areas Table */}
      <SectionCard
        title="High-Risk Zones & Hotspots"
        subtitle="Areas ranked by peak risk score and active hazard incident count"
      >
        {highRiskAreas.length === 0 ? (
          <EmptyState
            icon={MapPin}
            title="No high-risk zones recorded yet"
            description="Run AI risk scans or submit hazard reports to track hotspot risk trajectories."
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-emerald-500/20 text-emerald-300/80 uppercase text-[10px] tracking-wider">
                  <th className="py-3 pr-4">Location</th>
                  <th className="py-3 pr-4">Coordinates</th>
                  <th className="py-3 pr-4">Peak Risk Score</th>
                  <th className="py-3 pr-4">Category</th>
                  <th className="py-3 pr-4">Assessments</th>
                  <th className="py-3">Hazard Reports</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-emerald-500/10">
                {highRiskAreas.map((area) => (
                  <tr key={area.location_name} className="transition hover:bg-forest-850/60">
                    <td className="py-3.5 pr-4 font-semibold text-white">{area.location_name}</td>
                    <td className="py-3.5 pr-4 font-mono text-emerald-200/75">
                      {area.latitude?.toFixed(4)}, {area.longitude?.toFixed(4)}
                    </td>
                    <td className="py-3.5 pr-4">
                      <div className="flex items-center gap-2.5">
                        <span className="font-mono font-bold text-cyan-300 w-12">
                          {area.max_risk_score}
                        </span>
                        <div className="h-1.5 w-24 overflow-hidden rounded-full bg-forest-950">
                          <div
                            className="h-full rounded-full bg-gradient-to-r from-emerald-400 via-amber-400 to-red-500"
                            style={{ width: `${Math.min(100, area.max_risk_score)}%` }}
                          />
                        </div>
                      </div>
                    </td>
                    <td className="py-3.5 pr-4">
                      <RiskBadge level={area.risk_category} />
                    </td>
                    <td className="py-3.5 pr-4 font-mono">{area.assessments_count}</td>
                    <td className="py-3.5 font-mono">{area.incidents_count}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>
    </div>
  );
}
