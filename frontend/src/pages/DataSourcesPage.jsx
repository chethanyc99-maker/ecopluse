import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  CloudSun,
  Database,
  Flame,
  KeyRound,
  Radio,
  RefreshCw,
  Route,
  ShieldCheck,
} from "lucide-react";
import { api } from "../api/client";
import {
  ErrorState,
  LoadingState,
  SectionCard,
} from "../components/StatusViews";
import { formatTimestamp } from "../utils/formatters";

function statusPill(status) {
  const s = String(status || "unknown").toLowerCase();
  if (s === "available" || s === "connected") {
    return {
      label: "Connected",
      classes: "border-[#18C995]/35 bg-[#18C995]/15 text-[#18C995]",
      icon: CheckCircle2,
    };
  }
  if (s === "simulated") {
    return {
      label: "Simulated Demo",
      classes: "border-[#F4B942]/35 bg-[#F4B942]/15 text-[#F4B942]",
      icon: Clock,
    };
  }
  if (s === "unconfigured") {
    return {
      label: "Unconfigured",
      classes: "border-sky-400/35 bg-sky-500/15 text-sky-300",
      icon: KeyRound,
    };
  }
  if (s === "outside_region" || s === "no_stations_nearby") {
    return {
      label: s === "outside_region" ? "Outside India" : "No Nearby Stations",
      classes: "border-[#91AAA0]/30 bg-[#0B1B17] text-[#91AAA0]",
      icon: Clock,
    };
  }
  if (s === "rate_limited") {
    return {
      label: "Rate Limited",
      classes: "border-[#F4B942]/40 bg-[#F4B942]/15 text-[#F4B942]",
      icon: AlertCircle,
    };
  }
  return {
    label: s === "auth_error" ? "Invalid Key" : "Error / Unavailable",
    classes: "border-[#F06464]/40 bg-[#F06464]/15 text-[#F06464]",
    icon: AlertCircle,
  };
}

