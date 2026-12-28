import { useEffect, useState } from "react";

import { getAnalysis, listWorkspaces } from "../../api/client";
import { ApprovalPanel } from "../../components/ApprovalPanel/ApprovalPanel";
import { CommentsPanel } from "../../components/CommentsPanel/CommentsPanel";
import { LiveTraceView } from "../../components/LiveTraceView/LiveTraceView";
import { ReportView } from "../../components/ReportView/ReportView";
import { ScoreTable } from "../../components/ScoreTable/ScoreTable";
import { WhatIfPricing } from "../../components/WhatIfPricing/WhatIfPricing";
import { useAuth } from "../../context/AuthContext";
import { Link } from "../../router/Router";
import { getErrorMessage } from "../../utils/errors";
import "./AnalysisDetailPage.css";

export function AnalysisDetailPage({
  analysisId,
  analyses = [],
  onAnalysisUpdate,
  onAnalysisDeleted,
  onTraceEvent,
  onReportFeedback,
  onSaveWeights,
  onNotify,
}) {
  const { user } = useAuth();
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);
  const [userRole, setUserRole] = useState("owner");

  const analysis = analyses.find((item) => item.id === analysisId) ?? null;

  useEffect(() => {
    if (!analysisId) return;
    let cancelled = false;
    setLoading(true);
    setError(null);
    void getAnalysis(analysisId)
      .then((fresh) => {
        if (!cancelled) {
          onAnalysisUpdate(fresh);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getErrorMessage(err, "Failed to load analysis details."));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoading(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [analysisId, onAnalysisUpdate]);

  useEffect(() => {
    if (!analysis || !user) {
      setUserRole("owner");
      return;
    }
    if (!analysis.owner_id || analysis.owner_id === user.id) {
      setUserRole("owner");
      return;
    }
    let cancelled = false;
    void listWorkspaces()
      .then((items) => {
        if (cancelled) return;
        const list = Array.isArray(items) ? items : [];
        const wsIds = Array.isArray(analysis.workspace_ids)
          ? analysis.workspace_ids
          : [];
        const matching = list.filter((w) => wsIds.includes(w.id));
        if (matching.some((w) => w.my_role === "owner" || w.my_role === "approver")) {
          setUserRole("approver");
        } else if (matching.length > 0) {
          setUserRole("viewer");
        } else {
          setUserRole("viewer");
        }
      })
      .catch(() => {
        if (!cancelled) setUserRole("viewer");
      });
    return () => {
      cancelled = true;
    };
  }, [analysis, user]);

  return (
    <div className="analysis-detail-page">
      <div className="page-header">
        <div>
          <h1>{analysis ? analysis.product : "Analysis Details"}</h1>
          {analysis && (
            <div className="analysis-detail-meta">
              <span className={`badge badge--${analysis.status}`}>
                {analysis.status}
              </span>
              <span className={`badge badge--${userRole}`}>Role: {userRole}</span>
              <span className="muted-text">
                {analysis.price_band} · {analysis.target_customer} ·{" "}
                {analysis.regions.join(", ")}
              </span>
            </div>
          )}
        </div>
        <div className="page-header-actions">
          <Link to="/history" className="btn-secondary btn-sm">
            ← History
          </Link>
          <Link to="/new" className="btn-primary btn-sm">
            + New Analysis
          </Link>
        </div>
      </div>

      {error && (
        <div className="form-error error-banner" role="alert">
          <span>{error}</span>
        </div>
      )}

      {loading && !analysis && (
        <section className="card">
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>Loading analysis details...</span>
          </div>
        </section>
      )}

      {analysis && (
        <>
          <ApprovalPanel
            analysis={analysis}
            userRole={userRole}
            onApproved={onAnalysisUpdate}
            onDeleted={onAnalysisDeleted}
          />
          <CommentsPanel
            analysis={analysis}
            currentUser={user}
            onAnalysisUpdated={onAnalysisUpdate}
            onNotify={onNotify}
          />
          <ScoreTable
            analysis={analysis}
            canSaveWeights={userRole !== "viewer"}
            onSaveWeights={onSaveWeights}
          />
          <WhatIfPricing analysis={analysis} onAnalysisSaved={onAnalysisUpdate} />
          <ReportView
            analysis={analysis}
            onFeedback={onReportFeedback}
            onNotify={onNotify}
            canShare={Boolean(user)}
            persistFeedback={Boolean(user)}
          />
          <LiveTraceView
            analysis={analysis}
            onAnalysisUpdate={onAnalysisUpdate}
            onTraceEvent={onTraceEvent}
          />
        </>
      )}
    </div>
  );
}

export default AnalysisDetailPage;
