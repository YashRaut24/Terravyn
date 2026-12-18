import { render, screen, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";

import { makeAnalysis } from "../test/fixtures";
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
    expect(screen.getByRole("alert")).toHaveTextContent(
      /Provider timeout/
    );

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
});
