export function normalizeApiBase(raw) {
  const cleaned = String(raw || "").trim().replace(/\/+$/, "");
  if (!cleaned) return "/api";
  if (cleaned.startsWith("/")) return cleaned;
  const withProtocol = /^https?:\/\//i.test(cleaned)
    ? cleaned
    : `https://${cleaned}`;
  return withProtocol.endsWith("/api") ? withProtocol : `${withProtocol}/api`;
}

export const API_BASE = normalizeApiBase(import.meta.env.VITE_API_BASE_URL);

export function resolveAssetUrl(path) {
  if (!path) return null;
  if (path.startsWith("http://") || path.startsWith("https://")) return path;
  if (path.startsWith("/api/")) {
    return `${API_BASE}${path.slice(4)}`;
  }
  return `${API_BASE}/uploads/${path}`;
}

function buildQuery(params = {}) {
  const qs = new URLSearchParams();
  Object.entries(params).forEach(([key, val]) => {
    if (val !== undefined && val !== null && val !== "") {
      qs.append(key, String(val));
    }
  });
  const str = qs.toString();
  return str ? `?${str}` : "";
}

function extractCleanError(data, statusCode) {
  if (typeof data === "object" && data !== null) {
    if (Array.isArray(data.detail)) {
      return data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ");
    }
    return data.detail || `Request failed (${statusCode})`;
  }
  const rawText = String(data || "").trim();
  if (/<!doctype html|<html/i.test(rawText)) {
    if (statusCode >= 502 && statusCode <= 504) {
      return `EcoPulse backend is waking up on Render (HTTP ${statusCode}). Please wait a few seconds and retry.`;
    }
    return `Backend gateway returned HTTP ${statusCode}. Verify VITE_API_BASE_URL and service status.`;
  }
  return rawText.slice(0, 220) || `Request failed (${statusCode})`;
}

async function request(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const method = String(options.method || "GET").toUpperCase();
  const safeRetryPaths = [
    "/demo/scenario",
    "/analyze-risk",
    "/assistant/ask",
    "/aqi/cpcb",
    "/travel/analyze",
  ];
  const canRetry =
    method === "GET" ||
    method === "HEAD" ||
    safeRetryPaths.some((p) => path.startsWith(p));
  const maxAttempts = canRetry ? 3 : 1;

  const headers =
    isFormData || options.body === undefined
      ? { ...(options.headers || {}) }
      : { "Content-Type": "application/json", ...(options.headers || {}) };

  let lastError = null;
  for (let attempt = 0; attempt < maxAttempts; attempt += 1) {
    if (options.signal?.aborted) {
      const abortErr = new Error("Request cancelled.");
      abortErr.name = "AbortError";
      throw abortErr;
    }

    const timeoutController = typeof AbortController !== "undefined" ? new AbortController() : null;
    const onExternalAbort = () => {
      if (timeoutController) timeoutController.abort();
    };
    if (options.signal && timeoutController) {
      options.signal.addEventListener("abort", onExternalAbort, { once: true });
    }
    const timeoutId = timeoutController
      ? setTimeout(() => timeoutController.abort(), 45000)
      : null;

    try {
      const res = await fetch(`${API_BASE}${path}`, {
        ...options,
        headers,
        signal: timeoutController ? timeoutController.signal : options.signal,
      });
      if (timeoutId) clearTimeout(timeoutId);
      if (options.signal && onExternalAbort) {
        options.signal.removeEventListener("abort", onExternalAbort);
      }

      const contentType = res.headers.get("content-type") || "";
      const data = contentType.includes("application/json")
        ? await res.json()
        : await res.text();

      if (!res.ok) {
        if (canRetry && [502, 503, 504].includes(res.status) && attempt < maxAttempts - 1) {
          await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
          continue;
        }
        throw new Error(extractCleanError(data, res.status));
      }
      if (!contentType.includes("application/json") && /<!doctype html|<html/i.test(String(data || ""))) {
        throw new Error(
          `Frontend reached an HTML page instead of JSON at ${API_BASE}${path}. Check VITE_API_BASE_URL in Render Environment and redeploy ecopulse-web.`
        );
      }
      return data;
    } catch (err) {
      if (timeoutId) clearTimeout(timeoutId);
      if (options.signal) {
        options.signal.removeEventListener("abort", onExternalAbort);
      }
      // If cancelled by caller (e.g. rapid location change), rethrow immediately without retry
      if (options.signal?.aborted) {
        const abortErr = new Error("Request cancelled.");
        abortErr.name = "AbortError";
        throw abortErr;
      }
      const isTransient =
        err?.name === "AbortError" || err instanceof TypeError;
      if (err?.name === "AbortError") {
        lastError = new Error("Request timed out while waiting for the backend (cold start or slow upstream API).");
      } else if (err instanceof TypeError) {
        lastError = new Error(
          `Unable to reach API at ${API_BASE}. Wait ~30s if Render backend is waking up, or verify VITE_API_BASE_URL.`
        );
      } else {
        lastError = err;
      }
      if (canRetry && isTransient && attempt < maxAttempts - 1) {
        await new Promise((r) => setTimeout(r, 1500 * (attempt + 1)));
        continue;
      }
      throw lastError;
    }
  }
  throw lastError || new Error("Request failed.");
}

