import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis } from "../../test/fixtures";
import { SharedReportPage } from "./SharedReportPage";

describe("SharedReportPage", () => {
  it("loads a read-only snapshot and hides owner Share controls", async () => {
    const sample = makeAnalysis({ id: "snap-1", status: "approved" });
    vi.spyOn(api, "getSharedSnapshot").mockResolvedValueOnce({
      ...sample,
      analysis_id: sample.id,
      expires_at: "2026-12-30T10:00:00Z",
    });

    render(<SharedReportPage token="tok-abc" onBack={vi.fn()} />);

    await waitFor(() =>
      expect(screen.getByText("Shared Snapshot")).toBeInTheDocument()
    );
    expect(screen.getByText("82.50 / 100")).toBeInTheDocument();
    expect(
      screen.queryByRole("button", { name: "Share Link" })
    ).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Export CSV" })).toBeInTheDocument();
  });

  it("shows 404 Link unavailable view on expired or invalid tokens", async () => {
    const user = userEvent.setup();
    const onBack = vi.fn();
    vi.spyOn(api, "getSharedSnapshot").mockRejectedValueOnce(
      new Error("Snapshot expired")
    );

    render(<SharedReportPage token="expired-tok" onBack={onBack} />);

    await waitFor(() =>
      expect(screen.getByText("Link unavailable")).toBeInTheDocument()
    );
    expect(screen.getByText("Snapshot expired")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Return to Terravyn" }));
    expect(onBack).toHaveBeenCalledTimes(1);
  });
});
