import React, { useEffect, useMemo, useState } from "react";
import { Building2, Factory, HeartPulse, Info, Sparkles, Users } from "lucide-react";
import { api } from "../api/client";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  SectionCard,
} from "../components/StatusViews";

const AUDIENCE_META = {
  community: { label: "Community & Residents", icon: Users, accent: "text-emerald-300" },
  authorities: { label: "Local Authorities", icon: Building2, accent: "text-cyan-300" },
  vulnerable_groups: { label: "Sensitive & Vulnerable Groups", icon: HeartPulse, accent: "text-amber-300" },
  facility_operators: { label: "Site & Facility Operators", icon: Factory, accent: "text-orange-300" },
};

export default function RecommendationsPage({ mode, scenario, refreshKey }) {
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [audienceFilter, setAudienceFilter] = useState("all");

  const loadRecommendations = async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await api.getRecommendations({
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setItems(res.recommendations || []);
    } catch (err) {
      setError(err.message);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    loadRecommendations();
  }, [mode, scenario, refreshKey]);

  const filteredItems = useMemo(() => {
    if (audienceFilter === "all") return items;
    return items.filter((item) => item.target_audience === audienceFilter);
  }, [items, audienceFilter]);

  if (loading && items.length === 0) {
    return <LoadingState message="Generating proportionate environmental recommendations..." />;
  }
  if (error) {
    return (
      <ErrorState
        title="Could not load recommendations"
        message={error}
        onRetry={loadRecommendations}
      />
    );
  }

  return (
    <div className="space-y-6 animate-fade-in">
      <div className="rounded-2xl border border-emerald-400/25 bg-gradient-to-r from-forest-900 via-forest-900 to-emerald-950/50 p-4 sm:p-5 flex items-start gap-3.5">
        <div className="rounded-xl border border-emerald-400/30 bg-emerald-500/10 p-2 text-emerald-300 shrink-0">
          <Info className="h-4 w-4" />
        </div>
        <p className="text-xs text-emerald-100/85 leading-relaxed">
          Smart Recommendations are dynamically calibrated to verified air quality, thermal stress,
          dispersion conditions, and reported localized hazards. They are strictly advisory and do
          not replace official public-health or municipal emergency directives.
        </p>
      </div>

      <SectionCard
        title="Smart Recommendation Engine"
        icon={Sparkles}
        subtitle="Proportional guidance tailored by stakeholder role and hazard category"
        action={
          <div className="flex flex-wrap gap-1.5 rounded-xl border border-emerald-400/20 bg-forest-950 p-1">
            <button
              type="button"
              onClick={() => setAudienceFilter("all")}
              className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                audienceFilter === "all"
                  ? "bg-emerald-500 text-forest-950"
                  : "text-emerald-200/70 hover:text-white"
              }`}
            >
              All Roles
            </button>
            {Object.entries(AUDIENCE_META).map(([key, meta]) => (
              <button
                key={key}
                type="button"
                onClick={() => setAudienceFilter(key)}
                className={`rounded-lg px-2.5 py-1 text-[11px] font-semibold transition ${
                  audienceFilter === key
                    ? "bg-cyan-500 text-forest-950"
                    : "text-emerald-200/70 hover:text-white"
                }`}
              >
                {meta.label.split(" ")[0]}
              </button>
            ))}
          </div>
        }
      >
        {filteredItems.length === 0 ? (
          <EmptyState
            icon={Sparkles}
            title="No active recommendations for this filter"
            description="Run an AI Risk Scan on the Overview or AI Early Warning page to generate tailored guidance."
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-4">
            {filteredItems.map((rec, idx) => {
              const meta = AUDIENCE_META[rec.target_audience] || AUDIENCE_META.community;
              const Icon = meta.icon;
              return (
                <div
                  key={rec.id || `${rec.title}-${idx}`}
                  className="rounded-2xl border border-emerald-400/15 bg-forest-950/80 p-5 flex flex-col justify-between gap-3.5 transition hover:border-emerald-400/35"
                >
                  <div>
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <span
                        className={`inline-flex items-center gap-1.5 text-xs font-semibold ${meta.accent}`}
                      >
                        <Icon className="h-4 w-4" />
                        {meta.label}
                      </span>
                      <span
                        className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold uppercase ${
                          rec.priority === "urgent"
                            ? "border-red-400/40 bg-red-500/15 text-red-200"
                            : rec.priority === "high"
                            ? "border-orange-400/40 bg-orange-500/15 text-orange-200"
                            : rec.priority === "moderate"
                            ? "border-amber-400/40 bg-amber-500/15 text-amber-200"
                            : "border-emerald-400/35 bg-emerald-500/15 text-emerald-200"
                        }`}
                      >
                        {rec.priority} priority
                      </span>
                    </div>
                    <h3 className="mt-3 text-sm font-bold text-white">{rec.title}</h3>
                    <p className="mt-1.5 text-xs text-emerald-100/85 leading-relaxed">
                      {rec.action_text}
                    </p>
                  </div>
                  <div className="border-t border-emerald-500/15 pt-2.5 text-[10px] text-emerald-200/60">
                    {rec.advisory_note}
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
