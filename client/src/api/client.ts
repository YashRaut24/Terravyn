import axios from "axios";

import type {
  Analysis,
  AnalysisStatus,
  ApproveAnalysisRequest,
  CreateAnalysisRequest,
  TraceEvent,
  TraceKind,
} from "../types/analysis";

const baseURL = import.meta.env.VITE_API_BASE_URL ?? "";

export const apiClient = axios.create({
  baseURL,
  headers: {
    "Content-Type": "application/json",
  },
});

export async function checkHealth(): Promise<{ status: string }> {
  const { data } = await apiClient.get<{ status: string }>("/health");
  return data;
}

export async function createAnalysis(
  payload: CreateAnalysisRequest
): Promise<Analysis> {
  const { data } = await apiClient.post<Analysis>("/api/analyses", payload);
  return data;
}

export async function listAnalyses(params?: {
  status?: AnalysisStatus;
  limit?: number;
}): Promise<Analysis[]> {
  const { data } = await apiClient.get<Analysis[]>("/api/analyses", { params });
  return data;
}

export async function getAnalysis(analysisId: string): Promise<Analysis> {
  const { data } = await apiClient.get<Analysis>(
    `/api/analyses/${encodeURIComponent(analysisId)}`
  );
  return data;
}

export async function getAnalysisTraces(
  analysisId: string,
  params?: { kind?: TraceKind; after_seq?: number }
): Promise<TraceEvent[]> {
  const { data } = await apiClient.get<TraceEvent[]>(
    `/api/analyses/${encodeURIComponent(analysisId)}/traces`,
    { params }
  );
  return data;
}

export async function approveAnalysis(
  analysisId: string,
  payload?: ApproveAnalysisRequest
): Promise<Analysis> {
  const { data } = await apiClient.post<Analysis>(
    `/api/analyses/${encodeURIComponent(analysisId)}/approve`,
    payload ?? {}
  );
  return data;
}

export function getAnalysisStreamUrl(
  analysisId: string,
  afterSeq = 0
): string {
  const path = `/api/analyses/${encodeURIComponent(analysisId)}/stream`;
  const query = afterSeq > 0 ? `?after_seq=${afterSeq}` : "";
  return `${baseURL}${path}${query}`;
}
