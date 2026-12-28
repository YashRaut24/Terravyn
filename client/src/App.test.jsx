import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import App from "./App";
import * as api from "./api/client";
import { makeAnalysis, makeUser } from "./test/fixtures";
import { MockEventSource } from "./test/setup";

describe("App multi-page routing and user workflows", () => {
  it("runs / -> /login -> /dashboard -> /new -> /analyses/:id -> approve -> /history -> sign out", async () => {
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    const testUser = makeUser();
    const createdRunning = makeAnalysis({
      id: "run-100",
      product: "Smart Water Purifier",
      status: "running",
      region_scores: {},
      comparison: null,
      report: null,
      trace: [],
    });
    const completedRun = makeAnalysis({
      id: "run-100",
      product: "Smart Water Purifier",
      status: "awaiting_approval",
    });
    const approvedRun = makeAnalysis({
      id: "run-100",
      product: "Smart Water Purifier",
      status: "approved",
      approved_region: "North America",
      approved_at: "2026-12-01T12:15:00Z",
    });

    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValueOnce({
      response: { status: 401 },
    });
    vi.spyOn(api, "loginUser").mockResolvedValueOnce({ user: testUser });
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });
    vi.spyOn(api, "createAnalysis").mockResolvedValueOnce(createdRunning);
    vi.spyOn(api, "getAnalysis").mockResolvedValue(completedRun);
    vi.spyOn(api, "approveAnalysis").mockResolvedValueOnce(approvedRun);
    vi.spyOn(api, "logoutUser").mockResolvedValueOnce({ status: "logged_out" });

    render(<App />);

    // Public landing page (no embedded auth form)
    await waitFor(() =>
      expect(
        screen.getByText(/Know which market to launch in next/i)
      ).toBeInTheDocument()
    );
    expect(screen.getByText("Online")).toBeInTheDocument();

    // Navigate to dedicated /login page
    await user.click(screen.getAllByRole("link", { name: "Log In" })[0]);
    await waitFor(
      () => expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument(),
      { timeout: 5000 }
    );
    expect(window.location.pathname).toBe("/login");

    await user.type(screen.getByLabelText("Email"), "alex@terravyn.test");
    await user.type(screen.getByLabelText("Password"), "password123");
    await user.click(screen.getByRole("button", { name: "Sign In" }));

    // Redirects to /dashboard
    await waitFor(() =>
      expect(screen.getByText(/Welcome back, Alex Rivera/i)).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/dashboard");

    // Navigate to dedicated /new page
    await user.click(screen.getByRole("link", { name: "New Analysis" }));
    await waitFor(() =>
      expect(
        screen.getByRole("heading", { level: 1, name: "New Market-Entry Analysis" })
      ).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/new");

    await user.type(screen.getByLabelText("Product"), "Smart Water Purifier");
    await user.type(screen.getByLabelText("Target Customer"), "Families");
    await user.click(screen.getByRole("button", { name: "Start Analysis" }));

    // Navigates to /analyses/run-100
    await waitFor(() => expect(window.location.pathname).toBe("/analyses/run-100"));
    await waitFor(() =>
      expect(screen.getByText("Review & Approve Market-Entry Plan")).toBeInTheDocument()
    );
    expect(screen.getByText("82.50 / 100")).toBeInTheDocument();
    expect(screen.getByText("Market-Entry Report")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Approve" }));
    await waitFor(() =>
      expect(screen.getByText("Decision Approved")).toBeInTheDocument()
    );

    vi.spyOn(api, "listAnalyses").mockResolvedValueOnce({
      items: [approvedRun],
      next_cursor: null,
      has_more: false,
      total: 1,
    });
    await user.click(screen.getByRole("link", { name: /History \(1\)/ }));
    await waitFor(() =>
      expect(screen.getByText("Analysis History")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/history");
    expect(screen.getByText("Smart Water Purifier")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign Out" }));
    await waitFor(() => expect(window.location.pathname).toBe("/"));
  }, 15000);

  it("redirects unauthenticated visitors from protected /dashboard to /login?next=/dashboard", async () => {
    window.history.replaceState({}, "", "/dashboard");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValueOnce({
      response: { status: 401 },
    });

    render(<App />);

    await waitFor(() => {
      expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument();
      expect(window.location.pathname).toBe("/login");
      expect(window.location.search).toContain("next=%2Fdashboard");
    });
  });

  it("redirects authenticated visitors away from /login to /dashboard", async () => {
    window.history.replaceState({}, "", "/login");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText(/Welcome back, Alex Rivera/i)).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/dashboard");
  });

  it("shows connection error and recovers when clicking Retry Connection", async () => {
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth")
      .mockRejectedValueOnce(new Error("API unavailable"))
      .mockResolvedValueOnce({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValueOnce({
      response: { status: 401 },
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("API unavailable")
    );
    expect(screen.getByText("Service offline")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Retry Connection" }));

    await waitFor(() => expect(screen.getByText("Online")).toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("redirects to /login with notice when unauthorized handler fires", async () => {
    window.history.replaceState({}, "", "/dashboard");
    let capturedHandler = null;
    vi.spyOn(api, "setUnauthorizedHandler").mockImplementation((handler) => {
      capturedHandler = handler;
    });
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText(/Welcome back, Alex Rivera/i)).toBeInTheDocument()
    );

    act(() => {
      capturedHandler?.();
    });

    await waitFor(() =>
      expect(
        screen.getByText("Your session expired or was revoked. Please sign in.")
      ).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/login");
  });

  it("restores /analyses/:id and supports SSE streaming on AnalysisDetailPage", async () => {
    const activeRun = makeAnalysis({
      id: "live-1",
      product: "Trail Bottle",
      status: "running",
      region_scores: {},
      comparison: null,
      report: null,
      trace: [],
    });

    window.history.replaceState({}, "", "/analyses/live-1");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [activeRun],
      next_cursor: null,
      has_more: false,
      total: 1,
    });
    vi.spyOn(api, "getAnalysis").mockResolvedValue(activeRun);

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText("Research In Progress")).toBeInTheDocument()
    );
    await waitFor(() =>
      expect(MockEventSource.instances.length).toBeGreaterThanOrEqual(1)
    );
    const firstStream = MockEventSource.instances[0];
    expect(firstStream.url).toBe("/api/analyses/live-1/stream");

    act(() => {
      firstStream.emit("plan", {
        seq: 1,
        kind: "plan",
        stage: "research_plan",
        summary: "Planned research across 2 regions.",
        details: {},
      });
    });

    expect(screen.getByText("Planned research across 2 regions.")).toBeInTheDocument();
  });

  it("displays the server-reported total count in the History nav link", async () => {
    window.history.replaceState({}, "", "/dashboard");
    const first = makeAnalysis({
      id: "total-1",
      product: "Total Count Product",
      status: "approved",
    });
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [first],
      next_cursor: "cursor-next",
      has_more: true,
      total: 42,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("link", { name: "History (42)" })).toBeInTheDocument()
    );
  });

  it("renders 404 screen for unknown routes and navigates back to dashboard", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/nonexistent-route");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });

    render(<App />);

    await waitFor(() => expect(screen.getByText("Page not found")).toBeInTheDocument());
    expect(screen.getByText("/nonexistent-route")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back to Dashboard" }));
    await waitFor(() =>
      expect(screen.getByText(/Welcome back, Alex Rivera/i)).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/dashboard");
  });

  it("navigates to /usage, /documents, /compare, /settings, /terms, and /privacy", async () => {
    window.history.replaceState({}, "", "/dashboard");
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });
    vi.spyOn(api, "listDocuments").mockResolvedValue([]);
    vi.spyOn(api, "getObservability").mockResolvedValue({
      total_analyses: 3,
      completed_analyses: 3,
      failed_analyses: 0,
      total_llm_calls: 15,
      total_prompt_tokens: 4000,
      total_completion_tokens: 1000,
      total_tokens: 5000,
      total_estimated_cost_usd: 0.0456,
      avg_duration_ms: 2100,
      avg_llm_latency_ms: 520,
      total_search_cache_hits: 7,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("link", { name: "Usage" })).toBeInTheDocument()
    );

    await user.click(screen.getByRole("link", { name: "Usage" }));
    await waitFor(() => expect(screen.getByText("$0.0456")).toBeInTheDocument());
    expect(window.location.pathname).toBe("/usage");

    await user.click(screen.getByRole("link", { name: "Docs" }));
    await waitFor(() =>
      expect(screen.getByText("Your Company Documents")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/documents");

    await user.click(screen.getByRole("link", { name: "Compare" }));
    await waitFor(() =>
      expect(screen.getByText("Compare Two Analyses")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/compare");

    await user.click(screen.getByRole("link", { name: "Settings" }));
    await waitFor(() =>
      expect(screen.getByText("Account Settings")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/settings");

    await user.click(screen.getByRole("link", { name: "Terms of Service" }));
    await waitFor(() =>
      expect(
        screen.getByText("Terms of Service", { selector: "h2" })
      ).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/terms");

    await user.click(screen.getByRole("link", { name: "Privacy Policy" }));
    await waitFor(() =>
      expect(screen.getByText("Privacy Policy", { selector: "h2" })).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/privacy");
  });

  it("provides skip link, dark mode toggle, and offline recovery banner", async () => {
    window.localStorage.clear();
    window.history.replaceState({}, "", "/dashboard");
    const user = userEvent.setup();
    const healthSpy = vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
      total: 0,
    });

    render(<App />);

    await waitFor(() => expect(screen.getByText("Online")).toBeInTheDocument());

    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    expect(skipLink).toHaveAttribute("href", "#main-content");

    const toggleBtn = screen.getByRole("button", { name: /Switch to dark mode/i });
    await user.click(toggleBtn);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("terravyn_theme")).toBe("dark");

    act(() => {
      window.dispatchEvent(new Event("offline"));
    });
    expect(screen.getByText(/You are offline\./i)).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event("online"));
    });
    await waitFor(() =>
      expect(screen.queryByText(/You are offline\./i)).not.toBeInTheDocument()
    );
    expect(healthSpy).toHaveBeenCalledTimes(2);
  });

  it("opens the detailed How It Works guide from landing page without auth", async () => {
    window.localStorage.clear();
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValueOnce({
      response: { status: 401 },
    });

    render(<App />);

    await waitFor(() =>
      expect(
        screen.getByRole("link", { name: /See Detailed Visual Guide/i })
      ).toBeInTheDocument()
    );

    await user.click(screen.getByRole("link", { name: /See Detailed Visual Guide/i }));
    await waitFor(
      () => expect(screen.getByText("End-to-End Flow Diagram")).toBeInTheDocument(),
      { timeout: 5000 }
    );
    expect(window.location.pathname).toBe("/how-it-works");
    expect(screen.getByText("Team Roles & Permissions")).toBeInTheDocument();
  });
});
