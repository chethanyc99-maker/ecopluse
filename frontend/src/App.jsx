import React, { useCallback, useEffect, useRef, useState } from "react";
import { api } from "./api/client";
import Layout from "./components/Layout";
import { ToastBanner } from "./components/StatusViews";
import AiWarningPage from "./pages/AiWarningPage";
import AlertsPage from "./pages/AlertsPage";
import AnalyticsPage from "./pages/AnalyticsPage";
import AssistantPage from "./pages/AssistantPage";
import MonitoringPage from "./pages/MonitoringPage";
import OverviewPage from "./pages/OverviewPage";
import RecommendationsPage from "./pages/RecommendationsPage";
import ReportingPage from "./pages/ReportingPage";
import RiskMapPage from "./pages/RiskMapPage";
import SettingsPage from "./pages/SettingsPage";
import { PRESET_LOCATIONS } from "./utils/formatters";

export default function App() {
  const [activeTab, setActiveTab] = useState("overview");
  const [location, setLocation] = useState(PRESET_LOCATIONS[0]);
  const [mode, setMode] = useState("live");
  const [scenario, setScenario] = useState("pollution_spike");
  const [scenarios, setScenarios] = useState([]);

  const [apiHealth, setApiHealth] = useState(null);
  const [dashboard, setDashboard] = useState(null);
  const [loadingDash, setLoadingDash] = useState(true);
  const [dashError, setDashError] = useState(null);
  const [scanningAi, setScanningAi] = useState(false);
  const [refreshKey, setRefreshKey] = useState(0);
  const [toast, setToast] = useState(null);
  const [preferences, setPreferences] = useState(() => {
    try {
      const saved = localStorage.getItem("ecopulse_prefs");
      if (saved) return JSON.parse(saved);
    } catch {
      // ignore storage failure
    }
    return {
      basemapStyle: "dark",
      enableClustering: true,
      showUncertainAlerts: true,
    };
  });
  const toastTimerRef = useRef(null);
  const forceNextDashRef = useRef(false);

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
      setScenarios(scRes.scenarios || []);
    } catch {
      // Handled smoothly in UI badges
    }
  }, []);

  const loadDashboard = useCallback(
    async (forceRefresh = false, silent = false) => {
      if (!silent) setLoadingDash(true);
      setDashError(null);
      try {
        const res = await api.getDashboard({
          lat: location.latitude,
          lon: location.longitude,
          location: location.name,
          mode,
          scenario: mode === "demo" ? scenario : undefined,
          refresh: forceRefresh,
        });
        setDashboard(res);
      } catch (err) {
        setDashError(err.message);
      } finally {
        if (!silent) setLoadingDash(false);
      }
    },
    [location.latitude, location.longitude, location.name, mode, scenario]
  );

  useEffect(() => {
    loadHealthAndScenarios();
  }, [loadHealthAndScenarios]);

  useEffect(() => {
    if (dashboard && (!apiHealth || scenarios.length === 0)) {
      loadHealthAndScenarios();
    }
  }, [dashboard, apiHealth, scenarios.length, loadHealthAndScenarios]);

  useEffect(() => {
    const force = forceNextDashRef.current;
    forceNextDashRef.current = false;
    loadDashboard(force);
  }, [loadDashboard, refreshKey]);

  const handleChangeMode = async (nextMode) => {
    if (nextMode === mode) return;
    if (nextMode === "demo") {
      try {
        await api.switchDemoScenario({
          scenario,
          location_name: location.name,
          latitude: location.latitude,
          longitude: location.longitude,
        });
        setMode("demo");
        notify("Demo Mode activated with clearly labeled simulated data.");
      } catch (err) {
        notify(err.message, "error");
      }
    } else {
      setMode("live");
      notify("Switched back to Live Environmental API telemetry.");
    }
  };

  const handleChangeScenario = async (nextScenario) => {
    try {
      await api.switchDemoScenario({
        scenario: nextScenario,
        location_name: location.name,
        latitude: location.latitude,
        longitude: location.longitude,
      });
      setScenario(nextScenario);
      notify(`Demo scenario switched to: ${nextScenario.replace(/_/g, " ")}.`);
    } catch (err) {
      notify(err.message, "error");
    }
  };

  const handleRunAiScan = async () => {
    setScanningAi(true);
    try {
      const res = await api.analyzeRisk({
        location_name: location.name,
        latitude: location.latitude,
        longitude: location.longitude,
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

  const handleGlobalRefresh = () => {
    loadHealthAndScenarios();
    forceNextDashRef.current = true;
    setRefreshKey((k) => k + 1);
  };

  const activeAlertsCount = (dashboard?.active_alerts || []).length;

  return (
    <Layout
      activeTab={activeTab}
      onSelectTab={setActiveTab}
      location={location}
      onChangeLocation={(loc) => {
        setLocation(loc);
        setRefreshKey((k) => k + 1);
      }}
      mode={mode}
      onChangeMode={handleChangeMode}
      scenario={scenario}
      scenarios={scenarios}
      onChangeScenario={handleChangeScenario}
      activeAlertsCount={activeAlertsCount}
      apiHealth={apiHealth}
      onRefresh={handleGlobalRefresh}
      refreshing={loadingDash}
      notify={notify}
    >
      {activeTab === "overview" && (
        <OverviewPage
          dashboard={dashboard}
          loading={loadingDash}
          error={dashError}
          mode={mode}
          onRetry={() => loadDashboard(true)}
          onNavigate={setActiveTab}
          onSwitchToDemo={() => handleChangeMode("demo")}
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
          onChangeLocation={(loc) => {
            setLocation(loc);
            setRefreshKey((k) => k + 1);
          }}
          preferences={preferences}
          mode={mode}
          scenario={scenario}
          refreshKey={refreshKey}
          onNavigate={setActiveTab}
          onDataChanged={() => loadDashboard(false)}
          notify={notify}
        />
      )}
      {activeTab === "ai-warning" && (
        <AiWarningPage
          location={location}
          mode={mode}
          scenario={scenario}
          initialAssessment={dashboard?.risk_assessment}
          onAssessmentComplete={() => setRefreshKey((k) => k + 1)}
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
          onAlertsChanged={() => loadDashboard(false)}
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
          mode={mode}
          onChangeMode={handleChangeMode}
          scenario={scenario}
          scenarios={scenarios}
          onChangeScenario={handleChangeScenario}
          preferences={preferences}
          onUpdatePreferences={updatePreferences}
          notify={notify}
        />
      )}

      <ToastBanner toast={toast} onDismiss={() => setToast(null)} />
    </Layout>
  );
}
