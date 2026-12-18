import { beforeEach, describe, expect, it, vi } from "vitest";

import {
  apiClient,
  clearAuthToken,
  getAnalysisStreamUrl,
  getAuthToken,
  loginUser,
  logoutUser,
  registerUser,
  runWhatIfPricing,
  setAuthToken,
  setUnauthorizedHandler,
} from "./client";

describe("api/client", () => {
  beforeEach(() => {
    clearAuthToken();
    setUnauthorizedHandler(null);
  });

  it("stores, reads, and clears the auth token in localStorage", () => {
    expect(getAuthToken()).toBe("");
    setAuthToken("token-123");
    expect(getAuthToken()).toBe("token-123");
    clearAuthToken();
    expect(getAuthToken()).toBe("");
  });

  it("injects Bearer Authorization header when a token exists", async () => {
    setAuthToken("jwt-abc");
    const adapterSpy = vi.fn(async (config) => ({
      data: { ok: true },
      status: 200,
      statusText: "OK",
      headers: {},
      config,
    }));

    await apiClient.get("/api/analyses", { adapter: adapterSpy });

    expect(adapterSpy).toHaveBeenCalledTimes(1);
    const sentConfig = adapterSpy.mock.calls[0][0];
    expect(sentConfig.headers.Authorization).toBe("Bearer jwt-abc");
  });

  it("clears token and invokes unauthorized handler on 401 outside auth routes", async () => {
    setAuthToken("expired-token");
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

    expect(getAuthToken()).toBe("");
    expect(onUnauthorized).toHaveBeenCalledTimes(1);
  });

  it("does not invoke unauthorized handler on 401 for login/register attempts", async () => {
    setAuthToken("existing-token");
    const onUnauthorized = vi.fn();
    setUnauthorizedHandler(onUnauthorized);

    const failingAdapter = vi.fn(async (config) => {
      const error = new Error("Invalid credentials");
      error.config = config;
      error.response = { status: 401, data: { detail: "Wrong password" } };
      throw error;
    });

    await expect(
      apiClient.post(
        "/api/auth/login",
        { email: "a@b.com", password: "bad" },
        { adapter: failingAdapter }
      )
    ).rejects.toThrow("Invalid credentials");

    expect(getAuthToken()).toBe("existing-token");
    expect(onUnauthorized).not.toHaveBeenCalled();
  });

  it("persists token on registerUser and loginUser and clears on logoutUser", async () => {
    const postSpy = vi
      .spyOn(apiClient, "post")
      .mockResolvedValueOnce({ data: { token: "reg-token", user: { id: "u1" } } })
      .mockResolvedValueOnce({ data: { token: "login-token", user: { id: "u1" } } })
      .mockResolvedValueOnce({ data: { ok: true } });

    await registerUser({ name: "Alex", email: "alex@x.com", password: "secret123" });
    expect(getAuthToken()).toBe("reg-token");

    await loginUser({ email: "alex@x.com", password: "secret123" });
    expect(getAuthToken()).toBe("login-token");

    await logoutUser();
    expect(getAuthToken()).toBe("");
    expect(postSpy).toHaveBeenCalledTimes(3);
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

  it("builds SSE stream URL with optional after_seq and token parameters", () => {
    expect(getAnalysisStreamUrl("id 1")).toBe("/api/analyses/id%201/stream");

    setAuthToken("stream-tok");
    expect(getAnalysisStreamUrl("id-1", 4)).toBe(
      "/api/analyses/id-1/stream?after_seq=4&token=stream-tok"
    );
  });
});
