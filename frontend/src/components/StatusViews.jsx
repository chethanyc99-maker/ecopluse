import React, { useEffect, useRef } from "react";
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
      className={`liquid-glass-card min-w-0 rounded-2xl p-5 sm:p-6 transition-all duration-200 ${className}`}
    >
      {(title || action) && (
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3 border-b border-emerald-500/15 pb-3.5">
          <div className="flex items-start gap-3 min-w-0">
            {Icon && (
              <div className="liquid-glass-subcard mt-0.5 rounded-xl p-2 text-[#18C995] shrink-0">
                <Icon className="h-[18px] w-[18px]" />
              </div>
            )}
            <div className="min-w-0">
              {title && (
                <h2 className="text-base font-semibold tracking-tight text-[#E8F5EF]">
                  {title}
                </h2>
              )}
              {subtitle && (
                <p className="mt-0.5 text-xs sm:text-[13px] text-[#91AAA0] leading-relaxed">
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
  size = "md",
}) {
  const accentMap = {
    cyan: {
      iconBox: "border-[#36BFC4]/30 bg-[#36BFC4]/12 text-[#36BFC4]",
      bar: "from-[#36BFC4] to-[#18C995]",
      hoverBorder: "hover:border-[#36BFC4]/40",
    },
    amber: {
      iconBox: "border-[#F4B942]/35 bg-[#F4B942]/12 text-[#F4B942]",
      bar: "from-[#F4B942] to-orange-400",
      hoverBorder: "hover:border-[#F4B942]/45",
    },
    red: {
      iconBox: "border-[#F06464]/35 bg-[#F06464]/12 text-[#F06464]",
      bar: "from-orange-400 to-[#F06464]",
      hoverBorder: "hover:border-[#F06464]/45",
    },
    emerald: {
      iconBox: "border-[#18C995]/30 bg-[#18C995]/12 text-[#18C995]",
      bar: "from-[#18C995] to-[#36BFC4]",
      hoverBorder: "hover:border-[#18C995]/40",
    },
  };
  const cfg = accentMap[accent] || accentMap.emerald;
  const isLg = size === "lg";

  return (
    <div
      className={`liquid-glass-card group relative overflow-hidden rounded-2xl ${
        isLg ? "p-5 sm:p-6" : "p-4 sm:p-5"
      } transition-all duration-200 hover:-translate-y-0.5 ${cfg.hoverBorder}`}
    >
      <div className="flex items-start justify-between gap-2">
        <span className="text-xs font-semibold uppercase tracking-[0.06em] text-[#91AAA0]">
          {label}
        </span>
        {Icon && (
          <div
            className={`rounded-xl border ${isLg ? "p-2.5" : "p-2"} transition-transform duration-200 group-hover:scale-105 ${cfg.iconBox}`}
          >
            <Icon className={isLg ? "h-5 w-5" : "h-4 w-4"} />
          </div>
        )}
      </div>

      <div className={`${isLg ? "mt-3.5" : "mt-2.5"} flex items-baseline gap-2`}>
        <span
          className={`font-mono font-bold tracking-tight text-[#E8F5EF] tabular-nums ${
            isLg ? "text-3xl sm:text-[34px] leading-none" : "text-2xl sm:text-[26px]"
          }`}
        >
          {value !== null && value !== undefined ? value : "—"}
        </span>
        {unit && (
          <span className="text-xs sm:text-[13px] font-medium text-[#91AAA0]">{unit}</span>
        )}
      </div>

      {thresholdPct !== undefined && thresholdPct !== null && (
        <div className="mt-3.5 h-1.5 w-full overflow-hidden rounded-full bg-[#071512]/90">
          <div
            className={`h-full rounded-full bg-gradient-to-r ${cfg.bar} transition-all duration-500`}
            style={{ width: `${Math.min(100, Math.max(4, thresholdPct))}%` }}
          />
        </div>
      )}

      <div className="mt-3 flex items-center justify-between gap-2">
        <span className="truncate text-xs text-[#91AAA0]">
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

export function CustomChartTooltip({ active, payload, label, coordinate, unitMap = {} }) {
  const cardRef = useRef(null);
  const springRef = useRef({
    visX: null,
    visY: null,
    targetX: 0,
    targetY: 0,
    vx: 0,
    vy: 0,
    rafId: null,
    lastTs: 0,
  });

  const targetX = Number.isFinite(coordinate?.x) ? coordinate.x : 0;
  const targetY = Number.isFinite(coordinate?.y) ? coordinate.y : 0;

  useEffect(() => {
    const st = springRef.current;
    if (!active) {
      st.visX = null;
      st.visY = null;
      st.vx = 0;
      st.vy = 0;
      if (st.rafId) {
        cancelAnimationFrame(st.rafId);
        st.rafId = null;
      }
      return undefined;
    }

    const reduced =
      typeof window !== "undefined" &&
      window.matchMedia &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;

    st.targetX = targetX;
    st.targetY = targetY;

    if (st.visX === null || st.visY === null || reduced) {
      st.visX = targetX;
      st.visY = targetY;
      st.vx = 0;
      st.vy = 0;
      if (cardRef.current) {
        cardRef.current.style.transform = "translate3d(0px, 0px, 0px) scale(1, 1)";
      }
      return undefined;
    }

    if (st.rafId) cancelAnimationFrame(st.rafId);
    st.lastTs = performance.now();
    const stiffness = 240;
    const damping = 14.5;

    const tick = (now) => {
      const dt = Math.min(0.032, Math.max(0.004, (now - st.lastTs) / 1000));
      st.lastTs = now;

      const ax = stiffness * (st.targetX - st.visX) - damping * st.vx;
      const ay = stiffness * (st.targetY - st.visY) - damping * st.vy;
      st.vx += ax * dt;
      st.vy += ay * dt;
      st.visX += st.vx * dt;
      st.visY += st.vy * dt;

      const dx = st.visX - st.targetX;
      const dy = st.visY - st.targetY;
      const absVx = Math.abs(st.vx);
      const absVy = Math.abs(st.vy);
      const speed = Math.hypot(st.vx, st.vy);
      const stretch = Math.min(0.085, speed * 0.00022);
      const horizWeight = speed > 0.5 ? absVx / (absVx + absVy) : 0.5;
      const vertWeight = 1 - horizWeight;
      const sx = Math.max(0.91, 1 + stretch * (horizWeight - 0.45 * vertWeight));
      const sy = Math.max(0.91, 1 + stretch * (vertWeight - 0.45 * horizWeight));

      if (cardRef.current) {
        cardRef.current.style.transform = `translate3d(${dx.toFixed(2)}px, ${dy.toFixed(
          2
        )}px, 0px) scale(${sx.toFixed(4)}, ${sy.toFixed(4)})`;
      }

      const settled =
        Math.abs(dx) < 0.25 &&
        Math.abs(dy) < 0.25 &&
        Math.abs(st.vx) < 2 &&
        Math.abs(st.vy) < 2;

      if (settled) {
        st.visX = st.targetX;
        st.visY = st.targetY;
        st.vx = 0;
        st.vy = 0;
        if (cardRef.current) {
          cardRef.current.style.transform = "translate3d(0px, 0px, 0px) scale(1, 1)";
        }
        st.rafId = null;
      } else {
        st.rafId = requestAnimationFrame(tick);
      }
    };

    st.rafId = requestAnimationFrame(tick);
    return undefined;
  }, [active, targetX, targetY]);

  useEffect(() => {
    return () => {
      if (springRef.current.rafId) {
        cancelAnimationFrame(springRef.current.rafId);
      }
    };
  }, []);

  if (!active || !payload || payload.length === 0) return null;
  const displayLabel = payload[0]?.payload?.fullTime || label;

  return (
    <div ref={cardRef} className="liquid-glass-tooltip min-w-[190px] px-3.5 py-2.5 text-xs">
      <div className="liquid-glass-tooltip-backdrop" aria-hidden="true" />
      <div className="liquid-glass-tooltip-rim" aria-hidden="true" />
      <div className="relative z-10 origin-center transition-transform duration-200 motion-safe:scale-[1.06]">
        <div className="mb-1.5 border-b border-emerald-400/20 pb-1 font-mono text-[11px] font-semibold text-emerald-200">
          {displayLabel}
        </div>
        <div className="space-y-1">
          {payload.map((entry, idx) => (
            <div key={idx} className="flex items-center justify-between gap-4">
              <span className="flex items-center gap-1.5 text-emerald-100/85">
                <span
                  className="h-2 w-2 rounded-full shadow-[0_0_8px_currentColor]"
                  style={{
                    backgroundColor: entry.color || "#10b981",
                    color: entry.color || "#10b981",
                  }}
                />
                {entry.name}
              </span>
              <span className="font-mono font-bold text-white tabular-nums">
                {entry.value !== null && entry.value !== undefined ? entry.value : "—"}
                {unitMap[entry.dataKey] ? ` ${unitMap[entry.dataKey]}` : ""}
              </span>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}

export function LoadingState({ message = "Loading environmental telemetry..." }) {
  return (
    <div className="space-y-5 animate-fade-in">
      <div className="liquid-glass-card rounded-2xl p-5 flex items-center gap-3.5">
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
            className="liquid-glass-card h-28 rounded-2xl p-4 animate-pulse"
          >
            <div className="h-3 w-24 rounded bg-emerald-500/15" />
            <div className="mt-4 h-7 w-20 rounded bg-emerald-500/20" />
            <div className="mt-4 h-2.5 w-28 rounded bg-emerald-500/10" />
          </div>
        ))}
      </div>
      <div className="liquid-glass-card h-64 rounded-2xl animate-pulse" />
    </div>
  );
}

export function ErrorState({
  title = "Unable to load data",
  message,
  onRetry,
  secondaryAction,
}) {
  return (
    <div className="rounded-2xl border border-red-500/35 bg-gradient-to-br from-red-950/45 to-forest-900/80 p-5 text-red-100 shadow-lg">
      <div className="flex items-start gap-3.5">
        <div className="rounded-xl border border-red-400/30 bg-red-500/15 p-2 text-red-300 shrink-0">
          <AlertTriangle className="h-5 w-5" />
        </div>
        <div className="flex-1 min-w-0">
          <h3 className="text-sm font-semibold text-white">{title}</h3>
          <p className="mt-1 text-xs text-red-200/80 leading-relaxed">{message}</p>
          {(onRetry || secondaryAction) && (
            <div className="mt-3.5 flex flex-wrap items-center gap-2.5">
              {onRetry && (
                <button
                  type="button"
                  onClick={onRetry}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-red-400/40 bg-red-500/20 px-3.5 py-1.5 text-xs font-semibold text-red-100 transition hover:bg-red-500/30"
                >
                  <RefreshCw className="h-3.5 w-3.5" />
                  Retry Request
                </button>
              )}
              {secondaryAction && (
                <button
                  type="button"
                  onClick={secondaryAction.onClick}
                  disabled={secondaryAction.disabled}
                  className="inline-flex items-center gap-1.5 rounded-xl border border-amber-400/40 bg-amber-500/20 px-3.5 py-1.5 text-xs font-semibold text-amber-100 transition hover:bg-amber-500/30 disabled:opacity-50"
                >
                  {secondaryAction.label}
                </button>
              )}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

export function EmptyState({ icon: Icon = Info, title, description, action }) {
  return (
    <div className="liquid-glass-subcard flex flex-col items-center justify-center rounded-2xl border-dashed py-6 px-5 text-center">
      <div className="rounded-xl border border-[#18C995]/25 bg-[#18C995]/10 p-2.5 text-[#18C995]">
        <Icon className="h-5 w-5" />
      </div>
      <h3 className="mt-2.5 text-sm font-semibold text-[#E8F5EF]">{title}</h3>
      <p className="mt-1 max-w-md text-xs text-[#91AAA0] leading-relaxed">
        {description}
      </p>
      {action && <div className="mt-3.5">{action}</div>}
    </div>
  );
}

export function ToastBanner({ toast, onDismiss }) {
  if (!toast) return null;
  const isError = toast.type === "error";
  return (
    <div className="fixed bottom-20 md:bottom-5 right-5 z-[1100] max-w-sm animate-slide-up">
      <div
        className={`flex items-start gap-3 rounded-2xl border px-4 py-3.5 shadow-2xl backdrop-blur-xl ${
          isError
            ? "border-red-400/40 bg-red-950/90 text-red-100"
            : "liquid-glass-card border-emerald-400/35 text-emerald-50 shadow-glow-emerald"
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
