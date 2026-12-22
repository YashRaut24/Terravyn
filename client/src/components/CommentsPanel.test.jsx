import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { makeAnalysis, makeUser } from "../test/fixtures";
import { CommentsPanel } from "./CommentsPanel";

describe("CommentsPanel", () => {
  it("loads, posts, and deletes approval-gate comments", async () => {
    const user = userEvent.setup();
    const currentUser = makeUser({ id: "u1", name: "Alice" });
    const analysis = makeAnalysis({ id: "cmt-run-1", owner_id: "u1" });

    vi.spyOn(api, "listAnalysisComments").mockResolvedValueOnce([]);
    vi.spyOn(api, "listWorkspaces").mockResolvedValueOnce([]);
    const postSpy = vi.spyOn(api, "postAnalysisComment").mockResolvedValueOnce({
      id: "c1",
      analysis_id: "cmt-run-1",
      author_id: "u1",
      author_name: "Alice",
      author_role: "owner",
      body: "Ready for final sign-off.",
      created_at: "2026-12-22T11:00:00Z",
    });
    const delSpy = vi
      .spyOn(api, "deleteAnalysisComment")
      .mockResolvedValueOnce({ status: "deleted", id: "c1" });

    render(
      <CommentsPanel
        analysis={analysis}
        currentUser={currentUser}
        onAnalysisUpdated={vi.fn()}
        onNotify={vi.fn()}
      />
    );

    await user.type(
      screen.getByLabelText("Add approval comment"),
      "Ready for final sign-off."
    );
    await user.click(screen.getByRole("button", { name: "Post Comment" }));

    await waitFor(() =>
      expect(postSpy).toHaveBeenCalledWith("cmt-run-1", "Ready for final sign-off.")
    );
    expect(screen.getByText("Ready for final sign-off.")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await waitFor(() => expect(delSpy).toHaveBeenCalledWith("cmt-run-1", "c1"));
    expect(screen.queryByText("Ready for final sign-off.")).not.toBeInTheDocument();
  });
});
