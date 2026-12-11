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

async function request(path, options = {}) {
  const isFormData = options.body instanceof FormData;
  const headers = isFormData
    ? { ...(options.headers || {}) }
    : { "Content-Type": "application/json", ...(options.headers || {}) };

  const res = await fetch(`${API_BASE}${path}`, {
    ...options,
    headers,
  });

  const contentType = res.headers.get("content-type") || "";
  const data = contentType.includes("application/json")
    ? await res.json()
    : await res.text();

  if (!res.ok) {
    const detail =
      typeof data === "object" && data !== null
        ? Array.isArray(data.detail)
          ? data.detail.map((e) => e.msg || JSON.stringify(e)).join("; ")
          : data.detail || `Request failed (${res.status})`
        : data || `Request failed (${res.status})`;
    throw new Error(detail);
  }
  return data;
}

export const api = {
  getHealth: () => request("/health"),
  getDashboard: (params) => request(`/dashboard${buildQuery(params)}`),
  getEnvironmentalData: (params) => request(`/environmental-data${buildQuery(params)}`),
  getFirmsFires: (params) => request(`/firms${buildQuery(params)}`),
  getMeasurements: (params) => request(`/measurements${buildQuery(params)}`),
  getMonitoringStations: (params) => request(`/monitoring-stations${buildQuery(params)}`),
  getRiskMap: (params) => request(`/risk-map${buildQuery(params)}`),
  getAlerts: (params) => request(`/alerts${buildQuery(params)}`),
  createAlert: (body) =>
    request("/alerts", { method: "POST", body: JSON.stringify(body) }),
  updateAlertStatus: (id, status) =>
    request(`/alerts/${id}/status`, {
      method: "PATCH",
      body: JSON.stringify({ status }),
    }),
  getReports: (params) => request(`/reports${buildQuery(params)}`),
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
};
