import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import Layout from "./components/Layout";
import LiquidGlassDefs from "./components/LiquidGlassDefs";
import { ToastBanner } from "./components/StatusViews";
import AiWarningPage from "./pages/AiWarningPage";
import AlertsPage from "./pages/AlertsPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import AssistantPage from "./pages/AssistantPage";
import DataSourcesPage from "./pages/DataSourcesPage";
import MonitoringPage from "./pages/MonitoringPage";
import OverviewPage from "./pages/OverviewPage";
import PredictiveRiskPage from "./pages/PredictiveRiskPage";
import RecommendationsPage from "./pages/RecommendationsPage";
import ReportingPage from "./pages/ReportingPage";
import RiskMapPage from "./pages/RiskMapPage";
import SettingsPage from "./pages/SettingsPage";
import TravelRiskPage from "./pages/TravelRiskPage";
import { createLocationState, PRESET_LOCATIONS } from "./utils/formatters";
import {
  deliverBrowserNotificationForAlert,
  registerNotificationServiceWorker,
} from "./utils/notifications";

class TabErrorBoundary extends React.Component {
  constructor(props) {
    super(props);
    this.state = { error: null };
  }

  static getDerivedStateFromError(error) {
    return { error };
  }

  componentDidCatch(error, info) {
    console.error("EcoPulse tab render error:", error, info);
  }

  render() {
    if (this.state.error) {
      return (
        <div className="liquid-glass-card rounded-2xl border border-[#F06464]/45 p-6 space-y-3">
          <div className="text-sm font-bold text-[#F06464]">
            Section failed to render cleanly
          </div>
          <p className="text-xs font-mono text-[#E8F5EF]/90 break-words">
            {this.state.error?.message || "Unexpected rendering error."}
          </p>
          <div className="flex flex-wrap gap-2">
            <button
              type="button"
              onClick={() => this.setState({ error: null })}
              className="rounded-xl border border-[#36BFC4]/40 bg-[#36BFC4]/15 px-3.5 py-1.5 text-xs font-semibold text-[#36BFC4] hover:bg-[#36BFC4]/25"
            >
              Retry Section
            </button>
            {this.props.onResetToOverview && (
              <button
                type="button"
                onClick={() => {
                  this.setState({ error: null });
                  this.props.onResetToOverview();
                }}
                className="rounded-xl bg-[#18C995] px-3.5 py-1.5 text-xs font-bold text-[#071512]"
              >
                Return to Overview
              </button>
            )}
          </div>
        </div>
      );
    }
    return this.props.children;
  }
}

const DEFAULT_DEMO_SCENARIOS = [
  {
    id: "normal",
    name: "Normal Environmental Conditions",
    badge: "Baseline Safe",
    description: "Stable dispersion, low particulate load, moderate temperature.",
  },
  {
    id: "pollution_spike",
    name: "Sudden Pollution Spike",
    badge: "PM2.5 Surge",
    description: "Abrupt PM2.5 and NO2 spike triggering CPCB warnings and ML outlier detection.",
  },
  {
    id: "extreme_heat",
    name: "Extreme Heat Stress Scenario",
    badge: "Heat Emergency",
    description: "Severe thermal anomaly (43.4°C ambient) with elevated ozone.",
  },
  {
    id: "fire_hotspot_observation",
    name: "Nearby Satellite Fire Hotspot Detection",
    badge: "Fire Hotspot",
    description: "Simulated NASA FIRMS VIIRS thermal hotspots combined with smoke haze.",
  },
  {
    id: "waste_burning",
    name: "Localized Waste-Burning & Fire Smoke",
    badge: "Fire & Smoke",
    description: "Verified waste-burning report with elevated CO and PM2.5 smoke plume.",
  },
  {
    id: "high_risk_alert",
    name: "Compound Multi-Hazard & Flood Risk",
    badge: "Critical Multi-Hazard",
    description: "Compound severe haze, thermal stress, fires, and drainage flooding.",
  },
  {
    id: "stale_or_unavailable",
    name: "Data Source Unavailable / Stale Feed",
    badge: "Stale / Offline",
    description: "Simulates offline/stale sensors where official CPCB AQI is withheld.",
  },
];

