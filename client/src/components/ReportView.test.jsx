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

  it("blocks unsafe non-http(s) and malformed source_url values from rendering as links", () => {
    const analysis = makeAnalysis();
    const naFindings = analysis.agent_states["North America"].findings;
    const weFindings = analysis.agent_states["Western Europe"].findings;
    naFindings[0] = {
      ...naFindings[0],
      source_url: "javascript:alert(1)",
    };
    weFindings[0] = {
      ...weFindings[0],
      source_url: "data:text/html,<script>alert(1)</script>",
    };

    render(<ReportView analysis={analysis} />);

    expect(screen.queryAllByRole("link")).toHaveLength(0);
    expect(
      screen.getAllByText("Source: Invalid URL omitted").length
    ).toBeGreaterThanOrEqual(2);
    expect(
      screen.getAllByText("Invalid or unsupported URL omitted")
    ).toHaveLength(2);
  });

  it("allows valid http and https source_url values as external links", () => {
    const analysis = makeAnalysis();
    const naFindings = analysis.agent_states["North America"].findings;
    const weFindings = analysis.agent_states["Western Europe"].findings;
    naFindings[0] = {
      ...naFindings[0],
      source_url: "https://example.com/report",
    };
    weFindings[0] = {
      ...weFindings[0],
      source_url: "http://docs.example.org/entry",
    };

    render(<ReportView analysis={analysis} />);

    const links = screen.getAllByRole("link");
    expect(links.length).toBeGreaterThanOrEqual(2);
    for (const link of links) {
      expect(link.getAttribute("href")).toMatch(/^https?:\/\//);
      expect(link).toHaveAttribute("rel", "noreferrer noopener");
      expect(link).toHaveAttribute("target", "_blank");
    }
  });
});
