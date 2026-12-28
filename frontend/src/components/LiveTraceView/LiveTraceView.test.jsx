import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis } from "../../test/fixtures";
import { MockEventSource } from "../../test/setup";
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
    expect(source.url).toBe("/api/analyses/analysis-1/stream?after_seq=1");
    expect(source.options).toEqual({ withCredentials: true });
    expect(screen.getByText("Updating live")).toBeInTheDocument();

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
        stage: "region_completed",
        region: "Western Europe",
        topic: "regulations",
        summary: "Completed Western Europe research",
        details: {},
      });
    });

    expect(screen.getByText("Searching NA demand")).toBeInTheDocument();
    expect(screen.getByText("Completed Western Europe research")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Search (1)" }));
    expect(screen.getByText("Searching NA demand")).toBeInTheDocument();
    expect(
      screen.queryByText("Completed Western Europe research")
    ).not.toBeInTheDocument();

    await user.selectOptions(screen.getByLabelText(/Region:/), "Western Europe");
    expect(
      screen.getByText("No updates match the current filter.")
    ).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Clear Filters" }));
    expect(screen.getByText("Completed Western Europe research")).toBeInTheDocument();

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
    const getAnalysisSpy = vi.spyOn(api, "getAnalysis").mockResolvedValue(latest);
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
    expect(screen.getByText("Connection issue")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Refresh Progress" }));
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
    expect(screen.getByText("Finished")).toBeInTheDocument();
  });

  it("connects with after_seq matching last known trace event and resets across analysis switches", () => {
    const runOne = makeAnalysis({
      id: "run-1",
      status: "running",
      trace: [
        {
          id: "t-1",
          seq: 1,
          kind: "plan",
          stage: "research_plan",
          summary: "Step 1",
          details: {},
          timestamp: "2026-12-01T10:05:00Z",
        },
        {
          id: "t-3",
          seq: 3,
          kind: "action",
          stage: "tool_call",
          summary: "Step 3",
          details: {},
          timestamp: "2026-12-01T10:05:10Z",
        },
      ],
    });
    const runTwo = makeAnalysis({
      id: "run-2",
      status: "running",
      trace: [],
    });

    const { rerender } = render(
      <LiveTraceView analysis={runOne} onAnalysisUpdate={vi.fn()} />
    );
    expect(MockEventSource.instances[0].url).toBe(
      "/api/analyses/run-1/stream?after_seq=3"
    );

    rerender(<LiveTraceView analysis={runTwo} onAnalysisUpdate={vi.fn()} />);
    expect(MockEventSource.instances[1].url).toBe("/api/analyses/run-2/stream");
  });

  it("hydrates mid-run region scores immediately on region_scored before done", async () => {
    const active = makeAnalysis({
      id: "run-mid",
      status: "running",
      region_scores: {},
      comparison: null,
      report: null,
      trace: [],
    });
    const fullPartial = makeAnalysis({
      id: "run-mid",
      status: "running",
      region_scores: {
        "North America": active.agent_states["North America"]
          ? makeAnalysis().region_scores["North America"]
          : {},
      },
      comparison: null,
      report: null,
    });
    const getSpy = vi.spyOn(api, "getAnalysis").mockResolvedValueOnce(fullPartial);
    const onAnalysisUpdate = vi.fn();

    render(<LiveTraceView analysis={active} onAnalysisUpdate={onAnalysisUpdate} />);

    const source = MockEventSource.instances[0];
    await act(async () => {
      source.emit("decision", {
        seq: 4,
        kind: "decision",
        stage: "region_scored",
        region: "North America",
        summary: "Scored North America: 81.25/100.",
        details: {
          status: "completed",
          overall_score: 81.25,
          topic_scores: {
            demand: 85,
            competitors: 78,
            regulations: 80,
            distribution: 80,
          },
          cited_finding_ids: ["f-north-america-demand"],
        },
      });
    });

    expect(onAnalysisUpdate).toHaveBeenCalledWith(
      expect.objectContaining({
        id: "run-mid",
        region_scores: expect.objectContaining({
          "North America": expect.objectContaining({
            overall_score: 81.25,
          }),
        }),
      })
    );
    await waitFor(() => {
      expect(getSpy).toHaveBeenCalledWith("run-mid");
      expect(onAnalysisUpdate).toHaveBeenCalledWith(fullPartial);
    });
  });

  it("renders friendly UI cards and progress bars with zero raw JSON or developer labels", async () => {
    const user = userEvent.setup();
    const failed = makeAnalysis({
      status: "failed",
      trace: [
        {
          id: "t-q",
          seq: 4,
          kind: "plan",
          stage: "question_started",
          region: "North America",
          topic: "demand",
          summary: "Checking customer demand in North America.",
          details: { question_index: 0, total_questions: 5 },
          timestamp: "2026-12-23T15:32:35Z",
        },
        {
          id: "t-err",
          seq: 12,
          kind: "decision",
          stage: "stop_rule",
          region: "North America",
          topic: "demand",
          summary: "Stopped North America: repeated tool failure.",
          details: {
            reason: "repeated tool failure",
            region_status: "failed",
            question_count: 5,
            open_gaps: [
              "Tool web_search failed: Database objects do not implement truth value testing or bool(). Please compare with None instead: database is not None",
            ],
          },
          timestamp: "2026-12-23T15:32:40Z",
        },
      ],
    });

    render(<LiveTraceView analysis={failed} onAnalysisUpdate={vi.fn()} />);

    expect(screen.getByText("Checking question")).toBeInTheDocument();
    expect(
      screen.getByText("Stopped North America: repeated search issues.")
    ).toBeInTheDocument();
    expect(screen.getByText("Paused early")).toBeInTheDocument();
    expect(screen.getAllByText("Customer Demand").length).toBeGreaterThanOrEqual(1);

    const toggles = screen.getAllByText("See details");
    await user.click(toggles[0]);
    expect(screen.getByText("Question 1 of 5")).toBeInTheDocument();
    expect(screen.getByText("20%")).toBeInTheDocument();

    await user.click(toggles[1]);
    expect(screen.getByText("Questions to check")).toBeInTheDocument();
    expect(
      screen.getByText(/A temporary technical issue interrupted this search/i)
    ).toBeInTheDocument();
    expect(
      screen.queryByText(/Technical details \(for developers\)/i)
    ).not.toBeInTheDocument();
  });
});