export default function App() {
  const [activeTab, setActiveTab] = useState(() => {
    try {
      const qs = new URLSearchParams(window.location.search);
      const t = qs.get("tab");
      return t || "overview";
    } catch {
      return "overview";
    }
  });
  const [deferredInstallPrompt, setDeferredInstallPrompt] = useState(null);
  const [location, setLocation] = useState(() =>
    createLocationState({
      ...PRESET_LOCATIONS[0],
      source: "manual_search",
      radiusKm: 10,
    })
  );
  const [mapPickActive, setMapPickActive] = useState(false);
  const [mode, setMode] = useState("live");
  const [scenario, setScenario] = useState("pollution_spike");
  const [scenarios, setScenarios] = useState(DEFAULT_DEMO_SCENARIOS);
  const [switchingMode, setSwitchingMode] = useState(false);

  const [apiHealth, setApiHealth] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [loadingDash, setLoadingDash] = useState(true);
  const [dashError, setDashError] = useState(null);
  const [scanningAi, setScanningAi] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [toast, setToast] = useState(null);
  const [notificationsData, setNotificationsData] = useState({ unread_count: 0, notifications: [] });
  const [selectedNotificationAlert, setSelectedNotificationAlert] = useState(null);
  const [preferences, setPreferences] = useState(() => {
    try {
      const saved = localStorage.getItem("ecopulse_prefs");
      if (saved) {
        return {
          theme: "dark",
          basemapStyle: "dark",
          enableClustering: true,
          showUncertainAlerts: true,
          ...JSON.parse(saved),
        };
      }
    } catch {
      // ignore storage failure
    }
    return {
      theme: "dark",
      basemapStyle: "dark",
      enableClustering: true,
      showUncertainAlerts: true,
    };
  });
  const theme = preferences.theme === "light" ? "light" : "dark";
  const toastTimerRef = useRef(null);
  const forceNextDashRef = useRef(false);
  const dashReqIdRef = useRef(0);
  const dashAbortRef = useRef(null);
  const modeSwitchSeqRef = useRef(0);

  useEffect(() => {
    const root = document.documentElement;
    root.classList.toggle("dark", theme === "dark");
    root.classList.toggle("light", theme === "light");
  }, [theme]);

  const updatePreferences = useCallback((patch) => {
    setPreferences((prev) => {
      const next = { ...prev, ...patch };
      try {
        localStorage.setItem("ecopulse_prefs", JSON.stringify(next));
      } catch {
        // ignore storage failure
      }
      return next;
    });
  }, []);

  const handleChangeTheme = useCallback(
    (nextTheme) => {
      const normalized = nextTheme === "light" ? "light" : "dark";
      updatePreferences({
        theme: normalized,
        basemapStyle: normalized === "light" ? "standard" : "dark",
      });
    },
    [updatePreferences]
  );

  const notify = useCallback((message, type = "success") => {
    if (toastTimerRef.current) {
      clearTimeout(toastTimerRef.current);
    }
    setToast({ message, type });
    toastTimerRef.current = setTimeout(() => {
      setToast(null);
    }, 4500);
  }, []);

  const loadHealthAndScenarios = useCallback(async () => {
    try {
      const [healthRes, scRes] = await Promise.all([
        api.getHealth(),
        api.getDemoScenarios(),
      ]);
      setApiHealth(healthRes);
      if (Array.isArray(scRes?.scenarios) && scRes.scenarios.length > 0) {
        setScenarios(scRes.scenarios);
      }
    } catch {
      // Handled smoothly in UI badges and fallback scenario list
    }
  }, []);

  const handleSelectLocation = useCallback((nextLoc) => {
    setMapPickActive(false);
    setLocation((prev) =>
      createLocationState({
        ...nextLoc,
        radiusKm: nextLoc?.radiusKm ?? prev.radiusKm ?? 10,
      })
    );
    setRefreshKey((k) => k + 1);
  }, []);

  const handleChangeRadius = useCallback((nextRadiusKm) => {
    const parsed = Number(nextRadiusKm);
    if (!Number.isFinite(parsed) || parsed < 1 || parsed > 250) return;
    setLocation((prev) =>
      createLocationState({
        ...prev,
        radiusKm: parsed,
      })
    );
    setRefreshKey((k) => k + 1);
  }, []);

  const handleStartMapSelection = useCallback(() => {
    setMapPickActive(true);
    setActiveTab("map");
    notify("Click any point on the interactive Risk Map to select your monitoring location.");
  }, [notify]);

  const handleCompleteMapPick = useCallback(
    (pickedLoc) => {
      setMapPickActive(false);
      setLocation((prev) =>
        createLocationState({
          ...pickedLoc,
          source: "map_selection",
          accuracyMeters: null,
          radiusKm: pickedLoc?.radiusKm ?? prev.radiusKm ?? 10,
        })
      );
      setRefreshKey((k) => k + 1);
    },
    []
  );

  const loadDashboard = useCallback(
    async (forceRefresh = false, silent = false) => {
      if (dashAbortRef.current) {
        dashAbortRef.current.abort();
      }
      const controller = new AbortController();
      dashAbortRef.current = controller;
      const reqId = ++dashReqIdRef.current;
      if (!silent) setLoadingDash(true);
      setDashError(null);
      try {
        const res = await api.getDashboard(
          {
            lat: location.latitude,
            lon: location.longitude,
            radius_km: location.radiusKm || 10,
            location: location.displayName || location.name,
            mode,
            scenario: mode === "demo" ? scenario : undefined,
            refresh: forceRefresh,
          },
          { signal: controller.signal }
        );
        if (controller.signal.aborted || reqId !== dashReqIdRef.current) return;
        setDashboard(res);
      } catch (err) {
        if (err?.name === "AbortError" || controller.signal.aborted) return;
        if (reqId !== dashReqIdRef.current) return;
        setDashError(err.message);
      } finally {
        if (!controller.signal.aborted && reqId === dashReqIdRef.current && !silent) {
          setLoadingDash(false);
        }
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

  useEffect(() => {
    loadHealthAndScenarios();
    registerNotificationServiceWorker();

    const handleInstallPrompt = (e) => {
      e.preventDefault();
      setDeferredInstallPrompt(e);
    };
    window.addEventListener("beforeinstallprompt", handleInstallPrompt);

    const handleSwMessage = (event) => {
      if (event?.data?.type === "ECOPULSE_NOTIFICATION_CLICK") {
        setActiveTab("alerts");
        if (event.data.alertId) {
          api
            .getAlertDetail(event.data.alertId, {
              lat: location.latitude,
              lon: location.longitude,
            })
            .then((al) => setSelectedNotificationAlert(al))
            .catch(() => null);
        }
      }
    };
    navigator.serviceWorker?.addEventListener("message", handleSwMessage);

    try {
      const qs = new URLSearchParams(window.location.search);
      const aid = qs.get("alertId");
      if (aid) {
        api
          .getAlertDetail(aid, { lat: location.latitude, lon: location.longitude })
          .then((al) => setSelectedNotificationAlert(al))
          .catch(() => null);
      }
    } catch {
      // ignore invalid URL params
    }

    return () => {
      window.removeEventListener("beforeinstallprompt", handleInstallPrompt);
      navigator.serviceWorker?.removeEventListener("message", handleSwMessage);
    };
  }, [loadHealthAndScenarios]);

  const handleTriggerPwaInstall = async () => {
    if (!deferredInstallPrompt) return;
    deferredInstallPrompt.prompt();
    try {
      await deferredInstallPrompt.userChoice;
    } catch {
      // ignore choice rejection
    }
    setDeferredInstallPrompt(null);
  };

  useEffect(() => {
    if (dashboard && (!apiHealth || scenarios.length === 0)) {
      loadHealthAndScenarios();
    }
  }, [dashboard, apiHealth, scenarios.length, loadHealthAndScenarios]);

  useEffect(() => {
    const force = forceNextDashRef.current;
    forceNextDashRef.current = false;
    loadDashboard(force);
    return () => {
      if (dashAbortRef.current) {
        dashAbortRef.current.abort();
      }
    };
  }, [loadDashboard, refreshKey]);

  const activateDemoScenario = async (targetScenario, options = {}) => {
    const chosenScenario = targetScenario || scenario || "pollution_spike";
    const isEnteringDemo = mode !== "demo";
    const isScenarioChange = chosenScenario !== scenario;
    const seq = ++modeSwitchSeqRef.current;

    setSwitchingMode(true);
    setDashError(null);
    setLoadingDash(true);

    let syncError = null;
    try {
      await api.switchDemoScenario({
        scenario: chosenScenario,
        location_name: location.name,
        latitude: location.latitude,
        longitude: location.longitude,
      });
    } catch (err) {
      syncError = err;
    }

    if (seq !== modeSwitchSeqRef.current) {
      return;
    }

    setMode("demo");
    setScenario(chosenScenario);
    if (!isEnteringDemo && !isScenarioChange) {
      setRefreshKey((k) => k + 1);
    }
    setSwitchingMode(false);
    loadHealthAndScenarios();

    if (syncError && !options.silentFallback) {
      notify(
        `Switched to Demo Mode (${chosenScenario.replace(/_/g, " ")}); syncing scenario feed...`,
        "success"
      );
    } else if (isEnteringDemo) {
      notify(`Demo Mode activated: ${chosenScenario.replace(/_/g, " ")}.`);
    } else {
      notify(`Demo scenario switched to: ${chosenScenario.replace(/_/g, " ")}.`);
    }
  };

  const handleChangeMode = async (nextMode, targetScenario = scenario) => {
    if (nextMode === mode && (!targetScenario || targetScenario === scenario)) return;
    if (nextMode === "demo") {
      await activateDemoScenario(targetScenario);
    } else {
      modeSwitchSeqRef.current += 1;
      setSwitchingMode(false);
      setDashError(null);
      setLoadingDash(true);
      setMode("live");
      notify("Switched back to Live Environmental API telemetry.");
    }
  };

  const handleChangeScenario = async (nextScenario) => {
    await activateDemoScenario(nextScenario);
  };

  const handleRunAiScan = async () => {
    setScanningAi(true);
    try {
      const res = await api.analyzeRisk({
        location_name: location.displayName || location.name,
        latitude: location.latitude,
        longitude: location.longitude,
        radius_km: location.radiusKm || 10,
        use_latest_if_omitted: true,
        persist: true,
        auto_alert: true,
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      setDashboard((prev) =>
        prev
          ? {
              ...prev,
              risk_assessment: res,
              recommendations: res.recommendations || prev.recommendations,
              active_alerts: res.generated_alert
                ? [
                    res.generated_alert,
                    ...(prev.active_alerts || []).filter(
                      (a) => a.id !== res.generated_alert.id
                    ),
                  ]
                : prev.active_alerts,
              risk_history: [
                ...(prev.risk_history || []).slice(-23),
                {
                  id: res.id || Date.now(),
                  assessed_at: res.assessed_at,
                  risk_score: res.risk_score,
                  risk_category: res.risk_category,
                  anomaly_detected: res.anomaly_detected,
                  location_name: res.location_name,
                  domain_scores: res.domain_assessments,
                },
              ],
            }
          : prev
      );
      loadHealthAndScenarios();
      notify(
        res.generated_alert
          ? "AI scan detected elevated risk and generated an Early Warning Alert!"
          : `AI risk scan completed: ${res.risk_category} (${res.risk_score ?? "—"}/100).`
      );
    } catch (err) {
      notify(err.message, "error");
    } finally {
      setScanningAi(false);
    }
  };

  const loadNotificationsAndPrefs = useCallback(async () => {
    try {
      const [notifRes, prefRes] = await Promise.all([
        api.getNotifications({
          mode,
          scenario: mode === "demo" ? scenario : undefined,
          lat: location.latitude,
          lon: location.longitude,
        }),
        api.getAlertPreferences().catch(() => null),
      ]);
      if (notifRes) setNotificationsData(notifRes);

      if (
        prefRes?.enabled &&
        prefRes?.browser_notifications_enabled &&
        Array.isArray(notifRes?.notifications)
      ) {
        for (const item of notifRes.notifications) {
          if (!item.is_read && item.alert) {
            await deliverBrowserNotificationForAlert(item.alert, { enabled: true });
          }
        }
      }
    } catch {
      // ignore transient notification polling failures cleanly
    }
  }, [mode, scenario, location.latitude, location.longitude]);

  useEffect(() => {
    loadNotificationsAndPrefs();
    const timer = setInterval(loadNotificationsAndPrefs, 30000);
    return () => clearInterval(timer);
  }, [loadNotificationsAndPrefs, refreshKey]);

  const handleMarkNotificationRead = useCallback(
    async (notificationId) => {
      try {
        await api.markNotificationRead(notificationId);
        await loadNotificationsAndPrefs();
      } catch (err) {
        notify(err.message || "Could not mark notification read.", "error");
      }
    },
    [loadNotificationsAndPrefs, notify]
  );

  const handleMarkAllNotificationsRead = useCallback(async () => {
    try {
      await api.markAllNotificationsRead({
        mode,
        scenario: mode === "demo" ? scenario : undefined,
      });
      await loadNotificationsAndPrefs();
      notify("All unread notifications marked as read.");
    } catch (err) {
      notify(err.message || "Could not update notifications.", "error");
    }
  }, [mode, scenario, loadNotificationsAndPrefs, notify]);

  const handleInspectNotificationAlert = useCallback((alertObj) => {
    setSelectedNotificationAlert(alertObj);
    setActiveTab("alerts");
  }, []);

  const handleGlobalRefresh = () => {
    loadHealthAndScenarios();
    loadNotificationsAndPrefs();
    forceNextDashRef.current = true;
    setRefreshKey((k) => k + 1);
  };

  const unreadNotifications = notificationsData?.unread_count ?? 0;
  const activeAlertsCount =
    unreadNotifications > 0
      ? unreadNotifications
      : (dashboard?.active_alerts || []).length;

  return (
    <>
      <LiquidGlassDefs />
      <Layout
        activeTab={activeTab}
        onSelectTab={setActiveTab}
        location={location}
        onChangeLocation={handleSelectLocation}
        onChangeRadius={handleChangeRadius}
        onStartMapSelection={handleStartMapSelection}
        mapPickActive={mapPickActive}
        lastUpdated={dashboard?.generated_at || dashboard?.current_metrics?.measured_at}
        mode={mode}
        onChangeMode={handleChangeMode}
        switchingMode={switchingMode}
        scenario={scenario}
        scenarios={scenarios}
        onChangeScenario={handleChangeScenario}
        theme={theme}
        onChangeTheme={handleChangeTheme}
        activeAlertsCount={activeAlertsCount}
        notifications={notificationsData?.notifications || []}
        unreadNotifications={unreadNotifications}
        onMarkNotificationRead={handleMarkNotificationRead}
        onMarkAllNotificationsRead={handleMarkAllNotificationsRead}
        onInspectAlertNotification={handleInspectNotificationAlert}
        apiHealth={apiHealth}
        onRefresh={handleGlobalRefresh}
        refreshing={loadingDash || switchingMode}
        notify={notify}
      >
      <TabErrorBoundary
        key={activeTab}
        onResetToOverview={() => setActiveTab("overview")}
      >
      {activeTab === "overview" && (
        <OverviewPage
          dashboard={dashboard}
          loading={loadingDash}
          switchingMode={switchingMode}
          error={dashError}
          mode={mode}
          scenario={scenario}
          theme={theme}
          location={location}
          refreshKey={refreshKey}
          onRetry={() => loadDashboard(true)}
          onNavigate={setActiveTab}
          onSwitchToDemo={() => handleChangeMode("demo")}
          onSwitchToLive={() => handleChangeMode("live")}
          onRunAiScan={handleRunAiScan}
          scanningAi={scanningAi}
        />
      )}
      {activeTab === "monitoring" && (
        <MonitoringPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
        />
      )}
      {activeTab === "map" && (
        <RiskMapPage
          location={location}
          onChangeLocation={handleSelectLocation}
          onChangeRadius={handleChangeRadius}
          mapPickActive={mapPickActive}
          onStartMapPick={() => setMapPickActive(true)}
          onCancelMapPick={() => setMapPickActive(false)}
          onCompleteMapPick={handleCompleteMapPick}
          preferences={preferences}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
          onNavigate={setActiveTab}
          onDataChanged={() => loadDashboard(false)}
          notify={notify}
        />
      )}
      {activeTab === "travel" && (
        <TravelRiskPage
          location={location}
          theme={theme}
          notify={notify}
        />
      )}
      {activeTab === "ai-warning" && (
        <AiWarningPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
          initialAssessment={
            dashboard &&
            dashboard.mode === mode &&
            (mode !== "demo" || dashboard.scenario === scenario)
              ? dashboard.risk_assessment
              : null
          }
          onAssessmentComplete={() => setRefreshKey((k) => k + 1)}
          notify={notify}
        />
      )}
      {activeTab === "predictive" && (
        <PredictiveRiskPage
          location={location}
          onChangeLocation={handleSelectLocation}
          mode={mode}
          scenario={scenario}
          theme={theme}
          refreshKey={refreshKey}
          notify={notify}
        />
      )}
      {activeTab === "alerts" && (
        <AlertsPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
          showUncertainAlerts={preferences.showUncertainAlerts}
          initialSelectedAlert={selectedNotificationAlert}
          onClearInitialAlert={() => setSelectedNotificationAlert(null)}
          onNavigate={setActiveTab}
          onAlertsChanged={() => {
            loadDashboard(false);
            loadNotificationsAndPrefs();
          }}
          notify={notify}
        />
      )}
      {activeTab === "reporting" && (
        <ReportingPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
          onDataChanged={() => loadDashboard(false)}
          notify={notify}
        />
      )}
      {activeTab === "analytics" && (
        <AnalyticsPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
        />
      )}
      {activeTab === "data-sources" && (
        <DataSourcesPage
          location={location}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
        />
      )}
      {activeTab === "recommendations" && (
        <RecommendationsPage
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
        />
      )}
      {activeTab === "assistant" && (
        <AssistantPage
          location={location}
          mode={mode}
          scenario={scenario}
          notify={notify}
        />
      )}
      {activeTab === "settings" && (
        <SettingsPage
          location={location}
          mode={mode}
          onChangeMode={handleChangeMode}
          switchingMode={switchingMode}
          scenario={scenario}
          scenarios={scenarios}
          onChangeScenario={handleChangeScenario}
          theme={theme}
          onChangeTheme={handleChangeTheme}
          preferences={preferences}
          onUpdatePreferences={updatePreferences}
          onAlertPrefsChanged={() => {
            loadNotificationsAndPrefs();
          }}
          deferredInstallPrompt={deferredInstallPrompt}
          onTriggerPwaInstall={handleTriggerPwaInstall}
          onNavigate={setActiveTab}
          notify={notify}
        />
      )}
      </TabErrorBoundary>

      <ToastBanner toast={toast} onDismiss={() => setToast(null)} />
    </Layout>
    </>
  );
}
