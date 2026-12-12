import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import L from "leaflet";
import {
  Circle,
  MapContainer,
  Marker,
  Popup,
  TileLayer,
  useMap,
  useMapEvents,
} from "react-leaflet";
import {
  Activity,
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Clock,
  CloudFog,
  Cpu,
  Database,
  Droplets,
  Gauge,
  Info,
  Layers,
  MapPin,
  Minus,
  Radio,
  RefreshCw,
  ShieldCheck,
  Sparkles,
  Thermometer,
  TrendingDown,
  TrendingUp,
  Wind,
} from "lucide-react";
import {
  Area,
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
import LiquidToggle from "../components/LiquidToggle";
import {
  CustomChartTooltip,
  EmptyState,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
} from "../components/StatusViews";
import {
  formatCategoryLabel,
  formatObservationType,
  formatShortTime,
  formatTimestamp,
} from "../utils/formatters";

const HORIZON_OPTIONS = [
  { id: "1", label: "1H" },
  { id: "3", label: "3H" },
  { id: "6", label: "6H" },
  { id: "12", label: "12H" },
  { id: "24", label: "24H" },
];

const CHART_VIEW_OPTIONS = [
  { id: "risk", label: "Risk Score (0–100)" },
  { id: "pollutants", label: "AQI & PM2.5 Trajectory" },
];

function getBandVisual(category, score) {
  const cat = String(category || "").toLowerCase();
  if (score === null || score === undefined || cat === "unavailable") {
    return {
      text: "text-slate-300",
      border: "border-slate-500/35",
      bg: "bg-slate-500/15",
      hex: "#94a3b8",
      badgeLevel: "INSUFFICIENT_DATA",
    };
  }
  if (score >= 81 || cat.includes("severe")) {
    return {
      text: "text-red-300",
      border: "border-red-500/45",
      bg: "bg-red-500/15",
      hex: "#ef4444",
      badgeLevel: "CRITICAL",
    };
  }
  if (score >= 61 || cat.includes("high")) {
    return {
      text: "text-orange-300",
      border: "border-orange-500/45",
      bg: "bg-orange-500/15",
      hex: "#f97316",
      badgeLevel: "HIGH",
    };
  }
  if (score >= 41 || cat.includes("elevated")) {
    return {
      text: "text-amber-300",
      border: "border-amber-500/45",
      bg: "bg-amber-500/15",
      hex: "#f59e0b",
      badgeLevel: "MODERATE",
    };
  }
  if (score >= 21 || cat.includes("moderate")) {
    return {
      text: "text-cyan-300",
      border: "border-cyan-500/40",
      bg: "bg-cyan-500/12",
      hex: "#36BFC4",
      badgeLevel: "MODERATE",
    };
  }
  return {
    text: "text-emerald-300",
    border: "border-emerald-500/40",
    bg: "bg-emerald-500/12",
    hex: "#18C995",
    badgeLevel: "LOW",
  };
}

function createPredictiveTargetIcon(hexColor) {
  return L.divIcon({
    className: "ecopulse-div-icon",
    html: `
      <div style="position:relative;width:30px;height:30px;display:flex;align-items:center;justify-content:center;">
        <span style="position:absolute;inset:0;border-radius:9999px;border:2px solid ${hexColor};opacity:0.65;"></span>
        <span style="width:14px;height:14px;border-radius:9999px;background:${hexColor};border:2.5px solid #ffffff;box-shadow:0 0 12px ${hexColor};"></span>
      </div>
    `,
    iconSize: [30, 30],
    iconAnchor: [15, 15],
    popupAnchor: [0, -15],
  });
}

function createStationPinIcon() {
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

function PredictiveMapController({ center }) {
  const map = useMap();
  useEffect(() => {
    const container = map.getContainer();
    map.invalidateSize();
    const t1 = setTimeout(() => map.invalidateSize(), 160);
    let ro = null;
    if (typeof ResizeObserver !== "undefined" && container) {
      ro = new ResizeObserver(() => map.invalidateSize());
      ro.observe(container);
    }
    return () => {
      clearTimeout(t1);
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

function PredictiveMapClickHandler({ onSelectCoords }) {
  useMapEvents({
    click(e) {
      if (onSelectCoords) {
        onSelectCoords(e.latlng.lat, e.latlng.lng);
      }
    },
  });
  return null;
}

export default function PredictiveRiskPage({
  location,
  onChangeLocation,
  mode = "live",
  scenario = "normal",
  theme = "dark",
  refreshKey = 0,
  notify,
}) {
  const [horizonHours, setHorizonHours] = useState(6);
  const [chartView, setChartView] = useState("risk");
  const [prediction, setPrediction] = useState(null);
  const [comparison, setComparison] = useState(null);
  const [mapStations, setMapStations] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const abortRef = useRef(null);

  const targetLat = Number(location?.latitude ?? 12.9716);
  const targetLon = Number(location?.longitude ?? 77.5946);
  const locName = location?.displayName || location?.name || "Bengaluru";

  const loadPredictiveIntelligence = useCallback(
    async (horizon = horizonHours, forceRefresh = false) => {
      if (abortRef.current) abortRef.current.abort();
      const ctrl = typeof AbortController !== "undefined" ? new AbortController() : null;
      abortRef.current = ctrl;
      setLoading(true);
      setError(null);
      try {
        const commonParams = {
          latitude: targetLat,
          longitude: targetLon,
          location: locName,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
          refresh: forceRefresh,
        };
        const [predRes, compRes, mapRes] = await Promise.all([
          api.getPredictiveRisk(
            { ...commonParams, horizon_hours: horizon },
            ctrl ? { signal: ctrl.signal } : {}
          ),
          api
            .getPredictiveComparison(commonParams, ctrl ? { signal: ctrl.signal } : {})
            .catch(() => null),
          api
            .getRiskMap(
              { ...commonParams, radius_km: location?.radiusKm || 10 },
              ctrl ? { signal: ctrl.signal } : {}
            )
            .catch(() => null),
        ]);
        if (ctrl?.signal?.aborted) return;
        setPrediction(predRes);
        if (compRes) setComparison(compRes);
        setMapStations(
          (mapRes?.markers || []).filter(
            (m) => m.marker_type === "monitoring_station" || m.marker_type === "pm_measurement"
          )
        );
      } catch (err) {
        if (err?.name === "AbortError" || ctrl?.signal?.aborted) return;
        setError(err.message || "Unable to compute predictive environmental risk.");
      } finally {
        if (!ctrl?.signal?.aborted) setLoading(false);
      }
    },
    [targetLat, targetLon, locName, location?.radiusKm, mode, scenario, horizonHours]
  );

  useEffect(() => {
    loadPredictiveIntelligence(horizonHours, false);
    return () => abortRef.current?.abort();
  }, [loadPredictiveIntelligence, horizonHours, refreshKey]);

  const handleSelectHorizon = (val) => {
    const nextH = Number(val);
    if (![1, 3, 6, 12, 24].includes(nextH)) return;
    setHorizonHours(nextH);
  };

  const handleMapSelect = async (lat, lon) => {
    const rLat = Number(lat.toFixed(5));
    const rLon = Number(lon.toFixed(5));
    let label = `Map Pin (${rLat.toFixed(3)}, ${rLon.toFixed(3)})`;
    try {
      const rev = await api.reverseGeocode(rLat, rLon);
      if (rev?.display_name || rev?.name) label = rev.display_name || rev.name;
    } catch {
      // Keep coordinate label fallback
    }
    if (onChangeLocation) {
      onChangeLocation({
        latitude: rLat,
        longitude: rLon,
        displayName: label,
        name: label,
        source: "map_selection",
        radiusKm: location?.radiusKm || 10,
      });
    }
    if (notify) notify(`Predictive location updated: ${label}`);
  };

  const chartData = useMemo(() => {
    return (prediction?.timeline || []).map((pt) => ({
      ...pt,
      timeLabel: formatShortTime(pt.timestamp) || (pt.step_hours ? `+${pt.step_hours}h` : "Now"),
      fullTime: formatTimestamp(pt.timestamp),
    }));
  }, [prediction]);

  if (loading && !prediction) {
    return <LoadingState message="Computing multi-horizon predictive risk intelligence..." />;
  }

  if (error && !prediction) {
    return (
      <ErrorState
        title="Predictive Environmental Risk Engine unavailable"
        message={error}
        onRetry={() => loadPredictiveIntelligence(horizonHours, true)}
      />
    );
  }

  if (!prediction) return null;

  const cur = prediction.current_risk || {};
  const pred = prediction.predicted_risk || {};
  const modelInfo = prediction.model_information || {};
  const warnings = prediction.warnings || [];
  const factors = prediction.contributing_factors || [];
  const recs = prediction.recommendations || [];
  const indicators = Object.entries(prediction.indicator_forecasts || {});
  const verSummary = prediction.verification_summary || {};
  const recentPreds = prediction.recent_predictions || [];

  const curBand = getBandVisual(cur.risk_category, cur.risk_score);
  const predBand = getBandVisual(pred.risk_category, pred.risk_score);
  const obsCur = formatObservationType(cur.observation_type);
  const obsPred = formatObservationType(pred.observation_type);

  const isUnavailable = pred.risk_score === null || pred.risk_score === undefined;
  const TrendIcon =
    prediction.risk_trend === "increasing"
      ? TrendingUp
      : prediction.risk_trend === "decreasing"
      ? TrendingDown
      : Minus;

  const trendBadgeClass =
    prediction.risk_trend === "increasing"
      ? "border-red-500/40 bg-red-500/15 text-red-300"
      : prediction.risk_trend === "decreasing"
      ? "border-emerald-500/40 bg-emerald-500/15 text-emerald-300"
      : "border-cyan-500/35 bg-cyan-500/15 text-cyan-300";

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Header & Forecast Horizon Selector */}
      <SectionCard
        icon={TrendingUp}
        title="Predictive Environmental Risk Intelligence"
        subtitle={`Location-scoped forward risk forecast for ${prediction.location?.name || locName} (${Number(
          targetLat
        ).toFixed(4)}°, ${Number(targetLon).toFixed(4)}°) • Strictly distinguishes measurements from forecasts & model estimates.`}
        action={
          <div className="flex flex-wrap items-center gap-2.5">
            <LiquidToggle
              ariaLabel="Select prediction horizon"
              options={HORIZON_OPTIONS}
              value={String(horizonHours)}
              onChange={handleSelectHorizon}
              size="sm"
            />
            <button
              type="button"
              onClick={() => loadPredictiveIntelligence(horizonHours, true)}
              disabled={loading}
              className="liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] disabled:opacity-55"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Recompute
            </button>
          </div>
        }
      >
        {/* Reliability / Freshness / Baseline Warnings */}
        {warnings.length > 0 && (
          <div className="mb-4 space-y-2">
            {warnings.map((w, idx) => (
              <div
                key={idx}
                className={`rounded-xl border px-3.5 py-2.5 text-xs flex items-center gap-2 ${
                  w.includes("unavailable") || w.includes("outdated")
                    ? "border-[#F06464]/45 bg-[#F06464]/12 text-[#F06464]"
                    : "border-[#F4B942]/45 bg-[#F4B942]/12 text-[#F4B942]"
                }`}
              >
                <AlertTriangle className="h-4 w-4 shrink-0" />
                <span className="font-semibold">{w}</span>
              </div>
            ))}
          </div>
        )}

        {/* A. PREDICTED RISK CARD + HORIZON COMPARISON STRIP */}
        <div className="grid grid-cols-1 xl:grid-cols-12 gap-4">
          <div className="xl:col-span-5 liquid-glass-subcard rounded-2xl p-4 sm:p-5 space-y-4">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="text-xs font-bold uppercase tracking-wider text-[#91AAA0]">
                {horizonHours}H Predictive Risk Card
              </span>
              <span
                className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[11px] font-bold uppercase ${trendBadgeClass}`}
              >
                <TrendIcon className="h-3.5 w-3.5" />
                {prediction.risk_trend}
                {prediction.risk_delta !== null && prediction.risk_delta !== undefined
                  ? ` (${prediction.risk_delta > 0 ? "+" : ""}${prediction.risk_delta} pts)`
                  : ""}
              </span>
            </div>

            <div className="grid grid-cols-2 gap-3">
              {/* Current Risk Score Box */}
              <div className={`rounded-xl border p-3.5 space-y-1.5 ${curBand.border} ${curBand.bg}`}>
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[11px] font-semibold uppercase text-[#91AAA0]">
                    Current Risk
                  </span>
                  <span className={`rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${obsCur.badgeClass}`}>
                    {obsCur.label}
                  </span>
                </div>
                <div className="flex items-baseline gap-1.5">
                  <span className={`font-mono text-3xl font-extrabold tabular-nums ${curBand.text}`}>
                    {cur.risk_score !== null && cur.risk_score !== undefined ? cur.risk_score : "—"}
                  </span>
                  <span className="text-xs text-[#91AAA0]">/ 100</span>
                </div>
                <div className="text-xs font-bold text-[#E8F5EF]">{cur.risk_category}</div>
              </div>

              {/* Predicted Risk Score Box */}
              <div className={`rounded-xl border p-3.5 space-y-1.5 ${predBand.border} ${predBand.bg}`}>
                <div className="flex items-center justify-between gap-1">
                  <span className="text-[11px] font-semibold uppercase text-[#91AAA0]">
                    +{horizonHours}H Predicted
                  </span>
                  <span className={`rounded-full border px-1.5 py-0.5 text-[9px] font-semibold ${obsPred.badgeClass}`}>
                    {obsPred.label}
                  </span>
                </div>
                <div className="flex items-baseline gap-1.5">
                  <span className={`font-mono text-3xl font-extrabold tabular-nums ${predBand.text}`}>
                    {isUnavailable ? "N/A" : pred.risk_score}
                  </span>
                  <span className="text-xs text-[#91AAA0]">/ 100</span>
                </div>
                <div className="text-xs font-bold text-[#E8F5EF]">{pred.risk_category}</div>
                {pred.confidence_interval && (
                  <div className="font-mono text-[10px] text-[#91AAA0]">
                    Holdout band: {pred.confidence_interval.lower}–{pred.confidence_interval.upper}
                  </div>
                )}
              </div>
            </div>

            <div className="grid grid-cols-1 sm:grid-cols-2 gap-2 text-[11px] text-[#91AAA0] pt-1 border-t border-emerald-500/15">
              <div className="flex items-center gap-1.5">
                <Clock className="h-3.5 w-3.5 text-[#36BFC4] shrink-0" />
                <span>Predicted: {formatTimestamp(prediction.prediction_timestamp)}</span>
              </div>
              <div className="flex items-center gap-1.5">
                <Gauge className="h-3.5 w-3.5 text-[#18C995] shrink-0" />
                <span>Target (+{horizonHours}h): {formatTimestamp(prediction.target_timestamp)}</span>
              </div>
            </div>
          </div>

          {/* Model Provenance & Multi-Horizon Outlook */}
          <div className="xl:col-span-7 flex flex-col gap-4">
            <div className="liquid-glass-subcard rounded-2xl p-4 space-y-3">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-bold uppercase tracking-wider text-[#36BFC4] inline-flex items-center gap-1.5">
                  <BarChart3 className="h-3.5 w-3.5" />
                  1H – 24H Multi-Window Comparison
                </span>
                <span className="text-[11px] text-[#91AAA0]">
                  Click any horizon tile to inspect detailed drivers
                </span>
              </div>
              <div className="grid grid-cols-2 sm:grid-cols-5 gap-2">
                {(comparison?.horizons || HORIZON_OPTIONS.map((o) => ({ horizon_hours: Number(o.id) }))).map(
                  (hItem) => {
                    const active = Number(hItem.horizon_hours) === horizonHours;
                    const vis = getBandVisual(hItem.risk_category, hItem.predicted_risk_score);
                    return (
                      <button
                        key={hItem.horizon_hours}
                        type="button"
                        onClick={() => handleSelectHorizon(hItem.horizon_hours)}
                        className={`rounded-xl border p-2.5 text-left transition ${
                          active
                            ? "border-[#18C995] bg-[#18C995]/15 shadow-glow-emerald"
                            : "liquid-glass-subcard border-emerald-500/15 hover:border-[#36BFC4]/45"
                        }`}
                      >
                        <div className="flex items-center justify-between text-[11px] font-bold text-[#91AAA0]">
                          <span>+{hItem.horizon_hours}H</span>
                          {hItem.risk_delta !== null && hItem.risk_delta !== undefined && (
                            <span className="font-mono text-[10px]">
                              {hItem.risk_delta > 0 ? "+" : ""}
                              {hItem.risk_delta}
                            </span>
                          )}
                        </div>
                        <div className={`mt-1 font-mono text-lg font-extrabold ${vis.text}`}>
                          {hItem.predicted_risk_score !== null && hItem.predicted_risk_score !== undefined
                            ? hItem.predicted_risk_score
                            : "—"}
                        </div>
                        <div className="text-[10px] text-[#E8F5EF] truncate">
                          {hItem.risk_category || "Select"}
                        </div>
                      </button>
                    );
                  }
                )}
              </div>
            </div>

            <div className="liquid-glass-subcard rounded-2xl p-4 grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs">
              <div>
                <div className="text-[10px] uppercase tracking-wider text-[#91AAA0]">Prediction Engine</div>
                <div className="mt-0.5 font-semibold text-[#E8F5EF] line-clamp-2">
                  {modelInfo.model_name}
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-[#91AAA0]">Data Quality</div>
                <div className="mt-0.5 font-mono font-bold text-[#36BFC4] capitalize">
                  {String(modelInfo.data_quality || "unknown").replace(/_/g, " ")}
                </div>
                <div className="text-[10px] text-[#91AAA0]">
                  {modelInfo.historical_samples ?? 0} DB samples
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-[#91AAA0]">
                  Statistical Confidence
                </div>
                <div className="mt-0.5 font-mono font-bold text-[#E8F5EF]">
                  {modelInfo.confidence !== null && modelInfo.confidence !== undefined
                    ? `${Math.round(modelInfo.confidence * 100)}%`
                    : "Uncalibrated"}
                </div>
                <div className="text-[10px] text-[#91AAA0]">
                  {modelInfo.ml_trained ? "Holdout RMSE derived" : "Baseline heuristic"}
                </div>
              </div>
              <div>
                <div className="text-[10px] uppercase tracking-wider text-[#91AAA0]">Input Sources</div>
                <div className="mt-0.5 font-semibold text-[#18C995] line-clamp-2">
                  {modelInfo.data_source}
                </div>
              </div>
            </div>
          </div>
        </div>
      </SectionCard>

      {/* C. PREDICTIVE TREND CHART + E/F EXPLANATION & RECOMMENDATIONS */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          className="xl:col-span-7"
          icon={Activity}
          title="Predictive Environmental Risk Timeline"
          subtitle={`Historical trajectory vs Current Anchor vs +${horizonHours}H Predicted Outlook`}
          action={
            <LiquidToggle
              ariaLabel="Switch predictive chart metric"
              options={CHART_VIEW_OPTIONS}
              value={chartView}
              onChange={setChartView}
              size="sm"
            />
          }
        >
          {chartData.length === 0 ? (
            <EmptyState
              icon={Activity}
              title="Prediction currently unavailable"
              description="Forecast timeline could not be constructed from upstream or persisted measurements."
            />
          ) : (
            <div className="space-y-3">
              <div className="h-72 w-full">
                <ResponsiveContainer width="100%" height="100%">
                  <ComposedChart data={chartData} margin={{ top: 10, right: 16, left: -12, bottom: 4 }}>
                    <defs>
                      <linearGradient id="predRiskFill" x1="0" y1="0" x2="0" y2="1">
                        <stop offset="5%" stopColor="#36BFC4" stopOpacity={0.35} />
                        <stop offset="95%" stopColor="#36BFC4" stopOpacity={0.02} />
                      </linearGradient>
                    </defs>
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(145,170,160,0.14)" />
                    <XAxis dataKey="timeLabel" tick={{ fill: "#91AAA0", fontSize: 11 }} />
                    <YAxis
                      domain={chartView === "risk" ? [0, 100] : ["auto", "auto"]}
                      tick={{ fill: "#91AAA0", fontSize: 11 }}
                    />
                    <Tooltip
                      content={
                        <CustomChartTooltip
                          unitMap={{
                            historical_risk_score: "/100",
                            predicted_risk_score: "/100",
                            aqi: "US AQI",
                            pm25: "µg/m³",
                            temperature_c: "°C",
                          }}
                        />
                      }
                    />
                    {chartView === "risk" ? (
                      <>
                        <ReferenceLine y={60} stroke="#f59e0b" strokeDasharray="4 4" strokeOpacity={0.5} />
                        <ReferenceLine y={80} stroke="#ef4444" strokeDasharray="4 4" strokeOpacity={0.55} />
                        <Line
                          type="monotone"
                          dataKey="historical_risk_score"
                          name="Historical Risk"
                          stroke="#18C995"
                          strokeWidth={2.5}
                          dot={{ r: 2.5 }}
                          connectNulls={false}
                          isAnimationActive={false}
                        />
                        <Area
                          type="monotone"
                          dataKey="predicted_risk_score"
                          name="Predicted Future Risk"
                          stroke="#36BFC4"
                          strokeDasharray="6 4"
                          strokeWidth={2.5}
                          fill="url(#predRiskFill)"
                          dot={{ r: 3 }}
                          connectNulls={false}
                          isAnimationActive={false}
                        />
                      </>
                    ) : (
                      <>
                        <Line
                          type="monotone"
                          dataKey="aqi"
                          name="US AQI"
                          stroke="#F4B942"
                          strokeWidth={2.3}
                          dot={false}
                          isAnimationActive={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="pm25"
                          name="PM2.5"
                          stroke="#36BFC4"
                          strokeWidth={2.2}
                          dot={false}
                          isAnimationActive={false}
                        />
                        <Line
                          type="monotone"
                          dataKey="temperature_c"
                          name="Temp"
                          stroke="#18C995"
                          strokeWidth={2}
                          dot={false}
                          isAnimationActive={false}
                        />
                      </>
                    )}
                  </ComposedChart>
                </ResponsiveContainer>
              </div>
              <div className="flex flex-wrap items-center justify-between gap-2 text-[11px] text-[#91AAA0] pt-1 border-t border-emerald-500/10">
                <div className="flex flex-wrap items-center gap-4">
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-0.5 w-5 bg-[#18C995]" />
                    Solid Green: Historical / Current Anchor
                  </span>
                  <span className="inline-flex items-center gap-1.5">
                    <span className="h-0.5 w-5 border-t-2 border-dashed border-[#36BFC4]" />
                    Dashed Cyan: Model-Predicted Future Risk (+{horizonHours}H)
                  </span>
                </div>
                <span className="font-mono text-[10px]">
                  Heuristic 0–100 index (informational only)
                </span>
              </div>
            </div>
          )}
        </SectionCard>

        {/* E & F. RISK EXPLANATION PANEL + PREVENTIVE RECOMMENDATIONS */}
        <div className="xl:col-span-5 flex flex-col gap-5">
          <SectionCard
            icon={Info}
            title="Risk Explanation Panel"
            subtitle="Reasons backed exclusively by retrieved telemetry & forecast signals"
          >
            <div className="space-y-3 text-xs">
              <div className="rounded-xl border border-[#36BFC4]/30 bg-[#36BFC4]/10 p-3 font-semibold text-[#E8F5EF]">
                {prediction.summary_statement}
              </div>
              {factors.length === 0 ? (
                <p className="text-[#91AAA0]">
                  Insufficient data signals to attribute directional changes.
                </p>
              ) : (
                <div className="space-y-2">
                  {factors.map((f, idx) => (
                    <div key={idx} className="liquid-glass-subcard rounded-xl p-3 space-y-1">
                      <div className="flex items-center justify-between gap-2">
                        <span className="font-bold text-[#E8F5EF]">{f.factor}</span>
                        {f.current_value !== null && f.predicted_value !== null && (
                          <span className="font-mono text-[11px] text-[#36BFC4]">
                            {f.current_value} → {f.predicted_value} {f.unit}
                          </span>
                        )}
                      </div>
                      <p className="text-[11px] text-[#91AAA0] leading-relaxed">{f.detail}</p>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </SectionCard>

          <SectionCard
            icon={Sparkles}
            title="Preventive Recommendations"
            subtitle="Proportionate community precautions (not an official emergency alert)"
          >
            <div className="space-y-2.5 text-xs">
              {recs.map((rec, idx) => (
                <div key={idx} className="liquid-glass-subcard rounded-xl p-3 space-y-1">
                  <div className="flex items-center justify-between gap-2">
                    <span className="inline-flex items-center gap-1.5 font-bold text-[#E8F5EF]">
                      <CheckCircle2 className="h-3.5 w-3.5 text-[#18C995] shrink-0" />
                      {rec.title}
                    </span>
                    <span className="rounded-full border border-emerald-500/25 px-2 py-0.5 text-[10px] uppercase text-[#36BFC4]">
                      {rec.priority}
                    </span>
                  </div>
                  <p className="text-[11px] text-[#91AAA0] leading-relaxed">{rec.action_text}</p>
                </div>
              ))}
            </div>
          </SectionCard>
        </div>
      </div>

      {/* D. ENVIRONMENTAL INDICATOR FORECAST + 8. LOCATION-BASED LEAFLET MAP */}
      <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
        <SectionCard
          className="xl:col-span-6"
          icon={CloudFog}
          title={`Environmental Indicator Forecast (+${horizonHours}H)`}
          subtitle="Clear provenance comparing Current observations/analyses with Forecast predictions"
        >
          {indicators.length === 0 ? (
            <EmptyState
              icon={CloudFog}
              title="Indicator forecasts unavailable"
              description="Forecast indicators appear when Open-Meteo or historical measurements are connected."
            />
          ) : (
            <div className="overflow-x-auto">
              <table className="w-full text-xs text-left">
                <thead>
                  <tr className="border-b border-emerald-500/15 text-[#91AAA0]">
                    <th className="py-2 pr-2 font-semibold">Indicator</th>
                    <th className="py-2 px-2 font-semibold">Current</th>
                    <th className="py-2 px-2 font-semibold">+{horizonHours}H Pred</th>
                    <th className="py-2 px-2 font-semibold">Delta</th>
                    <th className="py-2 pl-2 font-semibold">Source & Type</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-emerald-500/10">
                  {indicators.map(([key, row]) => {
                    const obsMeta = formatObservationType(row.observation_type);
                    return (
                      <tr key={key}>
                        <td className="py-2.5 pr-2 font-bold text-[#E8F5EF]">{row.label}</td>
                        <td className="py-2.5 px-2 font-mono text-[#E8F5EF]">
                          {row.current_value !== null && row.current_value !== undefined
                            ? `${row.current_value} ${row.unit}`
                            : "Unavailable"}
                        </td>
                        <td className="py-2.5 px-2 font-mono font-semibold text-[#36BFC4]">
                          {row.predicted_value !== null && row.predicted_value !== undefined
                            ? `${row.predicted_value} ${row.unit}`
                            : "Unavailable"}
                        </td>
                        <td className="py-2.5 px-2 font-mono text-[11px]">
                          {row.delta !== null && row.delta !== undefined ? (
                            <span
                              className={
                                row.delta > 0
                                  ? "text-[#F4B942]"
                                  : row.delta < 0
                                  ? "text-[#18C995]"
                                  : "text-[#91AAA0]"
                              }
                            >
                              {row.delta > 0 ? `+${row.delta}` : row.delta}
                            </span>
                          ) : (
                            "—"
                          )}
                        </td>
                        <td className="py-2.5 pl-2">
                          <span className={`inline-block rounded-full border px-2 py-0.5 text-[10px] ${obsMeta.badgeClass}`}>
                            {obsMeta.label}
                          </span>
                          <div className="text-[10px] text-[#91AAA0] mt-0.5">{row.source}</div>
                        </td>
                      </tr>
                    );
                  })}
                </tbody>
              </table>
            </div>
          )}
        </SectionCard>

        <SectionCard
          className="xl:col-span-6"
          icon={Layers}
          title="Location-Scoped Predictive Risk Map"
          subtitle="Click map to re-anchor prediction • Strictly applies to selected coordinates, not entire surrounding region"
        >
          <div className="space-y-2.5">
            <div className="h-[340px] w-full overflow-hidden rounded-xl border border-emerald-500/20">
              <MapContainer
                center={[targetLat, targetLon]}
                zoom={11}
                scrollWheelZoom={true}
                style={{ height: "100%", width: "100%" }}
                className="h-full w-full"
              >
                <PredictiveMapController center={[targetLat, targetLon]} />
                <PredictiveMapClickHandler onSelectCoords={handleMapSelect} />
                <TileLayer
                  key={theme}
                  className={theme === "dark" ? "ecopulse-dark-tiles" : ""}
                  attribution='&copy; <a href="https://www.openstreetmap.org/copyright">OpenStreetMap</a>'
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <Circle
                  center={[targetLat, targetLon]}
                  radius={Number(location?.radiusKm || 10) * 1000}
                  pathOptions={{
                    color: predBand.hex,
                    weight: 1.5,
                    dashArray: "5 5",
                    fillColor: predBand.hex,
                    fillOpacity: 0.08,
                  }}
                />
                <Marker
                  position={[targetLat, targetLon]}
                  icon={createPredictiveTargetIcon(predBand.hex)}
                >
                  <Popup maxWidth={280}>
                    <div className="space-y-1.5 text-xs">
                      <div className="font-bold text-[#E8F5EF]">{locName}</div>
                      <RiskBadge level={predBand.badgeLevel} />
                      <div className="font-mono text-[11px]">
                        Current: <strong>{cur.risk_score ?? "N/A"}</strong> ({cur.risk_category})<br />
                        +{horizonHours}H Predicted: <strong>{pred.risk_score ?? "N/A"}</strong> ({pred.risk_category})
                      </div>
                      <div className="text-[10px] text-[#91AAA0]">
                        {prediction.location?.scope_note}
                      </div>
                    </div>
                  </Popup>
                </Marker>

                {mapStations.map((st) => (
                  <Marker
                    key={st.id}
                    position={[Number(st.latitude), Number(st.longitude)]}
                    icon={createStationPinIcon()}
                  >
                    <Popup maxWidth={250}>
                      <div className="space-y-1 text-xs">
                        <div className="font-bold text-[#36BFC4]">{st.title}</div>
                        <div className="text-[11px] text-[#E8F5EF]">{st.description}</div>
                        <div className="text-[10px] text-[#91AAA0]">
                          {st.source} • {formatTimestamp(st.last_updated)}
                        </div>
                      </div>
                    </Popup>
                  </Marker>
                ))}
              </MapContainer>
            </div>
            <p className="text-[11px] text-[#91AAA0]">
              {prediction.location?.scope_note}
            </p>
          </div>
        </SectionCard>
      </div>

      {/* 10 & 11. MODEL HOLDOUT EVALUATION + DATABASE VERIFICATION LOG */}
      <div className="grid grid-cols-1 lg:grid-cols-12 gap-5">
        <SectionCard
          className="lg:col-span-5"
          icon={Cpu}
          title="Model Evaluation & Holdout Diagnostics"
          subtitle="Metrics computed strictly against chronological holdout splits (never fabricated)"
        >
          {!modelInfo.holdout_evaluation?.evaluated ? (
            <div className="rounded-xl border border-dashed border-[#F4B942]/35 bg-[#F4B942]/8 p-4 text-xs space-y-1.5">
              <div className="font-bold text-[#F4B942]">
                Limited historical data – baseline estimate.
              </div>
              <p className="text-[#91AAA0] leading-relaxed">
                Scikit-learn chronological holdout validation activates automatically once at least 12 clean persisted SQLite records and 28 total hourly series points exist for this mode. Currently using weighted moving-average & Open-Meteo forecast baseline ({modelInfo.historical_samples} DB rows).
              </p>
            </div>
          ) : (
            <div className="space-y-2.5 text-xs">
              <div className="text-[11px] text-[#18C995] font-semibold">
                {modelInfo.holdout_evaluation.method}
              </div>
              {Object.entries(modelInfo.holdout_evaluation.targets || {}).map(([key, metrics]) => (
                <div key={key} className="liquid-glass-subcard rounded-xl p-3 space-y-1">
                  <div className="flex items-center justify-between font-bold text-[#E8F5EF]">
                    <span className="uppercase">{key}</span>
                    <span className="font-mono text-[11px] text-[#36BFC4]">
                      Holdout MAE {metrics.mae} • RMSE {metrics.rmse}
                    </span>
                  </div>
                  <div className="text-[11px] text-[#91AAA0] flex items-center justify-between">
                    <span>
                      Persistence baseline MAE: {metrics.persistence_mae}
                    </span>
                    <span className={metrics.beats_persistence ? "text-[#18C995]" : "text-[#F4B942]"}>
                      {metrics.beats_persistence ? "Outperforms persistence" : "Near persistence baseline"}
                    </span>
                  </div>
                </div>
              ))}
            </div>
          )}
        </SectionCard>

        <SectionCard
          className="lg:col-span-7"
          icon={Database}
          title="Persisted Prediction History & Observation Verification"
          subtitle={`Stored in SQLite (risk_predictions) • Verified predictions: ${
            verSummary.verified_count ?? 0
          }${verSummary.mean_absolute_error != null ? ` • Mean Abs Error: ${verSummary.mean_absolute_error} pts` : ""}`}
        >
          {recentPreds.length === 0 ? (
            <EmptyState
              icon={Database}
              title="No prediction history logged yet"
              description="Predictions are logged cleanly with target timestamps and reconciled against future measurements."
            />
          ) : (
            <div className="overflow-x-auto max-h-72 overflow-y-auto">
              <table className="w-full text-xs text-left">
                <thead>
                  <tr className="border-b border-emerald-500/15 text-[#91AAA0]">
                    <th className="py-2 pr-2 font-semibold">Location</th>
                    <th className="py-2 px-2 font-semibold">Horizon</th>
                    <th className="py-2 px-2 font-semibold">Predicted</th>
                    <th className="py-2 px-2 font-semibold">Actual / Error</th>
                    <th className="py-2 pl-2 font-semibold">Target Time</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-emerald-500/10">
                  {recentPreds.map((row) => (
                    <tr key={row.id}>
                      <td className="py-2 pr-2 font-medium text-[#E8F5EF] truncate max-w-[140px]">
                        {row.location_name}
                      </td>
                      <td className="py-2 px-2 font-mono text-[#36BFC4]">+{row.horizon_hours}H</td>
                      <td className="py-2 px-2 font-mono text-[#E8F5EF]">
                        {row.predicted_risk_score} ({row.risk_category})
                      </td>
                      <td className="py-2 px-2 font-mono text-[11px] text-[#91AAA0]">
                        {row.actual_risk_score !== null && row.actual_risk_score !== undefined
                          ? `${row.actual_risk_score} (err ${row.prediction_error > 0 ? "+" : ""}${row.prediction_error})`
                          : "Awaiting horizon"}
                      </td>
                      <td className="py-2 pl-2 text-[11px] text-[#91AAA0]">
                        {formatTimestamp(row.target_timestamp)}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}
        </SectionCard>
      </div>

      {/* Documented Scoring Methodology Disclosure */}
      <SectionCard
        icon={ShieldCheck}
        title="Environmental Risk Scoring Methodology & Thresholds"
        subtitle={prediction.scoring_methodology?.disclaimer}
      >
        <div className="grid grid-cols-1 md:grid-cols-5 gap-2.5 text-xs">
          {(prediction.scoring_methodology?.categories || []).map((band) => (
            <div key={band.category} className="liquid-glass-subcard rounded-xl p-3">
              <div className="font-mono font-bold text-[#36BFC4]">
                {band.min}–{band.max}
              </div>
              <div className="font-bold text-[#E8F5EF] mt-0.5">{band.category}</div>
            </div>
          ))}
        </div>
        <p className="mt-3 text-[11px] text-[#91AAA0] leading-relaxed">
          <strong>Collinearity &amp; Double-Counting Prevention:</strong>{" "}
          {prediction.scoring_methodology?.collinearity_safeguards}
        </p>
      </SectionCard>
    </div>
  );
}
