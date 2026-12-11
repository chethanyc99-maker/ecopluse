import React, { useEffect, useMemo, useState } from "react";
import {
  AlertTriangle,
  Bell,
  CheckCircle2,
  Clock,
  Filter,
  MapPin,
  Plus,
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
import { formatCategoryLabel, formatTimestamp } from "../utils/formatters";

export default function AlertsPage({
  location,
  mode,
  scenario,
  refreshKey,
  showUncertainAlerts = true,
  onAlertsChanged,
  notify,
}) {
  const [alerts, setAlerts] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [statusFilter, setStatusFilter] = useState("all");
  const [severityFilter, setSeverityFilter] = useState("all");
  const [showCreateModal, setShowCreateModal] = useState(false);

  const [newAlert, setNewAlert] = useState({
    title: "",
    location_name: location.name,
    severity: "HIGH",
    category: "air_quality_spike",
    explanation: "",
    recommended_action: "",
  });

  useEffect(() => {
    setNewAlert((prev) => ({ ...prev, location_name: location.name }));
  }, [location.name]);

  const loadAlerts = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getAlerts({
        status: statusFilter,
        severity: severityFilter,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setAlerts(res);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadAlerts();
  }, [statusFilter, severityFilter, mode, scenario, refreshKey]);

  const summary = useMemo(() => {
    return {
      total: alerts.length,
      active: alerts.filter((a) => a.status === "active").length,
      urgent: alerts.filter((a) => ["HIGH", "CRITICAL"].includes(a.severity)).length,
      resolved: alerts.filter((a) => a.status === "resolved").length,
    };
  }, [alerts]);

  const handleStatusChange = async (id, nextStatus) => {
    try {
      await api.updateAlertStatus(id, nextStatus);
      await loadAlerts();
      if (onAlertsChanged) onAlertsChanged();
      notify(`Alert marked as ${nextStatus}.`);
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const handleCreateAlert = async (e) => {
    e.preventDefault();
    const title = newAlert.title.trim();
    const loc = newAlert.location_name.trim();
    const expl = newAlert.explanation.trim();
    const action = newAlert.recommended_action.trim();
    if (title.length < 5 || loc.length < 2 || expl.length < 10 || action.length < 10) {
      notify(
        "Please fill out all alert fields cleanly (title >= 5, explanation & action >= 10 chars).",
        "error"
      );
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
      await loadAlerts();
      if (onAlertsChanged) onAlertsChanged();
      notify("Early warning alert dispatched.");
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const severityBorderClass = (sev) => {
    if (sev === "CRITICAL") return "border-l-4 border-l-red-500";
    if (sev === "HIGH") return "border-l-4 border-l-orange-500";
    if (sev === "MODERATE") return "border-l-4 border-l-amber-400";
    return "border-l-4 border-l-emerald-500";
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Alert Summary Strip */}
      <div className="grid grid-cols-2 lg:grid-cols-4 gap-4">
        <StatCard
          label="Matching Alerts"
          value={summary.total}
          sublabel="Current filter scope"
          icon={Bell}
          accent="cyan"
        />
        <StatCard
          label="Active Warnings"
          value={summary.active}
          sublabel="Requiring attention"
          icon={AlertTriangle}
          accent={summary.active > 0 ? "red" : "emerald"}
        />
        <StatCard
          label="High / Critical"
          value={summary.urgent}
          sublabel="Severe thresholds"
          icon={AlertTriangle}
          accent={summary.urgent > 0 ? "amber" : "emerald"}
        />
        <StatCard
          label="Resolved"
          value={summary.resolved}
          sublabel="Closed incidents"
          icon={ShieldCheck}
          accent="emerald"
        />
      </div>

      <SectionCard
        title="Early Warning Notifications & Alert History"
        icon={Bell}
        subtitle="Automated threshold warnings, AI anomaly alerts, and verified hazard escalations"
        action={
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="flex items-center gap-1.5 rounded-xl border border-emerald-400/20 bg-forest-950 px-2.5 py-1.5 text-xs">
              <Filter className="h-3.5 w-3.5 text-cyan-300" />
              <select
                value={statusFilter}
                onChange={(e) => setStatusFilter(e.target.value)}
                className="bg-transparent text-emerald-100 focus:outline-none"
              >
                <option value="all" className="bg-forest-900">All Statuses</option>
                <option value="active" className="bg-forest-900">Active</option>
                <option value="acknowledged" className="bg-forest-900">Acknowledged</option>
                <option value="resolved" className="bg-forest-900">Resolved</option>
                <option value="expired" className="bg-forest-900">Expired</option>
              </select>
            </div>
            <select
              value={severityFilter}
              onChange={(e) => setSeverityFilter(e.target.value)}
              className="rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-1.5 text-xs text-emerald-100 focus:outline-none"
            >
              <option value="all" className="bg-forest-900">All Severities</option>
              <option value="CRITICAL" className="bg-forest-900">Critical</option>
              <option value="HIGH" className="bg-forest-900">High</option>
              <option value="MODERATE" className="bg-forest-900">Moderate</option>
              <option value="LOW" className="bg-forest-900">Low</option>
            </select>
            <button
              type="button"
              onClick={() => setShowCreateModal(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 shadow-sm hover:brightness-110"
            >
              <Plus className="h-3.5 w-3.5" />
              Dispatch Alert
            </button>
          </div>
        }
      >
        {loading ? (
          <LoadingState message="Loading early warning alert history..." />
        ) : error ? (
          <ErrorState title="Could not fetch alerts" message={error} onRetry={loadAlerts} />
        ) : alerts.length === 0 ? (
          <EmptyState
            icon={Bell}
            title="No environmental alerts match the current filter"
            description="Alerts are automatically triggered when risk score crosses HIGH/CRITICAL or anomalies are verified."
          />
        ) : (
          <div className="space-y-3.5">
            {(showUncertainAlerts
              ? alerts
              : alerts.filter((a) => !a.is_uncertain)
            ).map((alert) => (
              <div
                key={alert.id}
                className={`rounded-2xl border border-emerald-400/15 bg-forest-950/80 p-4 sm:p-5 transition hover:border-emerald-400/35 ${severityBorderClass(
                  alert.severity
                )}`}
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <RiskBadge level={alert.severity} />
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
                      <span className="rounded-md border border-emerald-500/15 bg-forest-900 px-2 py-0.5 text-[10px] font-medium text-cyan-300">
                        {formatCategoryLabel(alert.category)}
                      </span>
                      {alert.verification_status && (
                        <span className="rounded-md border border-sky-400/25 bg-sky-500/10 px-2 py-0.5 text-[10px] font-medium text-sky-200">
                          {alert.verification_status.replace(/_/g, " ")}
                        </span>
                      )}
                      {alert.is_simulated && (
                        <span className="rounded-md bg-amber-500/15 border border-amber-400/30 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                          Simulated
                        </span>
                      )}
                      {alert.is_uncertain && (
                        <span className="rounded-md bg-orange-500/15 border border-orange-400/35 px-2 py-0.5 text-[10px] font-semibold text-orange-200">
                          Uncertain Data
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-bold text-white">{alert.title}</h3>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {alert.status === "active" && (
                      <button
                        type="button"
                        onClick={() => handleStatusChange(alert.id, "acknowledged")}
                        className="rounded-lg border border-amber-400/35 bg-amber-500/15 px-3 py-1.5 text-[11px] font-semibold text-amber-200 transition hover:bg-amber-500/25"
                      >
                        Acknowledge
                      </button>
                    )}
                    {alert.status !== "resolved" && (
                      <button
                        type="button"
                        onClick={() => handleStatusChange(alert.id, "resolved")}
                        className="inline-flex items-center gap-1 rounded-lg border border-emerald-400/35 bg-emerald-500/15 px-3 py-1.5 text-[11px] font-semibold text-emerald-200 transition hover:bg-emerald-500/25"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Resolve
                      </button>
                    )}
                  </div>
                </div>

                <div className="mt-2.5 flex flex-wrap items-center gap-4 text-[11px] text-emerald-200/65">
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5 text-cyan-300" />
                    {alert.location_name}
                  </span>
                  <span className="inline-flex items-center gap-1 font-mono">
                    <Clock className="h-3.5 w-3.5 text-emerald-400" />
                    {formatTimestamp(alert.detected_at)}
                  </span>
                  <span className="capitalize">Source: {alert.source_type.replace(/_/g, " ")}</span>
                  {alert.expires_at && (
                    <span className="font-mono text-emerald-200/55">
                      Expires: {formatTimestamp(alert.expires_at)}
                    </span>
                  )}
                </div>

                <p className="mt-3 text-xs text-emerald-100/85 leading-relaxed">
                  {alert.explanation}
                </p>
                {alert.is_uncertain && alert.uncertainty_reason && (
                  <div className="mt-2.5 flex items-start gap-2 rounded-xl border border-amber-400/30 bg-amber-500/10 px-3 py-2 text-[11px] text-amber-200">
                    <AlertTriangle className="h-3.5 w-3.5 shrink-0 text-amber-300 mt-0.5" />
                    <span>
                      <strong className="font-semibold">Uncertainty Caveat: </strong>
                      {alert.uncertainty_reason}
                    </span>
                  </div>
                )}
                <div className="mt-3 rounded-xl border border-emerald-500/15 bg-forest-900/75 px-3.5 py-2.5 text-[11px] text-cyan-200">
                  <strong className="font-semibold text-emerald-200">Preventive Action: </strong>
                  {alert.recommended_action}
                </div>
              </div>
            ))}
          </div>
        )}
      </SectionCard>

      {/* Manual Alert Modal */}
      {showCreateModal && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/75 backdrop-blur-sm p-4">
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
