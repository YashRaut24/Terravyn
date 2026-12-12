import { useEffect, useState } from "react";
import axios from "axios";

import { approveAnalysis } from "../api/client";

function extractApproveError(error) {
  if (axios.isAxiosError(error)) {
    const detail = error.response?.data?.detail;
    if (typeof detail === "string" && detail.trim()) {
      return detail;
    }
    return error.message || "Failed to approve analysis.";
  }
  if (error instanceof Error) {
    return error.message;
  }
  return "Failed to approve analysis.";
}

function defaultRegionFor(analysis) {
  return (
    analysis.approved_region ||
    analysis.report?.recommended_region ||
    analysis.comparison?.recommended_region ||
    analysis.regions?.[0] ||
    ""
  );
}

export function ApprovalPanel({ analysis, onApproved }) {
  const [selectedRegion, setSelectedRegion] = useState(() =>
    defaultRegionFor(analysis)
  );
  const [note, setNote] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    setSelectedRegion(defaultRegionFor(analysis));
    setNote("");
    setError(null);
  }, [
    analysis.id,
    analysis.status,
    analysis.report?.recommended_region,
    analysis.comparison?.recommended_region,
  ]);

  if (analysis.status === "approved") {
    return (
      <section
        className="card approval-card approval-card--approved"
        aria-label="Analysis approval status"
      >
        <div className="approval-header">
          <div>
            <span className="badge badge--approved">Approved</span>
            <h2>Decision Approved</h2>
            <p className="muted-text">
              {analysis.approved_region
                ? `Approved target region: ${analysis.approved_region}`
                : "Analysis approved."}
              {analysis.approved_at
                ? ` · ${new Date(analysis.approved_at).toLocaleString()}`
                : ""}
            </p>
          </div>
        </div>
        {analysis.approval_note && (
          <p className="approval-note">
            <strong>Approval note:</strong> {analysis.approval_note}
          </p>
        )}
      </section>
    );
  }

  if (analysis.status !== "awaiting_approval") {
    return null;
  }

  async function handleApprove() {
    setError(null);
    setSubmitting(true);
    try {
      const updated = await approveAnalysis(analysis.id, {
        approved_region: selectedRegion || null,
        note: note.trim() || null,
      });
      onApproved(updated);
    } catch (err) {
      setError(extractApproveError(err));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <section
      className="card approval-card approval-card--pending"
      aria-label="Approval required"
    >
      <div className="approval-header">
        <div>
          <span className="badge badge--awaiting_approval">
            awaiting_approval
          </span>
          <h2>Review & Approve Market-Entry Plan</h2>
          <p className="muted-text">
            Research, scoring, and grounded report are complete. Confirm the target region and approve to finalize this analysis.
          </p>
        </div>
      </div>

      <div className="approval-controls">
        <div className="form-field">
          <label htmlFor="approve-region-select">Approved Region</label>
          <select
            id="approve-region-select"
            value={selectedRegion}
            onChange={(e) => setSelectedRegion(e.target.value)}
            disabled={submitting}
          >
            {analysis.regions.map((region) => (
              <option key={region} value={region}>
                {region}
              </option>
            ))}
          </select>
        </div>

        <div className="form-field approval-note-field">
          <label htmlFor="approve-note-input">Approval Note (optional)</label>
          <input
            id="approve-note-input"
            type="text"
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder="e.g. Approved for Q1 pilot budget"
            disabled={submitting}
          />
        </div>

        <div className="approval-submit">
          <button
            type="button"
            className="btn-approve"
            onClick={handleApprove}
            disabled={submitting}
          >
            {submitting ? "Approving..." : "Approve Analysis"}
          </button>
        </div>
      </div>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}
