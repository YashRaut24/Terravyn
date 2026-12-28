import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { makeAnalysis, makeRegionScore } from "../../test/fixtures";
import { ScoreTable } from "./ScoreTable";

describe("ScoreTable", () => {
  it("renders loading, failure, and empty fallback states when scores are absent", () => {
    const running = makeAnalysis({
      status: "running",
      region_scores: {},
      comparison: null,
    });
    const { rerender } = render(<ScoreTable analysis={running} />);
    expect(screen.getByRole("status")).toHaveTextContent(
      /Researching regions and calculating weighted scores/
    );

    const failed = makeAnalysis({
      status: "failed",
      error: "Provider timeout",
      region_scores: {},
      comparison: null,
    });
    rerender(<ScoreTable analysis={failed} />);
    expect(screen.getByRole("alert")).toHaveTextContent(/Provider timeout/);

    const cancelled = makeAnalysis({
      status: "cancelled",
      region_scores: {},
      comparison: null,
    });
    rerender(<ScoreTable analysis={cancelled} />);
    expect(
      screen.getByText("No region scores are available for this analysis yet.")
    ).toBeInTheDocument();
  });

  it("renders ranked comparison metrics and expands rationales and cited findings", async () => {
    const user = userEvent.setup();
    const analysis = makeAnalysis();

    render(<ScoreTable analysis={analysis} />);

    const summary = screen.getByLabelText("Comparison summary");
    expect(within(summary).getByText("North America")).toBeInTheDocument();
    expect(within(summary).getByText("Western Europe")).toBeInTheDocument();
    expect(within(summary).getAllByText("8.50 pts")).toHaveLength(2);

    expect(screen.getByText("82.50 / 100")).toBeInTheDocument();
    expect(screen.getByText("74.00 / 100")).toBeInTheDocument();
    expect(screen.getByText("Top Pick")).toBeInTheDocument();

    await user.click(
      screen.getByRole("button", { name: "Show Rationales & Citations" })
    );

    expect(screen.getAllByText("High customer willingness to pay.")).toHaveLength(2);
    expect(
      screen.getByText(/demand \[high\]: Strong B2B buyer adoption across metro hubs./)
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Hide Rationales" }));
    expect(
      screen.queryByText("High customer willingness to pay.")
    ).not.toBeInTheDocument();
  });

  it("displays scored regions immediately while remaining regions are still running", () => {
    const base = makeAnalysis();
    const partial = makeAnalysis({
      status: "running",
      comparison: null,
      report: null,
      region_scores: {
        "North America": base.region_scores["North America"],
      },
    });

    render(<ScoreTable analysis={partial} />);

    expect(screen.getByText("82.50 / 100")).toBeInTheDocument();
    expect(screen.getByRole("status")).toHaveTextContent(
      "Scoring in progress (1 of 2 regions complete) — awaiting: Western Europe"
    );
  });

  it("re-ranks immediately with custom weight presets, resets, and saves weights", async () => {
    const user = userEvent.setup();
    const na = makeRegionScore("North America", 75);
    na.topic_scores.demand.score = 90;
    na.topic_scores.competitors.score = 75;
    na.topic_scores.regulations.score = 30;
    na.topic_scores.distribution.score = 75;

    const eu = makeRegionScore("Western Europe", 70);
    eu.topic_scores.demand.score = 55;
    eu.topic_scores.competitors.score = 65;
    eu.topic_scores.regulations.score = 96;
    eu.topic_scores.distribution.score = 75;

    const analysis = makeAnalysis({
      id: "wt-1",
      regions: ["North America", "Western Europe"],
      region_scores: {
        "North America": na,
        "Western Europe": eu,
      },
      comparison: {
        recommended_region: "North America",
        runner_up_region: "Western Europe",
        leader_margin: 5,
        score_spread: 5,
        regions: [
          {
            region: "North America",
            rank: 1,
            status: "completed",
            overall_score: 75,
            topic_scores: {
              demand: 90,
              competitors: 75,
              regulations: 30,
              distribution: 75,
            },
            finding_count: 1,
            open_gap_count: 0,
            cited_finding_ids: [],
          },
          {
            region: "Western Europe",
            rank: 2,
            status: "completed",
            overall_score: 70,
            topic_scores: {
              demand: 55,
              competitors: 65,
              regulations: 96,
              distribution: 75,
            },
            finding_count: 1,
            open_gap_count: 0,
            cited_finding_ids: [],
          },
        ],
        topic_leaders: {},
      },
    });
    const onSaveWeights = vi.fn().mockResolvedValueOnce(undefined);

    render(
      <ScoreTable analysis={analysis} canSaveWeights onSaveWeights={onSaveWeights} />
    );

    const summary = screen.getByLabelText("Comparison summary");
    expect(within(summary).getByText("North America")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Adjust Weights" }));
    await user.click(
      screen.getByRole("button", { name: "Regulatory-Heavy (Fintech)" })
    );

    expect(screen.getByText("Custom weights")).toBeInTheDocument();
    // Winner flips to Western Europe immediately!
    const topPickRow = screen.getAllByRole("columnheader")[1];
    expect(topPickRow).toHaveTextContent("Western Europe");
    expect(topPickRow).toHaveTextContent("Top Pick");

    await user.click(screen.getByRole("button", { name: "Save Weights" }));
    await waitFor(() => expect(onSaveWeights).toHaveBeenCalledTimes(1));
    expect(onSaveWeights).toHaveBeenCalledWith(
      "wt-1",
      expect.objectContaining({ regulations: 0.5 })
    );

    await user.click(
      screen.getByRole("button", { name: "Reset Default (35/25/20/20)" })
    );
    expect(screen.queryByText("Custom weights")).not.toBeInTheDocument();
  });
});
