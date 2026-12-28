import axios from "axios";

const baseURL = (import.meta.env.VITE_API_BASE_URL ?? "").trim().replace(/\/+$/, "");

let onUnauthorizedCallback = null;

export function setUnauthorizedHandler(handler) {
  onUnauthorizedCallback = typeof handler === "function" ? handler : null;
}

export const apiClient = axios.create({
  baseURL,
  withCredentials: true,
  headers: {
    "Content-Type": "application/json",
  },
});

apiClient.interceptors.response.use(
  (response) => response,
  (error) => {
    const status = error?.response?.status;
    const requestUrl = String(error?.config?.url ?? "");
    const isAuthAttempt =
      requestUrl.includes("/api/auth/login") ||
      requestUrl.includes("/api/auth/register") ||
      requestUrl.includes("/api/auth/me");

    if (status === 401 && !isAuthAttempt && onUnauthorizedCallback) {
      onUnauthorizedCallback();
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
  return data;
}

export async function loginUser(payload) {
  const { data } = await apiClient.post("/api/auth/login", payload);
  return data;
}

export async function getCurrentUser() {
  const { data } = await apiClient.get("/api/auth/me");
  return data;
}

export async function logoutUser() {
  await apiClient.post("/api/auth/logout");
}

export async function requestEmailVerification() {
  const { data } = await apiClient.post("/api/auth/request-email-verification");
  return data;
}

export async function verifyEmailToken(token) {
  const { data } = await apiClient.post("/api/auth/verify-email", { token });
  return data;
}

export async function requestPasswordReset(email) {
  const { data } = await apiClient.post("/api/auth/forgot-password", { email });
  return data;
}

export async function confirmPasswordReset({ token, newPassword }) {
  const { data } = await apiClient.post("/api/auth/reset-password", {
    token,
    new_password: newPassword,
  });
  return data;
}

export async function exportUserData() {
  const { data } = await apiClient.get("/api/auth/export");
  return data;
}

export async function deleteUserAccount(password) {
  const { data } = await apiClient.post("/api/auth/delete-account", { password });
  return data;
}

export async function updateProfileName(name) {
  const { data } = await apiClient.patch("/api/v1/auth/profile", { name });
  return data;
}

export async function changePassword({ currentPassword, newPassword }) {
  const { data } = await apiClient.post("/api/v1/auth/change-password", {
    current_password: currentPassword,
    new_password: newPassword,
  });
  return data;
}

export async function getUserQuota() {
  const { data } = await apiClient.get("/api/v1/auth/quota");
  return data;
}

export async function listActiveSessions() {
  const { data } = await apiClient.get("/api/v1/auth/sessions");
  return data;
}

export async function revokeSession(sessionId) {
  const { data } = await apiClient.delete(
    `/api/v1/auth/sessions/${encodeURIComponent(sessionId)}`
  );
  return data;
}

export async function revokeOtherSessions() {
  const { data } = await apiClient.post("/api/v1/auth/sessions/revoke-others");
  return data;
}

export async function getNotificationPreferences() {
  const { data } = await apiClient.get("/api/v1/auth/notifications");
  return data;
}

export async function updateNotificationPreferences(payload) {
  const { data } = await apiClient.put("/api/v1/auth/notifications", payload);
  return data;
}

export async function sendTestNotification() {
  const { data } = await apiClient.post("/api/v1/auth/notifications/test");
  return data;
}

export async function createWorkspace(name) {
  const { data } = await apiClient.post("/api/v1/workspaces", { name });
  return data;
}

export async function listWorkspaces() {
  const { data } = await apiClient.get("/api/v1/workspaces");
  return data;
}

export async function addWorkspaceMember(workspaceId, { email, role }) {
  const { data } = await apiClient.post(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/members`,
    { email, role }
  );
  return data;
}

export async function updateWorkspaceMemberRole(workspaceId, memberUserId, role) {
  const { data } = await apiClient.patch(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(memberUserId)}`,
    { role }
  );
  return data;
}

export async function removeWorkspaceMember(workspaceId, memberUserId) {
  const { data } = await apiClient.delete(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/members/${encodeURIComponent(memberUserId)}`
  );
  return data;
}

export async function shareAnalysisToWorkspace(workspaceId, analysisId) {
  const { data } = await apiClient.post(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/analyses/${encodeURIComponent(analysisId)}/share`
  );
  return data;
}

export async function listWorkspaceAnalyses(workspaceId) {
  const { data } = await apiClient.get(
    `/api/v1/workspaces/${encodeURIComponent(workspaceId)}/analyses`
  );
  return data;
}

export async function listAnalysisComments(analysisId) {
  const { data } = await apiClient.get(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/comments`
  );
  return data;
}

export async function postAnalysisComment(analysisId, body) {
  const { data } = await apiClient.post(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/comments`,
    { body }
  );
  return data;
}

export async function deleteAnalysisComment(analysisId, commentId) {
  const { data } = await apiClient.delete(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/comments/${encodeURIComponent(commentId)}`
  );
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

export async function getObservability() {
  const { data } = await apiClient.get("/api/v1/analyses/observability");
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
  const query = params.toString();
  return `${baseURL}${path}${query ? `?${query}` : ""}`;
}

export function getAnalysisCommentsWsUrl(analysisId) {
  const path = `/api/v1/analyses/${encodeURIComponent(analysisId)}/comments/ws`;
  const origin =
    baseURL || (typeof window !== "undefined" ? window.location.origin : "");
  if (!origin) return path;
  const wsOrigin = origin.replace(/^http:/i, "ws:").replace(/^https:/i, "wss:");
  return `${wsOrigin}${path}`;
}

export async function createShareLink(analysisId, expiresInHours = 168) {
  const { data } = await apiClient.post(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/share`,
    { expires_in_hours: expiresInHours }
  );
  return data;
}

export async function listShareLinks(analysisId) {
  const { data } = await apiClient.get(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/shares`
  );
  return data;
}

export async function revokeShareLink(analysisId, shareId) {
  const { data } = await apiClient.delete(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/shares/${encodeURIComponent(shareId)}`
  );
  return data;
}

export async function getSharedSnapshot(token) {
  const { data } = await apiClient.get(`/api/v1/shared/${encodeURIComponent(token)}`);
  return data;
}

export async function updateAnalysisWeights(analysisId, weights) {
  const { data } = await apiClient.patch(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/weights`,
    { weights }
  );
  return data;
}

export async function uploadDocument({ filename, contentBase64 }) {
  const { data } = await apiClient.post("/api/v1/documents", {
    filename,
    content_base64: contentBase64,
  });
  return data;
}

export async function listDocuments() {
  const { data } = await apiClient.get("/api/v1/documents");
  return data;
}

export async function deleteDocument(documentId) {
  const { data } = await apiClient.delete(
    `/api/v1/documents/${encodeURIComponent(documentId)}`
  );
  return data;
}

export async function searchDocuments(query, { topK = 5, documentIds = null } = {}) {
  const { data } = await apiClient.post("/api/v1/documents/search", {
    query,
    top_k: topK,
    ...(documentIds ? { document_ids: documentIds } : {}),
  });
  return data;
}

export async function getAnalysisFeedback(analysisId) {
  const { data } = await apiClient.get(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/feedback`
  );
  return data;
}

export async function submitReportFeedback(analysisId, vote, note = null) {
  const { data } = await apiClient.put(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/feedback`,
    { vote, ...(note ? { note } : {}) }
  );
  return data;
}

export async function submitClaimDispute(analysisId, findingId, reason, note = null) {
  const { data } = await apiClient.put(
    `/api/v1/analyses/${encodeURIComponent(analysisId)}/claims/dispute`,
    { finding_id: findingId, reason, ...(note ? { note } : {}) }
  );
  return data;
}
