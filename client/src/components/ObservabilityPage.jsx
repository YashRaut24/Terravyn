import { useCallback, useEffect, useState } from "react";

import { getObservability } from "../api/client";
import { getErrorMessage } from "../utils/errors";

function formatNumber(value) {
  return Number(value ?? 0).toLocaleString();
}

function formatCostUsd(value) {
  const numeric = Number(value ?? 0);
  if (!Number.isFinite(numeric)) return "$0.0000";
  return `$${numeric.toFixed(numeric < 0.01 && numeric > 0 ? 6 : 4)}`;
}

function formatDuration(ms) {
  const numeric = Number(ms ?? 0);
  if (!Number.isFinite(numeric) || numeric <= 0) return "—";
  if (numeric >= 1000) {
    return `${(numeric / 1000).toFixed(2)} s`;
  }
  return `${numeric.toFixed(0)} ms`;
}

export function ObservabilityPage() {
  const [summary, setSummary] = useState(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState(null);

  const loadSummary = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await getObservability();
      setSummary(data);
    } catch (err) {
      setError(getErrorMessage(err, "Unable to load usage and observability metrics."));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadSummary();
  }, [loadSummary]);

  const successRate =
    summary && summary.total_analyses > 0
      ? `${((summary.completed_analyses / summary.total_analyses) * 100).toFixed(0)}%`
      : "—";

  return (
    <section className="card" aria-label="Usage and observability">
      <div className="section-header observability-header">
        <div>
          <h2>Usage &amp; Observability</h2>
          <p className="muted-text">
            Aggregated LLM token usage, estimated spend, cache efficiency, and run
            latency for your account.
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary btn-sm"
          onClick={() => void loadSummary()}
          disabled={loading}
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      {error && (
        <div className="form-error error-banner" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => void loadSummary()}
            disabled={loading}
          >
            Retry
          </button>
        </div>
      )}

      {loading && !summary ? (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>Loading usage metrics...</span>
        </div>
      ) : summary ? (
        <>
          <div className="observability-grid">
            <div className="metric-box">
              <span className="metric-label">Total Analyses</span>
              <strong className="metric-value">
                {formatNumber(summary.total_analyses)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Completed / Failed</span>
              <strong className="metric-value">
                {formatNumber(summary.completed_analyses)} /{" "}
                {formatNumber(summary.failed_analyses)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Completion Rate</span>
              <strong className="metric-value">{successRate}</strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Estimated Spend</span>
              <strong className="metric-value">
                {formatCostUsd(summary.total_estimated_cost_usd)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Total LLM Calls</span>
              <strong className="metric-value">
                {formatNumber(summary.total_llm_calls)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Total Tokens</span>
              <strong className="metric-value">
                {formatNumber(summary.total_tokens)}
              </strong>
              <span className="metric-sub">
                {formatNumber(summary.total_prompt_tokens)} prompt ·{" "}
                {formatNumber(summary.total_completion_tokens)} completion
              </span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Avg Run Duration</span>
              <strong className="metric-value">
                {formatDuration(summary.avg_duration_ms)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Avg LLM Latency</span>
              <strong className="metric-value">
                {formatDuration(summary.avg_llm_latency_ms)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Search Cache Hits</span>
              <strong className="metric-value">
                {formatNumber(summary.total_search_cache_hits)}
              </strong>
            </div>
          </div>

          {summary.total_analyses === 0 && (
            <p className="empty-state">
              No completed runs yet. Launch a market-entry analysis to populate token,
              cost, and latency telemetry.
            </p>
          )}
        </>
      ) : null}
    </section>
  );
}

export default ObservabilityPage;
