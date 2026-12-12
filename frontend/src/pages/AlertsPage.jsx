import React, { useCallback, useEffect, useMemo, useRef, useState } from "react";
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  Clock,
  Eye,
  Filter,
  Info,
  MapPin,
  Plus,
  Radio,
  RefreshCw,
  ShieldCheck,
  X,
} from "lucide-react";
import { api } from "../api/client";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
  StatCard,
} from "../components/StatusViews";
import {
  formatAlertType,
  formatCategoryLabel,
  formatTimestamp,
} from "../utils/formatters";

const SEVERITY_FILTERS = [
  { id: "all", label: "All Severities" },
  { id: "CRITICAL", label: "Critical" },
  { id: "HIGH", label: "High" },
  { id: "MODERATE", label: "Moderate" },
  { id: "LOW", label: "Low" },
];

const DOMAIN_FILTERS = [
  { id: "all", label: "All Categories", param: {} },
  { id: "air_pollution", label: "Air Pollution", param: { category: "air_pollution" } },
  { id: "heat_stress", label: "Heat Stress", param: { category: "heat_stress" } },
  { id: "anomaly", label: "AI Anomalies", param: { alert_type: "ai_anomaly" } },
  { id: "fire_thermal", label: "Fire / Thermal", param: { category: "fire_thermal" } },
  { id: "community_reports", label: "Community Reports", param: { alert_type: "community_report" } },
  { id: "predictive_warning", label: "Predictive Warnings", param: { alert_type: "predictive_warning" } },
];

