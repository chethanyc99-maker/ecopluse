import React from "react";
import { AlertTriangle, CheckCircle2, Info, RefreshCw, X } from "lucide-react";
import { getRiskStyles } from "../utils/formatters";

export function SectionCard({
  title,
  subtitle,
  icon: Icon,
  action,
  children,
  className = "",
}) {
  return (
    <section
      className={`min-w-0 rounded-2xl border border-emerald-400/15 bg-forest-900/80 backdrop-blur-xl p-5 sm:p-6 shadow-glass transition-all duration-200 ${className}`}
    >
      {(title || action) && (
        <div className="mb-5 flex flex-wrap items-start justify-between gap-3 border-b border-emerald-500/10 pb-3.5">
          <div className="flex items-start gap-2.5 min-w-0">
            {Icon && (
              <div className="mt-0.5 rounded-xl border border-emerald-500/20 bg-emerald-500/10 p-2 text-emerald-300 shrink-0">
                <Icon className="h-4 w-4" />
              </div>
            )}
            <div className="min-w-0">
              {title && (
                <h2 className="text-[15px] sm:text-base font-semibold tracking-tight text-white">
                  {title}
                </h2>
              )}
              {subtitle && (
                <p className="mt-0.5 text-xs text-emerald-200/65 leading-relaxed">
                  {subtitle}
                </p>
              )}
            </div>
          </div>
          {action && <div className="shrink-0">{action}</div>}
        </div>
      )}
      {children}
    </section>
  );
}

