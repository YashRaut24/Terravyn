import { useCallback, useEffect, useState } from "react";

import { getSharedSnapshot } from "../../api/client";
import { LiveTraceView } from "../../components/LiveTraceView/LiveTraceView";
import { ReportView } from "../../components/ReportView/ReportView";
import { ScoreTable } from "../../components/ScoreTable/ScoreTable";
import { getErrorMessage } from "../../utils/errors";
import "./SharedReportPage.css";

function formatDate(iso) {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleString();
}

export function SharedReportPage({ token, onBack, onNotify = null }) {
  const [snapshot, setSnapshot] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadSnapshot = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getSharedSnapshot(token);
      setSnapshot(data);
    } catch (err) {
      setError(
        getErrorMessage(
          err,
          "This shared report link is invalid, expired, or has been revoked."
        )
      );
    } finally {
      setLoading(false);
    }
  }, [token]);

  useEffect(() => {
    void loadSnapshot();
  }, [loadSnapshot]);

  const analysis = snapshot
    ? {
        ...snapshot,
        id: snapshot.analysis_id,
      }
    : null;

  return (
    <div className="shared-report-page">
      <section
        className="card shared-report-banner"
        aria-label="Shared report snapshot"
      >
        <div className="shared-report-top">
          <div>
            <div className="shared-report-title-row">
              <span className="eyebrow">Shared Snapshot</span>
              <span className="badge">Read-only</span>
            </div>
            <h2>{snapshot ? snapshot.product : "Shared Market-Entry Report"}</h2>
            {snapshot && (
              <p className="muted-text">
                {snapshot.price_band} · {snapshot.target_customer} · Link expires{" "}
                {formatDate(snapshot.expires_at)}
              </p>
            )}
          </div>
          {onBack && (
            <button type="button" className="btn-secondary" onClick={onBack}>
              Back to Terravyn
            </button>
          )}
        </div>
      </section>

      {loading && (
        <section className="card">
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>Loading shared report snapshot...</span>
          </div>
        </section>
      )}

      {!loading && error && (
        <section className="card error-page-card" role="alert">
          <span className="error-page-code">404</span>
          <h2>Link unavailable</h2>
          <p className="muted-text">{error}</p>
          {onBack && (
            <button type="button" className="btn-primary" onClick={onBack}>
              Return to Terravyn
            </button>
          )}
        </section>
      )}

      {!loading && !error && analysis && (
        <>
          <ScoreTable analysis={analysis} />
          <ReportView analysis={analysis} readOnly onNotify={onNotify} />
          <LiveTraceView
            analysis={analysis}
            onAnalysisUpdate={() => {}}
            onTraceEvent={() => {}}
          />
        </>
      )}
    </div>
  );
}

export default SharedReportPage;
