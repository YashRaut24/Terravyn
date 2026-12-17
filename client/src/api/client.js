import axios from "axios";

const baseURL = (import.meta.env.VITE_API_BASE_URL ?? "")
  .trim()
  .replace(/\/+$/, "");

const AUTH_TOKEN_STORAGE_KEY = "terravyn_auth_token";
let onUnauthorizedCallback = null;

export function getAuthToken() {
  try {
    return (window.localStorage.getItem(AUTH_TOKEN_STORAGE_KEY) ?? "").trim();
  } catch {
    return "";
  }
}

export function setAuthToken(token) {
  try {
    if (token) {
      window.localStorage.setItem(AUTH_TOKEN_STORAGE_KEY, token);
    } else {
      window.localStorage.removeItem(AUTH_TOKEN_STORAGE_KEY);
    }
  } catch {
    // Ignore storage quota or restricted-context errors cleanly.
  }
}

export function clearAuthToken() {
  setAuthToken("");
}

export function setUnauthorizedHandler(handler) {
  onUnauthorizedCallback = typeof handler === "function" ? handler : null;
}

export const apiClient = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.request.use((config) => {
  const token = getAuthToken();
  if (token) {
    config.headers = config.headers ?? {};
    config.headers.Authorization = `Bearer ${token}`;
  }
  return config;
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const requestUrl = String(error?.config?.url ?? "");
    const isAuthAttempt =
      requestUrl.includes("/api/auth/login") ||
      requestUrl.includes("/api/auth/register");

    if (status === 401 && !isAuthAttempt) {
      clearAuthToken();
      if (onUnauthorizedCallback) {
        onUnauthorizedCallback();
      }
    }
    return Promise.reject(error);
  }
);

export async function checkHealth() {
  const { data } = await apiClient.get("/health");
  return data;
}

export async function registerUser(payload) {
  const { data } = await apiClient.post("/api/auth/register", payload);
  if (data?.token) {
    setAuthToken(data.token);
  }
  return data;
}

export async function loginUser(payload) {
  const { data } = await apiClient.post("/api/auth/login", payload);
  if (data?.token) {
    setAuthToken(data.token);
  }
  return data;
}

export async function getCurrentUser() {
  const { data } = await apiClient.get("/api/auth/me");
  return data;
}

export async function logoutUser() {
  try {
    if (getAuthToken()) {
      await apiClient.post("/api/auth/logout");
    }
  } finally {
    clearAuthToken();
  }
}

export async function createAnalysis(payload) {
  const { data } = await apiClient.post("/api/analyses", payload);
  return data;
}

export async function listAnalyses(params) {
  const { data } = await apiClient.get("/api/analyses", { params });
  return data;
}

export async function getAnalysis(analysisId) {
  const { data } = await apiClient.get(
    `/api/analyses/${encodeURIComponent(analysisId)}`
  );
  return data;
}

export async function getAnalysisTraces(analysisId, params) {
  const { data } = await apiClient.get(
    `/api/analyses/${encodeURIComponent(analysisId)}/traces`,
    { params }
  );
  return data;
}

export async function approveAnalysis(analysisId, payload) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/approve`,
    payload ?? {}
  );
  return data;
}

export async function rejectAnalysis(analysisId, payload) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/reject`,
    payload ?? {}
  );
  return data;
}

export async function cancelAnalysis(analysisId) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/cancel`
  );
  return data;
}

export async function rerunAnalysis(analysisId, feedback) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/rerun`,
    { feedback }
  );
  return data;
}

export async function deleteAnalysis(analysisId) {
  const { data } = await apiClient.delete(
    `/api/analyses/${encodeURIComponent(analysisId)}`
  );
  return data;
}

export async function runWhatIfPricing(analysisId, priceBand, options = {}) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/what-if`,
    {
      price_band: priceBand,
      re_research: options.reResearch ?? true,
      regenerate_report: options.regenerateReport ?? true,
      save: options.save ?? false,
    }
  );
  return data;
}

export function getAnalysisStreamUrl(analysisId, afterSeq = 0) {
  const path = `/api/analyses/${encodeURIComponent(analysisId)}/stream`;
  const params = new URLSearchParams();
  if (afterSeq > 0) {
    params.set("after_seq", String(afterSeq));
  }
  const token = getAuthToken();
  if (token) {
    params.set("token", token);
  }
  const query = params.toString();
  return `${baseURL}${path}${query ? `?${query}` : ""}`;
}
