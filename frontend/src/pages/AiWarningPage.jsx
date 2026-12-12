import React, { useEffect, useState } from "react";
import {
  AlertTriangle,
  BarChart3,
  CheckCircle2,
  Cpu,
  Droplets,
  Flame,
  Info,
  RefreshCw,
  ShieldCheck,
  Sliders,
  Thermometer,
  Waves,
  Wind,
  Zap,
} from "lucide-react";
import {
  Bar,
  BarChart,
  CartesianGrid,
  Cell,
  ResponsiveContainer,
  Tooltip,
  XAxis,
  YAxis,
} from "recharts";
import { api } from "../api/client";
import RiskGauge from "../components/RiskGauge";
import {
  CustomChartTooltip,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
} from "../components/StatusViews";
import { formatTimestamp } from "../utils/formatters";

const STRESS_PRESETS = [
  {
    label: "Normal Baseline",
    values: {
      aqi: "38",
      pm25: "9.2",
      pm10: "18.0",
      temperature_c: "23.5",
      humidity_pct: "52",
      wind_speed_kmh: "14.0",
    },
  },
  {
    label: "PM2.5 Spike",
    values: {
      aqi: "185",
      pm25: "112.0",
      pm10: "174.0",
      temperature_c: "28.0",
      humidity_pct: "66",
      wind_speed_kmh: "3.1",
    },
  },
  {
    label: "Extreme Heat",
    values: {
      aqi: "108",
      pm25: "38.0",
      pm10: "82.0",
      temperature_c: "43.6",
      humidity_pct: "56",
      wind_speed_kmh: "5.2",
    },
  },
  {
    label: "Compound Crisis",
    values: {
      aqi: "242",
      pm25: "168.0",
      pm10: "256.0",
      temperature_c: "41.0",
      humidity_pct: "64",
      wind_speed_kmh: "2.4",
    },
  },
];

