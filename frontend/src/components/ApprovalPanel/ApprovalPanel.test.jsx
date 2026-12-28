import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it, vi } from "vitest";

import * as api from "../../api/client";
import { makeAnalysis } from "../../test/fixtures";
import { ApprovalPanel } from "./ApprovalPanel";

describe("ApprovalPanel", () => {
  it("cancels an active running analysis", async () => {
    const user = userEvent.setup();
    const active = makeAnalysis({ status: "running" });
    const cancelled = makeAnalysis({ status: "cancelled" });
    const cancelSpy = vi.spyOn(api, "cancelAnalysis").mockResolvedValueOnce(cancelled);
    const onApproved = vi.fn();

    render(
      <ApprovalPanel analysis={active} onApproved={onApproved} onDeleted={vi.fn()} />
    );

    expect(screen.getByText("Research In Progress")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Cancel Run" }));

    expect(cancelSpy).toHaveBeenCalledWith(active.id);
    expect(onApproved).toHaveBeenCalledWith(cancelled);
  });

  it("approves or rejects an awaiting_approval analysis with selected region and note", async () => {
    const user = userEvent.setup();
    const awaiting = makeAnalysis({ status: "awaiting_approval" });
    const approved = makeAnalysis({
      status: "approved",
      approved_region: "Western Europe",
      approval_note: "Prioritize EU",
      approved_at: "2026-12-01T12:00:00Z",
    });
    const rejected = makeAnalysis({
      status: "rejected",
      rejection_reason: "Need competitor margins",
      rejected_at: "2026-12-01T12:05:00Z",
    });
    const approveSpy = vi.spyOn(api, "approveAnalysis").mockResolvedValueOnce(approved);
    const rejectSpy = vi.spyOn(api, "rejectAnalysis").mockResolvedValueOnce(rejected);
    const onApproved = vi.fn();

    render(
      <ApprovalPanel analysis={awaiting} onApproved={onApproved} onDeleted={vi.fn()} />
    );

    await user.selectOptions(screen.getByLabelText("Target Region"), "Western Europe");
    await user.type(
      screen.getByLabelText("Decision Note / Rejection Reason (optional)"),
      "Prioritize EU"
    );
    await user.click(screen.getByRole("button", { name: "Approve" }));

    expect(approveSpy).toHaveBeenCalledWith(awaiting.id, {
      approved_region: "Western Europe",
      note: "Prioritize EU",
    });
    expect(onApproved).toHaveBeenCalledWith(approved);

    await user.clear(
      screen.getByLabelText("Decision Note / Rejection Reason (optional)")
    );
    await user.type(
      screen.getByLabelText("Decision Note / Rejection Reason (optional)"),
      "Need competitor margins"
    );
    await user.click(screen.getByRole("button", { name: "Reject" }));

    expect(rejectSpy).toHaveBeenCalledWith(awaiting.id, {
      reason: "Need competitor margins",
    });
    expect(onApproved).toHaveBeenCalledWith(rejected);
  });

  it("launches feedback re-run and executes confirmed deletion", async () => {
    const user = userEvent.setup();
    const rejected = makeAnalysis({
      status: "rejected",
      rejection_reason: "Too broad",
      rejected_at: "2026-12-01T12:05:00Z",
    });
    const rerunResult = makeAnalysis({
      status: "running",
      feedback: "Check enterprise B2B channels",
    });
    const rerunSpy = vi.spyOn(api, "rerunAnalysis").mockResolvedValueOnce(rerunResult);
    const deleteSpy = vi
      .spyOn(api, "deleteAnalysis")
      .mockResolvedValueOnce({ deleted: true });
    const onApproved = vi.fn();
    const onDeleted = vi.fn();

    render(
      <ApprovalPanel
        analysis={rejected}
        onApproved={onApproved}
        onDeleted={onDeleted}
      />
    );

    expect(screen.getByText(/Too broad/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Re-run with Feedback" }));
    await user.type(
      screen.getByLabelText("Feedback for Next Research Pass"),
      "Check enterprise B2B channels"
    );
    await user.click(screen.getByRole("button", { name: "Launch Feedback Re-run" }));

    expect(rerunSpy).toHaveBeenCalledWith(rejected.id, "Check enterprise B2B channels");
    expect(onApproved).toHaveBeenCalledWith(rerunResult);

    await user.click(screen.getByRole("button", { name: "Delete" }));
    await user.click(screen.getByRole("button", { name: "Confirm Delete" }));

    expect(deleteSpy).toHaveBeenCalledWith(rejected.id);
    expect(onDeleted).toHaveBeenCalledWith(rejected.id);
  });

  it("disables decision and owner actions for viewer role (RBAC)", () => {
    const awaiting = makeAnalysis({ status: "awaiting_approval" });

    render(
      <ApprovalPanel
        analysis={awaiting}
        userRole="viewer"
        onApproved={vi.fn()}
        onDeleted={vi.fn()}
      />
    );

    expect(screen.getByText("Role: viewer")).toBeInTheDocument();
    expect(screen.getByText(/View-only role/i)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Approve" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Reject" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Re-run with Feedback" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Delete" })).toBeDisabled();
  });
});
