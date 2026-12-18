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
    vi.spyOn(api, "loginUser").mockImplementation(async () => {
      api.setAuthToken("valid-session-token");
      return { token: "valid-session-token", user: testUser };
    });
    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [],
      next_cursor: null,
      has_more: false,
    });
    vi.spyOn(api, "createAnalysis").mockResolvedValueOnce(createdRunning);
    vi.spyOn(api, "getAnalysis").mockResolvedValueOnce(completedRun);
    vi.spyOn(api, "approveAnalysis").mockResolvedValueOnce(approvedRun);
    vi.spyOn(api, "logoutUser").mockImplementation(async () => {
      api.clearAuthToken();
    });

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
    expect(
      screen.getByText("Planned research across 2 regions.")
    ).toBeInTheDocument();

    await act(async () => {
      stream.emit("done", { status: "awaiting_approval" });
    });

    await waitFor(() =>
      expect(
        screen.getByText("Review & Approve Market-Entry Plan")
      ).toBeInTheDocument()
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
  });

  it("shows connection error and recovers when clicking Retry Connection", async () => {
    const user = userEvent.setup();
    vi.spyOn(api, "checkHealth")
      .mockRejectedValueOnce(new Error("API unavailable"))
      .mockResolvedValueOnce({ status: "ok" });

    render(<App />);

    await waitFor(() =>
      expect(screen.getByRole("alert")).toHaveTextContent("API unavailable")
    );
    expect(screen.getByText("API offline")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Retry Connection" }));

    await waitFor(() =>
      expect(screen.getByText("API connected")).toBeInTheDocument()
    );
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("returns user to AuthForm with notice when unauthorized handler fires", async () => {
    let capturedHandler = null;
    vi.spyOn(api, "setUnauthorizedHandler").mockImplementation((handler) => {
      capturedHandler = handler;
    });
    api.setAuthToken("valid-token");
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
        screen.getByText(
          "Your session expired or was revoked. Please sign in."
        )
      ).toBeInTheDocument()
    );
  });
});
