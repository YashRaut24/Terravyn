import axios from "axios";

const baseURL = (import.meta.env.VITE_API_BASE_URL ?? "")
  .trim()
  .replace(/\/+$/, "");
const apiAuthToken = (import.meta.env.VITE_API_AUTH_TOKEN ?? "").trim();

export const apiClient = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
    ...(apiAuthToken ? { Authorization: `Bearer ${apiAuthToken}` } : {}),
  },
});

export async function checkHealth() {
  const { data } = await apiClient.get("/health");
  return data;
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

export async function runWhatIfPricing(analysisId, priceBand) {
  const { data } = await apiClient.post(
    `/api/analyses/${encodeURIComponent(analysisId)}/what-if`,
    { price_band: priceBand }
  );
  return data;
}

export function getAnalysisStreamUrl(analysisId, afterSeq = 0) {
  const path = `/api/analyses/${encodeURIComponent(analysisId)}/stream`;
  const params = new URLSearchParams();
  if (afterSeq > 0) {
    params.set("after_seq", String(afterSeq));
  }
  if (apiAuthToken) {
    params.set("token", apiAuthToken);
  }
  const query = params.toString();
  return `${baseURL}${path}${query ? `?${query}` : ""}`;
}
