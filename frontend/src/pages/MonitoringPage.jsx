import React, { useCallback, useEffect, useRef, useState } from "react";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  CloudFog,
  Flame,
  Globe,
  MapPin,
  Radio,
  RefreshCw,
  ShieldCheck,
  Thermometer,
} from "lucide-react";
import { api } from "../api/client";
import LiquidSwitch from "../components/LiquidSwitch";
import {
  EmptyState,
  ErrorState,
  LoadingState,
  SectionCard,
} from "../components/StatusViews";
import {
  formatObservationType,
  formatTimestamp,
  getAqiDescriptor,
  getCpcbDescriptor,
} from "../utils/formatters";

export default function MonitoringPage({ location, mode, scenario, refreshKey }) {
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);
  const [autoRefresh, setAutoRefresh] = useState(true);
  const [secondsLeft, setSecondsLeft] = useState(60);
  const [firmsOverride, setFirmsOverride] = useState(null);
  const [firmsLoading, setFirmsLoading] = useState(false);
  const [firmsError, setFirmsError] = useState(null);
  const [firmsDays, setFirmsDays] = useState(2);
  const [firmsSource, setFirmsSource] = useState("VIIRS_NOAA20_NRT");
  const [firmsExpandedRadius, setFirmsExpandedRadius] = useState(false);
  const [firmsKeyStatus, setFirmsKeyStatus] = useState(null);
  const [firmsStatusLoading, setFirmsStatusLoading] = useState(false);

  const telAbortRef = useRef(null);
  const firmsAbortRef = useRef(null);

  const activeRadiusKm = Number(location.radiusKm || 10);

  const refreshFirmsFeed = useCallback(
    async (
      days = firmsDays,
      forceRefresh = true,
      source = firmsSource,
      expanded = firmsExpandedRadius
    ) => {
      if (firmsAbortRef.current) firmsAbortRef.current.abort();
      const controller = new AbortController();
      firmsAbortRef.current = controller;
      setFirmsLoading(true);
      setFirmsError(null);
      try {
        const res = await api.getFirmsDetections(
          {
            latitude: location.latitude,
            longitude: location.longitude,
            radius_km: expanded ? 50 : activeRadiusKm,
            location: location.displayName || location.name,
            source,
            days,
            refresh: forceRefresh,
            mode,
            scenario: mode === "demo" ? scenario : undefined,
          },
          { signal: controller.signal }
        );
        if (controller.signal.aborted) return;
        setFirmsOverride(res);
      } catch (err) {
        if (err?.name === "AbortError" || controller.signal.aborted) return;
        setFirmsError(err.message);
      } finally {
        if (!controller.signal.aborted) setFirmsLoading(false);
      }
    },
    [
      activeRadiusKm,
      location.latitude,
      location.longitude,
      location.displayName,
      location.name,
      mode,
      scenario,
      firmsDays,
      firmsSource,
      firmsExpandedRadius,
    ]
  );

  const verifyFirmsKey = useCallback(async () => {
    setFirmsStatusLoading(true);
    try {
      const res = await api.getFirmsKeyStatus();
      setFirmsKeyStatus(res);
    } catch (err) {
      setFirmsKeyStatus({
        status: "unavailable",
        valid: false,
        message: err.message || "Failed to check NASA FIRMS MAP_KEY status.",
      });
    } finally {
      setFirmsStatusLoading(false);
    }
  }, []);

  const loadTelemetry = useCallback(
    async (forceRefresh = false) => {
      if (telAbortRef.current) telAbortRef.current.abort();
      const controller = new AbortController();
      telAbortRef.current = controller;
      setLoading(true);
      setError(null);
      setFirmsError(null);
      try {
        const res = await api.getEnvironmentalData(
          {
            lat: location.latitude,
            lon: location.longitude,
            radius_km: activeRadiusKm,
            location: location.displayName || location.name,
            mode,
            scenario: mode === "demo" ? scenario : undefined,
            refresh: forceRefresh,
          },
          { signal: controller.signal }
        );
        if (controller.signal.aborted) return;
        setData(res);
        setSecondsLeft(60);
      } catch (err) {
        if (err?.name === "AbortError" || controller.signal.aborted) return;
        setError(err.message);
      } finally {
        if (!controller.signal.aborted) setLoading(false);
      }
    },
    [
      activeRadiusKm,
      location.latitude,
      location.longitude,
      location.displayName,
      location.name,
      mode,
      scenario,
    ]
  );

  useEffect(() => {
    loadTelemetry(false);
    return () => {
      telAbortRef.current?.abort();
    };
  }, [loadTelemetry, refreshKey]);

  useEffect(() => {
    refreshFirmsFeed(firmsDays, false);
    return () => {
      firmsAbortRef.current?.abort();
    };
  }, [refreshFirmsFeed, firmsDays, refreshKey]);

  useEffect(() => {
    if (!autoRefresh) return undefined;
    const timer = setInterval(() => {
      setSecondsLeft((prev) => (prev <= 1 ? 0 : prev - 1));
    }, 1000);
    return () => clearInterval(timer);
  }, [autoRefresh]);

  useEffect(() => {
    if (autoRefresh && secondsLeft === 0) {
      loadTelemetry(true);
    }
  }, [autoRefresh, secondsLeft, loadTelemetry]);

  if (loading && !data) {
    return <LoadingState message="Polling Open-Meteo and OpenAQ environmental stations..." />;
  }
  if (error && !data) {
    return (
      <ErrorState
        title="Telemetry endpoint error"
        message={error}
        onRetry={() => loadTelemetry(true)}
      />
    );
  }
  if (!data) return null;

  const weather = data.weather || {};
  const air = data.air_quality || {};
  const openaq = data.openaq || {};
  const cpcb = data.cpcb || {};
  const firms = data.firms || {};
  const quality = data.quality || {};
  const cpcbNaqi = data.cpcb_naqi;
  const openaqStations = openaq.stations || [];
  const cpcbStations = cpcb.stations || [];
  const allStations = [...cpcbStations, ...openaqStations];
  const activeFirms = firmsOverride || firms;
  const fires = activeFirms.detections || activeFirms.fires || [];
  const firmsBbox = activeFirms.bbox;
  const cpcbDesc = getCpcbDescriptor(cpcbNaqi?.official_aqi ?? cpcbNaqi?.preliminary_sub_index_estimate);
  const obsBadge = formatObservationType(
    data.is_simulated ? "simulated_demo" : quality.primary_observation_type || "modeled_analysis"
  );

  const renderProviderStatus = (status) => {
    if (status === "available") {
      return (
        <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/20 border border-emerald-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-emerald-200">
          <span className="relative flex h-2 w-2">
            <span className="animate-ping absolute inline-flex h-full w-full rounded-full bg-emerald-400 opacity-75" />
            <span className="relative inline-flex rounded-full h-2 w-2 bg-emerald-400" />
          </span>
          LIVE API
        </span>
      );
    }
    if (status === "simulated") {
      return (
        <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 border border-amber-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-amber-200">
          SIMULATED (DEMO)
        </span>
      );
    }
    return (
      <span className="inline-flex items-center gap-1 rounded-full bg-red-500/15 border border-red-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-red-200">
        <AlertCircle className="h-3 w-3" />
        {String(status || "unavailable").toUpperCase()}
      </span>
    );
  };

  return (
    <div className="space-y-6 animate-fade-in">
      {/* Control Header */}
      <SectionCard
        title="Live Environmental Telemetry Streams"
        icon={Radio}
        subtitle={`Station target: ${data.location_name} (${data.latitude}, ${data.longitude}) • Real-time observations never substituted with simulated data`}
        action={
          <div className="flex flex-wrap items-center gap-2.5">
            <div className="liquid-glass-subcard inline-flex items-center gap-2.5 rounded-full px-3.5 py-1.5 text-xs text-emerald-100">
              <span>Auto-poll</span>
              <span className="font-mono text-cyan-300 w-7 text-center">
                {autoRefresh ? `${secondsLeft}s` : "Off"}
              </span>
              <LiquidSwitch
                ariaLabel="Toggle automatic telemetry polling"
                checked={autoRefresh}
                onChange={setAutoRefresh}
              />
            </div>
            <button
              type="button"
              onClick={() => loadTelemetry(true)}
              className="inline-flex items-center gap-1.5 rounded-xl bg-gradient-to-r from-emerald-500 to-cyan-500 px-3.5 py-1.5 text-xs font-bold text-forest-950 shadow-sm hover:brightness-110"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${loading ? "animate-spin" : ""}`} />
              Poll Now
            </button>
          </div>
        }
      >
        {quality.data_quality_score !== undefined && (
          <div className="mb-4 rounded-xl border border-emerald-400/20 bg-forest-950/75 px-4 py-3 text-xs space-y-2.5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="flex flex-wrap items-center gap-2.5">
                <span className={`rounded-full border px-2.5 py-0.5 text-[10px] font-bold ${obsBadge.badgeClass}`}>
                  {obsBadge.label}
                </span>
                <span className="text-emerald-100">
                  Data Quality Indicator (Heuristic):{" "}
                  <strong className="font-mono text-white">{quality.data_quality_score}/100</strong>{" "}
                  ({quality.quality_tier}, {quality.completeness_pct}% fields)
                </span>
              </div>
              <span
                className={`font-mono text-[11px] font-semibold ${
                  quality.freshness?.is_stale ? "text-red-300" : "text-emerald-300"
                }`}
              >
                {quality.freshness?.label || "Freshness Unknown"}
              </span>
            </div>
            {quality.dimensions && (
              <div className="grid grid-cols-2 sm:grid-cols-4 gap-2 border-t border-emerald-500/15 pt-2 text-[11px]">
                {Object.entries(quality.dimensions).map(([k, v]) => (
                  <div key={k} className="text-emerald-200/75">
                    <span className="uppercase text-[9px] text-emerald-300/60 block">
                      {k.replace(/_/g, " ")}
                    </span>
                    <span className="font-mono text-white">{String(v)}</span>
                  </div>
                ))}
              </div>
            )}
            {(quality.warnings || []).length > 0 && (
              <div className="rounded-lg border border-amber-400/25 bg-amber-500/10 px-3 py-1.5 text-[11px] text-amber-200">
                {quality.warnings.join(" • ")}
              </div>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 md:grid-cols-2 xl:grid-cols-5 gap-4 text-xs">
          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-white">Open-Meteo Weather</span>
              {renderProviderStatus(weather.status)}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-1">
              <span className="text-emerald-200/65 text-[11px]">
                {weather.provider || "Open-Meteo Forecast API"}
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 text-[9px] font-semibold ${
                  formatObservationType(weather.observation_type || "modeled_analysis").badgeClass
                }`}
              >
                {formatObservationType(weather.observation_type || "modeled_analysis").label}
              </span>
            </div>
            <div className="flex items-center gap-1.5 font-mono text-[11px] text-cyan-300">
              <Clock className="h-3.5 w-3.5" />
              {formatTimestamp(weather.measured_at)}
            </div>
            {weather.error && <p className="text-[11px] text-red-300">{weather.error}</p>}
          </div>

          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-white">Open-Meteo AQ</span>
              {renderProviderStatus(air.status)}
            </div>
            <div className="flex flex-wrap items-center justify-between gap-1">
              <span className="text-emerald-200/65 text-[11px]">
                {air.provider || "Open-Meteo Air Quality"}
              </span>
              <span
                className={`rounded-full border px-2 py-0.5 text-[9px] font-semibold ${
                  formatObservationType(air.observation_type || "modeled_analysis").badgeClass
                }`}
              >
                {formatObservationType(air.observation_type || "modeled_analysis").label}
              </span>
            </div>
            <div className="flex items-center gap-1.5 font-mono text-[11px] text-cyan-300">
              <Clock className="h-3.5 w-3.5" />
              {formatTimestamp(air.measured_at)}
            </div>
            {air.error && <p className="text-[11px] text-red-300">{air.error}</p>}
          </div>

          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-white">OpenAQ v3</span>
              {renderProviderStatus(openaq.status)}
            </div>
            <span
              className={`inline-block rounded-full border px-2 py-0.5 text-[9px] font-semibold ${
                formatObservationType(openaq.observation_type || "station_observation").badgeClass
              }`}
            >
              {formatObservationType(openaq.observation_type || "station_observation").label}
            </span>
            <p className="text-[11px] text-emerald-200/70 leading-relaxed">
              {openaq.message || openaq.error || "Ground monitor feed status."}
            </p>
          </div>

          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-white">CPCB (India)</span>
              {renderProviderStatus(cpcb.status)}
            </div>
            <span
              className={`inline-block rounded-full border px-2 py-0.5 text-[9px] font-semibold ${
                formatObservationType(cpcb.observation_type || "station_observation").badgeClass
              }`}
            >
              {formatObservationType(cpcb.observation_type || "station_observation").label}
            </span>
            <p className="text-[11px] text-emerald-200/70 leading-relaxed">
              {cpcb.message || cpcb.error || "CPCB CAAQMS data.gov.in status."}
            </p>
          </div>

          <div className="rounded-xl border border-emerald-400/15 bg-forest-950/75 p-4 space-y-2.5">
            <div className="flex items-center justify-between gap-2">
              <span className="font-semibold text-white">NASA FIRMS</span>
              {renderProviderStatus(firms.status)}
            </div>
            <span
              className={`inline-block rounded-full border px-2 py-0.5 text-[9px] font-semibold ${
                formatObservationType(firms.observation_type || "satellite_detection").badgeClass
              }`}
            >
              {formatObservationType(firms.observation_type || "satellite_detection").label}
            </span>
            <p className="text-[11px] text-emerald-200/70 leading-relaxed">
              {firms.message || firms.error || "Satellite thermal anomaly feed."}
            </p>
          </div>
        </div>
      </SectionCard>

      {/* Live Parameter Breakdown */}
      <div className="grid grid-cols-1 lg:grid-cols-2 gap-5">
        <SectionCard
          title="Meteorological Observations"
          icon={Thermometer}
          subtitle="Ambient temperature, apparent heat stress, humidity, and wind dispersion"
        >
          {weather.current ? (
            <div className="grid grid-cols-2 gap-3.5">
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  Ambient Temperature
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-white tabular-nums">
                  {weather.current.temperature_c ?? "—"}{" "}
                  <span className="text-xs font-medium text-emerald-300">
                    {weather.units?.temperature || "°C"}
                  </span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  Apparent Heat Index
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-white tabular-nums">
                  {weather.current.apparent_temp_c ?? "—"}{" "}
                  <span className="text-xs font-medium text-emerald-300">
                    {weather.units?.temperature || "°C"}
                  </span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  Relative Humidity
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-cyan-300 tabular-nums">
                  {weather.current.humidity_pct ?? "—"}{" "}
                  <span className="text-xs font-medium">{weather.units?.humidity || "%"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  10m Wind Speed & Dir
                </div>
                <div className="mt-1.5 font-mono text-xl font-bold text-emerald-300 tabular-nums">
                  {weather.current.wind_speed_kmh ?? "—"}{" "}
                  <span className="text-xs font-medium">{weather.units?.wind_speed || "km/h"}</span>
                </div>
                <div className="mt-0.5 text-[10px] font-mono text-cyan-200">
                  {weather.current.wind_direction_cardinal || "—"} (
                  {weather.current.wind_direction_deg ?? "—"}°)
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  24h Rain Observed
                </div>
                <div className="mt-1.5 font-mono text-xl font-bold text-sky-300 tabular-nums">
                  {weather.current.precip_24h_mm ?? weather.current.precipitation_mm ?? "—"}{" "}
                  <span className="text-xs font-medium">{weather.units?.precipitation || "mm"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  24h Rain Forecast
                </div>
                <div className="mt-1.5 font-mono text-xl font-bold text-cyan-200 tabular-nums">
                  {weather.current.forecast_precip_24h_mm ?? "—"}{" "}
                  <span className="text-xs font-medium">{weather.units?.precipitation || "mm"}</span>
                </div>
              </div>
            </div>
          ) : (
            <EmptyState
              icon={Globe}
              title="Weather feed unavailable"
              description="Open-Meteo weather telemetry could not be retrieved."
            />
          )}
        </SectionCard>

        <SectionCard
          title="Particulate & Gas Observations"
          icon={CloudFog}
          subtitle="Criteria pollutants with standard CPCB units and AQI scales"
        >
          {air.current ? (
            <div>
            <div className="grid grid-cols-2 gap-3.5">
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="flex items-center justify-between">
                  <span className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                    US Air Quality Index
                  </span>
                  <span
                    className={`text-[10px] font-semibold ${
                      getAqiDescriptor(air.current.us_aqi).colorClass
                    }`}
                  >
                    {getAqiDescriptor(air.current.us_aqi).label}
                  </span>
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-white tabular-nums">
                  {air.current.us_aqi ?? "—"}{" "}
                  <span className="text-xs text-emerald-300">US AQI</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  European AQI
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-cyan-300 tabular-nums">
                  {air.current.european_aqi ?? "—"} <span className="text-xs">EAQI</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  PM2.5 Concentration
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-emerald-300 tabular-nums">
                  {air.current.pm25 ?? "—"}{" "}
                  <span className="text-xs">{air.units?.pm25 || "µg/m³"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-4">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  PM10 Concentration
                </div>
                <div className="mt-1.5 font-mono text-2xl font-bold text-emerald-300 tabular-nums">
                  {air.current.pm10 ?? "—"}{" "}
                  <span className="text-xs">{air.units?.pm10 || "µg/m³"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">NO₂</div>
                <div className="mt-1 font-mono text-lg font-bold text-white tabular-nums">
                  {air.current.no2 ?? "—"}{" "}
                  <span className="text-[11px] text-emerald-300">{air.units?.no2 || "µg/m³"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">SO₂</div>
                <div className="mt-1 font-mono text-lg font-bold text-white tabular-nums">
                  {air.current.so2 ?? "—"}{" "}
                  <span className="text-[11px] text-emerald-300">{air.units?.so2 || "µg/m³"}</span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  CO (8h basis)
                </div>
                <div className="mt-1 font-mono text-lg font-bold text-white tabular-nums">
                  {air.current.co_mg_m3 ?? "—"}{" "}
                  <span className="text-[11px] text-emerald-300">
                    {air.units?.co || "mg/m³"}
                  </span>
                </div>
              </div>
              <div className="rounded-xl border border-emerald-400/15 bg-forest-950/65 p-3.5">
                <div className="text-[11px] uppercase tracking-wider text-emerald-200/60">
                  Ozone (O₃)
                </div>
                <div className="mt-1 font-mono text-lg font-bold text-white tabular-nums">
                  {air.current.o3 ?? "—"}{" "}
                  <span className="text-[11px] text-emerald-300">{air.units?.o3 || "µg/m³"}</span>
                </div>
              </div>
            </div>
            {cpcbNaqi && (
              <div className="mt-3.5 rounded-xl border border-emerald-400/15 bg-forest-950/75 p-3 text-xs">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <span className="font-semibold text-white">
                    CPCB NAQI Evaluation:{" "}
                    <span className={`font-mono ${cpcbDesc.colorClass}`}>
                      {cpcbNaqi.official_aqi_available
                        ? `${cpcbNaqi.official_aqi} (${cpcbNaqi.category})`
                        : `Not Issued (Preliminary est: ${
                            cpcbNaqi.preliminary_sub_index_estimate ?? "N/A"
                          })`}
                    </span>
                  </span>
                  <span className="text-[10px] text-emerald-200/70">
                    {cpcbNaqi.source_label}
                  </span>
                </div>
                <p className="mt-1 text-[11px] text-emerald-200/75">
                  {cpcbNaqi.calculation_explanation}
                </p>
              </div>
            )}
          </div>
          ) : (
            <EmptyState
              icon={Radio}
              title="Air quality feed unavailable"
              description="Open-Meteo air quality telemetry could not be retrieved."
            />
          )}
        </SectionCard>
      </div>

      {/* Ground Stations Table (CPCB India + OpenAQ v3) */}
      <SectionCard
        title="Ground Monitoring Stations (CPCB & OpenAQ v3)"
        icon={MapPin}
        subtitle="Physical sensor coordinates, provenance type, measurement units, and timestamps"
      >
        {allStations.length === 0 ? (
          <EmptyState
            icon={MapPin}
            title="No physical ground stations returned"
            description={
              openaq.message ||
              cpcb.message ||
              "Configure OPENAQ_API_KEY and/or DATA_GOV_IN_API_KEY in backend/.env. EcoPulse never fabricates station readings."
            }
          />
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-xs">
              <thead>
                <tr className="border-b border-emerald-500/20 text-emerald-300/80 uppercase text-[10px] tracking-wider">
                  <th className="py-3 pr-4">Station & Provenance</th>
                  <th className="py-3 pr-4">Coordinates</th>
                  <th className="py-3 pr-4">Distance</th>
                  <th className="py-3 pr-4">PM2.5 (µg/m³)</th>
                  <th className="py-3 pr-4">PM10 (µg/m³)</th>
                  <th className="py-3 pr-4">AQI</th>
                  <th className="py-3">Last Updated</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-emerald-500/10">
                {allStations.map((st, idx) => {
                  const stAqi = st.cpcb_aqi ?? st.us_aqi ?? st.aqi;
                  const desc =
                    st.cpcb_aqi !== null && st.cpcb_aqi !== undefined
                      ? getCpcbDescriptor(st.cpcb_aqi)
                      : getAqiDescriptor(stAqi);
                  const badge = formatObservationType(st.observation_type || "station_observation");
                  return (
                    <tr
                      key={`${st.external_id || st.name}-${idx}`}
                      className="transition hover:bg-forest-850/70"
                    >
                      <td className="py-3.5 pr-4 font-semibold text-white">
                        <div className="flex flex-wrap items-center gap-2">
                          <CheckCircle2 className="h-3.5 w-3.5 text-emerald-400 shrink-0" />
                          <span>{st.name}</span>
                          <span className={`rounded-full border px-2 py-0.5 text-[9px] ${badge.badgeClass}`}>
                            {badge.label}
                          </span>
                        </div>
                        <div className="mt-0.5 pl-5 text-[11px] font-normal text-emerald-200/55">
                          {st.provider_name || st.source}
                        </div>
                      </td>
                      <td className="py-3.5 pr-4 font-mono text-emerald-200/80">
                        {st.latitude?.toFixed(4)}, {st.longitude?.toFixed(4)}
                      </td>
                      <td className="py-3.5 pr-4">
                        <span className="rounded-md bg-forest-950 border border-emerald-500/20 px-2 py-0.5 font-mono text-[11px]">
                          {st.distance_km ?? "—"} km
                        </span>
                      </td>
                      <td className="py-3.5 pr-4 font-mono text-cyan-300 tabular-nums">
                        {st.pm25 ?? "—"}
                      </td>
                      <td className="py-3.5 pr-4 font-mono text-emerald-300 tabular-nums">
                        {st.pm10 ?? "—"}
                      </td>
                      <td className="py-3.5 pr-4">
                        <span className={`font-mono font-bold ${desc.colorClass}`}>
                          {stAqi ?? "—"}
                        </span>
                        {st.cpcb_aqi !== null && st.cpcb_aqi !== undefined && (
                          <span className="ml-1 text-[10px] text-emerald-200/60">CPCB</span>
                        )}
                      </td>
                      <td className="py-3.5 font-mono text-emerald-200/65">
                        {formatTimestamp(st.measured_at)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        )}
      </SectionCard>

      {/* NASA FIRMS Satellite Thermal Detections */}
      <SectionCard
        title="NASA FIRMS Thermal Anomaly Detections"
        icon={Flame}
        subtitle={`Satellite infrared observations (${activeFirms.source || "VIIRS_NOAA20_NRT"}) for ${location.name} bounding box • NASA satellite thermal anomaly observations, not confirmed fires`}
        action={
          <div className="flex flex-wrap items-center gap-2">
            <select
              aria-label="FIRMS satellite source"
              value={firmsSource}
              onChange={(e) => {
                const nextSrc = e.target.value;
                setFirmsSource(nextSrc);
                refreshFirmsFeed(firmsDays, true, nextSrc, firmsExpandedRadius);
              }}
              className="rounded-xl border border-emerald-400/25 bg-forest-950/90 px-2.5 py-1.5 text-xs text-emerald-100 focus:outline-none focus:border-emerald-400"
            >
              <option value="VIIRS_NOAA20_NRT">VIIRS_NOAA20_NRT</option>
              <option value="VIIRS_NOAA21_NRT">VIIRS_NOAA21_NRT</option>
              <option value="VIIRS_SNPP_NRT">VIIRS_SNPP_NRT</option>
              <option value="MODIS_NRT">MODIS_NRT</option>
            </select>
            <button
              type="button"
              onClick={() => {
                const nextExp = !firmsExpandedRadius;
                setFirmsExpandedRadius(nextExp);
                refreshFirmsFeed(firmsDays, true, firmsSource, nextExp);
              }}
              className={`rounded-xl border px-2.5 py-1.5 text-xs font-semibold transition ${
                firmsExpandedRadius
                  ? "border-cyan-400/45 bg-cyan-500/20 text-cyan-100"
                  : "border-emerald-400/25 bg-forest-950/90 text-emerald-200 hover:border-emerald-400/40"
              }`}
            >
              {firmsExpandedRadius ? "50 km Radius Box" : `${activeRadiusKm} km Target Box`}
            </button>
            <select
              aria-label="FIRMS lookback days"
              value={firmsDays}
              onChange={(e) => {
                const nextDays = Number(e.target.value);
                setFirmsDays(nextDays);
                refreshFirmsFeed(nextDays, true, firmsSource, firmsExpandedRadius);
              }}
              className="rounded-xl border border-emerald-400/25 bg-forest-950/90 px-2.5 py-1.5 text-xs text-emerald-100 focus:outline-none focus:border-emerald-400"
            >
              <option value={1}>Last 24h</option>
              <option value={2}>Last 48h (2d)</option>
              <option value={3}>Last 72h</option>
              <option value={5}>Last 5 days</option>
            </select>
            <button
              type="button"
              onClick={verifyFirmsKey}
              disabled={firmsStatusLoading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-cyan-400/35 bg-cyan-500/10 hover:bg-cyan-500/20 px-3 py-1.5 text-xs font-semibold text-cyan-200 transition disabled:opacity-50"
            >
              <ShieldCheck className={`h-3.5 w-3.5 ${firmsStatusLoading ? "animate-pulse" : ""}`} />
              {firmsStatusLoading ? "Checking Key..." : "Verify MAP_KEY"}
            </button>
            <button
              type="button"
              onClick={() => refreshFirmsFeed(firmsDays, true, firmsSource, firmsExpandedRadius)}
              disabled={firmsLoading}
              className="inline-flex items-center gap-1.5 rounded-xl border border-orange-400/35 bg-orange-500/15 hover:bg-orange-500/25 px-3 py-1.5 text-xs font-semibold text-orange-100 transition disabled:opacity-50"
            >
              <RefreshCw className={`h-3.5 w-3.5 ${firmsLoading ? "animate-spin" : ""}`} />
              {firmsLoading ? "Checking FIRMS..." : "Refresh FIRMS"}
            </button>
            {activeFirms.status === "available" ? (
              <span className="inline-flex items-center gap-1.5 rounded-full bg-emerald-500/20 border border-emerald-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-emerald-200">
                <CheckCircle2 className="h-3 w-3" />
                CONNECTED ({fires.length} HITS{activeFirms.cached ? " • CACHED" : ""})
              </span>
            ) : activeFirms.status === "simulated" ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-amber-500/20 border border-amber-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-amber-200">
                SIMULATED (DEMO)
              </span>
            ) : activeFirms.status === "unconfigured" ? (
              <span className="inline-flex items-center gap-1 rounded-full bg-sky-500/15 border border-sky-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-sky-200">
                KEY REQUIRED
              </span>
            ) : (
              <span className="inline-flex items-center gap-1 rounded-full bg-red-500/15 border border-red-400/35 px-2.5 py-0.5 text-[10px] font-bold tracking-wider text-red-200">
                <AlertCircle className="h-3 w-3" />
                {activeFirms.status === "auth_error"
                  ? "INVALID MAP_KEY"
                  : activeFirms.status === "rate_limited"
                  ? "RATE LIMITED"
                  : "UNAVAILABLE"}
              </span>
            )}
          </div>
        }
      >
        <div className="mb-4 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-emerald-500/15 bg-forest-950/70 px-3.5 py-2.5 text-[11px] text-emerald-200/80">
          <div className="flex flex-wrap items-center gap-3">
            <span>
              Region: <strong className="text-white">{location.name}</strong>
            </span>
            {firmsBbox && (
              <span className="font-mono text-cyan-300/90">
                BBox: [{firmsBbox.west}, {firmsBbox.south}, {firmsBbox.east}, {firmsBbox.north}]
              </span>
            )}
            <span className="font-mono text-emerald-200/65">
              Source: {activeFirms.provider || "NASA FIRMS"} ({activeFirms.day_range || firmsDays}d)
            </span>
          </div>
          <span className="text-[10px] text-amber-200/85 font-medium">
            {activeFirms.limitations ||
              "NASA satellite thermal anomaly observations only — NOT confirmed fires or waste burning."}
          </span>
        </div>

        {firmsKeyStatus && (
          <div
            className={`mb-4 rounded-xl border px-3.5 py-2.5 text-xs flex flex-wrap items-center justify-between gap-2 ${
              firmsKeyStatus.valid
                ? "border-emerald-400/30 bg-emerald-500/10 text-emerald-200"
                : "border-amber-400/30 bg-amber-500/10 text-amber-200"
            }`}
          >
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-4 w-4 shrink-0" />
              <span>
                <strong>NASA FIRMS mapkey_status:</strong> {firmsKeyStatus.message}
              </span>
            </div>
            {firmsKeyStatus.transaction_limit !== null && firmsKeyStatus.transaction_limit !== undefined && (
              <span className="font-mono text-[11px]">
                Transactions: {firmsKeyStatus.current_transactions ?? 0} / {firmsKeyStatus.transaction_limit}
                {firmsKeyStatus.transaction_interval ? ` (${firmsKeyStatus.transaction_interval})` : ""}
              </span>
            )}
          </div>
        )}

        {firmsLoading ? (
          <div className="flex items-center justify-center gap-3 rounded-xl border border-emerald-500/15 bg-forest-950/60 py-8 text-xs text-emerald-200">
            <RefreshCw className="h-4 w-4 animate-spin text-cyan-400" />
            Querying NASA FIRMS area endpoint for {location.name}...
          </div>
        ) : firmsError || ["auth_error", "rate_limited", "unavailable"].includes(activeFirms.status) ? (
          <div className="rounded-xl border border-red-400/30 bg-red-500/10 p-4 text-xs space-y-1.5">
            <div className="flex items-center gap-2 font-semibold text-red-200">
              <AlertCircle className="h-4 w-4 text-red-300" />
              {activeFirms.status === "auth_error"
                ? "NASA FIRMS Rejected API Key (Invalid MAP_KEY)"
                : activeFirms.status === "rate_limited"
                ? "NASA FIRMS Rate Limit Reached"
                : "NASA FIRMS Connection Error"}
            </div>
            <p className="text-red-100/85">
              {firmsError || activeFirms.message || "Unable to retrieve NASA FIRMS fire detections."}
            </p>
            {activeFirms.error && (
              <p className="font-mono text-[11px] text-red-200/75">
                Detail: {activeFirms.error}
              </p>
            )}
          </div>
        ) : activeFirms.status === "unconfigured" ? (
          <div className="rounded-xl border border-sky-400/30 bg-sky-500/10 p-4 text-xs space-y-2">
            <div className="flex items-center gap-2 font-semibold text-sky-200">
              <Flame className="h-4 w-4 text-sky-300" />
              NASA FIRMS MAP_KEY Not Configured (No Fake Detections Shown)
            </div>
            <p className="text-sky-100/85">
              {activeFirms.message ||
                "Configure NASA_FIRMS_MAP_KEY in your backend .env file to enable live satellite thermal detections."}
            </p>
            <div className="whitespace-pre-line rounded-lg border border-sky-400/20 bg-forest-950/80 px-3 py-2 font-mono text-[11px] text-emerald-200/85">
              1. Copy backend/.env.example to backend/.env{"\n"}
              2. Paste your FIRMS key: NASA_FIRMS_MAP_KEY=your_32_char_key{"\n"}
              3. Restart the FastAPI backend and click "Test / Refresh FIRMS"
            </div>
          </div>
        ) : fires.length === 0 ? (
          <EmptyState
            icon={Flame}
            title="No Satellite Thermal Anomalies Returned"
            description="No satellite thermal anomalies detected in the selected area and period."
          />
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 lg:grid-cols-3 gap-3 text-xs">
            {fires.map((fire) => {
              const badge = formatObservationType(fire.observation_type || "satellite_detection");
              return (
                <div
                  key={fire.id}
                  className="rounded-xl border border-orange-400/25 bg-forest-950/75 p-3.5 space-y-2"
                >
                  <div className="flex items-center justify-between gap-2">
                    <span className="font-semibold text-orange-200">
                      Satellite: {fire.satellite} ({fire.instrument || "VIIRS"})
                    </span>
                    <span className={`rounded-full border px-2 py-0.5 text-[9px] ${badge.badgeClass}`}>
                      {badge.label}
                    </span>
                  </div>
                  <div className="font-mono text-[11px] text-emerald-200/85">
                    Lat: {fire.latitude?.toFixed(4)} • Lon: {fire.longitude?.toFixed(4)} •{" "}
                    {fire.distance_km ?? "—"} km
                  </div>
                  <div className="grid grid-cols-2 gap-1.5 text-[11px] text-orange-100/85">
                    <span>
                      FRP:{" "}
                      <strong className="font-mono">
                        {(fire.frp ?? fire.frp_mw) !== null && (fire.frp ?? fire.frp_mw) !== undefined
                          ? `${fire.frp ?? fire.frp_mw} MW`
                          : "N/A"}
                      </strong>
                    </span>
                    <span>
                      Confidence:{" "}
                      <strong className="uppercase font-mono">
                        {fire.confidence_label || fire.confidence || "N/A"}
                      </strong>
                    </span>
                    <span>
                      Brightness:{" "}
                      <strong className="font-mono">
                        {fire.bright_ti4_k !== null && fire.bright_ti4_k !== undefined
                          ? `${fire.bright_ti4_k} K`
                          : "N/A"}
                      </strong>
                    </span>
                    <span>
                      Pass:{" "}
                      <strong className="font-mono">
                        {fire.daynight === "D" ? "Day (D)" : fire.daynight === "N" ? "Night (N)" : "N/A"}
                      </strong>
                    </span>
                  </div>
                  <div className="text-[10px] font-mono text-emerald-200/65">
                    Acquired:{" "}
                    {fire.acq_date && (fire.acq_time_utc || fire.acq_time)
                      ? `${fire.acq_date} ${fire.acq_time_utc || fire.acq_time} UTC`
                      : formatTimestamp(fire.acquired_at || fire.detected_at)}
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
