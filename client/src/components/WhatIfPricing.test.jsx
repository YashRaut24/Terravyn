import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeAnalysis, makeRegionScore, makeReport } from "../test/fixtures";
import { WhatIfPricing } from "./WhatIfPricing";

describe("WhatIfPricing", () => {
  it("hides simulator when analysis is still running or failed", () => {
    const { container } = render(
      <WhatIfPricing
        analysis={makeAnalysis({ status: "running" })}
        onAnalysisSaved={vi.fn()}
      />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("simulates alternate price band, displays score shift + report preview, and applies save", async () => {
    const user = userEvent.setup();
    const analysis = makeAnalysis();
    const simResult = {
      analysis_id: analysis.id,
      baseline_price_band: "mid-range",
      what_if_price_band: "premium",
      new_findings_count: 2,
      saved: false,
      comparison: {
        recommended_region: "Western Europe",
      },
      report: makeReport({
        recommended_region: "Western Europe",
        executive_summary: "At premium pricing, Western Europe takes the lead.",
      }),
      regions: [
        {
          region: "Western Europe",
          baseline_overall_score: 74.0,
          what_if_score: makeRegionScore("Western Europe", 86.0),
          score_delta: 12.0,
        },
        {
          region: "North America",
          baseline_overall_score: 82.5,
          what_if_score: makeRegionScore("North America", 77.5),
          score_delta: -5.0,
        },
      ],
    };
    const savedResult = { ...simResult, saved: true };
    const refreshedAnalysis = makeAnalysis({ price_band: "premium" });

    const runSpy = vi
      .spyOn(api, "runWhatIfPricing")
      .mockResolvedValueOnce(simResult)
      .mockResolvedValueOnce(savedResult);
    const getSpy = vi
      .spyOn(api, "getAnalysis")
      .mockResolvedValueOnce(refreshedAnalysis);
    const onAnalysisSaved = vi.fn();

    render(
      <WhatIfPricing analysis={analysis} onAnalysisSaved={onAnalysisSaved} />
    );

    await user.click(screen.getByRole("button", { name: "premium" }));
    await user.click(
      screen.getByLabelText("Regenerate market-entry report")
    );
    await user.click(screen.getByLabelText("Regenerate market-entry report"));
    await user.click(screen.getByRole("button", { name: "Run What-If" }));

    expect(runSpy).toHaveBeenCalledWith(analysis.id, "premium", {
      reResearch: true,
      regenerateReport: true,
      save: false,
    });
    expect(screen.getByText("+2 new findings", { exact: false })).toBeInTheDocument();
    expect(screen.getByText("Changed from North America")).toBeInTheDocument();
    expect(
      screen.getByText("At premium pricing, Western Europe takes the lead.")
    ).toBeInTheDocument();
    expect(screen.getByText("+12.00 pts")).toBeInTheDocument();
    expect(screen.getByText("-5.00 pts")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Apply & Save Plan" }));

    expect(runSpy).toHaveBeenLastCalledWith(analysis.id, "premium", {
      reResearch: true,
      regenerateReport: true,
      save: true,
    });
    expect(getSpy).toHaveBeenCalledWith(analysis.id);
    expect(onAnalysisSaved).toHaveBeenCalledWith(refreshedAnalysis);
  });
});
