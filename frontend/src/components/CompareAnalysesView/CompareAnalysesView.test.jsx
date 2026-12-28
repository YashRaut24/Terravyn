import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis, makeRegionScore } from "../../test/fixtures";
import { CompareAnalysesView } from "./CompareAnalysesView";

describe("CompareAnalysesView", () => {
  it("computes overall score delta, rank shift, winner flip, and topic deltas", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    const naV1 = makeRegionScore("North America", 80);
    naV1.topic_scores.demand.score = 80;
    const euV1 = makeRegionScore("Western Europe", 72);
    euV1.topic_scores.demand.score = 70;

    const naV2 = makeRegionScore("North America", 76);
    naV2.topic_scores.demand.score = 74;
    const euV2 = makeRegionScore("Western Europe", 84);
    euV2.topic_scores.demand.score = 86;

    const v1 = makeAnalysis({
      id: "run-v1",
      product: "Smart Kettle",
      price_band: "mid-range",
      status: "approved",
      approved_region: "North America",
      region_scores: { "North America": naV1, "Western Europe": euV1 },
      comparison: {
        recommended_region: "North America",
        regions: [
          {
            region: "North America",
            rank: 1,
            overall_score: 80,
            finding_count: 1,
            open_gap_count: 0,
          },
          {
            region: "Western Europe",
            rank: 2,
            overall_score: 72,
            finding_count: 1,
            open_gap_count: 1,
          },
        ],
      },
    });
    const v2 = makeAnalysis({
      id: "run-v2",
      product: "Smart Kettle",
      price_band: "premium",
      status: "awaiting_approval",
      approved_region: null,
      region_scores: { "North America": naV2, "Western Europe": euV2 },
      comparison: {
        recommended_region: "Western Europe",
        regions: [
          {
            region: "Western Europe",
            rank: 1,
            overall_score: 84,
            finding_count: 2,
            open_gap_count: 0,
          },
          {
            region: "North America",
            rank: 2,
            overall_score: 76,
            finding_count: 1,
            open_gap_count: 0,
          },
        ],
      },
    });

    render(
      <CompareAnalysesView
        analyses={[v2, v1]}
        initialLeftId="run-v1"
        initialRightId="run-v2"
        onClose={onClose}
      />
    );

    expect(screen.getByText("Winner shifted")).toBeInTheDocument();
    expect(screen.getByText("mid-range → premium")).toBeInTheDocument();
    expect(screen.getAllByText("+12.00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getAllByText("-4.00").length).toBeGreaterThanOrEqual(1);
    expect(screen.getByText("↑ +1 (#2 → #1)")).toBeInTheDocument();
    expect(screen.getByText("↓ -1 (#1 → #2)")).toBeInTheDocument();
    expect(screen.getByText("+16.00")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Swap v1 / v2" }));
    expect(screen.getByText("premium → mid-range")).toBeInTheDocument();
    expect(screen.getAllByText("-12.00").length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole("button", { name: "Back to History" }));
    expect(onClose).toHaveBeenCalledTimes(1);
  });

  it("hydrates summary-only analyses via getAnalysis", async () => {
    const summaryV1 = {
      id: "sum-1",
      product: "Product A",
      price_band: "budget",
      status: "approved",
      regions: ["North America"],
      created_at: "2026-12-01T10:00:00Z",
    };
    const summaryV2 = {
      id: "sum-2",
      product: "Product A",
      price_band: "mid-range",
      status: "approved",
      regions: ["North America"],
      created_at: "2026-12-02T10:00:00Z",
    };

    const getSpy = vi
      .spyOn(api, "getAnalysis")
      .mockResolvedValueOnce(
        makeAnalysis({
          id: "sum-1",
          price_band: "budget",
          region_scores: { "North America": makeRegionScore("North America", 70) },
          comparison: {
            recommended_region: "North America",
            regions: [{ region: "North America", rank: 1, overall_score: 70 }],
          },
        })
      )
      .mockResolvedValueOnce(
        makeAnalysis({
          id: "sum-2",
          price_band: "mid-range",
          region_scores: { "North America": makeRegionScore("North America", 80) },
          comparison: {
            recommended_region: "North America",
            regions: [{ region: "North America", rank: 1, overall_score: 80 }],
          },
        })
      );

    render(
      <CompareAnalysesView
        analyses={[summaryV2, summaryV1]}
        initialLeftId="sum-1"
        initialRightId="sum-2"
      />
    );

    await waitFor(() => expect(getSpy).toHaveBeenCalledTimes(2));
    await waitFor(() =>
      expect(screen.getAllByText("+10.00").length).toBeGreaterThanOrEqual(1)
    );
  });
});