export default function AiWarningPage({
  location,
  mode,
  scenario,
  refreshKey = 0,
  initialAssessment,
  onAssessmentComplete,
  notify,
}) {
  const [assessment, setAssessment] = useState(initialAssessment || null);
  const [mlEvaluation, setMlEvaluation] = useState(null);
  const [reviewedEval, setReviewedEval] = useState(null);
  const [anomalyRecords, setAnomalyRecords] = useState([]);
  const [mlStatus, setMlStatus] = useState(null);
  const [loading, setLoading] = useState(!initialAssessment);
  const [analyzing, setAnalyzing] = useState(false);
  const [training, setTraining] = useState(false);
  const [error, setError] = useState(null);

  const [form, setForm] = useState({
    aqi: "168",
    pm25: "92.4",
    pm10: "148.0",
    temperature_c: "36.5",
    humidity_pct: "62",
    wind_speed_kmh: "3.5",
    auto_alert: true,
  });

  useEffect(() => {
    if (
      initialAssessment &&
      Boolean(initialAssessment.is_simulated) === (mode === "demo")
    ) {
      setAssessment(initialAssessment);
      setLoading(false);
    } else if (!initialAssessment) {
      setAssessment(null);
    }
  }, [initialAssessment, mode]);

  const loadPipelineDiagnostics = async () => {
    try {
      const params = { mode, scenario: mode === "demo" ? scenario : undefined };
      const [statusRes, evalRes, reviewedRes, anomalyRes] = await Promise.all([
        api.getMlStatus(params),
        api.evaluateMlPipeline(params),
        api.evaluateReviewedMl(params).catch(() => null),
        api.getAnomalyRecords(params).catch(() => []),
      ]);
      setMlStatus(statusRes);
      setMlEvaluation(evalRes);
      setReviewedEval(reviewedRes);
      setAnomalyRecords(Array.isArray(anomalyRes) ? anomalyRes : []);
    } catch {
      // Non-fatal diagnostics
    }
  };

  const runCurrentScan = async () => {
    setAnalyzing(true);
    setError(null);
    if (!assessment) {
      setLoading(true);
    }
    try {
      const res = await api.analyzeRisk({
        location_name: location.displayName || location.name,
        latitude: location.latitude,
        longitude: location.longitude,
        radius_km: location.radiusKm || 10,
        use_latest_if_omitted: true,
        persist: true,
        auto_alert: true,
        include_evaluation: true,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setAssessment(res);
      if (res.experimental_ml_output?.evaluation) {
        setMlEvaluation({ evaluated: true, ...res.experimental_ml_output.evaluation });
      }
      if (onAssessmentComplete) onAssessmentComplete(res);
      notify("Environmental risk & Isolation Forest scan completed.");
    } catch (err) {
      setError(err.message);
    } finally {
      setAnalyzing(false);
      setLoading(false);
    }
  };

  const handleTrainPipeline = async () => {
    setTraining(true);
    try {
      const res = await api.trainMlPipeline({
        mode,
        scenario: mode === "demo" ? scenario : undefined,
        location_name: location.name,
        latitude: location.latitude,
        longitude: location.longitude,
        force_retrain: true,
      });
      setMlEvaluation({ evaluated: true, ...res.evaluation });
      await loadPipelineDiagnostics();
      await runCurrentScan();
      notify(`Reproducible pipeline trained (${res.model_version}).`);
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setTraining(false);
    }
  };

  useEffect(() => {
    loadPipelineDiagnostics();
    if (
      !initialAssessment ||
      Boolean(initialAssessment.is_simulated) !== (mode === "demo")
    ) {
      runCurrentScan();
    }
  }, [location.latitude, location.longitude, location.radiusKm, mode, scenario, refreshKey]);

  const handleCustomAnalyze = async (e) => {
    e.preventDefault();
    const aqi = parseFloat(form.aqi);
    const pm25 = parseFloat(form.pm25);
    const pm10 = parseFloat(form.pm10);
    const temp = parseFloat(form.temperature_c);
    const humidity = parseFloat(form.humidity_pct);
    const wind = parseFloat(form.wind_speed_kmh);

    if (
      ![aqi, pm25, pm10, temp, humidity, wind].every(Number.isFinite) ||
      aqi < 0 ||
      pm25 < 0 ||
      pm10 < 0 ||
      wind < 0 ||
      humidity < 0 ||
      humidity > 100
    ) {
      notify(
        "Please enter valid finite metrics (non-negative AQI/PM/Wind and Humidity 0-100%).",
        "error"
      );
      return;
    }

    setAnalyzing(true);
    setError(null);
    try {
      const res = await api.analyzeRisk({
        location_name: location.displayName || location.name,
        latitude: location.latitude,
        longitude: location.longitude,
        radius_km: location.radiusKm || 10,
        aqi,
        pm25,
        pm10,
        temperature_c: temp,
        humidity_pct: humidity,
        wind_speed_kmh: wind,
        use_latest_if_omitted: false,
        persist: true,
        auto_alert: form.auto_alert,
        include_evaluation: true,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setAssessment(res);
      if (onAssessmentComplete) onAssessmentComplete(res);
      notify(
        res.generated_alert
          ? "Risk evaluated & Early Warning Alert dispatched!"
          : "Custom telemetry evaluated by heuristic & Isolation Forest engines."
      );
    } catch (err) {
      setError(err.message);
      notify(err.message, "error");
    } finally {
      setAnalyzing(false);
    }
  };

  if (loading && !assessment) {
    return <LoadingState message="Initializing Isolation Forest & Heuristic Risk Engine..." />;
  }

  const factors = assessment?.contributing_factors || [];
  const heuristic = assessment?.heuristic_assessment;
  const mlOut = assessment?.experimental_ml_output;
  const domainAssessments = assessment?.domain_assessments || {};
  const forecastOutlook = assessment?.forecast_outlook;
  const sampleCount =
    mlStatus?.available_historical_samples ?? assessment?.training_samples ?? 0;
  const sampleProgress = Math.min(100, Math.round((sampleCount / 20) * 100));

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Model Governance & Reproducibility Header */}
      <div className="rounded-2xl border border-cyan-400/25 bg-gradient-to-r from-cyan-950/40 via-forest-900/90 to-forest-900/90 p-4 sm:p-5 flex flex-col lg:flex-row lg:items-center justify-between gap-4">
        <div className="flex items-start gap-3">
          <div className="rounded-xl border border-cyan-400/30 bg-cyan-500/15 p-2 text-cyan-300 shrink-0">
            <Info className="h-4 w-4" />
          </div>
          <div className="text-xs space-y-1">
            <div className="flex flex-wrap items-center gap-2 font-semibold text-white">
              <span>Deterministic Heuristic vs. Experimental ML Separation</span>
              <span className="rounded-md border border-cyan-400/30 bg-cyan-500/15 px-2 py-0.5 font-mono text-[10px] text-cyan-200">
                {mlOut?.model_version || assessment?.model_mode || "rules_baseline"}
              </span>
              {mlStatus?.random_state !== undefined && (
                <span className="rounded-md border border-emerald-400/25 bg-forest-950 px-2 py-0.5 font-mono text-[10px] text-emerald-300">
                  seed={mlStatus.random_state}
                </span>
              )}
            </div>
            <p className="text-emerald-100/75 leading-relaxed">
              {assessment?.evaluation_disclaimer ||
                "Heuristic domain scores and experimental Isolation Forest outputs are evaluated and displayed independently."}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-3 shrink-0">
          <div className="w-40">
            <div className="flex items-center justify-between text-[11px] text-cyan-200/80 mb-1">
              <span>Historical Samples</span>
              <span className="font-mono font-bold">{sampleCount}/20</span>
            </div>
            <div className="h-2 w-full overflow-hidden rounded-full bg-forest-950">
              <div
                className="h-full rounded-full bg-gradient-to-r from-cyan-400 to-emerald-400 transition-all duration-500"
                style={{ width: `${sampleProgress}%` }}
              />
            </div>
          </div>
          <button
            type="button"
            onClick={handleTrainPipeline}
            disabled={training || sampleCount < 20}
            className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/15 px-3 py-2 text-xs font-semibold text-cyan-200 transition hover:bg-cyan-500/25 disabled:opacity-45"
            title={
              sampleCount < 20
                ? "Requires at least 20 historical measurements"
                : "Retrain reproducible Isolation Forest pipeline"
            }
          >
            <RefreshCw className={`h-3.5 w-3.5 ${training ? "animate-spin" : ""}`} />
            {training ? "Training..." : "Train Pipeline"}
          </button>
        </div>
      </div>

      {error && (
        <ErrorState title="Risk analysis issue" message={error} onRetry={runCurrentScan} />
      )}

      {assessment && (
        <>
          {/* Explicit Split: Deterministic Heuristic Score vs Experimental ML Output */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
            {/* Left: Authoritative Heuristic Score */}
            <SectionCard
              title="Deterministic Heuristic Risk Score"
              icon={ShieldCheck}
              subtitle={`Domain rules baseline • Assessed ${formatTimestamp(assessment.assessed_at)}`}
              className="xl:col-span-6"
              action={
                <button
                  type="button"
                  onClick={runCurrentScan}
                  disabled={analyzing}
                  className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 shadow-sm hover:brightness-110 disabled:opacity-50"
                >
                  <Zap className="h-3.5 w-3.5" />
                  {analyzing ? "Scanning..." : "Scan Current"}
                </button>
              }
            >
              <div className="flex flex-col sm:flex-row items-center gap-6 py-1">
                <RiskGauge
                  score={heuristic?.heuristic_score ?? assessment.risk_score}
                  category={heuristic?.heuristic_category ?? assessment.risk_category}
                  size="lg"
                />
                <div className="space-y-3 flex-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <RiskBadge level={heuristic?.heuristic_category ?? assessment.risk_category} />
                    <span className="rounded-full border border-emerald-400/30 bg-emerald-500/10 px-2.5 py-0.5 text-[10px] font-bold uppercase text-emerald-200">
                      Authoritative Rules
                    </span>
                  </div>

                  {/* Specific Anomaly Detector Badges */}
                  <div className="grid grid-cols-2 gap-2 text-[11px]">
                    <div
                      className={`rounded-xl border p-2.5 flex items-center gap-2 ${
                        assessment.aqi_pm25_spike_detected
                          ? "border-red-400/40 bg-red-500/15 text-red-200"
                          : "border-emerald-400/15 bg-forest-950/65 text-emerald-200/70"
                      }`}
                    >
                      <Flame className="h-3.5 w-3.5 shrink-0" />
                      <div>
                        <div className="font-semibold">AQI/PM2.5 Spike</div>
                        <div className="font-mono text-[10px]">
                          {assessment.aqi_pm25_spike_detected ? "DETECTED" : "Normal"}
                        </div>
                      </div>
                    </div>

                    <div
                      className={`rounded-xl border p-2.5 flex items-center gap-2 ${
                        assessment.heat_anomaly_detected
                          ? "border-orange-400/40 bg-orange-500/15 text-orange-200"
                          : "border-emerald-400/15 bg-forest-950/65 text-emerald-200/70"
                      }`}
                    >
                      <Thermometer className="h-3.5 w-3.5 shrink-0" />
                      <div>
                        <div className="font-semibold">Heat Anomaly</div>
                        <div className="font-mono text-[10px]">
                          {assessment.heat_anomaly_detected ? "DETECTED" : "Normal"}
                        </div>
                      </div>
                    </div>
                  </div>

                  <p className="text-xs text-emerald-100/85 leading-relaxed">
                    {assessment.anomaly_summary}
                  </p>
                </div>
              </div>

              {assessment.generated_alert && (
                <div className="mt-4 rounded-xl border border-red-400/40 bg-red-500/10 p-3.5 text-xs">
                  <div className="flex items-center gap-2 font-bold text-red-200">
                    <AlertTriangle className="h-4 w-4 shrink-0" />
                    Early Warning Alert Triggered
                  </div>
                  <p className="mt-1 text-red-100/85">{assessment.generated_alert.title}</p>
                </div>
              )}

              <div className="mt-4 rounded-xl border border-emerald-400/20 bg-forest-950/70 p-3.5 text-xs">
                <div className="font-semibold text-emerald-200 mb-1">Recommended Action</div>
                <p className="text-emerald-100/80 leading-relaxed">
                  {assessment.recommended_action}
                </p>
              </div>
            </SectionCard>

            {/* Right: Strictly Separated Experimental Isolation Forest Output */}
            <SectionCard
              title="Experimental Isolation Forest Output"
              icon={Cpu}
              subtitle="Unsupervised Scikit-learn anomaly signal (kept separate from heuristic score)"
              className="xl:col-span-6"
              action={
                <span className="rounded-full border border-cyan-400/35 bg-cyan-500/15 px-2.5 py-0.5 text-[10px] font-bold uppercase tracking-wider text-cyan-200">
                  Experimental ML
                </span>
              }
            >
              <div className="grid grid-cols-1 sm:grid-cols-3 gap-3 mb-4">
                <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5">
                  <div className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                    ML Anomaly Risk
                  </div>
                  <div className="mt-1 font-mono text-2xl font-bold text-cyan-300 tabular-nums">
                    {mlOut?.ml_active && mlOut?.normalized_anomaly_risk !== null
                      ? `${mlOut.normalized_anomaly_risk}`
                      : "Standby"}
                  </div>
                  <div className="mt-0.5 text-[10px] text-emerald-200/55">
                    {mlOut?.ml_active ? "/ 100 unsupervised" : "Needs ≥ 20 samples"}
                  </div>
                </div>

                <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5">
                  <div className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                    Outlier Flag
                  </div>
                  <div
                    className={`mt-1 font-mono text-lg font-bold ${
                      mlOut?.anomaly_flag === true
                        ? "text-red-300"
                        : mlOut?.anomaly_flag === false
                        ? "text-emerald-300"
                        : "text-amber-300"
                    }`}
                  >
                    {mlOut?.anomaly_flag === true
                      ? "OUTLIER (-1)"
                      : mlOut?.anomaly_flag === false
                      ? "INLIER (+1)"
                      : "STANDBY"}
                  </div>
                  <div className="mt-0.5 text-[10px] text-emerald-200/55">
                    predict() output
                  </div>
                </div>

                <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3.5">
                  <div className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                    Decision Score
                  </div>
                  <div className="mt-1 font-mono text-xl font-bold text-white tabular-nums">
                    {mlOut?.raw_decision_score !== null && mlOut?.raw_decision_score !== undefined
                      ? mlOut.raw_decision_score.toFixed(4)
                      : "—"}
                  </div>
                  <div className="mt-0.5 text-[10px] text-emerald-200/55">
                    {"< 0"} indicates anomaly
                  </div>
                </div>
              </div>

              {/* Persistence Check & Quality Filter Diagnostics */}
              {mlOut && (
                <div className="mb-4 grid grid-cols-1 sm:grid-cols-2 gap-2.5 text-xs">
                  <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                        Persistence Check
                      </span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold uppercase ${
                          mlOut.persistence?.is_persistent
                            ? "bg-red-500/20 text-red-200 border border-red-400/35"
                            : mlOut.persistence?.is_transient
                            ? "bg-amber-500/20 text-amber-200 border border-amber-400/35"
                            : "bg-emerald-500/15 text-emerald-200 border border-emerald-400/30"
                        }`}
                      >
                        {String(mlOut.persistence?.persistence_status || "standby").replace(/_/g, " ")}
                      </span>
                    </div>
                    <p className="mt-1.5 text-[11px] text-emerald-100/80 leading-snug">
                      {mlOut.persistence?.note}
                    </p>
                  </div>

                  <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                    <div className="flex items-center justify-between gap-2">
                      <span className="text-[10px] uppercase tracking-wider text-emerald-200/60">
                        Data-Quality Filter
                      </span>
                      <span className="font-mono text-[11px] font-bold text-cyan-200">
                        {mlOut.quality_filter?.retained_records ?? sampleCount}/
                        {mlOut.quality_filter?.input_records ?? sampleCount} clean
                      </span>
                    </div>
                    <p className="mt-1.5 text-[11px] text-emerald-100/80 leading-snug">
                      Filtered out {mlOut.quality_filter?.filtered_out_records ?? 0} sparse or corrupted historical record(s) before Isolation Forest fitting.
                    </p>
                  </div>
                </div>
              )}

              {/* Top Deviating Features */}
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-4 space-y-2.5">
                <div className="flex items-center justify-between text-xs font-semibold text-white">
                  <span>Top Deviating Multivariate Features (Z-Score)</span>
                  <span className="font-mono text-[10px] text-cyan-300">
                    {mlOut?.model_version || "Not trained"}
                  </span>
                </div>
                {mlOut?.top_deviating_features && mlOut.top_deviating_features.length > 0 ? (
                  <div className="space-y-2">
                    {mlOut.top_deviating_features.map((feat) => (
                      <div
                        key={feat.feature}
                        className="flex items-center justify-between gap-2 rounded-lg border border-emerald-500/15 bg-forest-900/80 px-3 py-2 text-xs"
                      >
                        <div>
                          <span className="font-mono font-semibold text-emerald-100">
                            {feat.feature}
                          </span>
                          <span className="ml-2 text-[11px] text-emerald-200/60">
                            obs {feat.observed} vs mean {feat.baseline_mean}
                          </span>
                        </div>
                        <span
                          className={`font-mono font-bold ${
                            Math.abs(feat.z_score) >= 3 ? "text-red-300" : "text-amber-300"
                          }`}
                        >
                          {feat.z_score > 0 ? `+${feat.z_score}` : feat.z_score}σ
                        </span>
                      </div>
                    ))}
                  </div>
                ) : (
                  <p className="text-[11px] text-emerald-200/65 leading-relaxed">
                    {mlOut?.ml_active
                      ? "No features deviate more than ±1.5σ from the historical baseline mean."
                      : mlOut?.experimental_disclaimer}
                  </p>
                )}
              </div>

              <p className="mt-3 text-[11px] text-cyan-200/75 leading-relaxed">
                {mlOut?.experimental_disclaimer}
              </p>
            </SectionCard>
          </div>

          {/* Clear Risk Explanation Panel ("Why This Risk Assessment Was Generated") */}
          <SectionCard
            title="Why This Risk Assessment Was Generated"
            icon={Info}
            subtitle={`Location: ${assessment.location_name || location.displayName || location.name} • Assessed ${formatTimestamp(assessment.assessed_at)}`}
          >
            <div className="grid grid-cols-1 lg:grid-cols-12 gap-4 text-xs">
              <div className="lg:col-span-8 liquid-glass-subcard rounded-xl p-4 space-y-2">
                <div className="flex flex-wrap items-center gap-2">
                  <RiskBadge level={assessment.risk_category || "INSUFFICIENT_DATA"} />
                  <span className="font-semibold text-[#E8F5EF]">
                    {assessment.insufficient_evidence
                      ? "Insufficient Evidence to Compute Numerical Score"
                      : `Composite Score: ${Math.round(assessment.risk_score ?? 0)}/100`}
                  </span>
                </div>
                <p className="text-xs sm:text-[13px] text-[#E8F5EF] leading-relaxed">
                  {assessment.anomaly_summary ||
                    "Combined deterministic domain evaluation across particulates, heat stress, combustion/fire detections, and surface drainage context."}
                </p>
                <div className="pt-1 text-xs text-[#91AAA0]">
                  <strong className="text-[#18C995]">Recommended Response: </strong>
                  {assessment.recommended_action}
                </div>
              </div>
              <div className="lg:col-span-4 liquid-glass-subcard rounded-xl p-4 space-y-2">
                <div className="text-xs font-semibold text-[#E8F5EF]">Evidence &amp; Data Quality</div>
                <div className="font-mono text-sm font-bold text-[#36BFC4]">
                  {assessment.evidence_quality?.data_quality_score !== undefined
                    ? `${Math.round(assessment.evidence_quality.data_quality_score)}/100 Quality`
                    : `${sampleCount} Historical Baseline Samples`}
                </div>
                <p className="text-xs text-[#91AAA0] leading-relaxed">
                  {assessment.evidence_quality?.freshness_label ||
                    (assessment.evidence_quality?.has_physical_station
                      ? "Includes physical station telemetry"
                      : "Modeled grid + hyperlocal reports")}
                </p>
              </div>
            </div>
          </SectionCard>

          {/* 5-Domain Explainable Environmental Risk Cards + Separated Forecast Outlook */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
            <SectionCard
              title="5-Domain Explainable Environmental Risk Intelligence"
              icon={ShieldCheck}
              subtitle="Category, risk level, justified score, evidence, contributing factors, data quality, and recommendations"
              className="xl:col-span-8"
            >
              <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
                {[
                  { key: "air_pollution", label: "Air Pollution", icon: Wind },
                  { key: "extreme_heat", label: "Extreme Heat", icon: Thermometer },
                  { key: "fire_smoke", label: "Fire & Smoke", icon: Flame },
                  { key: "water_stagnation", label: "Water Stagnation", icon: Droplets },
                  { key: "flood_risk", label: "Flood Hazard", icon: Waves },
                ].map(({ key, label, icon: DomIcon }) => {
                  const dom = domainAssessments[key];
                  if (!dom) return null;
                  const noScore =
                    dom.score === null || dom.score === undefined || dom.insufficient_evidence;
                  const matchedRec = (assessment.recommendations || []).find(
                    (rec) => rec.category === key || rec.category === "air_pollution" && key === "air_pollution"
                  );
                  return (
                    <div
                      key={key}
                      className="liquid-glass-subcard rounded-xl p-4 space-y-3 border border-emerald-500/15"
                    >
                      <div className="flex items-start justify-between gap-2">
                        <span className="inline-flex items-center gap-2 text-sm font-bold text-[#E8F5EF]">
                          <DomIcon className="h-4 w-4 text-[#36BFC4]" />
                          {dom.title || label}
                        </span>
                        <div className="flex items-center gap-2 shrink-0">
                          <span className="font-mono text-sm font-extrabold text-[#E8F5EF]">
                            {noScore ? "N/A" : `${Math.round(dom.score)}/100`}
                          </span>
                          <RiskBadge level={dom.category || "INSUFFICIENT_DATA"} />
                        </div>
                      </div>

                      <div className="rounded-lg bg-[#071512]/75 px-3 py-2 text-xs">
                        <span className="font-semibold text-[#36BFC4]">Primary Evidence: </span>
                        <span className="text-[#E8F5EF]">{dom.primary_driver}</span>
                      </div>

                      <div className="space-y-1.5">
                        <div className="text-[11px] font-semibold uppercase tracking-wider text-[#91AAA0]">
                          Contributing Factors
                        </div>
                        {(dom.factors || []).map((f, idx) => (
                          <div
                            key={idx}
                            className="rounded-lg bg-[#071512]/50 border border-emerald-500/10 p-2 text-xs leading-relaxed space-y-0.5"
                          >
                            <div className="flex items-center justify-between gap-2">
                              <span className="font-semibold text-[#E8F5EF]">{f.factor}</span>
                              <span className="font-mono text-[11px] text-[#18C995]">
                                +{f.points} pts
                              </span>
                            </div>
                            <div className="text-[#91AAA0]">{f.current_value} (base {f.baseline_value})</div>
                            <div className="text-[#E8F5EF]/85">{f.explanation}</div>
                          </div>
                        ))}
                      </div>

                      <div className="border-t border-emerald-500/15 pt-2.5 space-y-1 text-xs">
                        <div className="text-[#91AAA0]">
                          <strong className="text-[#E8F5EF]">Data Quality:</strong>{" "}
                          {dom.data_quality_note || "Checked with current stream"}
                        </div>
                        <div className="text-[#91AAA0]">
                          <strong className="text-[#18C995]">Recommendation:</strong>{" "}
                          {matchedRec?.action_text || assessment.recommended_action}
                        </div>
                      </div>
                    </div>
                  );
                })}
              </div>
            </SectionCard>

            <SectionCard
              title="Forward Forecast Outlook"
              icon={Zap}
              subtitle="Separated from ML anomaly detection — modeled weather/dispersion trajectory"
              className="xl:col-span-4"
              action={
                <span className="rounded-full border border-sky-400/35 bg-sky-500/15 px-2.5 py-0.5 text-[10px] font-bold uppercase text-sky-200">
                  Forecast Only
                </span>
              }
            >
              {forecastOutlook?.available ? (
                <div className="space-y-3 text-xs">
                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] uppercase text-emerald-200/60">Horizon</span>
                      <div className="mt-0.5 font-mono text-base font-bold text-white">
                        {forecastOutlook.horizon_hours}h
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] uppercase text-emerald-200/60">Trajectory</span>
                      <div className="mt-0.5 text-xs font-bold capitalize text-sky-200">
                        {String(forecastOutlook.trajectory || "stable").replace(/_/g, " ")}
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] uppercase text-emerald-200/60">Peak Fcst AQI</span>
                      <div className="mt-0.5 font-mono text-base font-bold text-cyan-200">
                        {forecastOutlook.peak_forecast_aqi ?? "—"}
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] uppercase text-emerald-200/60">Fcst Rain</span>
                      <div className="mt-0.5 font-mono text-base font-bold text-sky-300">
                        {forecastOutlook.forecast_rain_24h_mm ?? 0} mm
                      </div>
                    </div>
                  </div>
                  <p className="text-[11px] leading-relaxed text-emerald-100/80">
                    {forecastOutlook.summary}
                  </p>
                  <div className="rounded-xl border border-sky-400/20 bg-sky-500/10 p-2.5 text-[10px] text-sky-100/85">
                    is_anomaly_detection = false: Forecast extrapolation estimates future ambient
                    risk and never fires Isolation Forest anomaly alerts retroactively.
                  </div>
                </div>
              ) : (
                <p className="text-xs text-emerald-200/70">
                  {forecastOutlook?.summary || "Future modeled forecast series unavailable."}
                </p>
              )}
            </SectionCard>
          </div>

          {/* Model Evaluation & Attribution Row */}
          <div className="grid grid-cols-1 xl:grid-cols-12 gap-5">
            <SectionCard
              title="Explainable Heuristic Factor Attribution"
              subtitle="Exact point contribution of domain rules summing to the deterministic heuristic score"
              className="xl:col-span-7"
            >
              <div className="h-56 w-full mb-4">
                <ResponsiveContainer width="100%" height="100%">
                  <BarChart
                    data={factors}
                    layout="vertical"
                    margin={{ top: 4, right: 16, left: 10, bottom: 4 }}
                  >
                    <CartesianGrid strokeDasharray="3 3" stroke="rgba(52,211,153,0.1)" />
                    <XAxis type="number" stroke="#6ee7b7" fontSize={11} domain={[0, 40]} />
                    <YAxis
                      type="category"
                      dataKey="factor"
                      width={180}
                      stroke="#a7f3d0"
                      fontSize={10}
                      tickFormatter={(v) => (v.length > 26 ? `${v.slice(0, 26)}…` : v)}
                    />
                    <Tooltip
                      content={<CustomChartTooltip unitMap={{ contribution_points: "pts" }} />}
                    />
                    <Bar dataKey="contribution_points" name="Heuristic Points" radius={[0, 8, 8, 0]}>
                      {factors.map((f, idx) => (
                        <Cell
                          key={idx}
                          fill={
                            f.severity === "high"
                              ? "#ef4444"
                              : f.severity === "moderate"
                              ? "#f59e0b"
                              : "#10b981"
                          }
                        />
                      ))}
                    </Bar>
                  </BarChart>
                </ResponsiveContainer>
              </div>
              <div className="grid grid-cols-1 md:grid-cols-2 gap-2.5">
                {factors.map((f, idx) => (
                  <div
                    key={idx}
                    className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3 text-xs"
                  >
                    <div className="flex items-start justify-between gap-2">
                      <span className="font-semibold text-white">{f.factor}</span>
                      <span className="font-mono font-bold text-cyan-300 shrink-0">
                        +{f.contribution_points} pts
                      </span>
                    </div>
                    <div className="mt-1 font-mono text-[10px] text-emerald-200/70">
                      {f.current_value}
                    </div>
                    <p className="mt-1 text-[11px] text-emerald-200/75">{f.explanation}</p>
                  </div>
                ))}
              </div>
            </SectionCard>

            {/* Pipeline Evaluation Card */}
            <SectionCard
              title="Model Evaluation & Stability Diagnostics"
              icon={BarChart3}
              subtitle="Temporal holdout consistency & synthetic spike/heat stress probes"
              className="xl:col-span-5"
            >
              {!mlEvaluation || !mlEvaluation.evaluated ? (
                <div className="rounded-xl border border-dashed border-emerald-400/25 bg-forest-950/60 p-5 text-xs text-emerald-200/75 space-y-2">
                  <div className="font-semibold text-white">Evaluation Standby</div>
                  <p>
                    {mlEvaluation?.message ||
                      "At least 20 historical measurements are required to run Isolation Forest stability and stress-probe evaluation."}
                  </p>
                </div>
              ) : (
                <div className="space-y-3.5 text-xs">
                  <div className="grid grid-cols-2 gap-2.5">
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] text-emerald-200/60 uppercase">
                        AQI/PM2.5 Probe Recall
                      </span>
                      <div className="mt-1 font-mono text-lg font-bold text-emerald-300">
                        {Math.round(
                          (mlEvaluation.synthetic_stress_probes?.aqi_pm25_spike_detection_rate || 0) *
                            100
                        )}
                        %
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] text-emerald-200/60 uppercase">
                        Heat Probe Recall
                      </span>
                      <div className="mt-1 font-mono text-lg font-bold text-orange-300">
                        {Math.round(
                          (mlEvaluation.synthetic_stress_probes?.heat_anomaly_detection_rate || 0) *
                            100
                        )}
                        %
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] text-emerald-200/60 uppercase">
                        Baseline Specificity
                      </span>
                      <div className="mt-1 font-mono text-lg font-bold text-cyan-300">
                        {Math.round(
                          (mlEvaluation.synthetic_stress_probes?.normal_baseline_specificity || 0) *
                            100
                        )}
                        %
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] text-emerald-200/60 uppercase">
                        Precision / Recall
                      </span>
                      <div className="mt-1 font-mono text-base font-bold text-white">
                        {Math.round((mlEvaluation.synthetic_stress_probes?.precision || 0) * 100)}% /{" "}
                        {Math.round((mlEvaluation.synthetic_stress_probes?.recall || 0) * 100)}%
                      </div>
                    </div>
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3">
                      <span className="text-[10px] text-emerald-200/60 uppercase">
                        FP / Missed (FN)
                      </span>
                      <div className="mt-1 font-mono text-base font-bold text-amber-200">
                        {mlEvaluation.synthetic_stress_probes?.false_positives ?? 0} FP /{" "}
                        {mlEvaluation.synthetic_stress_probes?.missed_anomalies ?? 0} FN
                      </div>
                    </div>
                  </div>

                  {/* Reviewed Field Incident Evaluation (if verified/rejected pairs exist) */}
                  {mlEvaluation.statistical_baseline_comparison && (
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3.5 space-y-1.5">
                      <div className="font-semibold text-white">
                        Statistical Baseline Comparison (Z-Score vs Isolation Forest)
                      </div>
                      <div className="text-[11px] text-cyan-200/80">
                        {mlEvaluation.statistical_baseline_comparison.baseline_name}
                      </div>
                      <div className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-[11px] text-emerald-200/80">
                        <span>
                          Baseline Prec/Rec:{" "}
                          {Math.round((mlEvaluation.statistical_baseline_comparison.precision || 0) * 100)}%/
                          {Math.round((mlEvaluation.statistical_baseline_comparison.recall || 0) * 100)}%
                        </span>
                        <span>
                          FP / Missed:{" "}
                          {mlEvaluation.statistical_baseline_comparison.false_positives} /{" "}
                          {mlEvaluation.statistical_baseline_comparison.missed_anomalies}
                        </span>
                      </div>
                    </div>
                  )}

                  <div className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3.5 space-y-1.5">
                    <div className="flex items-center justify-between font-semibold text-white">
                      <span>Reviewed-Incident Benchmark (Field Ground Truth)</span>
                      <span
                        className={`rounded-full px-2 py-0.5 text-[10px] font-bold ${
                          reviewedEval?.evaluated
                            ? "bg-emerald-500/20 text-emerald-200"
                            : "bg-amber-500/15 text-amber-200"
                        }`}
                      >
                        {reviewedEval?.evaluated ? `${reviewedEval.matched_pairs} Pairs` : "Pending Ground Truth"}
                      </span>
                    </div>
                    {reviewedEval?.evaluated ? (
                      <div className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-[11px] text-emerald-200/85">
                        <span>Precision: {Math.round((reviewedEval.precision || 0) * 100)}%</span>
                        <span>Recall: {Math.round((reviewedEval.recall || 0) * 100)}%</span>
                        <span>False Positives: {reviewedEval.false_positives}</span>
                        <span>Missed Anomalies: {reviewedEval.missed_anomalies}</span>
                      </div>
                    ) : (
                      <p className="text-[11px] text-emerald-200/70">
                        {reviewedEval?.reason ||
                          "Verify and reject citizen hazard reports paired within 3h & 25 km of measurements to benchmark real-world precision/recall."}
                      </p>
                    )}
                  </div>

                  {mlEvaluation.statistical_baseline_comparison && (
                    <div className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3.5 space-y-1.5">
                      <div className="font-semibold text-white">
                        Statistical Baseline Comparison (Z-Score vs Isolation Forest)
                      </div>
                      <div className="text-[11px] text-cyan-200/80">
                        {mlEvaluation.statistical_baseline_comparison.baseline_name}
                      </div>
                      <div className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-[11px] text-emerald-200/80">
                        <span>
                          Baseline Prec/Rec:{" "}
                          {Math.round((mlEvaluation.statistical_baseline_comparison.precision || 0) * 100)}%/
                          {Math.round((mlEvaluation.statistical_baseline_comparison.recall || 0) * 100)}%
                        </span>
                        <span>
                          FP / Missed:{" "}
                          {mlEvaluation.statistical_baseline_comparison.false_positives} /{" "}
                          {mlEvaluation.statistical_baseline_comparison.missed_anomalies}
                        </span>
                      </div>
                    </div>
                  )}

                  <div className="rounded-xl border border-emerald-400/15 bg-forest-950/70 p-3.5 space-y-1.5">
                    <div className="flex items-center justify-between font-semibold text-white">
                      <span>Unsupervised Distribution</span>
                      <span className="font-mono text-[11px] text-cyan-300">
                        {mlEvaluation.feature_count} features
                      </span>
                    </div>
                    <div className="grid grid-cols-2 gap-x-4 gap-y-1 font-mono text-[11px] text-emerald-200/75">
                      <span>
                        Outlier rate:{" "}
                        {mlEvaluation.unsupervised_distribution?.baseline_outlier_rate}
                      </span>
                      <span>
                        Score p50: {mlEvaluation.unsupervised_distribution?.decision_score_p50}
                      </span>
                      <span>
                        Sep. margin:{" "}
                        {mlEvaluation.synthetic_stress_probes?.score_separation_margin}
                      </span>
                      <span>
                        Holdout drift:{" "}
                        {mlEvaluation.temporal_split_consistency?.evaluated
                          ? mlEvaluation.temporal_split_consistency.score_drift
                          : "N/A (<28 pts)"}
                      </span>
                    </div>
                  </div>

                  <div className="flex items-start gap-2 rounded-xl border border-amber-400/25 bg-amber-500/10 p-3 text-[11px] text-amber-100/85">
                    <CheckCircle2 className="h-4 w-4 shrink-0 text-amber-300 mt-0.5" />
                    <span>{mlEvaluation.disclaimer}</span>
                  </div>
                </div>
              )}
            </SectionCard>
          </div>
          {/* Stored Structured Anomaly Records */}
          <SectionCard
            title="Persisted Environmental Anomaly Log"
            icon={AlertTriangle}
            subtitle="Structured anomaly records with previous baseline, deviation, Z-score, persistence status, and detector provenance"
          >
            {anomalyRecords.length === 0 ? (
              <p className="text-xs text-emerald-200/65">
                No anomaly records triggered under current mode yet. Run a spike/heat stress test or switch scenarios to log records.
              </p>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead>
                    <tr className="border-b border-emerald-500/20 text-[10px] uppercase tracking-wider text-emerald-300/80">
                      <th className="py-2.5 pr-4">Variable</th>
                      <th className="py-2.5 pr-4">Baseline → Current</th>
                      <th className="py-2.5 pr-4">Deviation / Z</th>
                      <th className="py-2.5 pr-4">Severity & Persistence</th>
                      <th className="py-2.5 pr-4">Explanation</th>
                      <th className="py-2.5">Detected</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-emerald-500/10">
                    {anomalyRecords.slice(0, 10).map((ar) => (
                      <tr key={ar.id} className="hover:bg-forest-850/60">
                        <td className="py-2.5 pr-4 font-mono font-bold text-white">
                          {ar.variable_name}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-cyan-200">
                          {ar.previous_baseline ?? "—"} → {ar.current_reading ?? "—"}
                        </td>
                        <td className="py-2.5 pr-4 font-mono text-amber-200">
                          {ar.deviation_value ?? "—"} ({ar.z_score !== null ? `${ar.z_score}σ` : "—"})
                        </td>
                        <td className="py-2.5 pr-4">
                          <RiskBadge level={ar.severity} />
                          <span className="ml-1.5 text-[10px] text-emerald-200/70">
                            {ar.persistence_status.replace(/_/g, " ")}
                          </span>
                        </td>
                        <td className="py-2.5 pr-4 text-[11px] text-emerald-100/80 max-w-sm">
                          {ar.explanation}
                        </td>
                        <td className="py-2.5 font-mono text-[10px] text-emerald-200/60">
                          {formatTimestamp(ar.detected_at)}
                        </td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            )}
          </SectionCard>
        </>
      )}

      {/* Interactive Custom Telemetry Stress Test */}
      <SectionCard
        title="What-If Environmental Anomaly Simulator"
        icon={Sliders}
        subtitle="Test custom telemetry against deterministic heuristic detectors and the trained Isolation Forest pipeline"
        action={
          <div className="flex flex-wrap gap-1.5">
            {STRESS_PRESETS.map((preset) => (
              <button
                key={preset.label}
                type="button"
                onClick={() => setForm((prev) => ({ ...prev, ...preset.values }))}
                className="rounded-lg border border-emerald-400/25 bg-forest-950 px-2.5 py-1 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-500/20 hover:text-white"
              >
                {preset.label}
              </button>
            ))}
          </div>
        }
      >
        <form
          onSubmit={handleCustomAnalyze}
          className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-7 gap-3 items-end"
        >
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              US AQI
            </label>
            <input
              type="number"
              step="1"
              min="0"
              max="500"
              value={form.aqi}
              onChange={(e) => setForm({ ...form, aqi: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              PM2.5 (µg/m³)
            </label>
            <input
              type="number"
              step="0.1"
              min="0"
              value={form.pm25}
              onChange={(e) => setForm({ ...form, pm25: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              PM10 (µg/m³)
            </label>
            <input
              type="number"
              step="0.1"
              min="0"
              value={form.pm10}
              onChange={(e) => setForm({ ...form, pm10: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              Temp (°C)
            </label>
            <input
              type="number"
              step="0.1"
              value={form.temperature_c}
              onChange={(e) => setForm({ ...form, temperature_c: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              Humidity (%)
            </label>
            <input
              type="number"
              step="1"
              min="0"
              max="100"
              value={form.humidity_pct}
              onChange={(e) => setForm({ ...form, humidity_pct: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <div>
            <label className="block text-[11px] font-medium text-emerald-200/75 mb-1">
              Wind (km/h)
            </label>
            <input
              type="number"
              step="0.1"
              min="0"
              value={form.wind_speed_kmh}
              onChange={(e) => setForm({ ...form, wind_speed_kmh: e.target.value })}
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 font-mono text-xs text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>
          <button
            type="submit"
            disabled={analyzing}
            className="inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2 text-xs font-bold text-forest-950 shadow-glow-emerald hover:brightness-110 disabled:opacity-50"
          >
            <Cpu className="h-3.5 w-3.5" />
            {analyzing ? "Evaluating..." : "Run Score"}
          </button>
        </form>
      </SectionCard>
    </div>
  );
}