export const api = {
  getHealth: (reqOpts = {}) => request("/health", reqOpts),
  geocodeLocation: (q, limit = 6, reqOpts = {}) =>
    request(`/location/geocode${buildQuery({ q, limit })}`, reqOpts),
  reverseGeocode: (latitude, longitude, reqOpts = {}) =>
    request(`/location/reverse-geocode${buildQuery({ latitude, longitude })}`, reqOpts),
  getDashboard: (params, reqOpts = {}) =>
    request(`/dashboard${buildQuery(params)}`, reqOpts),
  getEnvironmentalOverview: (params, reqOpts = {}) =>
    request(`/environmental/overview${buildQuery(params)}`, reqOpts),
  getEnvironmentalWeather: (params, reqOpts = {}) =>
    request(`/environmental/weather${buildQuery(params)}`, reqOpts),
  getEnvironmentalAirQuality: (params, reqOpts = {}) =>
    request(`/environmental/air-quality${buildQuery(params)}`, reqOpts),
  getEnvironmentalRisk: (params, reqOpts = {}) =>
    request(`/environmental/risk${buildQuery(params)}`, reqOpts),
  getEnvironmentalAlerts: (params, reqOpts = {}) =>
    request(`/environmental/alerts${buildQuery(params)}`, reqOpts),
  getNearbyReports: (params, reqOpts = {}) =>
    request(`/reports/nearby${buildQuery(params)}`, reqOpts),
  getEnvironmentalData: (params, reqOpts = {}) =>
    request(`/environmental-data${buildQuery(params)}`, reqOpts),
  getFirmsFires: (params, reqOpts = {}) =>
    request(`/firms${buildQuery(params)}`, reqOpts),
  getFirmsDetections: (params, reqOpts = {}) =>
    request(`/firms/detections${buildQuery(params)}`, reqOpts),
  getFirmsKeyStatus: (reqOpts = {}) => request("/firms/status", reqOpts),
  getMeasurements: (params, reqOpts = {}) =>
    request(`/measurements${buildQuery(params)}`, reqOpts),
  getMonitoringStations: (params, reqOpts = {}) =>
    request(`/monitoring-stations${buildQuery(params)}`, reqOpts),
  getRiskMap: (params, reqOpts = {}) =>
    request(`/risk-map${buildQuery(params)}`, reqOpts),
  getAlerts: (params, reqOpts = {}) =>
    request(`/alerts${buildQuery(params)}`, reqOpts),
  getAlertsSummary: (params, reqOpts = {}) =>
    request(`/alerts/summary${buildQuery(params)}`, reqOpts),
  getNearbyAlerts: (params, reqOpts = {}) =>
    request(`/alerts/nearby${buildQuery(params)}`, reqOpts),
  getAlertDetail: (id, params, reqOpts = {}) =>
    request(`/alerts/${id}${buildQuery(params)}`, reqOpts),
  evaluateAlerts: (body, reqOpts = {}) =>
    request("/alerts/evaluate", {
      method: "POST",
      body: JSON.stringify(body),
      ...reqOpts,
    }),
  createAlert: (body) =>
    request("/alerts", { method: "POST", body: JSON.stringify(body) }),
  updateAlertStatus: (id, status) =>
    request(`/alerts/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  getNotifications: (params, reqOpts = {}) =>
    request(`/notifications${buildQuery(params)}`, reqOpts),
  markNotificationRead: (id) =>
    request(`/notifications/${id}/read`, { method: "POST" }),
  markAllNotificationsRead: (params) =>
    request(`/notifications/read-all${buildQuery(params)}`, { method: "POST" }),
  getAlertPreferences: (params, reqOpts = {}) =>
    request(`/alert-preferences${buildQuery(params)}`, reqOpts),
  updateAlertPreferences: (body, params) =>
    request(`/alert-preferences${buildQuery(params)}`, {
      method: "PUT",
      body: JSON.stringify(body),
    }),
  getPushStatus: (params, reqOpts = {}) =>
    request(`/push/status${buildQuery(params)}`, reqOpts),
  subscribePush: (body) =>
    request("/push/subscribe", { method: "POST", body: JSON.stringify(body) }),
  unsubscribePush: (body) =>
    request("/push/unsubscribe", { method: "POST", body: JSON.stringify(body) }),
  sendTestPush: (body = {}) =>
    request("/push/test", { method: "POST", body: JSON.stringify(body) }),
  getReports: (params, reqOpts = {}) =>
    request(`/reports${buildQuery(params)}`, reqOpts),
  createReport: (payload) => {
    const body = payload instanceof FormData ? payload : JSON.stringify(payload);
    return request("/reports", { method: "POST", body });
  },
  verifyReport: (id, body) =>
    request(`/reports/${id}/verify`, {
      method: "PATCH",
      body: JSON.stringify(body),
    }),
  getAnalytics: (params) => request(`/analytics${buildQuery(params)}`),
  analyzeRisk: (body) =>
    request("/analyze-risk", { method: "POST", body: JSON.stringify(body) }),
  getMlStatus: (params) => request(`/ml/status${buildQuery(params)}`),
  trainMlPipeline: (body) =>
    request("/ml/train", { method: "POST", body: JSON.stringify(body) }),
  evaluateMlPipeline: (params) => request(`/ml/evaluate${buildQuery(params)}`),
  evaluateReviewedMl: (params) =>
    request(`/ml/evaluate-reviewed${buildQuery(params)}`),
  getAnomalyRecords: (params) =>
    request(`/ml/anomalies${buildQuery(params)}`),
  calculateCpcbAqi: (body) =>
    request("/aqi/cpcb", { method: "POST", body: JSON.stringify(body) }),
  askAssistant: (body) =>
    request("/assistant/ask", { method: "POST", body: JSON.stringify(body) }),
  getSystemSettings: () => request("/settings/system"),
  getDemoScenarios: () => request("/demo/scenarios"),
  switchDemoScenario: (body) =>
    request("/demo/scenario", { method: "POST", body: JSON.stringify(body) }),
  getRecommendations: (params) => request(`/recommendations${buildQuery(params)}`),
  getTravelRoute: (params, reqOpts = {}) =>
    request(`/travel/route${buildQuery(params)}`, reqOpts),
  getTravelAirQuality: (params, reqOpts = {}) =>
    request(`/travel/air-quality${buildQuery(params)}`, reqOpts),
  getTravelNearbyStations: (params, reqOpts = {}) =>
    request(`/travel/nearby-stations${buildQuery(params)}`, reqOpts),
  analyzeTravelRisk: (body, reqOpts = {}) =>
    request("/travel/analyze", {
      method: "POST",
      body: JSON.stringify(body),
      ...reqOpts,
    }),
  getPredictiveRisk: (params, reqOpts = {}) =>
    request(`/predictive-risk${buildQuery(params)}`, reqOpts),
  getPredictiveComparison: (params, reqOpts = {}) =>
    request(`/predictive-risk/comparison${buildQuery(params)}`, reqOpts),
  getPredictiveHistory: (params, reqOpts = {}) =>
    request(`/predictive-risk/history${buildQuery(params)}`, reqOpts),
};