export default function AlertsPage({
  location,
  mode,
  scenario,
  refreshKey,
  showUncertainAlerts = true,
  initialSelectedAlert = null,
  onClearInitialAlert,
  onNavigate,
  onAlertsChanged,
  notify,
}) {
  const [alerts, setAlerts] = useState([]);
  const [summaryData, setSummaryData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [evaluating, setEvaluating] = useState(false);
  const [error, setError] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [domainFilter, setDomainFilter] = useState("all");
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [selectedAlert, setSelectedAlert] = useState(initialSelectedAlert);
  const [showCreateModal, setShowCreateModal] = useState(false);

  const alertsAbortRef = useRef(null);

  const [newAlert, setNewAlert] = useState({
    title: "",
    location_name: location.displayName || location.name,
    severity: "HIGH",
    category: "air_quality_spike",
    explanation: "",
    recommended_action: "",
  });

  useEffect(() => {
    setNewAlert((prev) => ({
      ...prev,
      location_name: location.displayName || location.name,
    }));
  }, [location.displayName, location.name]);

  useEffect(() => {
    if (initialSelectedAlert) {
      setSelectedAlert(initialSelectedAlert);
    }
  }, [initialSelectedAlert]);

  const activeDomainCfg = useMemo(
    () => DOMAIN_FILTERS.find((d) => d.id === domainFilter) || DOMAIN_FILTERS[0],
    [domainFilter]
  );

  const loadAlerts = useCallback(
    async (silent = false) => {
      if (alertsAbortRef.current) alertsAbortRef.current.abort();
      const controller = new AbortController();
      alertsAbortRef.current = controller;
      if (!silent) setLoading(true);
      setError(null);

      try {
        const baseGeo = {
          latitude: location.latitude,
          longitude: location.longitude,
          radius_km: Math.max(10, location.radiusKm || 10),
          mode,
          scenario: mode === "demo" ? scenario : undefined,
        };
        const [alertsRes, sumRes] = await Promise.all([
          api.getAlerts(
            {
              ...baseGeo,
              status: statusFilter,
              severity: severityFilter,
              ...(activeDomainCfg.param || {}),
            },
            { signal: controller.signal }
          ),
          api.getAlertsSummary(baseGeo, { signal: controller.signal }).catch(() => null),
        ]);
        if (controller.signal.aborted) return;
        setAlerts(Array.isArray(alertsRes) ? alertsRes : alertsRes?.alerts || []);
        if (sumRes) setSummaryData(sumRes);
      } catch (err) {
        if (err?.name === "AbortError" || controller.signal.aborted) return;
        setError(err.message);
      } finally {
        if (!controller.signal.aborted && !silent) setLoading(false);
      }
    },
    [
      location.latitude,
      location.longitude,
      location.radiusKm,
      mode,
      scenario,
      statusFilter,
      severityFilter,
      activeDomainCfg,
    ]
  );

  useEffect(() => {
    loadAlerts(false);
    return () => alertsAbortRef.current?.abort();
  }, [loadAlerts, refreshKey]);

  // Automatic 30s polling while Notification Center is visible
  useEffect(() => {
    if (!autoRefresh) return undefined;
    const timer = setInterval(() => {
      loadAlerts(true);
    }, 30000);
    return () => clearInterval(timer);
  }, [autoRefresh, loadAlerts]);

  const visibleAlerts = useMemo(() => {
    return showUncertainAlerts ? alerts : alerts.filter((a) => !a.is_uncertain);
  }, [alerts, showUncertainAlerts]);

  const summary = useMemo(() => {
    if (summaryData) {
      return {
        active: summaryData.active_alerts ?? 0,
        critical: summaryData.critical_alerts ?? 0,
        high: summaryData.high_alerts ?? 0,
        moderate: summaryData.moderate_alerts ?? 0,
        resolved: (summaryData.resolved_alerts ?? 0) + (summaryData.expired_alerts ?? 0),
      };
    }
    const activeItems = alerts.filter((a) => a.status === "active");
    return {
      active: activeItems.length,
      critical: activeItems.filter((a) => a.severity === "CRITICAL").length,
      high: activeItems.filter((a) => a.severity === "HIGH").length,
      moderate: activeItems.filter((a) => a.severity === "MODERATE").length,
      resolved: alerts.filter((a) => ["resolved", "expired"].includes(a.status)).length,
    };
  }, [summaryData, alerts]);

  const handleEvaluateLocationNow = async () => {
    setEvaluating(true);
    try {
      const res = await api.evaluateAlerts({
        latitude: location.latitude,
        longitude: location.longitude,
        location_name: location.displayName || location.name,
        radius_km: location.radiusKm || 10,
        horizon_hours: 6,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
        refresh: true,
      });
      await loadAlerts(true);
      if (onAlertsChanged) onAlertsChanged();
      if (notify) {
        notify(
          res?.skipped_stale
            ? "Skipped alert triggers because telemetry feed is currently stale or unavailable."
            : `Early-warning sweep completed (${res?.alerts_created || 0} new alert(s) issued).`
        );
      }
    } catch (err) {
      if (notify) notify(err.message, "error");
    } finally {
      setEvaluating(false);
    }
  };

  const handleStatusChange = async (id, nextStatus) => {
    try {
      const updated = await api.updateAlertStatus(id, nextStatus);
      await loadAlerts(true);
      if (selectedAlert?.id === id) setSelectedAlert(updated);
      if (onAlertsChanged) onAlertsChanged();
      if (notify) notify(`Alert marked as ${nextStatus}.`);
    } catch (err) {
      if (notify) notify(err.message, "error");
    }
  };

  const handleCreateAlert = async (e) => {
    e.preventDefault();
    const title = newAlert.title.trim();
    const loc = newAlert.location_name.trim();
    const expl = newAlert.explanation.trim();
    const action = newAlert.recommended_action.trim();
    if (title.length < 5 || loc.length < 2 || expl.length < 10 || action.length < 10) {
      if (notify) {
        notify(
          "Please fill out all alert fields cleanly (title >= 5, explanation & action >= 10 chars).",
          "error"
        );
      }
      return;
    }
    try {
      await api.createAlert({
        ...newAlert,
        title,
        location_name: loc,
        explanation: expl,
        recommended_action: action,
        latitude: location.latitude,
        longitude: location.longitude,
        source_type: "manual",
        alert_type: "current_condition",
      });
      setShowCreateModal(false);
      setNewAlert({
        title: "",
        location_name: location.name,
        severity: "HIGH",
        category: "air_quality_spike",
        explanation: "",
        recommended_action: "",
      });
      await loadAlerts(true);
      if (onAlertsChanged) onAlertsChanged();
      if (notify) notify("Early warning alert dispatched and added to notifications.");
    } catch (err) {
      if (notify) notify(err.message, "error");
    }
  };

  const severityBorderClass = (sev) => {
    if (sev === "CRITICAL") return "border-l-4 border-l-red-500";
    if (sev === "HIGH") return "border-l-4 border-l-orange-500";
    if (sev === "MODERATE") return "border-l-4 border-l-amber-400";
    return "border-l-4 border-l-emerald-500";
  };

  const detailIndicators = Object.entries(
    selectedAlert?.metadata?.triggering_indicators || {}
  ).filter(([, v]) => v !== null && v !== undefined && v !== "");

  return (
    <div className="space-y-6 animate-fade-in">
      {/* A. 5 ALERT SUMMARY CARDS */}
      <div className="grid grid-cols-2 sm:grid-cols-3 lg:grid-cols-5 gap-4">
        <StatCard
          label="Active Alerts"
          value={summary.active}
          sublabel="Ongoing warnings"
          icon={Bell}
          accent={summary.active > 0 ? "cyan" : "emerald"}
        />
        <StatCard
          label="Critical (Red)"
          value={summary.critical}
          sublabel="Immediate caution"
          icon={AlertTriangle}
          accent={summary.critical > 0 ? "red" : "emerald"}
        />
        <StatCard
          label="High (Orange)"
          value={summary.high}
          sublabel="Significant risk"
          icon={AlertTriangle}
          accent={summary.high > 0 ? "amber" : "emerald"}
        />
        <StatCard
          label="Moderate (Yellow)"
          value={summary.moderate}
          sublabel="Rising risk / monitor"
          icon={Info}
          accent={summary.moderate > 0 ? "amber" : "emerald"}
        />
        <StatCard
          label="Resolved / Expired"
          value={summary.resolved}
          sublabel="Historical log"
          icon={ShieldCheck}
          accent="emerald"
        />
      </div>

      {/* B & C. LIVE ALERT FEED + COMPREHENSIVE FILTERS */}
      <SectionCard
        title="Smart Environmental Notification Center"
        icon={Bell}
        subtitle={`Real-time threshold, AI anomaly, predictive (+1H–24H), FIRMS thermal & community hazard alerts for ${location.displayName || location.name}`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <button
              type="button"
              onClick={() => setAutoRefresh((v) => !v)}
              className={`liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold transition ${
                autoRefresh ? "text-[#18C995]" : "text-[#91AAA0]"
              }`}
            >
              <Radio className={`h-3.5 w-3.5 ${autoRefresh ? "animate-pulse" : ""}`} />
              <span>{autoRefresh ? "Auto-Feed 30s" : "Polling Paused"}</span>
            </button>
            <button
              type="button"
              onClick={handleEvaluateLocationNow}
              disabled={evaluating}
              className="liquid-glass-pill inline-flex items-center gap-1.5 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] disabled:opacity-55"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${evaluating ? "animate-spin" : ""}`} />
              <span>{evaluating ? "Scanning..." : "Scan Alerts"}</span>
            </button>
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-[#18C995] to-[#36BFC4] px-3.5 py-1.5 text-xs font-bold text-[#071512] shadow-sm hover:brightness-110"
            >
              <Plus className="h-3.5 w-3.5" />
              Dispatch Alert
            </button>
          </div>
        }
      >
        {/* Filter Controls */}
        <div className="mb-5 space-y-3 border-b border-emerald-500/15 pb-4">
          <div className="flex flex-wrap items-center justify-between gap-2.5">
            <div className="flex flex-wrap items-center gap-1.5">
              {SEVERITY_FILTERS.map((sf) => (
                <button
                  key={sf.id}
                  type="button"
                  onClick={() => setSeverityFilter(sf.id)}
                  className={`rounded-full border px-3 py-1 text-[11px] font-semibold transition ${
                    severityFilter === sf.id
                      ? "border-[#18C995] bg-[#18C995]/15 text-[#18C995]"
                      : "border-emerald-500/15 text-[#91AAA0] hover:text-[#E8F5EF]"
                  }`}
                >
                  {sf.label}
                </button>
              ))}
            </div>

            <div className="flex items-center gap-1.5 rounded-xl border border-emerald-400/20 bg-forest-950 px-2.5 py-1.5 text-xs">
              <Filter className="h-3.5 w-3.5 text-[#36BFC4]" />
              <select
                aria-label="Filter alerts by status"
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="bg-transparent text-[#E8F5EF] focus:outline-none"
              >
                <option value="all" className="bg-forest-900">All Statuses</option>
                <option value="active" className="bg-forest-900">Active</option>
                <option value="acknowledged" className="bg-forest-900">Acknowledged</option>
                <option value="resolved" className="bg-forest-900">Resolved</option>
                <option value="expired" className="bg-forest-900">Expired</option>
              </select>
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-1.5">
            {DOMAIN_FILTERS.map((df) => (
              <button
                key={df.id}
                type="button"
                onClick={() => setDomainFilter(df.id)}
                className={`rounded-lg border px-2.5 py-1 text-[11px] font-semibold transition ${
                  domainFilter === df.id
                    ? "border-[#36BFC4] bg-[#36BFC4]/15 text-[#36BFC4]"
                    : "border-emerald-500/15 text-[#91AAA0] hover:text-[#E8F5EF]"
                }`}
              >
                {df.label}
              </button>
            ))}
          </div>
        </div>

        {loading && visibleAlerts.length === 0 ? (
          <LoadingState message="Loading early warning alert feed..." />
        ) : error && visibleAlerts.length === 0 ? (
          <ErrorState title="Could not fetch alerts" message={error} onRetry={() => loadAlerts(false)} />
        ) : visibleAlerts.length === 0 ? (
          <EmptyState
            icon={Bell}
            title="No environmental alerts match the selected filters"
            description="Alerts are generated automatically when monitored AQI/pollutant/heat thresholds, AI anomalies, predictive surges, FIRMS anomalies, or local hazard reports cross risk rules."
          />
        ) : (
          <div className="space-y-3.5">
            {visibleAlerts.map((alert) => {
              const typeMeta = formatAlertType(alert.alert_type);
              return (
                <div
                  key={alert.id}
                  className={`liquid-glass-subcard rounded-2xl border border-emerald-400/15 p-4 sm:p-5 transition hover:border-emerald-400/35 ${severityBorderClass(
                    alert.severity
                  )}`}
                >
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div className="space-y-1.5 flex-1 min-w-[220px]">
                      <div className="flex flex-wrap items-center gap-2">
                        <RiskBadge level={alert.severity} />
                        <span
                          className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${typeMeta.badgeClass}`}
                        >
                          {typeMeta.label}
                        </span>
                        <span
                          className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                            alert.status === "active"
                              ? "border-red-400/35 bg-red-500/15 text-red-200"
                              : alert.status === "acknowledged"
                              ? "border-amber-400/35 bg-amber-500/15 text-amber-200"
                              : "border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                          }`}
                        >
                          {alert.status}
                        </span>
                        <span className="rounded-md border border-emerald-500/15 bg-forest-900 px-2 py-0.5 text-[10px] font-medium text-[#36BFC4]">
                          {formatCategoryLabel(alert.category)}
                        </span>
                        {alert.is_simulated && (
                          <span className="rounded-md bg-amber-500/15 border border-amber-400/30 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                            Simulated
                          </span>
                        )}
                        {alert.is_uncertain && (
                          <span className="rounded-md bg-orange-500/15 border border-orange-400/35 px-2 py-0.5 text-[10px] font-semibold text-orange-200">
                            Uncertain / Preliminary
                          </span>
                        )}
                      </div>
                      <h3 className="text-sm font-bold text-[#E8F5EF]">{alert.title}</h3>
                    </div>

                    <div className="flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => setSelectedAlert(alert)}
                        className="inline-flex items-center gap-1 rounded-lg border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] transition hover:bg-[#36BFC4]/25"
                      >
                        <Eye className="h-3.5 w-3.5" />
                        View Details
                      </button>
                      {alert.status === "active" && (
                        <button
                          type="button"
                          onClick={() => handleStatusChange(alert.id, "acknowledged")}
                          className="rounded-lg border border-[#F4B942]/40 bg-[#F4B942]/15 px-3 py-1.5 text-xs font-semibold text-[#F4B942] transition hover:bg-[#F4B942]/25"
                        >
                          Acknowledge
                        </button>
                      )}
                      {alert.status !== "resolved" && (
                        <button
                          type="button"
                          onClick={() => handleStatusChange(alert.id, "resolved")}
                          className="inline-flex items-center gap-1 rounded-lg border border-[#18C995]/40 bg-[#18C995]/15 px-3 py-1.5 text-xs font-semibold text-[#18C995] transition hover:bg-[#18C995]/25"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Resolve
                        </button>
                      )}
                    </div>
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center gap-4 text-xs text-[#91AAA0]">
                    <span className="inline-flex items-center gap-1">
                      <MapPin className="h-3.5 w-3.5 text-[#36BFC4]" />
                      {alert.location_name}
                      {alert.distance_km !== null && alert.distance_km !== undefined
                        ? ` (${alert.distance_km} km away)`
                        : ""}
                    </span>
                    <span className="inline-flex items-center gap-1 font-mono">
                      <Clock className="h-3.5 w-3.5 text-[#18C995]" />
                      {formatTimestamp(alert.detected_at)}
                    </span>
                    {alert.risk_score !== null && alert.risk_score !== undefined && (
                      <span className="font-mono text-[#36BFC4]">
                        Risk: {alert.risk_score}/100
                      </span>
                    )}
                    <span className="text-[11px]">
                      Source: {alert.data_source || alert.source_type.replace(/_/g, " ")}
                    </span>
                  </div>

                  <p className="mt-3 text-xs sm:text-[13px] text-[#E8F5EF] leading-relaxed">
                    {alert.explanation}
                  </p>

                  {alert.is_uncertain && alert.uncertainty_reason && (
                    <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-[#F4B942]/35 bg-[#F4B942]/10 px-3 py-2 text-xs text-[#F4B942]">
                      <AlertTriangle className="h-3.5 w-3.5 shrink-0 mt-0.5" />
                      <span>
                        <strong className="font-semibold">Uncertainty Caveat: </strong>
                        {alert.uncertainty_reason}
                      </span>
                    </div>
                  )}

                  <div className="mt-3 rounded-xl border border-emerald-500/15 bg-[#0B1B17] px-3.5 py-2.5 text-xs text-[#E8F5EF]">
                    <strong className="font-semibold text-[#18C995]">Recommended Action: </strong>
                    {alert.recommended_action}
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </SectionCard>

      {/* D. ALERT DETAILS INSPECTOR MODAL */}
      {selectedAlert && (
        <div className="fixed inset-0 z-[75] flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
          <div className="liquid-glass-card w-full max-w-2xl rounded-2xl border border-emerald-400/30 p-5 sm:p-6 shadow-2xl max-h-[90vh] overflow-y-auto space-y-4 animate-fade-in">
            <div className="flex items-start justify-between gap-3 border-b border-emerald-500/15 pb-3">
              <div className="space-y-1.5">
                <div className="flex flex-wrap items-center gap-2">
                  <RiskBadge level={selectedAlert.severity} />
                  <span
                    className={`rounded-full border px-2 py-0.5 text-[10px] font-bold uppercase ${
                      formatAlertType(selectedAlert.alert_type).badgeClass
                    }`}
                  >
                    {formatAlertType(selectedAlert.alert_type).label}
                  </span>
                  <span className="rounded-md border border-emerald-500/20 px-2 py-0.5 text-[10px] uppercase text-[#91AAA0]">
                    Verification: {String(selectedAlert.verification_status || "unverified").replace(/_/g, " ")}
                  </span>
                </div>
                <h3 className="text-base font-bold text-[#E8F5EF]">{selectedAlert.title}</h3>
              </div>
              <button
                type="button"
                aria-label="Close alert details"
                onClick={() => {
                  setSelectedAlert(null);
                  if (onClearInitialAlert) onClearInitialAlert();
                }}
                className="rounded-lg p-1.5 text-[#91AAA0] hover:text-[#E8F5EF]"
              >
                <X className="h-5 w-5" />
              </button>
            </div>

            <div className="grid grid-cols-2 sm:grid-cols-4 gap-2.5 text-xs">
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">Location & Distance</div>
                <div className="mt-1 font-semibold text-[#E8F5EF]">
                  {selectedAlert.location_name}
                </div>
                <div className="font-mono text-[10px] text-[#36BFC4]">
                  {selectedAlert.latitude != null && selectedAlert.longitude != null
                    ? `${Number(selectedAlert.latitude).toFixed(4)}, ${Number(selectedAlert.longitude).toFixed(4)}`
                    : "Regional"}
                  {selectedAlert.distance_km != null ? ` (${selectedAlert.distance_km} km)` : ""}
                </div>
              </div>
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">Risk Score</div>
                <div className="mt-1 font-mono text-lg font-extrabold text-[#36BFC4]">
                  {selectedAlert.risk_score != null ? `${selectedAlert.risk_score} / 100` : "Rule Trigger"}
                </div>
                <div className="text-[10px] text-[#91AAA0]">
                  {selectedAlert.metadata?.aqi_standard || "Threshold / Heuristic"}
                </div>
              </div>
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">Detection & Review</div>
                <div className="mt-1 font-mono text-[11px] text-[#E8F5EF]">
                  {formatTimestamp(selectedAlert.detected_at)}
                </div>
                <div className="font-mono text-[10px] text-[#91AAA0]">
                  Expires: {selectedAlert.expires_at ? formatTimestamp(selectedAlert.expires_at) : "—"}
                </div>
              </div>
              <div className="liquid-glass-subcard rounded-xl p-3">
                <div className="text-[10px] uppercase text-[#91AAA0]">Data Source</div>
                <div className="mt-1 font-semibold text-[#18C995]">
                  {selectedAlert.data_source || selectedAlert.source_type}
                </div>
                {selectedAlert.metadata?.horizon_hours && (
                  <div className="font-mono text-[10px] text-[#36BFC4]">
                    Horizon: +{selectedAlert.metadata.horizon_hours}H
                  </div>
                )}
              </div>
            </div>

            <div className="liquid-glass-subcard rounded-xl p-4 space-y-2 text-xs">
              <div className="font-bold uppercase tracking-wider text-[#91AAA0] text-[10px]">
                Full Environmental Explanation
              </div>
              <p className="text-[13px] text-[#E8F5EF] leading-relaxed">
                {selectedAlert.explanation}
              </p>
              {selectedAlert.metadata?.prediction_timestamp && (
                <div className="font-mono text-[11px] text-[#36BFC4] pt-1">
                  Prediction generated: {formatTimestamp(selectedAlert.metadata.prediction_timestamp)} •
                  Data quality: {String(selectedAlert.metadata.data_quality || "modeled").replace(/_/g, " ")}
                </div>
              )}
            </div>

            {detailIndicators.length > 0 && (
              <div className="liquid-glass-subcard rounded-xl p-4 space-y-2 text-xs">
                <div className="font-bold uppercase tracking-wider text-[#91AAA0] text-[10px]">
                  Triggering Environmental Readings
                </div>
                <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
                  {detailIndicators.map(([k, val]) => (
                    <div key={k} className="rounded-lg border border-emerald-500/15 px-3 py-2">
                      <div className="text-[10px] uppercase text-[#91AAA0]">
                        {k.replace(/_/g, " ")}
                      </div>
                      <div className="font-mono font-bold text-[#E8F5EF]">
                        {Array.isArray(val) ? val.join(", ") : String(val)}
                      </div>
                    </div>
                  ))}
                </div>
              </div>
            )}

            <div className="rounded-xl border border-emerald-500/20 bg-[#0B1B17] p-3.5 text-xs text-[#E8F5EF]">
              <strong className="font-semibold text-[#18C995]">Recommended Preventive Action: </strong>
              {selectedAlert.recommended_action}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-2 pt-2 border-t border-emerald-500/15">
              {onNavigate && (
                <button
                  type="button"
                  onClick={() => {
                    setSelectedAlert(null);
                    if (onClearInitialAlert) onClearInitialAlert();
                    onNavigate("map");
                  }}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-3.5 py-2 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25"
                >
                  <MapPin className="h-3.5 w-3.5" />
                  Inspect Alert on Risk Map
                </button>
              )}
              <div className="flex items-center gap-2 ml-auto">
                {selectedAlert.status === "active" && (
                  <button
                    type="button"
                    onClick={() => handleStatusChange(selectedAlert.id, "acknowledged")}
                    className="rounded-xl border border-[#F4B942]/40 bg-[#F4B942]/15 px-3.5 py-2 text-xs font-semibold text-[#F4B942]"
                  >
                    Acknowledge
                  </button>
                )}
                {selectedAlert.status !== "resolved" && (
                  <button
                    type="button"
                    onClick={() => handleStatusChange(selectedAlert.id, "resolved")}
                    className="rounded-xl bg-[#18C995] px-4 py-2 text-xs font-bold text-[#071512]"
                  >
                    Resolve Alert
                  </button>
                )}
              </div>
            </div>
          </div>
        </div>
      )}

      {/* Manual Alert Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-[75] flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
          <div className="w-full max-w-lg rounded-2xl border border-emerald-400/30 bg-forest-900 p-6 shadow-2xl animate-slide-up">
            <div className="flex items-center justify-between pb-3 border-b border-emerald-500/20">
              <h3 className="text-base font-bold text-white">Dispatch Early Warning Alert</h3>
              <button
                type="button"
                onClick={() => setShowCreateModal(false)}
                className="rounded-lg p-1 text-emerald-200 hover:bg-forest-800"
              >
                <X className="h-4 w-4" />
              </button>
            </div>
            <form onSubmit={handleCreateAlert} className="mt-4 space-y-3.5 text-xs">
              <div>
                <label className="block text-emerald-200/80 mb-1">Alert Title</label>
                <input
                  required
                  minLength={5}
                  value={newAlert.title}
                  onChange={(e) => setNewAlert({ ...newAlert, title: e.target.value })}
                  placeholder="WARNING: Localized smoke plume near school district"
                  className="w-full rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
                />
              </div>
              <div className="grid grid-cols-2 gap-3">
                <div>
                  <label className="block text-emerald-200/80 mb-1">Location</label>
                  <input
                    required
                    value={newAlert.location_name}
                    onChange={(e) => setNewAlert({ ...newAlert, location_name: e.target.value })}
                    className="w-full rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
                  />
                </div>
                <div>
                  <label className="block text-emerald-200/80 mb-1">Severity</label>
                  <select
                    value={newAlert.severity}
                    onChange={(e) => setNewAlert({ ...newAlert, severity: e.target.value })}
                    className="w-full rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
                  >
                    <option value="LOW">LOW</option>
                    <option value="MODERATE">MODERATE</option>
                    <option value="HIGH">HIGH</option>
                    <option value="CRITICAL">CRITICAL</option>
                  </select>
                </div>
              </div>
              <div>
                <label className="block text-emerald-200/80 mb-1">Explanation</label>
                <textarea
                  required
                  minLength={10}
                  rows={3}
                  value={newAlert.explanation}
                  onChange={(e) => setNewAlert({ ...newAlert, explanation: e.target.value })}
                  placeholder="Describe observed spike or verified local hazard..."
                  className="w-full rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
                />
              </div>
              <div>
                <label className="block text-emerald-200/80 mb-1">Recommended Preventive Action</label>
                <textarea
                  required
                  minLength={10}
                  rows={2}
                  value={newAlert.recommended_action}
                  onChange={(e) =>
                    setNewAlert({ ...newAlert, recommended_action: e.target.value })
                  }
                  placeholder="Reduce prolonged outdoor exposure and inspect reported emission source..."
                  className="w-full rounded-xl border border-emerald-400/25 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
                />
              </div>
              <div className="flex justify-end gap-2 pt-2">
                <button
                  type="button"
                  onClick={() => setShowCreateModal(false)}
                  className="rounded-xl px-4 py-2 text-emerald-200 hover:bg-forest-850"
                >
                  Cancel
                </button>
                <button
                  type="submit"
                  className="rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2 font-bold text-forest-950 hover:brightness-110"
                >
                  Publish Alert
                </button>
              </div>
            </form>
          </div>
        </div>
      )}
    </div>
  );
}
