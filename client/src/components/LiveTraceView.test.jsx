import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeAnalysis } from "../test/fixtures";
import { MockEventSource } from "../test/setup";
import { LiveTraceView } from "./LiveTraceView";

describe("LiveTraceView", () => {
  it("streams live SSE trace events, filters by kind/region, and closes on done", async () => {
    const user = userEvent.setup();
    const active = makeAnalysis({
      status: "running",
      trace: [
        {
          id: "t-1",
          seq: 1,
          kind: "plan",
          stage: "research_plan",
          region: null,
          topic: null,
          summary: "Planned multi-region pass.",
          details: {},
          timestamp: "2026-12-01T10:05:00Z",
        },
      ],
    });
    const completed = makeAnalysis({ status: "awaiting_approval" });
    const getAnalysisSpy = vi
      .spyOn(api, "getAnalysis")
      .mockResolvedValueOnce(completed);
    const onAnalysisUpdate = vi.fn();

    render(<LiveTraceView analysis={active} onAnalysisUpdate={onAnalysisUpdate} />);

    expect(MockEventSource.instances).toHaveLength(1);
    const source = MockEventSource.instances[0];
    expect(source.url).toBe("/api/analyses/analysis-1/stream");
    expect(screen.getByText("Live streaming")).toBeInTheDocument();

    act(() => {
      source.emit("action", {
        seq: 2,
        kind: "action",
        stage: "tool_call",
        region: "North America",
        topic: "demand",
        summary: "Searching NA demand",
        details: { query: "bottle demand" },
      });
      source.emit("decision", {
        seq: 3,
        kind: "decision",
        stage: "region_scored",
        region: "Western Europe",
        topic: "regulations",
        summary: "Scored Western Europe",
        details: {},
      });
    });

    expect(screen.getByText("Searching NA demand")).toBeInTheDocument();
    expect(screen.getByText("Scored Western Europe")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "action (1)" }));
    expect(screen.getByText("Searching NA demand")).toBeInTheDocument();
    expect(
      screen.queryByText("Scored Western Europe")
    ).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText(/Region:/), "Western Europe");
    expect(
      screen.getByText("No trace events match the current filter.")
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear Filters" }));
    expect(screen.getByText("Scored Western Europe")).toBeInTheDocument();

    await act(async () => {
      source.emit("done", { status: "awaiting_approval" });
    });

    await waitFor(() => {
      expect(source.closed).toBe(true);
      expect(getAnalysisSpy).toHaveBeenCalledWith("analysis-1");
      expect(onAnalysisUpdate).toHaveBeenCalledWith(completed);
    });
  });

  it("displays structured SSE error and allows manual Sync Trace refresh", async () => {
    const user = userEvent.setup();
    const active = makeAnalysis({ status: "running", trace: [] });
    const latest = makeAnalysis({ status: "failed", error: "Upstream error" });
    const getAnalysisSpy = vi
      .spyOn(api, "getAnalysis")
      .mockResolvedValue(latest);
    const onAnalysisUpdate = vi.fn();

    render(<LiveTraceView analysis={active} onAnalysisUpdate={onAnalysisUpdate} />);
    const source = MockEventSource.instances[0];

    await act(async () => {
      source.emit("error", {
        error_code: "UPSTREAM_TIMEOUT",
        error: "Search provider timed out.",
      });
    });

    expect(screen.getByRole("alert")).toHaveTextContent(
      "[UPSTREAM_TIMEOUT] Search provider timed out."
    );
    expect(screen.getByText("Stream error")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Sync Trace" }));
    expect(getAnalysisSpy).toHaveBeenCalledTimes(2);
    expect(onAnalysisUpdate).toHaveBeenCalledWith(latest);
  });

  it("does not open an EventSource for terminal analyses", () => {
    render(
      <LiveTraceView
        analysis={makeAnalysis({ status: "awaiting_approval" })}
        onAnalysisUpdate={vi.fn()}
      />
    );
    expect(MockEventSource.instances).toHaveLength(0);
    expect(screen.getByText("Trace complete")).toBeInTheDocument();
  });
});