export default function DataSourcesPage({
  location,
  mode = "live",
  scenario = "normal",
  refreshKey = 0,
}) {
  const [telemetry, setTelemetry] = useState(null);
  const [sysConfig, setSysConfig] = useState(null);
  const [firmsKeyStatus, setFirmsKeyStatus] = useState(null);
  const [loading, setLoading] = useState(true);
  const [checkingKey, setCheckingKey] = useState(false);
  const [error, setError] = useState(null);
  const abortRef = useRef(null);

  const loadAll = useCallback(
    async (forceRefresh = false) => {
      if (abortRef.current) abortRef.current.abort();
      const ctrl = new AbortController();
      abortRef.current = ctrl;
      setLoading(true);
      setError(null);
      try {
        const [telRes, cfgRes] = await Promise.all([
          api.getEnvironmentalData(
            {
              latitude: location.latitude,
              longitude: location.longitude,
              radius_km: location.radiusKm || 10,
              location: location.displayName || location.name,
              mode,
              scenario: mode === "demo" ? scenario : undefined,
              refresh: forceRefresh,
            },
            { signal: ctrl.signal }
          ),
          api.getSystemSettings({ signal: ctrl.signal }),
        ]);
        if (ctrl.signal.aborted) return;
        setTelemetry(telRes);
        setSysConfig(cfgRes);
      } catch (err) {
        if (err?.name === "AbortError" || ctrl.signal.aborted) return;
        setError(err.message || "Unable to poll upstream API diagnostics.");
      } finally {
        if (!ctrl.signal.aborted) setLoading(false);
      }
    },
    [
      location.latitude,
      location.longitude,
      location.radiusKm,
      location.displayName,
      location.name,
      mode,
      scenario,
    ]
  );

  const verifyFirmsKey = async () => {
    setCheckingKey(true);
    try {
      const res = await api.getFirmsKeyStatus();
      setFirmsKeyStatus(res);
    } catch (err) {
      setFirmsKeyStatus({
        status: "unavailable",
        valid: false,
        message: err.message || "Unable to contact NASA FIRMS mapkey_status endpoint.",
      });
    } finally {
      setCheckingKey(false);
    }
  };

  useEffect(() => {
    loadAll(false);
    return () => abortRef.current?.abort();
  }, [loadAll, refreshKey]);

  if (loading && !telemetry) {
    return <LoadingState message="Auditing Open-Meteo, OpenAQ, CPCB, and NASA FIRMS connectors..." />;
  }

  if (error && !telemetry) {
    return (
      <ErrorState
        title="Data Sources diagnostic failed"
        message={error}
        onRetry={() => loadAll(true)}
      />
    );
  }

  const weather = telemetry?.weather || {};
  const air = telemetry?.air_quality || {};
  const openaq = telemetry?.openaq || {};
  const cpcb = telemetry?.cpcb || {};
  const firms = telemetry?.firms || {};
  const quality = telemetry?.quality || {};
  const providersCfg = sysConfig?.providers || {};

  const openMeteoOk = weather.status === "available" || air.status === "available";
  const openMeteoStatus =
    mode === "demo"
      ? "simulated"
      : openMeteoOk
      ? "available"
      : weather.status || air.status || "unavailable";

  const sourceCards = [
    {
      id: "nasa_firms",
      name: "NASA FIRMS Satellite Fire API",
      subtitle: "Active thermal anomaly observations (VIIRS / MODIS NRT)",
      icon: Flame,
      status: firms.status,
      configured: providersCfg.nasa_firms?.configured,
      lastFetch: firms.fetched_at || telemetry?.fetched_at,
      lastError: firms.error || (firms.status === "unconfigured" ? firms.message : null),
      recordCount: (firms.detections || firms.fires || []).length,
      recordUnit: "thermal anomalies",
      freshness:
        firms.data_timestamp
          ? `Latest pass ${formatTimestamp(firms.data_timestamp)}`
          : quality.freshness?.label || "On demand",
      guidance:
        "Add NASA_FIRMS_MAP_KEY=<your_32_char_key> in backend/.env and restart FastAPI. Free keys available via NASA EARTHDATA FIRMS.",
      extraAction: (
        <button
          type="button"
          onClick={verifyFirmsKey}
          disabled={checkingKey}
          className="inline-flex items-center gap-1.5 rounded-xl border border-[#36BFC4]/35 bg-[#36BFC4]/15 px-3 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25 disabled:opacity-55"
        >
          <ShieldCheck className={`h-3.5 w-3.5 ${checkingKey ? "animate-pulse" : ""}`} />
          {checkingKey ? "Checking..." : "Test MAP_KEY Status"}
        </button>
      ),
    },
    {
      id: "openaq",
      name: "OpenAQ v3 Monitoring Network",
      subtitle: "Physical reference air-quality ground stations within <= 25 km",
      icon: Radio,
      status: openaq.status,
      configured: providersCfg.openaq_v3?.configured,
      lastFetch: telemetry?.fetched_at,
      lastError: openaq.error || (openaq.status === "unconfigured" ? openaq.message : null),
      recordCount: (openaq.stations || []).length,
      recordUnit: "stations matched",
      freshness:
        openaq.stations?.[0]?.measured_at
          ? `Latest reading ${formatTimestamp(openaq.stations[0].measured_at)}`
          : openaq.message || "No local reading",
      guidance:
        "Add OPENAQ_API_KEY=<your_openaq_key> in backend/.env for global physical monitor station discovery.",
    },
    {
      id: "cpcb",
      name: "CPCB India CAAQMS (data.gov.in)",
      subtitle: "Official Central Pollution Control Board station feed (India only)",
      icon: Database,
      status: cpcb.status,
      configured: providersCfg.cpcb_data_gov_in?.configured,
      lastFetch: telemetry?.fetched_at,
      lastError: cpcb.error || (cpcb.status === "unconfigured" ? cpcb.message : null),
      recordCount: (cpcb.stations || []).length,
      recordUnit: "CPCB stations",
      freshness:
        telemetry?.in_india === false
          ? "Outside CPCB India jurisdiction"
          : cpcb.stations?.[0]?.measured_at
          ? `Latest reading ${formatTimestamp(cpcb.stations[0].measured_at)}`
          : cpcb.message || "Standby",
      guidance:
        "Add DATA_GOV_IN_API_KEY=<your_ogd_key> in backend/.env. Used exclusively when target coordinates fall within India.",
    },
    {
      id: "open_meteo",
      name: "Open-Meteo Weather & CAMS AQ",
      subtitle: "Global meteorological telemetry, hourly forecasts, and CAMS air quality",
      icon: CloudSun,
      status: openMeteoStatus,
      configured: true,
      lastFetch: telemetry?.fetched_at,
      lastError: weather.error || air.error || null,
      recordCount:
        (weather.hourly_history?.length || 0) +
        (air.hourly_history?.length || 0) +
        (air.hourly_forecast?.length || 0),
      recordUnit: "hourly datapoints",
      freshness:
        weather.measured_at
          ? `Observed ${formatTimestamp(weather.measured_at)}`
          : quality.freshness?.label || "Unknown",
      guidance:
        "Open-Meteo endpoints require zero API credentials and operate worldwide across all latitudes and longitudes.",
    },
    {
      id: "travel_routing",
      name: providersCfg.travel_routing?.google_routes_configured
        ? "Google Routes API v2 (Travel Corridor)"
        : "OpenStreetMap OSRM + Optional Google Routes",
      subtitle: "Route geometry, alternatives, and transit/two-wheeler pathing for Travel Risk Checker",
      icon: Route,
      status: "available",
      configured: true,
      lastFetch: telemetry?.fetched_at,
      lastError: null,
      recordCount: providersCfg.travel_routing?.public_transport_supported ? 4 : 3,
      recordUnit: "travel modes ready",
      freshness: providersCfg.travel_routing?.google_routes_configured
        ? "Google Routes v2 Active"
        : "OSRM Open Road/Foot Active",
      guidance:
        "Add GOOGLE_ROUTES_API_KEY in backend/.env to enable Google Routes traffic-aware two-wheeler and Public Transport (Transit) routing; otherwise open OSM OSRM serves Driving, Motorcycle (road proxy), and Walking routes.",
    },
  ];

  return (
    <div className="space-y-6 animate-fade-in">
      <SectionCard
        title="External Environmental Data Sources"
        icon={Database}
        subtitle={`Live API connectivity & provenance for ${location.displayName || location.name} (${Number(location.latitude).toFixed(3)}°, ${Number(location.longitude).toFixed(3)}°) — All secrets stay strictly inside backend .env`}
        action={
          <button
            type="button"
            onClick={() => loadAll(true)}
            disabled={loading}
            className="inline-flex items-center gap-2 rounded-xl bg-[#18C995] hover:bg-[#15b586] px-4 py-2 text-xs font-bold text-[#071512] transition disabled:opacity-55"
          >
            <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
            Re-check All APIs
          </button>
        }
      >
        {firmsKeyStatus && (
          <div
            className={`mb-5 rounded-xl border px-4 py-3 text-xs flex flex-wrap items-center justify-between gap-2 ${
              firmsKeyStatus.valid
                ? "border-[#18C995]/35 bg-[#18C995]/10 text-[#18C995]"
                : "border-[#F4B942]/40 bg-[#F4B942]/10 text-[#F4B942]"
            }`}
          >
            <span>
              <strong>NASA FIRMS mapkey_status:</strong> {firmsKeyStatus.message}
            </span>
            {firmsKeyStatus.transaction_limit !== null && firmsKeyStatus.transaction_limit !== undefined && (
              <span className="font-mono">
                Quota: {firmsKeyStatus.current_transactions ?? 0} / {firmsKeyStatus.transaction_limit}
              </span>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
          {sourceCards.map((card) => {
            const Icon = card.icon;
            const pill = statusPill(card.status);
            const PillIcon = pill.icon;
            return (
              <div
                key={card.id}
                className="liquid-glass-subcard rounded-2xl p-5 space-y-4 border border-emerald-500/15"
              >
                <div className="flex flex-wrap items-start justify-between gap-3">
                  <div className="flex items-start gap-3">
                    <div className="rounded-xl border border-emerald-500/20 bg-[#10231E] p-2.5 text-[#18C995]">
                      <Icon className="h-5 w-5" />
                    </div>
                    <div>
                      <h3 className="text-sm font-bold text-[#E8F5EF]">{card.name}</h3>
                      <p className="text-xs text-[#91AAA0] mt-0.5">{card.subtitle}</p>
                    </div>
                  </div>
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-1 text-[11px] font-bold ${pill.classes}`}
                  >
                    <PillIcon className="h-3.5 w-3.5" />
                    {pill.label}
                  </span>
                </div>

                <div className="grid grid-cols-2 sm:grid-cols-3 gap-3 rounded-xl bg-[#071512]/70 border border-emerald-500/10 p-3 text-xs">
                  <div>
                    <div className="text-[11px] text-[#91AAA0]">Records Returned</div>
                    <div className="font-mono font-bold text-[#E8F5EF] mt-0.5">
                      {card.recordCount} {card.recordUnit}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-[#91AAA0]">Last Successful Fetch</div>
                    <div className="font-mono text-[#E8F5EF] mt-0.5">
                      {card.lastFetch ? formatTimestamp(card.lastFetch) : "—"}
                    </div>
                  </div>
                  <div>
                    <div className="text-[11px] text-[#91AAA0]">Data Freshness</div>
                    <div className="text-[#36BFC4] font-medium mt-0.5 truncate" title={card.freshness}>
                      {card.freshness}
                    </div>
                  </div>
                </div>

                {card.lastError && (
                  <div className="rounded-xl border border-[#F4B942]/30 bg-[#F4B942]/10 px-3 py-2 text-xs text-[#E8F5EF]">
                    <span className="font-semibold text-[#F4B942]">Notice / Error: </span>
                    {card.lastError}
                  </div>
                )}

                <div className="flex flex-wrap items-center justify-between gap-2 pt-1 text-xs text-[#91AAA0]">
                  <span className="flex-1 min-w-[200px] leading-relaxed">
                    <strong className="text-[#E8F5EF]">Setup:</strong> {card.guidance}
                  </span>
                  {card.extraAction}
                </div>
              </div>
            );
          })}
        </div>
      </SectionCard>
    </div>
  );
}
