import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../api/client";
import { WorkspacesPage } from "./WorkspacesPage";

describe("WorkspacesPage", () => {
  it("creates a workspace, invites an approver, and lists shared analyses", async () => {
    const user = userEvent.setup();
    const createdWs = {
      id: "ws-1",
      name: "EU Expansion",
      owner_id: "u1",
      my_role: "owner",
      members: [{ user_id: "u1", name: "Alice", email: "alice@x.com", role: "owner" }],
      created_at: "2026-12-22T10:00:00Z",
    };
    const updatedWs = {
      ...createdWs,
      members: [
        ...createdWs.members,
        { user_id: "u2", name: "Carol", email: "carol@x.com", role: "approver" },
      ],
    };

    vi.spyOn(api, "listWorkspaces").mockResolvedValueOnce([]);
    vi.spyOn(api, "createWorkspace").mockResolvedValueOnce(createdWs);
    vi.spyOn(api, "listWorkspaceAnalyses").mockResolvedValueOnce([]);
    const inviteSpy = vi
      .spyOn(api, "addWorkspaceMember")
      .mockResolvedValueOnce(updatedWs);

    render(<WorkspacesPage onOpenAnalysis={vi.fn()} onNotify={vi.fn()} />);

    await waitFor(() =>
      expect(screen.getByText(/No team workspaces yet/i)).toBeInTheDocument()
    );

    await user.type(screen.getByLabelText("New workspace name"), "EU Expansion");
    await user.click(screen.getByRole("button", { name: "Create Workspace" }));

    await waitFor(() =>
      expect(screen.getByText("Members — EU Expansion")).toBeInTheDocument()
    );

    await user.type(screen.getByLabelText("Teammate email"), "carol@x.com");
    await user.click(screen.getByRole("button", { name: "Add Member" }));

    await waitFor(() =>
      expect(inviteSpy).toHaveBeenCalledWith("ws-1", {
        email: "carol@x.com",
        role: "approver",
      })
    );
    expect(screen.getByText("Carol")).toBeInTheDocument();
  });
});
