import { useEffect, useState } from "react";

import { getAnalysis, runWhatIfPricing } from "../api/client";
import { getErrorMessage } from "../utils/errors";

const PRICE_PRESETS = ["budget", "mid-range", "premium", "enterprise"];
const TOPICS = [
  { key: "demand", label: "Demand" },
  { key: "competitors", label: "Competitors" },
  { key: "regulations", label: "Regulations" },
  { key: "distribution", label: "Distribution" },
];

function formatDelta(delta) {
  if (delta > 0) return `+${delta.toFixed(2)}`;
  return delta.toFixed(2);
}

function deltaClass(delta) {
  if (delta > 0) return "delta-pill delta-pill--up";
  if (delta < 0) return "delta-pill delta-pill--down";
  return "delta-pill";
}

export function WhatIfPricing({ analysis, onAnalysisSaved }) {
  const [priceBand, setPriceBand] = useState(analysis.price_band);
  const [reResearch, setReResearch] = useState(true);
  const [regenerateReport, setRegenerateReport] = useState(true);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    setPriceBand(analysis.price_band);
    setResult(null);
    setError(null);
  }, [analysis.id, analysis.price_band]);

  const canRun =
    analysis.status === "awaiting_approval" ||
    analysis.status === "approved" ||
    analysis.status === "rejected";

  if (!canRun) {
    return null;
  }

  async function runSimulation(saveToAnalysis = false) {
    const cleaned = priceBand.trim();
    if (!cleaned) {
      setError("Please enter a target price band for the what-if simulation.");
      return;
    }

    setError(null);
    if (saveToAnalysis) {
      setSaving(true);
    } else {
      setLoading(true);
    }
    try {
      const response = await runWhatIfPricing(analysis.id, cleaned, {
        reResearch,
        regenerateReport,
        save: saveToAnalysis,
      });
      setResult(response);
      if (saveToAnalysis && response.saved && onAnalysisSaved) {
        const refreshed = await getAnalysis(analysis.id);
        onAnalysisSaved(refreshed);
      }
    } catch (err) {
      setError(
        getErrorMessage(
          err,
          saveToAnalysis
            ? "Failed to apply and save what-if pricing."
            : "Failed to run what-if pricing simulation."
        )
      );
    } finally {
      setLoading(false);
      setSaving(false);
    }
  }

  async function handleSimulate(event) {
    event.preventDefault();
    await runSimulation(false);
  }

  const baselineTop =
    analysis.comparison?.recommended_region ??
    analysis.report?.recommended_region ??
    null;

  return (
    <section className="card what-if-card" aria-label="What-if pricing mode">
      <div className="what-if-header">
        <div>
          <h2>What-If Pricing Simulator</h2>
          <p className="muted-text">
            Test shifting the price band from{" "}
            <strong>{analysis.price_band}</strong>: re-research price-tier
            competitors and channels, re-score regions, regenerate the grounded
            report, and optionally save to the analysis.
          </p>
        </div>
        {result && (
          <div className="hitl-header-actions">
            {!result.saved && (
              <button
                type="button"
                className="btn-approve btn-sm"
                onClick={() => void runSimulation(true)}
                disabled={saving || loading}
              >
                {saving ? "Saving..." : "Apply & Save Plan"}
              </button>
            )}
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => {
                setResult(null);
                setPriceBand(analysis.price_band);
                setError(null);
              }}
              disabled={saving || loading}
            >
              Reset
            </button>
          </div>
        )}
      </div>

      <form className="what-if-form" onSubmit={handleSimulate} noValidate>
        <div className="what-if-input-row">
          <div className="form-field what-if-input-field">
            <label htmlFor="what-if-price-input">Alternate Price Band</label>
            <input
              id="what-if-price-input"
              type="text"
              value={priceBand}
              onChange={(e) => setPriceBand(e.target.value)}
              placeholder="e.g. premium or $79/mo"
              disabled={loading || saving}
            />
          </div>
          <button
            type="submit"
            className="btn-primary"
            disabled={loading || saving || !priceBand.trim()}
          >
            {loading ? "Simulating..." : "Run What-If"}
          </button>
        </div>

        <div className="what-if-options">
          <label className="what-if-checkbox">
            <input
              type="checkbox"
              checked={reResearch}
              onChange={(e) => setReResearch(e.target.checked)}
              disabled={loading || saving}
            />
            <span>Re-research competitors & channels for this price band</span>
          </label>
          <label className="what-if-checkbox">
            <input
              type="checkbox"
              checked={regenerateReport}
              onChange={(e) => setRegenerateReport(e.target.checked)}
              disabled={loading || saving}
            />
            <span>Regenerate market-entry report</span>
          </label>
        </div>

        <div className="chip-row" aria-label="What-if price presets">
          {PRICE_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              className={`chip ${priceBand === preset ? "chip--selected" : ""}`}
              onClick={() => setPriceBand(preset)}
              disabled={loading || saving}
            >
              {preset}
            </button>
          ))}
        </div>
      </form>

      {(loading || saving) && (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>
            {saving
              ? `Applying and saving "${priceBand.trim()}" plan...`
              : `Simulating "${priceBand.trim()}" (re-researching channels, scoring, reporting)...`}
          </span>
        </div>
      )}

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      {result && !loading && (
        <div className="what-if-results">
          <div className="what-if-summary">
            <span>
              Baseline: <strong>{result.baseline_price_band}</strong> →{" "}
              What-If: <strong>{result.what_if_price_band}</strong>
              {result.new_findings_count > 0 &&
                ` · +${result.new_findings_count} new findings`}
              {result.saved && " · Saved to analysis"}
            </span>
            <span>
              Top Region:{" "}
              <strong>{result.comparison.recommended_region ?? "None"}</strong>
              {baselineTop &&
                result.comparison.recommended_region &&
                baselineTop !== result.comparison.recommended_region && (
                  <span className="leader-badge what-if-shift">
                    Changed from {baselineTop}
                  </span>
                )}
            </span>
          </div>

          {result.report && (
            <div className="report-summary-box what-if-report-preview">
              <h3>Updated Report Preview</h3>
              <p>{result.report.executive_summary}</p>
            </div>
          )}

          <div className="what-if-grid">
            {result.regions.map((item, idx) => {
              const baselineScoreObj = analysis.region_scores?.[item.region];
              return (
                <article key={item.region} className="what-if-region-card">
                  <div className="what-if-region-head">
                    <div>
                      <strong>
                        #{idx + 1} {item.region}
                      </strong>
                      <p className="muted-text">
                        {item.baseline_overall_score.toFixed(2)} →{" "}
                        <strong>
                          {item.what_if_score.overall_score.toFixed(2)}
                        </strong>{" "}
                        / 100
                      </p>
                    </div>
                    <span className={deltaClass(item.score_delta)}>
                      {formatDelta(item.score_delta)} pts
                    </span>
                  </div>

                  <p className="what-if-region-summary">
                    {item.what_if_score.summary}
                  </p>

                  <ul className="what-if-topic-list">
                    {TOPICS.map(({ key, label }) => {
                      const nextTopic =
                        item.what_if_score.topic_scores?.[key];
                      const prevTopic =
                        baselineScoreObj?.topic_scores?.[key];
                      if (!nextTopic) return null;
                      const topicDelta = prevTopic
                        ? Number((nextTopic.score - prevTopic.score).toFixed(1))
                        : 0;
                      return (
                        <li key={key} className="what-if-topic-row">
                          <span>{label}</span>
                          <span>
                            {prevTopic ? `${prevTopic.score.toFixed(1)} → ` : ""}
                            <strong>{nextTopic.score.toFixed(1)}</strong>
                            {prevTopic && (
                              <span className="score-weighted-sub">
                                {" "}
                                ({topicDelta > 0 ? `+${topicDelta}` : topicDelta})
                              </span>
                            )}
                          </span>
                        </li>
                      );
                    })}
                  </ul>
                </article>
              );
            })}
          </div>
        </div>
      )}
    </section>
  );
}
