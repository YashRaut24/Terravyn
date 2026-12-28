import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis } from "../../test/fixtures";
import { ReportView } from "./ReportView";

describe("ReportView", () => {
  it("renders loading, failure, and empty states when report is null", () => {
    const { rerender } = render(
      <ReportView analysis={makeAnalysis({ status: "running", report: null })} />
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
      <ReportView analysis={makeAnalysis({ status: "cancelled", report: null })} />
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
    expect(screen.getAllByText("high confidence").length).toBeGreaterThanOrEqual(2);
    expect(screen.getAllByText("Source: example.com ↗").length).toBeGreaterThanOrEqual(
      1
    );
    expect(screen.getByText("Source: Tool evidence (no URL)")).toBeInTheDocument();
    expect(screen.getByText("Cited Sources (2)")).toBeInTheDocument();
    expect(screen.getByText("Confirm distributor slotting fees.")).toBeInTheDocument();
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
    expect(screen.getAllByText("Invalid or unsupported URL omitted")).toHaveLength(2);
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

  it("toggles and persists thumbs up/down report feedback", async () => {
    window.localStorage.clear();
    const user = userEvent.setup();
    const onFeedback = vi.fn();
    const analysis = makeAnalysis({ id: "fb-1" });

    const { unmount } = render(
      <ReportView analysis={analysis} onFeedback={onFeedback} />
    );

    const upBtn = screen.getByRole("button", { name: /Helpful/i });
    const downBtn = screen.getByRole("button", { name: /Needs work/i });
    expect(upBtn).toHaveAttribute("aria-pressed", "false");
    expect(downBtn).toHaveAttribute("aria-pressed", "false");

    await user.click(upBtn);
    expect(upBtn).toHaveAttribute("aria-pressed", "true");
    expect(onFeedback).toHaveBeenCalledWith("up", "fb-1");

    unmount();
    render(<ReportView analysis={analysis} onFeedback={onFeedback} />);
    expect(screen.getByRole("button", { name: /Helpful/i })).toHaveAttribute(
      "aria-pressed",
      "true"
    );

    await user.click(screen.getByRole("button", { name: /Helpful/i }));
    expect(screen.getByRole("button", { name: /Helpful/i })).toHaveAttribute(
      "aria-pressed",
      "false"
    );
    expect(onFeedback).toHaveBeenLastCalledWith(null, "fb-1");
  });

  it("creates, lists, and revokes shareable snapshot links for owners", async () => {
    const user = userEvent.setup();
    const onNotify = vi.fn();
    const analysis = makeAnalysis({ id: "share-ui-1" });

    vi.spyOn(api, "listShareLinks").mockResolvedValueOnce([]);
    vi.spyOn(api, "createShareLink").mockResolvedValueOnce({
      id: "sh-1",
      analysis_id: "share-ui-1",
      token: "tok-xyz",
      share_url: "http://localhost:5173/shared/tok-xyz",
      expires_at: "2026-12-28T10:00:00Z",
      created_at: "2026-12-21T10:00:00Z",
    });
    vi.spyOn(api, "revokeShareLink").mockResolvedValueOnce({
      status: "revoked",
      id: "sh-1",
    });

    render(<ReportView analysis={analysis} canShare onNotify={onNotify} />);

    await user.click(screen.getByRole("button", { name: "Share Link" }));
    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Create Share Link" })
      ).toBeInTheDocument()
    );

    await user.click(screen.getByRole("button", { name: "Create Share Link" }));
    await waitFor(() =>
      expect(screen.getByLabelText("Shareable snapshot URL")).toHaveValue(
        "http://localhost:5173/shared/tok-xyz"
      )
    );

    await user.click(screen.getByRole("button", { name: "Revoke" }));
    await waitFor(() =>
      expect(screen.queryByRole("button", { name: "Revoke" })).not.toBeInTheDocument()
    );
  });

  it("persists report vote and per-claim inaccurate/stale disputes to backend", async () => {
    window.localStorage.clear();
    const user = userEvent.setup();
    const onNotify = vi.fn();
    const analysis = makeAnalysis({ id: "persist-fb-1" });

    vi.spyOn(api, "getAnalysisFeedback").mockResolvedValueOnce({
      report_vote: null,
      claim_disputes: {},
    });
    const voteSpy = vi.spyOn(api, "submitReportFeedback").mockResolvedValueOnce({
      report_vote: "down",
      claim_disputes: {},
    });
    const disputeSpy = vi.spyOn(api, "submitClaimDispute").mockResolvedValueOnce({
      report_vote: "down",
      claim_disputes: {
        "f-north-america-demand": {
          finding_id: "f-north-america-demand",
          reason: "stale",
          updated_at: "2026-12-22T10:00:00Z",
        },
      },
    });

    render(<ReportView analysis={analysis} persistFeedback onNotify={onNotify} />);

    await user.click(screen.getByRole("button", { name: /Needs work/i }));
    await waitFor(() => expect(voteSpy).toHaveBeenCalledWith("persist-fb-1", "down"));

    const staleButtons = screen.getAllByRole("button", { name: "Mark stale" });
    await user.click(staleButtons[0]);
    await waitFor(() =>
      expect(disputeSpy).toHaveBeenCalledWith(
        "persist-fb-1",
        "f-north-america-demand",
        "stale"
      )
    );
    await waitFor(() =>
      expect(screen.getAllByText("Flagged: stale").length).toBeGreaterThanOrEqual(1)
    );
  });
});
