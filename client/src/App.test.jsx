import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import App from "./App";
import * as api from "./api/client";
import { makeAnalysis, makeUser } from "./test/fixtures";
import { MockEventSource } from "./test/setup";

describe("App end-to-end user workflows", () => {
  it("runs login -> create analysis -> live SSE stream -> approval -> history -> sign out", async () => {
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
    });
    vi.spyOn(api, "createAnalysis").mockResolvedValueOnce(createdRunning);
    vi.spyOn(api, "getAnalysis").mockResolvedValueOnce(completedRun);
    vi.spyOn(api, "approveAnalysis").mockResolvedValueOnce(approvedRun);
    vi.spyOn(api, "logoutUser").mockResolvedValueOnce({ status: "logged_out" });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument()
    );
    expect(screen.getByText("API connected")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Email"), "alex@terravyn.test");
    await user.type(screen.getByLabelText("Password"), "password123");
    await user.click(screen.getByRole("button", { name: "Sign In" }));

    await waitFor(() =>
      expect(screen.getByText("New Market-Entry Analysis")).toBeInTheDocument()
    );
    expect(screen.getByText("Alex Rivera")).toBeInTheDocument();

    await user.type(screen.getByLabelText("Product"), "Smart Water Purifier");
    await user.type(screen.getByLabelText("Target Customer"), "Families");
    await user.click(screen.getByRole("button", { name: "Start Analysis" }));

    await waitFor(() =>
      expect(screen.getByText("Research In Progress")).toBeInTheDocument()
    );
    expect(MockEventSource.instances).toHaveLength(1);

    const stream = MockEventSource.instances[0];
    act(() => {
      stream.emit("plan", {
        seq: 1,
        kind: "plan",
        stage: "research_plan",
        summary: "Planned research across 2 regions.",
        details: {},
      });
    });
    expect(screen.getByText("Planned research across 2 regions.")).toBeInTheDocument();

    await act(async () => {
      stream.emit("done", { status: "awaiting_approval" });
    });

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
    });
    await user.click(screen.getByRole("button", { name: /History \(1\)/ }));
    await waitFor(() =>
      expect(screen.getByText("Analysis History")).toBeInTheDocument()
    );
    expect(screen.getByText("Smart Water Purifier")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sign Out" }));
    await waitFor(() =>
      expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument()
    );
  }, 15000);

  it("shows connection error and recovers when clicking Retry Connection", async () => {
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
    expect(screen.getByText("API offline")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Retry Connection" }));

    await waitFor(() => expect(screen.getByText("API connected")).toBeInTheDocument());
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("returns user to AuthForm with notice when unauthorized handler fires", async () => {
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
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText("New Market-Entry Analysis")).toBeInTheDocument()
    );

    act(() => {
      capturedHandler?.();
    });

    await waitFor(() =>
      expect(
        screen.getByText("Your session expired or was revoked. Please sign in.")
      ).toBeInTheDocument()
    );
  });

  it("restores /analyses/:id and /history routes on refresh and browser popstate", async () => {
    const user = userEvent.setup();
    const olderTarget = makeAnalysis({
      id: "deep-id-42",
      product: "Deep Linked Product",
      status: "approved",
    });
    const newestSummary = makeAnalysis({
      id: "newest-1",
      product: "Newest Summary",
      status: "awaiting_approval",
    });

    window.history.replaceState({}, "", "/analyses/deep-id-42");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [newestSummary],
      next_cursor: null,
      has_more: false,
    });
    vi.spyOn(api, "getAnalysis").mockResolvedValue(olderTarget);

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText("Decision Approved")).toBeInTheDocument()
    );
    expect(
      screen.getByText("Live Research Trace — Deep Linked Product")
    ).toBeInTheDocument();
    expect(window.location.pathname).toBe("/analyses/deep-id-42");

    await user.click(screen.getByRole("button", { name: /History \(2\)/ }));
    await waitFor(() =>
      expect(screen.getByText("Analysis History")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/history");

    act(() => {
      window.history.replaceState({}, "", "/analyses/deep-id-42");
      window.dispatchEvent(new PopStateEvent("popstate"));
    });

    await waitFor(() =>
      expect(
        screen.getByText("Live Research Trace — Deep Linked Product")
      ).toBeInTheDocument()
    );
  });

  it("hydrates mid-run scores immediately and resumes SSE with after_seq after tab switch", async () => {
    const user = userEvent.setup();
    const activeRun = makeAnalysis({
      id: "live-1",
      product: "Trail Bottle",
      status: "running",
      region_scores: {},
      comparison: null,
      report: null,
      trace: [],
    });
    const partialRefreshed = makeAnalysis({
      id: "live-1",
      product: "Trail Bottle",
      status: "running",
      comparison: null,
      report: null,
      region_scores: {
        "North America": makeAnalysis().region_scores["North America"],
      },
      trace: [
        {
          id: "t-5",
          seq: 5,
          kind: "decision",
          stage: "region_scored",
          region: "North America",
          summary: "Scored North America: 82.50/100.",
          details: {},
          timestamp: "2026-12-01T10:07:00Z",
        },
      ],
    });

    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [activeRun],
      next_cursor: null,
      has_more: false,
    });
    vi.spyOn(api, "getAnalysis")
      .mockResolvedValueOnce(activeRun)
      .mockResolvedValueOnce(partialRefreshed);

    render(<App />);

    await waitFor(() =>
      expect(screen.getByText("Research In Progress")).toBeInTheDocument()
    );
    expect(
      screen.getByText(/Researching regions and calculating weighted scores/)
    ).toBeInTheDocument();

    const firstStream = MockEventSource.instances[0];
    expect(firstStream.url).toBe("/api/analyses/live-1/stream");
    expect(firstStream.options).toEqual({ withCredentials: true });

    await act(async () => {
      firstStream.emit("decision", {
        seq: 5,
        kind: "decision",
        stage: "region_scored",
        region: "North America",
        summary: "Scored North America: 82.50/100.",
        details: {
          status: "completed",
          overall_score: 82.5,
          topic_scores: {
            demand: 84.5,
            competitors: 78.5,
            regulations: 82.5,
            distribution: 81.5,
          },
          cited_finding_ids: ["f-north-america-demand"],
        },
      });
    });

    await waitFor(() => expect(screen.getByText("82.50 / 100")).toBeInTheDocument());
    expect(
      screen.getByText(
        /Scoring in progress \(1 of 2 regions complete\) — awaiting: Western Europe/
      )
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /History \(1\)/ }));
    await waitFor(() =>
      expect(screen.getByText("Analysis History")).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Workspace" }));
    await waitFor(() =>
      expect(screen.getByText("Research In Progress")).toBeInTheDocument()
    );

    const reconnectedStream =
      MockEventSource.instances[MockEventSource.instances.length - 1];
    expect(reconnectedStream.url).toBe("/api/analyses/live-1/stream?after_seq=5");
  });

  it("displays the server-reported total count in the History tab badge", async () => {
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
    vi.spyOn(api, "getAnalysis").mockResolvedValue(first);

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "History (42)" })).toBeInTheDocument()
    );
  });

  it("renders landing intro panel on AuthForm when signed out", async () => {
    window.history.replaceState({}, "", "/");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockRejectedValueOnce({
      response: { status: 401 },
    });

    render(<App />);

    await waitFor(() =>
      expect(
        screen.getByText("Compare global markets with evidence-backed research.")
      ).toBeInTheDocument()
    );
    expect(screen.getByText("Grounded reports & citations")).toBeInTheDocument();
  });

  it("renders 404 screen for unknown routes and navigates back to workspace", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/nonexistent-route");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });

    render(<App />);

    await waitFor(() => expect(screen.getByText("Page not found")).toBeInTheDocument());
    expect(screen.getByText("/nonexistent-route")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back to Workspace" }));
    await waitFor(() =>
      expect(screen.getByText("New Market-Entry Analysis")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/");
  });

  it("shows offline banner when browser goes offline and recovers online", async () => {
    window.history.replaceState({}, "", "/");
    const healthSpy = vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });

    render(<App />);

    await waitFor(() => expect(screen.getByText("API connected")).toBeInTheDocument());

    act(() => {
      window.dispatchEvent(new Event("offline"));
    });

    expect(screen.getByText(/You are offline\./i)).toBeInTheDocument();
    expect(screen.getByText("Offline")).toBeInTheDocument();

    act(() => {
      window.dispatchEvent(new Event("online"));
    });

    await waitFor(() =>
      expect(screen.queryByText(/You are offline\./i)).not.toBeInTheDocument()
    );
    expect(healthSpy).toHaveBeenCalledTimes(2);
    expect(screen.getByText("API connected")).toBeInTheDocument();
  });

  it("opens lazy-loaded Usage view and renders observability metrics", async () => {
    const user = userEvent.setup();
    window.history.replaceState({}, "", "/");
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });
    const obsSpy = vi.spyOn(api, "getObservability").mockResolvedValueOnce({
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
      expect(screen.getByRole("button", { name: "Usage" })).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Usage" }));
    await waitFor(() => expect(screen.getByText("$0.0456")).toBeInTheDocument());
    expect(window.location.pathname).toBe("/usage");
    expect(obsSpy).toHaveBeenCalledTimes(1);
    expect(screen.getByText("Usage & Observability")).toBeInTheDocument();
    expect(screen.getByText("5,000")).toBeInTheDocument();
  });

  it("provides a skip link, dark mode toggle, and report feedback toast", async () => {
    window.localStorage.clear();
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    const analysis = makeAnalysis({ id: "toast-1", status: "approved" });

    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [analysis],
      next_cursor: null,
      has_more: false,
    });
    vi.spyOn(api, "getAnalysis").mockResolvedValue(analysis);

    render(<App />);

    const skipLink = screen.getByRole("link", { name: "Skip to main content" });
    expect(skipLink).toHaveAttribute("href", "#main-content");

    const toggleBtn = screen.getByRole("button", { name: /Switch to dark mode/i });
    await user.click(toggleBtn);
    expect(document.documentElement.dataset.theme).toBe("dark");
    expect(window.localStorage.getItem("terravyn_theme")).toBe("dark");

    await waitFor(() =>
      expect(screen.getByRole("button", { name: /Helpful/i })).toBeInTheDocument()
    );
    await user.click(screen.getByRole("button", { name: /Helpful/i }));
    await waitFor(() =>
      expect(screen.getByText("Thanks — marked report as helpful.")).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Dismiss notification" }));
    expect(
      screen.queryByText("Thanks — marked report as helpful.")
    ).not.toBeInTheDocument();
  });

  it("navigates to Account, Terms of Service, and Privacy Policy routes", async () => {
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Account" })).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Account" }));
    await waitFor(() =>
      expect(screen.getByText("Account Settings")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/account");

    await user.click(screen.getByRole("button", { name: "Terms of Service" }));
    await waitFor(() =>
      expect(
        screen.getByText("Terms of Service", { selector: "h2" })
      ).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/terms");

    await user.click(screen.getByRole("button", { name: "Privacy Policy" }));
    await waitFor(() =>
      expect(screen.getByText("Privacy Policy", { selector: "h2" })).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/privacy");
  });

  it("shows guided onboarding templates on first run and prefills AnalysisForm", async () => {
    window.localStorage.clear();
    window.history.replaceState({}, "", "/");
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth").mockResolvedValue({ status: "ok" });
    vi.spyOn(api, "getCurrentUser").mockResolvedValue(makeUser());
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });

    render(<App />);

    await waitFor(() =>
      expect(
        screen.getByText("Launch your first market-entry analysis")
      ).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: /Cold-Chain IoT Sensor/i }));
    expect(screen.getByLabelText("Product")).toHaveValue(
      "B2B cold-chain telemetry sensor"
    );
    expect(screen.getByLabelText("Target Customer")).toHaveValue(
      "Cold-storage logistics operators"
    );
    expect(screen.getByLabelText("Price Band")).toHaveValue("enterprise");

    await user.click(screen.getByRole("button", { name: "Hide guide" }));
    expect(
      screen.queryByText("Launch your first market-entry analysis")
    ).not.toBeInTheDocument();
  });

  it("opens the read-only guest demo sandbox without authentication", async () => {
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
        screen.getByRole("button", { name: "Try Read-Only Demo" })
      ).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Try Read-Only Demo" }));
    await waitFor(() =>
      expect(screen.getByText("Read-Only Guest Sandbox")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/demo");
    expect(screen.getByText("84.20 / 100")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Back to Home" }));
    await waitFor(() =>
      expect(screen.getByText("Sign In to Terravyn")).toBeInTheDocument()
    );
    expect(window.location.pathname).toBe("/");
  });
});
