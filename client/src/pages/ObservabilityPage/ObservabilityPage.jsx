import { useCallback, useEffect, useState } from "react";

import { getObservability } from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./ObservabilityPage.css";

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

  const totalRuns = Number(summary?.total_analyses ?? 0);
  const completedRuns = Number(summary?.completed_analyses ?? 0);
  const failedRuns = Number(summary?.failed_analyses ?? 0);
  const otherRuns = Math.max(0, totalRuns - completedRuns - failedRuns);
  const completedPct = totalRuns > 0 ? (completedRuns / totalRuns) * 100 : 0;
  const failedPct = totalRuns > 0 ? (failedRuns / totalRuns) * 100 : 0;
  const otherPct = totalRuns > 0 ? (otherRuns / totalRuns) * 100 : 0;

  const totalTokens = Number(summary?.total_tokens ?? 0);
  const promptTokens = Number(summary?.total_prompt_tokens ?? 0);
  const completionTokens = Number(summary?.total_completion_tokens ?? 0);
  const promptPct = totalTokens > 0 ? (promptTokens / totalTokens) * 100 : 0;
  const completionPct = totalTokens > 0 ? (completionTokens / totalTokens) * 100 : 0;

  const avgCostPerRun =
    totalRuns > 0 ? Number(summary?.total_estimated_cost_usd ?? 0) / totalRuns : 0;
  const avgTokensPerRun = totalRuns > 0 ? Math.round(totalTokens / totalRuns) : 0;

  return (
    <section className="card" aria-label="Usage and observability">
      <div className="section-header observability-header">
        <div>
          <h2>Usage &amp; Costs</h2>
          <p className="muted-text">
            Track your completed runs, AI usage, estimated spend, speed, and report
            quality feedback.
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
              <span className="metric-sub">
                {totalRuns > 0 ? `${formatCostUsd(avgCostPerRun)} avg / run` : "—"}
              </span>
            </div>
            <div className="metric-box">
              <span className="metric-label">AI Requests</span>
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
                {totalRuns > 0
                  ? `${formatNumber(avgTokensPerRun)} avg / run`
                  : `${formatNumber(summary.total_prompt_tokens)} prompt · ${formatNumber(summary.total_completion_tokens)} completion`}
              </span>
            </div>
            <div className="metric-box">
              <span className="metric-label">Avg Run Duration</span>
              <strong className="metric-value">
                {formatDuration(summary.avg_duration_ms)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Average Response Time</span>
              <strong className="metric-value">
                {formatDuration(summary.avg_llm_latency_ms)}
              </strong>
            </div>
            <div className="metric-box">
              <span className="metric-label">Saved Search Reuses</span>
              <strong className="metric-value">
                {formatNumber(summary.total_search_cache_hits)}
              </strong>
            </div>
          </div>

          {summary.total_analyses > 0 && (
            <div className="observability-breakdowns">
              <div className="breakdown-card">
                <div className="breakdown-head">
                  <h3>Run Outcomes</h3>
                  <span className="muted-text">{formatNumber(totalRuns)} total</span>
                </div>
                <div
                  className="stacked-bar"
                  role="img"
                  aria-label={`Completed ${completedPct.toFixed(0)}%, Failed ${failedPct.toFixed(0)}%, Other ${otherPct.toFixed(0)}%`}
                >
                  {completedPct > 0 && (
                    <span
                      className="stacked-bar__seg stacked-bar__seg--ok"
                      style={{ width: `${completedPct}%` }}
                    />
                  )}
                  {failedPct > 0 && (
                    <span
                      className="stacked-bar__seg stacked-bar__seg--fail"
                      style={{ width: `${failedPct}%` }}
                    />
                  )}
                  {otherPct > 0 && (
                    <span
                      className="stacked-bar__seg stacked-bar__seg--other"
                      style={{ width: `${otherPct}%` }}
                    />
                  )}
                </div>
                <div className="breakdown-legend">
                  <span>
                    <i className="legend-dot legend-dot--ok" aria-hidden="true" />
                    Completed: {formatNumber(completedRuns)} ({completedPct.toFixed(0)}
                    %)
                  </span>
                  <span>
                    <i className="legend-dot legend-dot--fail" aria-hidden="true" />
                    Failed: {formatNumber(failedRuns)} ({failedPct.toFixed(0)}%)
                  </span>
                  {otherRuns > 0 && (
                    <span>
                      <i className="legend-dot legend-dot--other" aria-hidden="true" />
                      Active / Other: {formatNumber(otherRuns)} ({otherPct.toFixed(0)}%)
                    </span>
                  )}
                </div>
              </div>

              <div className="breakdown-card">
                <div className="breakdown-head">
                  <h3>Input vs. Output Usage</h3>
                  <span className="muted-text">{formatNumber(totalTokens)} tokens</span>
                </div>
                <div
                  className="stacked-bar"
                  role="img"
                  aria-label={`Prompt tokens ${promptPct.toFixed(0)}%, Completion tokens ${completionPct.toFixed(0)}%`}
                >
                  {promptPct > 0 && (
                    <span
                      className="stacked-bar__seg stacked-bar__seg--prompt"
                      style={{ width: `${promptPct}%` }}
                    />
                  )}
                  {completionPct > 0 && (
                    <span
                      className="stacked-bar__seg stacked-bar__seg--completion"
                      style={{ width: `${completionPct}%` }}
                    />
                  )}
                </div>
                <div className="breakdown-legend">
                  <span>
                    <i className="legend-dot legend-dot--prompt" aria-hidden="true" />
                    Prompt: {formatNumber(promptTokens)} ({promptPct.toFixed(0)}%)
                  </span>
                  <span>
                    <i
                      className="legend-dot legend-dot--completion"
                      aria-hidden="true"
                    />
                    Completion: {formatNumber(completionTokens)} (
                    {completionPct.toFixed(0)}%)
                  </span>
                </div>
              </div>
            </div>
          )}

          <div className="quality-metrics-section">
            <h3>Report Quality Feedback</h3>
            <div className="observability-grid quality-metrics-grid">
              <div className="metric-box">
                <span className="metric-label">Helpful Votes</span>
                <strong className="metric-value">
                  👍 {formatNumber(summary.feedback_thumbs_up)}
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">Needs Work Votes</span>
                <strong className="metric-value">
                  👎 {formatNumber(summary.feedback_thumbs_down)}
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">Helpfulness Rate</span>
                <strong className="metric-value">
                  {Number(summary.feedback_thumbs_up ?? 0) +
                    Number(summary.feedback_thumbs_down ?? 0) >
                  0
                    ? `${Math.round(
                        (Number(summary.feedback_thumbs_up ?? 0) /
                          (Number(summary.feedback_thumbs_up ?? 0) +
                            Number(summary.feedback_thumbs_down ?? 0))) *
                          100
                      )}%`
                    : "—"}
                </strong>
              </div>
              <div className="metric-box">
                <span className="metric-label">Disputed Claims</span>
                <strong className="metric-value">
                  {formatNumber(summary.disputed_claims_count)}
                </strong>
                <span className="metric-sub">
                  {formatNumber(summary.disputed_inaccurate_count)} inaccurate ·{" "}
                  {formatNumber(summary.disputed_stale_count)} stale
                </span>
              </div>
            </div>
          </div>

          {summary.total_analyses === 0 && (
            <p className="empty-state">
              No completed runs yet. Launch a market-entry analysis to see your usage,
              estimated costs, and speed metrics.
            </p>
          )}
        </>
      ) : null}
    </section>
  );
}

export default ObservabilityPage;
