import React from "react";
import { getRiskStyles } from "../utils/formatters";

export default function RiskGauge({ score = 0, category = "LOW", size = "md" }) {
  const isInsufficient =
    score === null || score === undefined || String(category).toUpperCase() === "INSUFFICIENT_DATA";
  const safeScore = isInsufficient ? 0 : Math.min(100, Math.max(0, Number(score) || 0));
  const styles = getRiskStyles(category);

  // 240-degree precision telemetry arc
  const radius = 58;
  const circumference = 2 * Math.PI * radius;
  const arcFraction = 240 / 360;
  const arcLength = circumference * arcFraction;
  const filledLength = (safeScore / 100) * arcLength;

  const dim = size === "lg" ? "h-44 w-44" : "h-36 w-36";
  const gradId = `gauge-grad-${String(category).toLowerCase()}`;

  const gradColors =
    category === "CRITICAL"
      ? ["#f97316", "#ef4444"]
      : category === "HIGH"
      ? ["#f59e0b", "#f97316"]
      : category === "MODERATE"
      ? ["#22d3ee", "#f59e0b"]
      : ["#10b981", "#22d3ee"];

  return (
    <div className={`relative flex flex-col items-center justify-center shrink-0 ${dim}`}>
      {/* Ambient radial halo */}
      <div
        className="pointer-events-none absolute inset-3 rounded-full blur-xl opacity-25 transition-colors duration-500"
        style={{ background: styles.hex }}
      />
      <svg className="h-full w-full" viewBox="0 0 144 144">
        <defs>
          <linearGradient id={gradId} x1="0%" y1="0%" x2="100%" y2="100%">
            <stop offset="0%" stopColor={gradColors[0]} />
            <stop offset="100%" stopColor={gradColors[1]} />
          </linearGradient>
        </defs>

        {/* Subtle perimeter ticks */}
        <g transform="translate(72,72)">
          {Array.from({ length: 13 }).map((_, idx) => {
            const angle = 150 + idx * 20;
            const rad = (angle * Math.PI) / 180;
            const x1 = Math.cos(rad) * 48;
            const y1 = Math.sin(rad) * 48;
            const x2 = Math.cos(rad) * 51.5;
            const y2 = Math.sin(rad) * 51.5;
            return (
              <line
                key={idx}
                x1={x1}
                y1={y1}
                x2={x2}
                y2={y2}
                stroke="rgba(167, 243, 208, 0.25)"
                strokeWidth={idx % 3 === 0 ? "1.6" : "1"}
                strokeLinecap="round"
              />
            );
          })}
        </g>

        {/* Track arc (rotated to start at 150 deg) */}
        <circle
          cx="72"
          cy="72"
          r={radius}
          fill="none"
          stroke="rgba(16, 185, 129, 0.13)"
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={`${arcLength} ${circumference}`}
          transform="rotate(150 72 72)"
        />

        {/* Active Risk Arc */}
        <circle
          cx="72"
          cy="72"
          r={radius}
          fill="none"
          stroke={`url(#${gradId})`}
          strokeWidth="10"
          strokeLinecap="round"
          strokeDasharray={`${filledLength} ${circumference}`}
          transform="rotate(150 72 72)"
          className="transition-all duration-700 ease-out"
          style={{ filter: `drop-shadow(0 0 6px ${styles.hex}80)` }}
        />
      </svg>

      <div className="absolute inset-0 flex flex-col items-center justify-center pt-1">
        <span className="font-mono text-3xl sm:text-[34px] font-bold tracking-tight text-white tabular-nums leading-none">
          {isInsufficient ? "—" : safeScore.toFixed(0)}
        </span>
        <span className="mt-1 text-[10px] font-semibold uppercase tracking-[0.14em] text-emerald-200/60">
          {isInsufficient ? "No Evidence" : "Risk / 100"}
        </span>
        <span
          className="mt-1.5 rounded-full px-2 py-0.5 text-[9px] font-bold uppercase tracking-wider"
          style={{
            color: styles.hex,
            backgroundColor: `${styles.hex}18`,
            border: `1px solid ${styles.hex}44`,
          }}
        >
          {category}
        </span>
      </div>
    </div>
  );
}
