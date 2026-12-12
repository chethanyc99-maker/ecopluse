import React, { useEffect, useRef, useState } from "react";
import L from "leaflet";
import { MapContainer, Marker, TileLayer, useMap, useMapEvents } from "react-leaflet";
import {
  CheckCircle2,
  Clock,
  CloudFog,
  Droplets,
  Factory,
  Flame,
  MapPin,
  Search,
  Send,
  ShieldAlert,
  Thermometer,
  Upload,
  Waves,
  Wind,
  X,
  XCircle,
} from "lucide-react";
import { api, resolveAssetUrl } from "../api/client";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  RiskBadge,
  SectionCard,
} from "../components/StatusViews";
import {
  formatCategoryLabel,
  formatTimestamp,
  getVerificationStyles,
  HAZARD_CATEGORIES,
} from "../utils/formatters";

const PIN_ICON = L.divIcon({
  className: "ecopulse-div-icon",
  html: `<div style="width:22px;height:22px;border-radius:9999px;background:#22d3ee;border:3px solid #020b08;box-shadow:0 0 14px #22d3ee;"></div>`,
  iconSize: [22, 22],
  iconAnchor: [11, 11],
});

const CATEGORY_ICONS = {
  waste_burning: Flame,
  smoke: CloudFog,
  dust_pollution: Wind,
  stagnant_water: Droplets,
  flooding: Waves,
  excessive_heat: Thermometer,
  industrial_pollution: Factory,
  other: ShieldAlert,
};

function PinPickerEvents({ onPick }) {
  useMapEvents({
    click(e) {
      onPick(Number(e.latlng.lat.toFixed(5)), Number(e.latlng.lng.toFixed(5)));
    },
  });
  return null;
}

function MiniMapRecenter({ center }) {
  const map = useMap();
  useEffect(() => {
    map.setView(center, map.getZoom());
  }, [center[0], center[1], map]);
  return null;
}

