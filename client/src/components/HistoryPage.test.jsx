import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeAnalysis } from "../test/fixtures";
import { HistoryPage } from "./HistoryPage";

describe("HistoryPage", () => {
  it("loads analyses, supports status/search filtering, and resets empty filters", async () => {
    const user = userEvent.setup();
    const a1 = makeAnalysis({
      id: "a1",
      product: "Insulated Bottle",
      status: "awaiting_approval",
    });
    const a2 = makeAnalysis({
      id: "a2",
      product: "Solar Lamp",
      status: "rejected",
      rejected_at: "2026-12-01T11:00:00Z",
    });
    const listSpy = vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [a1, a2],
      next_cursor: null,
      has_more: false,
    });
    const onAnalysesLoaded = vi.fn();

    render(
      <HistoryPage
        analyses={[a1, a2]}
        selectedId="a1"
        onAnalysesLoaded={onAnalysesLoaded}
        onSelectAnalysis={vi.fn()}
        onAnalysisUpdated={vi.fn()}
        onAnalysisDeleted={vi.fn()}
      />
    );

    await waitFor(() => {
      expect(listSpy).toHaveBeenCalledWith({ limit: 20 });
      expect(onAnalysesLoaded).toHaveBeenCalledWith([a1, a2], true);
    });

    await user.type(screen.getByLabelText("Search analyses"), "Nonexistent");
    expect(
      screen.getByText("No analyses match the selected filters.")
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Reset Filters" }));
    expect(screen.getByText("Insulated Bottle")).toBeInTheDocument();
    expect(screen.getByText("Solar Lamp")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "rejected" }));
    expect(listSpy).toHaveBeenLastCalledWith({
      status: "rejected",
      limit: 20,
    });
  });

  it("opens full analysis, cancels active runs, and confirms deletions", async () => {
    const user = userEvent.setup();
    const active = makeAnalysis({
      id: "a-run",
      product: "Smart Mug",
      status: "running",
    });
    const done = makeAnalysis({
      id: "a-done",
      product: "Trail Watch",
      status: "approved",
    });
    const cancelled = { ...active, status: "cancelled" };

    vi.spyOn(api, "listAnalyses").mockResolvedValue({
      items: [active, done],
      next_cursor: "cursor-2",
      has_more: true,
    });
    const getSpy = vi.spyOn(api, "getAnalysis").mockResolvedValueOnce(done);
    const cancelSpy = vi.spyOn(api, "cancelAnalysis").mockResolvedValueOnce(cancelled);
    const deleteSpy = vi
      .spyOn(api, "deleteAnalysis")
      .mockResolvedValueOnce({ deleted: true });

    const onSelectAnalysis = vi.fn();
    const onAnalysisUpdated = vi.fn();
    const onAnalysisDeleted = vi.fn();

    render(
      <HistoryPage
        analyses={[active, done]}
        selectedId={null}
        onAnalysesLoaded={vi.fn()}
        onSelectAnalysis={onSelectAnalysis}
        onAnalysisUpdated={onAnalysisUpdated}
        onAnalysisDeleted={onAnalysisDeleted}
      />
    );

    await waitFor(() =>
      expect(
        screen.getByRole("button", { name: "Load More Analyses" })
      ).toBeInTheDocument()
    );

    const openButtons = screen.getAllByRole("button", { name: "Open Analysis" });
    await user.click(openButtons[1]);
    expect(getSpy).toHaveBeenCalledWith("a-done");
    expect(onSelectAnalysis).toHaveBeenCalledWith(done);

    await user.click(screen.getByRole("button", { name: "Cancel" }));
    expect(cancelSpy).toHaveBeenCalledWith("a-run");
    expect(onAnalysisUpdated).toHaveBeenCalledWith(cancelled);

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Confirm" }));
    expect(deleteSpy).toHaveBeenCalledWith("a-done");
    expect(onAnalysisDeleted).toHaveBeenCalledWith("a-done");
  });
});