export function StatCard({
  label,
  value,
  unit,
  sublabel,
  icon: Icon,
  accent = "emerald",
  badge,
  thresholdPct,
}) {
  const accentMap = {
    cyan: {
      iconBox: "border-cyan-400/25 bg-cyan-500/10 text-cyan-300",
      bar: "from-cyan-400 to-emerald-400",
      hoverBorder: "hover:border-cyan-400/35",
    },
    amber: {
      iconBox: "border-amber-400/30 bg-amber-500/10 text-amber-300",
      bar: "from-amber-400 to-orange-400",
      hoverBorder: "hover:border-amber-400/40",
    },
    red: {
      iconBox: "border-red-400/30 bg-red-500/10 text-red-300",
      bar: "from-orange-500 to-red-500",
      hoverBorder: "hover:border-red-400/40",
    },
    emerald: {
      iconBox: "border-emerald-400/25 bg-emerald-500/10 text-emerald-300",
      bar: "from-emerald-400 to-cyan-400",
      hoverBorder: "hover:border-emerald-400/35",
    },
  };
  const cfg = accentMap[accent] || accentMap.emerald;

  return (
    <div
      className={`group relative overflow-hidden rounded-2xl border border-emerald-400/15 bg-forest-900/85 p-4 sm:p-5 shadow-glass transition-all duration-200 hover:-translate-y-0.5 ${cfg.hoverBorder}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-[11px] font-semibold uppercase tracking-[0.08em] text-emerald-200/65">
          {label}
        </span>
        {Icon && (
          <div className={`rounded-xl border p-2 transition-transform duration-200 group-hover:scale-105 ${cfg.iconBox}`}>
            <Icon className="h-4 w-4" />
          </div>
        )}
      </div>

      <div className="mt-3 flex items-baseline gap-1.5">
        <span className="font-mono text-2xl sm:text-[26px] font-bold tracking-tight text-white tabular-nums">
          {value !== null && value !== undefined ? value : "—"}
        </span>
        {unit && (
          <span className="text-xs font-medium text-emerald-300/75">{unit}</span>
        )}
      </div>

      {thresholdPct !== undefined && thresholdPct !== null && (
        <div className="mt-3 h-1.5 w-full overflow-hidden rounded-full bg-forest-950/90">
          <div
            className={`h-full rounded-full bg-gradient-to-r ${cfg.bar} transition-all duration-700`}
            style={{ width: `${Math.min(100, Math.max(4, thresholdPct))}%` }}
          />
        </div>
      )}

      <div className="mt-2.5 flex items-center justify-between gap-2">
        <span className="truncate text-[11px] text-emerald-200/60">
          {sublabel || "Observed"}
        </span>
        {badge}
      </div>
    </div>
  );
}

export function RiskBadge({ level }) {
  const s = getRiskStyles(level);
  const isUrgent = ["HIGH", "CRITICAL"].includes(String(level || "").toUpperCase());
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-[10px] font-bold tracking-wider uppercase ${s.bg} ${s.border} ${s.text}`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${s.dot} ${isUrgent ? "animate-pulse" : ""}`}
      />
      {String(level || "LOW").toUpperCase()}
    </span>
  );
}

export function CustomChartTooltip({ active, payload, label, unitMap = {} }) {
  if (!active || !payload || payload.length === 0) return null;
  const displayLabel = payload[0]?.payload?.fullTime || label;
  return (
    <div className="rounded-xl border border-emerald-400/25 bg-forest-950/95 px-3.5 py-2.5 shadow-2xl backdrop-blur-md text-xs">
      <div className="mb-1.5 border-b border-emerald-500/15 pb-1 font-mono text-[11px] font-semibold text-emerald-200">
        {displayLabel}
      </div>
      <div className="space-y-1">
        {payload.map((entry, idx) => (
          <div key={idx} className="flex items-center justify-between gap-4">
            <span className="flex items-center gap-1.5 text-emerald-100/80">
              <span
                className="h-2 w-2 rounded-full"
                style={{ backgroundColor: entry.color || "#10b981" }}
              />
              {entry.name}
            </span>
            <span className="font-mono font-semibold text-white tabular-nums">
              {entry.value !== null && entry.value !== undefined ? entry.value : "—"}
              {unitMap[entry.dataKey] ? ` ${unitMap[entry.dataKey]}` : ""}
            </span>
          </div>
        ))}
      </div>
    </div>
  );
}

export function LoadingState({ message = "Loading environmental telemetry..." }) {
  return (
    <div className="space-y-5 animate-fade-in">
      <div className="rounded-2xl border border-emerald-500/20 bg-forest-900/75 p-5 flex items-center gap-3.5">
        <div className="flex h-10 w-10 items-center justify-center rounded-xl border border-cyan-400/30 bg-cyan-500/10">
          <RefreshCw className="h-5 w-5 animate-spin text-cyan-300" />
        </div>
        <div>
          <p className="text-sm font-semibold text-emerald-50">{message}</p>
          <p className="text-xs text-emerald-200/60">
            Synchronizing atmospheric feeds, AI anomaly scoring, and spatial layers...
          </p>
        </div>
      </div>
      <div className="grid grid-cols-2 md:grid-cols-4 gap-4">
        {[0, 1, 2, 3].map((idx) => (
          <div
            key={idx}
            className="h-28 rounded-2xl border border-emerald-500/15 bg-forest-900/50 p-4 animate-pulse"
          >
            <div className="h-3 w-24 rounded bg-emerald-500/15" />
            <div className="mt-4 h-7 w-20 rounded bg-emerald-500/20" />
            <div className="mt-4 h-2.5 w-28 rounded bg-emerald-500/10" />
          </div>
        ))}
      </div>
      <div className="h-64 rounded-2xl border border-emerald-500/15 bg-forest-900/45 animate-pulse" />
    </div>
  );
}

export function ErrorState({ title = "Unable to load data", message, onRetry }) {
  return (
    <div className="rounded-2xl border border-red-500/35 bg-gradient-to-br from-red-950/45 to-forest-900/80 p-5 text-red-100 shadow-lg">
      <div className="flex items-start gap-3.5">
        <div className="rounded-xl border border-red-400/30 bg-red-500/15 p-2 text-red-300 shrink-0">
          <AlertTriangle className="h-5 w-5" />
        </div>
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          <p className="mt-1 text-xs text-red-200/80 leading-relaxed">{message}</p>
          {onRetry && (
            <button
              type="button"
              onClick={onRetry}
              className="mt-3.5 inline-flex items-center gap-1.5 rounded-xl border border-red-400/40 bg-red-500/20 px-3.5 py-1.5 text-xs font-semibold text-red-100 transition hover:bg-red-500/30"
            >
              <RefreshCw className="h-3.5 w-3.5" />
              Retry Request
            </button>
          )}
        </div>
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon = Info, title, description, action }) {
  return (
    <div className="flex flex-col items-center justify-center rounded-2xl border border-dashed border-emerald-500/25 bg-forest-950/45 py-11 px-6 text-center">
      <div className="rounded-2xl border border-emerald-400/20 bg-emerald-500/10 p-3.5 text-emerald-300 shadow-inner">
        <Icon className="h-6 w-6" />
      </div>
      <h3 className="mt-3.5 text-sm font-semibold text-emerald-50">{title}</h3>
      <p className="mt-1 max-w-md text-xs text-emerald-200/65 leading-relaxed">
        {description}
      </p>
      {action && <div className="mt-4">{action}</div>}
    </div>
  );
}

export function ToastBanner({ toast, onDismiss }) {
  if (!toast) return null;
  const isError = toast.type === "error";
  return (
    <div className="fixed bottom-5 right-5 z-[1100] max-w-sm animate-slide-up">
      <div
        className={`flex items-start gap-3 rounded-2xl border px-4 py-3.5 shadow-2xl backdrop-blur-xl ${
          isError
            ? "border-red-400/40 bg-red-950/90 text-red-100"
            : "border-emerald-400/40 bg-forest-900/95 text-emerald-50 shadow-glow-emerald"
        }`}
      >
        {isError ? (
          <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0 text-red-400" />
        ) : (
          <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0 text-emerald-400" />
        )}
        <p className="text-xs font-medium leading-relaxed">{toast.message}</p>
        <button
          type="button"
          onClick={onDismiss}
          className="ml-2 rounded-lg p-1 text-emerald-200/60 transition hover:bg-white/10 hover:text-white"
          aria-label="Dismiss notification"
        >
          <X className="h-3.5 w-3.5" />
        </button>
      </div>
    </div>
  );
}
