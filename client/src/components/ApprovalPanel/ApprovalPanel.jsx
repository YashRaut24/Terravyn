import { useEffect, useState } from "react";

import {
  approveAnalysis,
  cancelAnalysis,
  deleteAnalysis,
  rejectAnalysis,
  rerunAnalysis,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./ApprovalPanel.css";

function defaultRegionFor(analysis) {
  return (
    analysis.approved_region ||
    analysis.report?.recommended_region ||
    analysis.comparison?.recommended_region ||
    analysis.regions?.[0] ||
    ""
  );
}

export function ApprovalPanel({ analysis, onApproved, onDeleted, userRole = "owner" }) {
  const canDecide = userRole === "owner" || userRole === "approver";
  const canManage = userRole === "owner";
  const [selectedRegion, setSelectedRegion] = useState(() =>
    defaultRegionFor(analysis)
  );
  const [note, setNote] = useState("");
  const [feedback, setFeedback] = useState(analysis.feedback ?? "");
  const [showRerun, setShowRerun] = useState(false);
  const [confirmDelete, setConfirmDelete] = useState(false);
  const [submitting, setSubmitting] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    setSelectedRegion(defaultRegionFor(analysis));
    setNote("");
    setFeedback(analysis.feedback ?? "");
    setShowRerun(false);
    setConfirmDelete(false);
    setError(null);
  }, [
    analysis.id,
    analysis.status,
    analysis.feedback,
    analysis.report?.recommended_region,
    analysis.comparison?.recommended_region,
  ]);

  const isActive = analysis.status === "pending" || analysis.status === "running";

  async function handleApprove() {
    setError(null);
    setSubmitting("approve");
    try {
      const updated = await approveAnalysis(analysis.id, {
        approved_region: selectedRegion || null,
        note: note.trim() || null,
      });
      onApproved(updated);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to approve analysis."));
    } finally {
      setSubmitting(null);
    }
  }

  async function handleReject() {
    setError(null);
    setSubmitting("reject");
    try {
      const updated = await rejectAnalysis(analysis.id, {
        reason: note.trim() || null,
      });
      onApproved(updated);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to reject analysis."));
    } finally {
      setSubmitting(null);
    }
  }

  async function handleCancel() {
    setError(null);
    setSubmitting("cancel");
    try {
      const updated = await cancelAnalysis(analysis.id);
      onApproved(updated);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to cancel active run."));
    } finally {
      setSubmitting(null);
    }
  }

  async function handleRerun(event) {
    event.preventDefault();
    const cleaned = feedback.trim();
    if (!cleaned) {
      setError("Please enter feedback describing what the re-run should focus on.");
      return;
    }
    setError(null);
    setSubmitting("rerun");
    try {
      const updated = await rerunAnalysis(analysis.id, cleaned);
      setShowRerun(false);
      onApproved(updated);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to re-run analysis."));
    } finally {
      setSubmitting(null);
    }
  }

  async function handleDelete() {
    setError(null);
    setSubmitting("delete");
    try {
      await deleteAnalysis(analysis.id);
      if (onDeleted) {
        onDeleted(analysis.id);
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to delete analysis."));
      setConfirmDelete(false);
    } finally {
      setSubmitting(null);
    }
  }

  const cardVariant =
    analysis.status === "approved"
      ? "approval-card--approved"
      : analysis.status === "awaiting_approval"
        ? "approval-card--pending"
        : analysis.status === "rejected" || analysis.status === "cancelled"
          ? "approval-card--rejected"
          : "";

  return (
    <section
      className={`card approval-card ${cardVariant}`}
      aria-label="Analysis lifecycle and review"
    >
      <div className="approval-header">
        <div>
          <div className="hitl-header-actions">
            <span className={`badge badge--${analysis.status}`}>{analysis.status}</span>
            {userRole && userRole !== "owner" && (
              <span className={`badge badge--${userRole}`}>Role: {userRole}</span>
            )}
          </div>
          <h2>
            {isActive
              ? "Research In Progress"
              : analysis.status === "approved"
                ? "Decision Approved"
                : analysis.status === "rejected"
                  ? "Decision Rejected"
                  : analysis.status === "cancelled"
                    ? "Run Cancelled"
                    : analysis.status === "failed"
                      ? "Run Failed"
                      : "Review & Approve Market-Entry Plan"}
          </h2>
          <p className="muted-text">
            {isActive && "Live agent tasks are running across your target regions."}
            {analysis.status === "awaiting_approval" &&
              "Research, scoring, and grounded report are complete. Approve, reject, or re-run with feedback."}
            {analysis.status === "approved" &&
              `${
                analysis.approved_region
                  ? `Approved target region: ${analysis.approved_region}`
                  : "Analysis approved."
              }${
                analysis.approved_at
                  ? ` · ${new Date(analysis.approved_at).toLocaleString()}`
                  : ""
              }`}
            {analysis.status === "rejected" &&
              `Rejected${
                analysis.rejected_at
                  ? ` · ${new Date(analysis.rejected_at).toLocaleString()}`
                  : ""
              }. Adjust feedback below to launch a revised run.`}
            {analysis.status === "cancelled" &&
              "This analysis was cancelled before completion. Re-run with feedback or delete it."}
            {analysis.status === "failed" &&
              (analysis.error || "An unexpected error stopped the research run.")}
          </p>
        </div>

        <div className="hitl-header-actions">
          {isActive ? (
            <button
              type="button"
              className="btn-danger"
              onClick={handleCancel}
              disabled={submitting !== null || !canManage}
            >
              {submitting === "cancel" ? "Cancelling..." : "Cancel Run"}
            </button>
          ) : (
            <>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setError(null);
                  setShowRerun((prev) => !prev);
                }}
                disabled={submitting !== null || !canManage}
              >
                {showRerun ? "Close Feedback" : "Re-run with Feedback"}
              </button>
              {!confirmDelete ? (
                <button
                  type="button"
                  className="btn-danger btn-sm"
                  onClick={() => setConfirmDelete(true)}
                  disabled={submitting !== null || !canManage}
                >
                  Delete
                </button>
              ) : (
                <div className="inline-confirm">
                  <button
                    type="button"
                    className="btn-danger btn-sm"
                    onClick={handleDelete}
                    disabled={submitting !== null || !canManage}
                  >
                    {submitting === "delete" ? "Deleting..." : "Confirm Delete"}
                  </button>
                  <button
                    type="button"
                    className="btn-secondary btn-sm"
                    onClick={() => setConfirmDelete(false)}
                    disabled={submitting !== null}
                  >
                    Keep
                  </button>
                </div>
              )}
            </>
          )}
        </div>
      </div>

      {analysis.approval_note && analysis.status === "approved" && (
        <p className="approval-note">
          <strong>Approval note:</strong> {analysis.approval_note}
        </p>
      )}

      {analysis.rejection_reason && analysis.status === "rejected" && (
        <p className="approval-note approval-note--rejected">
          <strong>Rejection reason:</strong> {analysis.rejection_reason}
        </p>
      )}

      {analysis.feedback && (
        <p className="approval-note">
          <strong>Active rerun feedback:</strong> {analysis.feedback}
        </p>
      )}

      {!canDecide && (
        <p className="rbac-notice" role="status">
          View-only role — an approver or owner must approve, reject, rerun, or delete
          this analysis.
        </p>
      )}

      {analysis.status === "awaiting_approval" && (
        <div className="approval-controls">
          <div className="form-field">
            <label htmlFor="approve-region-select">Target Region</label>
            <select
              id="approve-region-select"
              value={selectedRegion}
              onChange={(e) => setSelectedRegion(e.target.value)}
              disabled={submitting !== null || !canDecide}
            >
              {analysis.regions.map((region) => (
                <option key={region} value={region}>
                  {region}
                </option>
              ))}
            </select>
          </div>

          <div className="form-field approval-note-field">
            <label htmlFor="approve-note-input">
              Decision Note / Rejection Reason (optional)
            </label>
            <input
              id="approve-note-input"
              type="text"
              value={note}
              onChange={(e) => setNote(e.target.value)}
              placeholder="e.g. Approved for Q1 pilot or Need deeper B2B competitor data"
              disabled={submitting !== null || !canDecide}
            />
          </div>

          <div className="approval-submit hitl-decision-buttons">
            <button
              type="button"
              className="btn-approve"
              onClick={handleApprove}
              disabled={submitting !== null || !canDecide}
            >
              {submitting === "approve" ? "Approving..." : "Approve"}
            </button>
            <button
              type="button"
              className="btn-warning"
              onClick={handleReject}
              disabled={submitting !== null || !canDecide}
            >
              {submitting === "reject" ? "Rejecting..." : "Reject"}
            </button>
          </div>
        </div>
      )}

      {showRerun && !isActive && (
        <form className="rerun-form" onSubmit={handleRerun} noValidate>
          <div className="form-field">
            <label htmlFor="rerun-feedback-input">
              Feedback for Next Research Pass
            </label>
            <input
              id="rerun-feedback-input"
              type="text"
              value={feedback}
              onChange={(e) => setFeedback(e.target.value)}
              placeholder="e.g. Focus on B2B enterprise resellers and verify local compliance timelines"
              disabled={submitting !== null}
            />
          </div>
          <div className="rerun-actions">
            <button
              type="submit"
              className="btn-primary"
              disabled={submitting !== null || !feedback.trim()}
            >
              {submitting === "rerun" ? "Starting Re-run..." : "Launch Feedback Re-run"}
            </button>
          </div>
        </form>
      )}

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
