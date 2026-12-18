import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import { makeAnalysis } from "../test/fixtures";
import { ReportView } from "./ReportView";

describe("ReportView", () => {
  it("renders loading, failure, and empty states when report is null", () => {
    const { rerender } = render(
      <ReportView
        analysis={makeAnalysis({ status: "running", report: null })}
      />
    );
    expect(screen.getByRole("status")).toHaveTextContent(
      /Waiting for region scoring and grounding checks/
    );

    rerender(
      <ReportView
        analysis={makeAnalysis({
          status: "failed",
          report: null,
          error: "Grounding failed",
        })}
      />
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Grounding failed");

    rerender(
      <ReportView
        analysis={makeAnalysis({ status: "cancelled", report: null })}
      />
    );
    expect(
      screen.getByText("No report has been generated for this analysis yet.")
    ).toBeInTheDocument();
  });

  it("renders structured claims, confidence labels, deduplicated cited sources, and markdown view", async () => {
    const user = userEvent.setup();
    const writeText = vi.fn().mockResolvedValue(undefined);
    Object.defineProperty(navigator, "clipboard", {
      value: { writeText },
      configurable: true,
    });

    render(<ReportView analysis={makeAnalysis()} />);

    expect(
      screen.getByText(
        "North America leads demand readiness with 18% annual adoption growth."
      )
    ).toBeInTheDocument();
    expect(screen.getAllByText("high confidence").length).toBeGreaterThanOrEqual(
      2
    );
    expect(screen.getAllByText("Source: example.com ↗").length).toBeGreaterThanOrEqual(
      1
    );
    expect(
      screen.getByText("Source: Tool evidence (no URL)")
    ).toBeInTheDocument();
    expect(screen.getByText("Cited Sources (2)")).toBeInTheDocument();
    expect(
      screen.getByText("Confirm distributor slotting fees.")
    ).toBeInTheDocument();
    expect(
      screen.getByText("Shortlist 3 national specialty distributors.")
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Markdown" }));
    expect(screen.getByText(/# Market Entry Plan/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Copy Markdown" }));
    expect(writeText).toHaveBeenCalledWith(
      "# Market Entry Plan\n\nRecommended: North America"
    );
    expect(screen.getByRole("button", { name: "Copied!" })).toBeInTheDocument();
  });
});
