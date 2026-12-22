import { beforeEach, describe, expect, it, vi } from "vitest";

import * as api from "./client";
import {
  apiClient,
  getAnalysisStreamUrl,
  getObservability,
  loginUser,
  logoutUser,
  registerUser,
  runWhatIfPricing,
  setUnauthorizedHandler,
} from "./client";

describe("api/client", () => {
  beforeEach(() => {
    window.localStorage.clear();
    setUnauthorizedHandler(null);
  });

  it("sends cookies with credentials and never stores tokens in localStorage", async () => {
    expect(apiClient.defaults.withCredentials).toBe(true);

    const postSpy = vi
      .spyOn(apiClient, "post")
      .mockResolvedValueOnce({ data: { token: "reg-token", user: { id: "u1" } } })
      .mockResolvedValueOnce({ data: { token: "login-token", user: { id: "u1" } } })
      .mockResolvedValueOnce({ data: { status: "logged_out" } });

    await registerUser({ name: "Alex", email: "alex@x.com", password: "secret123" });
    expect(window.localStorage.length).toBe(0);

    await loginUser({ email: "alex@x.com", password: "secret123" });
    expect(window.localStorage.length).toBe(0);

    await logoutUser();
    expect(window.localStorage.length).toBe(0);
    expect(postSpy).toHaveBeenCalledTimes(3);
  });

  it("invokes unauthorized handler on 401 outside auth routes", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    const failingAdapter = vi.fn(async (config) => {
      const error = new Error("Unauthorized");
      error.config = config;
      error.response = { status: 401, data: { detail: "Session expired" } };
      throw error;
    });

    await expect(
      apiClient.get("/api/analyses", { adapter: failingAdapter })
    ).rejects.toThrow("Unauthorized");

    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("does not invoke unauthorized handler on 401 for auth endpoints", async () => {
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    const failingAdapter = vi.fn(async (config) => {
      const error = new Error("Invalid credentials");
      error.config = config;
      error.response = { status: 401, data: { detail: "Unauthorized" } };
      throw error;
    });

    await expect(
      apiClient.post(
        "/api/auth/login",
        { email: "a@b.com", password: "bad" },
        { adapter: failingAdapter }
      )
    ).rejects.toThrow("Invalid credentials");

    await expect(
      apiClient.post(
        "/api/auth/register",
        { name: "A", email: "a@b.com", password: "bad" },
        { adapter: failingAdapter }
      )
    ).rejects.toThrow("Invalid credentials");

    await expect(
      apiClient.get("/api/auth/me", { adapter: failingAdapter })
    ).rejects.toThrow("Invalid credentials");

    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("formats runWhatIfPricing request body with defaults and overrides", async () => {
    const postSpy = vi
      .spyOn(apiClient, "post")
      .mockResolvedValue({ data: { saved: true } });

    await runWhatIfPricing("a/1", "premium", {
      reResearch: false,
      regenerateReport: true,
      save: true,
    });

    expect(postSpy).toHaveBeenCalledWith("/api/analyses/a%2F1/what-if", {
      price_band: "premium",
      re_research: false,
      regenerate_report: true,
      save: true,
    });
  });

  it("builds SSE stream URL with optional after_seq and never includes token query param", () => {
    expect(getAnalysisStreamUrl("id 1")).toBe("/api/analyses/id%201/stream");
    expect(getAnalysisStreamUrl("id-1", 4)).toBe(
      "/api/analyses/id-1/stream?after_seq=4"
    );
  });

  it("requests canonical /api/v1/analyses/observability endpoint", async () => {
    const getSpy = vi
      .spyOn(apiClient, "get")
      .mockResolvedValueOnce({ data: { total_analyses: 2 } });

    const res = await getObservability();
    expect(res).toEqual({ total_analyses: 2 });
    expect(getSpy).toHaveBeenCalledWith("/api/v1/analyses/observability");
  });

  it("calls all remaining v1 REST helper wrappers cleanly", async () => {
    const getSpy = vi.spyOn(apiClient, "get").mockResolvedValue({ data: {} });
    const postSpy = vi.spyOn(apiClient, "post").mockResolvedValue({ data: {} });
    const putSpy = vi.spyOn(apiClient, "put").mockResolvedValue({ data: {} });
    const patchSpy = vi.spyOn(apiClient, "patch").mockResolvedValue({ data: {} });
    const delSpy = vi.spyOn(apiClient, "delete").mockResolvedValue({ data: {} });

    await api.checkHealth();
    await api.getCurrentUser();
    await api.requestEmailVerification();
    await api.verifyEmailToken("tok");
    await api.requestPasswordReset("a@x.com");
    await api.confirmPasswordReset({ token: "tok", newPassword: "Password123!" });
    await api.exportUserData();
    await api.deleteUserAccount("pw");
    await api.updateProfileName("Alice");
    await api.changePassword({ currentPassword: "old", newPassword: "newpassword" });
    await api.getUserQuota();
    await api.listActiveSessions();
    await api.revokeSession("s1");
    await api.revokeOtherSessions();
    await api.getNotificationPreferences();
    await api.updateNotificationPreferences({ email_on_complete: true });
    await api.sendTestNotification();
    await api.createWorkspace("Team");
    await api.listWorkspaces();
    await api.addWorkspaceMember("w1", { email: "b@x.com", role: "viewer" });
    await api.updateWorkspaceMemberRole("w1", "u2", "approver");
    await api.removeWorkspaceMember("w1", "u2");
    await api.shareAnalysisToWorkspace("w1", "a1");
    await api.listWorkspaceAnalyses("w1");
    await api.listAnalysisComments("a1");
    await api.postAnalysisComment("a1", "Nice");
    await api.deleteAnalysisComment("a1", "c1");
    await api.createAnalysis({ product: "X" });
    await api.listAnalyses({ limit: 5 });
    await api.getAnalysis("a1");
    await api.getAnalysisTraces("a1", { after_seq: 0 });
    await api.approveAnalysis("a1", {});
    await api.rejectAnalysis("a1", {});
    await api.cancelAnalysis("a1");
    await api.rerunAnalysis("a1", "focus");
    await api.deleteAnalysis("a1");
    await api.createShareLink("a1", 24);
    await api.listShareLinks("a1");
    await api.revokeShareLink("a1", "sh1");
    await api.getSharedSnapshot("tok");
    await api.updateAnalysisWeights("a1", { demand: 1 });
    await api.uploadDocument({ filename: "a.txt", contentBase64: "QQ==" });
    await api.listDocuments();
    await api.deleteDocument("d1");
    await api.searchDocuments("query", { topK: 2, documentIds: ["d1"] });
    await api.getAnalysisFeedback("a1");
    await api.submitReportFeedback("a1", "up", "Good");
    await api.submitClaimDispute("a1", "f1", "stale", "Old");

    expect(getSpy).toHaveBeenCalled();
    expect(postSpy).toHaveBeenCalled();
    expect(putSpy).toHaveBeenCalled();
    expect(patchSpy).toHaveBeenCalled();
    expect(delSpy).toHaveBeenCalled();
  });
});