export default function ReportingPage({
  location,
  mode,
  scenario,
  refreshKey,
  onDataChanged,
  notify,
}) {
  const [reports, setReports] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [submitting, setSubmitting] = useState(false);
  const [statusFilter, setStatusFilter] = useState("all");
  const [searchQuery, setSearchQuery] = useState("");

  const [form, setForm] = useState({
    reporter_name: "",
    category: "waste_burning",
    title: "",
    description: "",
    location_name: location.displayName || location.name,
    latitude: String(location.latitude),
    longitude: String(location.longitude),
    severity: "high",
    observed_at: "",
  });
  const [imageFile, setImageFile] = useState(null);
  const [imagePreview, setImagePreview] = useState(null);
  const fileInputRef = useRef(null);
  const reportsAbortRef = useRef(null);

  useEffect(() => {
    setForm((prev) => ({
      ...prev,
      location_name: location.displayName || location.name,
      latitude: String(location.latitude),
      longitude: String(location.longitude),
    }));
  }, [location.displayName, location.name, location.latitude, location.longitude]);

  useEffect(() => {
    return () => {
      if (imagePreview) URL.revokeObjectURL(imagePreview);
    };
  }, [imagePreview]);

  const loadReports = async () => {
    if (reportsAbortRef.current) reportsAbortRef.current.abort();
    const controller = new AbortController();
    reportsAbortRef.current = controller;
    setLoading(true);
    setError(null);
    try {
      const res = await api.getNearbyReports(
        {
          latitude: location.latitude,
          longitude: location.longitude,
          radius_km: location.radiusKm || 10,
          verification_status: statusFilter,
          search: searchQuery.trim() || undefined,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
        },
        { signal: controller.signal }
      );
      if (controller.signal.aborted) return;
      setReports(Array.isArray(res) ? res : res?.reports || []);
    } catch (err) {
      if (err?.name === "AbortError" || controller.signal.aborted) return;
      setError(err.message);
    } finally {
      if (!controller.signal.aborted) setLoading(false);
    }
  };

  useEffect(() => {
    const timer = setTimeout(() => {
      loadReports();
    }, 200);
    return () => {
      clearTimeout(timer);
      reportsAbortRef.current?.abort();
    };
  }, [
    location.latitude,
    location.longitude,
    location.radiusKm,
    statusFilter,
    searchQuery,
    mode,
    scenario,
    refreshKey,
  ]);

  const handleFileChange = (e) => {
    const file = e.target.files?.[0] || null;
    if (imagePreview) {
      URL.revokeObjectURL(imagePreview);
    }
    setImageFile(file);
    if (file) {
      setImagePreview(URL.createObjectURL(file));
    } else {
      setImagePreview(null);
    }
  };

  const handleClearImage = () => {
    if (imagePreview) {
      URL.revokeObjectURL(imagePreview);
    }
    setImageFile(null);
    setImagePreview(null);
    if (fileInputRef.current) {
      fileInputRef.current.value = "";
    }
  };

  const handleSubmit = async (e) => {
    e.preventDefault();
    const cleanDesc = form.description.trim();
    const cleanLoc = form.location_name.trim();
    const parsedLat = parseFloat(form.latitude);
    const parsedLon = parseFloat(form.longitude);

    if (cleanLoc.length < 2) {
      notify("Please enter a location name (at least 2 characters).", "error");
      return;
    }
    if (cleanDesc.length < 10) {
      notify("Please provide a detailed description (at least 10 characters).", "error");
      return;
    }
    if (
      !Number.isFinite(parsedLat) ||
      !Number.isFinite(parsedLon) ||
      parsedLat < -90 ||
      parsedLat > 90 ||
      parsedLon < -180 ||
      parsedLon > 180
    ) {
      notify("Coordinates must be valid (latitude -90..90, longitude -180..180).", "error");
      return;
    }

    setSubmitting(true);
    try {
      const fd = new FormData();
      fd.append("reporter_name", form.reporter_name.trim() || "Community Reporter");
      fd.append("category", form.category);
      if (form.title.trim()) fd.append("title", form.title.trim());
      fd.append("description", cleanDesc);
      fd.append("location_name", cleanLoc);
      fd.append("latitude", String(parsedLat));
      fd.append("longitude", String(parsedLon));
      fd.append("severity", form.severity);
      if (form.observed_at) {
        fd.append("observed_at", new Date(form.observed_at).toISOString());
      }
      if (imageFile) {
        fd.append("image", imageFile);
      }

      const created = await api.createReport(fd);
      notify(
        created?.is_potential_duplicate
          ? `Report submitted (flagged as potential nearby duplicate of report #${created.duplicate_of_report_id || "existing"}).`
          : "Hazard report submitted and added to the Risk Map as Pending verification."
      );
      setForm((prev) => ({
        ...prev,
        title: "",
        description: "",
        observed_at: "",
      }));
      handleClearImage();
      await loadReports();
      if (onDataChanged) onDataChanged();
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setSubmitting(false);
    }
  };

  const handleVerify = async (reportId, nextStatus) => {
    try {
      await api.verifyReport(reportId, {
        verification_status: nextStatus,
        verified_by: "Duty Environmental Officer",
        verification_notes: `Reviewed in Citizen Hazard Portal (${nextStatus}).`,
        trigger_alert_if_verified: true,
      });
      notify(
        nextStatus === "verified"
          ? "Report verified! High/critical incidents trigger an early alert automatically."
          : `Report marked as ${nextStatus}.`
      );
      await loadReports();
      if (onDataChanged) onDataChanged();
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const parsedLatVal = parseFloat(form.latitude);
  const parsedLonVal = parseFloat(form.longitude);
  const latNum =
    Number.isFinite(parsedLatVal) && parsedLatVal >= -90 && parsedLatVal <= 90
      ? parsedLatVal
      : location.latitude;
  const lonNum =
    Number.isFinite(parsedLonVal) && parsedLonVal >= -180 && parsedLonVal <= 180
      ? parsedLonVal
      : location.longitude;

  return (
    <div className="grid grid-cols-1 xl:grid-cols-12 gap-6 animate-fade-in">
      {/* Citizen Submission Form */}
      <SectionCard
        title="Submit Citizen Hazard Report"
        icon={ShieldAlert}
        subtitle="Reports appear on the Hyperlocal Risk Map immediately with Pending status"
        className="xl:col-span-5"
      >
        <form onSubmit={handleSubmit} className="space-y-4 text-xs">
          {/* Visual Category Pills */}
          <div>
            <label className="block text-[11px] font-semibold uppercase tracking-wider text-emerald-200/75 mb-2">
              Hazard Category
            </label>
            <div className="grid grid-cols-2 sm:grid-cols-3 gap-2">
              {HAZARD_CATEGORIES.map((cat) => {
                const CatIcon = CATEGORY_ICONS[cat.value] || ShieldAlert;
                const selected = form.category === cat.value;
                return (
                  <button
                    key={cat.value}
                    type="button"
                    onClick={() => setForm({ ...form, category: cat.value })}
                    className={`flex items-center gap-2 rounded-xl border px-2.5 py-2 text-left text-[11px] font-semibold transition ${
                      selected
                        ? "border-cyan-400/60 bg-cyan-500/15 text-white shadow-sm"
                        : "border-emerald-400/15 bg-forest-950/70 text-emerald-200/75 hover:border-emerald-400/35 hover:text-white"
                    }`}
                  >
                    <CatIcon
                      className={`h-3.5 w-3.5 shrink-0 ${
                        selected ? "text-cyan-300" : "text-emerald-400/70"
                      }`}
                    />
                    <span className="truncate">{cat.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          {/* Visual Severity Pills */}
          <div>
            <label className="block text-[11px] font-semibold uppercase tracking-wider text-emerald-200/75 mb-2">
              Observed Severity
            </label>
            <div className="grid grid-cols-4 gap-2">
              {[
                { id: "low", label: "Low", active: "border-emerald-400 bg-emerald-500/20 text-emerald-200" },
                { id: "moderate", label: "Moderate", active: "border-amber-400 bg-amber-500/20 text-amber-200" },
                { id: "high", label: "High", active: "border-orange-400 bg-orange-500/20 text-orange-200" },
                { id: "critical", label: "Critical", active: "border-red-400 bg-red-500/20 text-red-200" },
              ].map((sev) => (
                <button
                  key={sev.id}
                  type="button"
                  onClick={() => setForm({ ...form, severity: sev.id })}
                  className={`rounded-xl border py-1.5 text-[11px] font-bold transition ${
                    form.severity === sev.id
                      ? sev.active
                      : "border-emerald-400/15 bg-forest-950/70 text-emerald-200/65 hover:text-white"
                  }`}
                >
                  {sev.label}
                </button>
              ))}
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-emerald-200/80 mb-1">Reporter Name</label>
              <input
                type="text"
                value={form.reporter_name}
                onChange={(e) => setForm({ ...form, reporter_name: e.target.value })}
                placeholder="Community Reporter"
                className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-emerald-200/80 mb-1">Location / Neighborhood</label>
              <input
                required
                minLength={2}
                type="text"
                value={form.location_name}
                onChange={(e) => setForm({ ...form, location_name: e.target.value })}
                className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
          </div>

          <div className="grid grid-cols-1 sm:grid-cols-2 gap-3">
            <div>
              <label className="block text-emerald-200/80 mb-1">Summary Title (Optional)</label>
              <input
                type="text"
                value={form.title}
                onChange={(e) => setForm({ ...form, title: e.target.value })}
                placeholder="e.g., Plastic waste burning behind community park"
                className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
            <div>
              <label className="block text-emerald-200/80 mb-1">Observed Time (Optional)</label>
              <input
                type="datetime-local"
                value={form.observed_at}
                onChange={(e) => setForm({ ...form, observed_at: e.target.value })}
                className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
          </div>

          <div>
            <label className="block text-emerald-200/80 mb-1">Detailed Description</label>
            <textarea
              required
              minLength={10}
              rows={3}
              value={form.description}
              onChange={(e) => setForm({ ...form, description: e.target.value })}
              placeholder="Describe smoke density, odor, stagnant water area, or nearby schools/clinics..."
              className="w-full rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-2 text-white focus:border-cyan-400 focus:outline-none"
            />
          </div>

          {/* Click-to-Pin Mini Map */}
          <div>
            <label className="block text-emerald-200/80 mb-1.5">
              Coordinates (Click map to pin exact hazard location)
            </label>
            <div className="grid grid-cols-2 gap-3 mb-2">
              <input
                required
                type="number"
                step="0.00001"
                min="-90"
                max="90"
                value={form.latitude}
                onChange={(e) => setForm({ ...form, latitude: e.target.value })}
                className="rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-1.5 font-mono text-white focus:border-cyan-400 focus:outline-none"
              />
              <input
                required
                type="number"
                step="0.00001"
                min="-180"
                max="180"
                value={form.longitude}
                onChange={(e) => setForm({ ...form, longitude: e.target.value })}
                className="rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-1.5 font-mono text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
            <div className="h-44 w-full overflow-hidden rounded-xl border border-emerald-400/25">
              <MapContainer center={[latNum, lonNum]} zoom={13} className="h-full w-full">
                <MiniMapRecenter center={[latNum, lonNum]} />
                <TileLayer
                  className="ecopulse-dark-tiles"
                  attribution="&copy; OpenStreetMap"
                  url="https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png"
                />
                <PinPickerEvents
                  onPick={(lat, lon) =>
                    setForm((prev) => ({
                      ...prev,
                      latitude: String(lat),
                      longitude: String(lon),
                    }))
                  }
                />
                <Marker position={[latNum, lonNum]} icon={PIN_ICON} />
              </MapContainer>
            </div>
          </div>

          {/* Optional Image Upload */}
          <div>
            <label className="block text-emerald-200/80 mb-1.5">
              Optional Photo Evidence (PNG, JPG, WEBP — max 5 MB)
            </label>
            <label className="flex cursor-pointer items-center justify-center gap-2 rounded-xl border border-dashed border-emerald-400/35 bg-forest-950/70 px-3 py-3 text-emerald-200/80 transition hover:border-cyan-400/60 hover:text-cyan-200">
              <Upload className="h-4 w-4" />
              <span className="truncate">{imageFile ? imageFile.name : "Choose photo evidence..."}</span>
              <input
                ref={fileInputRef}
                type="file"
                accept=".png,.jpg,.jpeg,.webp"
                onChange={handleFileChange}
                className="hidden"
              />
            </label>
            {imagePreview && (
              <div className="relative mt-2 inline-block">
                <img
                  src={imagePreview}
                  alt="Preview"
                  className="h-28 w-48 object-cover rounded-xl border border-emerald-400/30"
                />
                <button
                  type="button"
                  onClick={handleClearImage}
                  className="absolute -right-2 -top-2 rounded-full bg-forest-950 border border-emerald-400/40 p-1 text-emerald-200 hover:text-white"
                  title="Remove image"
                >
                  <X className="h-3 w-3" />
                </button>
              </div>
            )}
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full inline-flex items-center justify-center gap-2 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-4 py-2.5 text-xs font-bold text-forest-950 shadow-glow-emerald hover:brightness-110 disabled:opacity-50"
          >
            <Send className="h-4 w-4" />
            {submitting ? "Submitting Report..." : "Submit Environmental Hazard Report"}
          </button>
        </form>
      </SectionCard>

      {/* Citizen Reports Feed & Verification Queue */}
      <SectionCard
        title="Community Reports & Verification Queue"
        subtitle="Verify field reports to distinguish corroborated hazards from pending citizen observations"
        className="xl:col-span-7"
        action={
          <div className="flex flex-wrap items-center gap-2">
            <div className="relative">
              <Search className="pointer-events-none absolute left-2.5 top-2 h-3.5 w-3.5 text-emerald-300/60" />
              <input
                type="text"
                value={searchQuery}
                onChange={(e) => setSearchQuery(e.target.value)}
                onKeyDown={(e) => {
                  if (e.key === "Enter") loadReports();
                }}
                placeholder="Search reports..."
                className="w-36 sm:w-44 rounded-xl border border-emerald-400/20 bg-forest-950 pl-8 pr-3 py-1.5 text-xs text-white focus:border-cyan-400 focus:outline-none"
              />
            </div>
            <select
              value={statusFilter}
              onChange={(e) => setStatusFilter(e.target.value)}
              className="rounded-xl border border-emerald-400/20 bg-forest-950 px-3 py-1.5 text-xs text-emerald-100 focus:outline-none"
            >
              <option value="all" className="bg-forest-900">All States</option>
              <option value="pending" className="bg-forest-900">Pending</option>
              <option value="under_review" className="bg-forest-900">Under Review</option>
              <option value="verified" className="bg-forest-900">Verified</option>
              <option value="resolved" className="bg-forest-900">Resolved</option>
              <option value="rejected" className="bg-forest-900">Rejected</option>
            </select>
          </div>
        }
      >
        {loading ? (
          <LoadingState message="Loading citizen hazard reports..." />
        ) : error ? (
          <ErrorState title="Could not load reports" message={error} onRetry={loadReports} />
        ) : reports.length === 0 ? (
          <EmptyState
            icon={ShieldAlert}
            title="No hazard reports found"
            description="Submit a report using the form to track localized waste burning, smoke, dust, or stagnant water."
          />
        ) : (
          <div className="space-y-3.5 max-h-[820px] overflow-y-auto pr-1">
            {reports.map((rep) => {
              const verStyle = getVerificationStyles(rep.verification_status);
              return (
              <div
                key={rep.id}
                className="rounded-2xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5 transition hover:border-emerald-400/35"
              >
                <div className="flex flex-wrap items-start justify-between gap-2">
                  <div className="space-y-1.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <RiskBadge level={rep.severity} />
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${verStyle.badgeClass}`}
                      >
                        {verStyle.label}
                      </span>
                      <span className="rounded-md border border-emerald-500/15 bg-forest-900 px-2 py-0.5 text-[10px] font-medium text-cyan-300">
                        {formatCategoryLabel(rep.category)}
                      </span>
                      {rep.is_potential_duplicate && (
                        <span className="rounded-md bg-amber-500/15 border border-amber-400/35 px-2 py-0.5 text-[10px] font-semibold text-amber-200">
                          Potential Duplicate
                          {rep.duplicate_of_report_id ? ` (#${rep.duplicate_of_report_id})` : ""}
                        </span>
                      )}
                      {rep.is_simulated && (
                        <span className="rounded-md bg-amber-500/15 border border-amber-400/30 px-2 py-0.5 text-[10px] text-amber-200">
                          Simulated
                        </span>
                      )}
                    </div>
                    <h3 className="text-sm font-bold text-[#E8F5EF]">{rep.title}</h3>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5">
                    {rep.verification_status !== "verified" &&
                      rep.verification_status !== "resolved" && (
                        <button
                          type="button"
                          onClick={() => handleVerify(rep.id, "verified")}
                          className="inline-flex items-center gap-1 rounded-lg bg-[#18C995]/15 border border-[#18C995]/40 px-2.5 py-1 text-xs font-semibold text-[#18C995] transition hover:bg-[#18C995]/25"
                        >
                          <CheckCircle2 className="h-3.5 w-3.5" />
                          Verify
                        </button>
                      )}
                    {rep.verification_status === "verified" && (
                      <button
                        type="button"
                        onClick={() => handleVerify(rep.id, "resolved")}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#36BFC4]/15 border border-[#36BFC4]/40 px-2.5 py-1 text-xs font-semibold text-[#36BFC4] transition hover:bg-[#36BFC4]/25"
                      >
                        <CheckCircle2 className="h-3.5 w-3.5" />
                        Resolve
                      </button>
                    )}
                    {rep.verification_status === "pending" && (
                      <button
                        type="button"
                        onClick={() => handleVerify(rep.id, "under_review")}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#36BFC4]/10 border border-[#36BFC4]/35 px-2.5 py-1 text-xs font-semibold text-[#36BFC4] transition hover:bg-[#36BFC4]/20"
                      >
                        <Clock className="h-3.5 w-3.5" />
                        Under Review
                      </button>
                    )}
                    {rep.verification_status !== "rejected" && (
                      <button
                        type="button"
                        onClick={() => handleVerify(rep.id, "rejected")}
                        className="inline-flex items-center gap-1 rounded-lg bg-[#F06464]/15 border border-[#F06464]/40 px-2.5 py-1 text-xs font-semibold text-[#F06464] transition hover:bg-[#F06464]/25"
                      >
                        <XCircle className="h-3.5 w-3.5" />
                        Reject
                      </button>
                    )}
                  </div>
                </div>

                <p className="text-xs sm:text-[13px] text-[#E8F5EF] leading-relaxed">{rep.description}</p>

                {rep.image_path && (
                  <img
                    src={resolveAssetUrl(rep.image_path)}
                    alt={rep.title}
                    className="h-36 w-full max-w-xs object-cover rounded-xl border border-emerald-500/25"
                  />
                )}

                <div className="flex flex-wrap items-center gap-4 text-xs text-[#91AAA0]">
                  <span className="inline-flex items-center gap-1">
                    <MapPin className="h-3.5 w-3.5 text-[#36BFC4]" />
                    {rep.location_name} ({rep.latitude.toFixed(4)}, {rep.longitude.toFixed(4)})
                  </span>
                  <span>By: {rep.reporter_name}</span>
                  <span className="font-mono">
                    Observed: {formatTimestamp(rep.observed_at || rep.created_at)}
                  </span>
                </div>
              </div>
              );
            })}
          </div>
        )}
      </SectionCard>
    </div>
  );
}
