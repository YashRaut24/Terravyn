import { useEffect, useState } from "react";

import { runWhatIfPricing } from "../api/client";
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

export function WhatIfPricing({ analysis }) {
  const [priceBand, setPriceBand] = useState(analysis.price_band);
  const [result, setResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  useEffect(() => {
    setPriceBand(analysis.price_band);
    setResult(null);
    setError(null);
  }, [analysis.id, analysis.price_band]);

  const canRun =
    analysis.status === "awaiting_approval" || analysis.status === "approved";

  if (!canRun) {
    return null;
  }

  async function handleSimulate(event) {
    event.preventDefault();
    const cleaned = priceBand.trim();
    if (!cleaned) {
      setError("Please enter a target price band for the what-if simulation.");
      return;
    }

    setError(null);
    setLoading(true);
    try {
      const response = await runWhatIfPricing(analysis.id, cleaned);
      setResult(response);
    } catch (err) {
      setError(getErrorMessage(err, "Failed to re-score under new price band."));
    } finally {
      setLoading(false);
    }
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
            Test how changing the price band from{" "}
            <strong>{analysis.price_band}</strong> impacts regional scores
            without altering the saved analysis.
          </p>
        </div>
        {result && (
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => {
              setResult(null);
              setPriceBand(analysis.price_band);
              setError(null);
            }}
          >
            Reset Simulation
          </button>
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
              disabled={loading}
            />
          </div>
          <button
            type="submit"
            className="btn-primary"
            disabled={loading || !priceBand.trim()}
          >
            {loading ? "Re-scoring..." : "Re-score Regions"}
          </button>
        </div>

        <div className="chip-row" aria-label="What-if price presets">
          {PRICE_PRESETS.map((preset) => (
            <button
              key={preset}
              type="button"
              className={`chip ${priceBand === preset ? "chip--selected" : ""}`}
              onClick={() => setPriceBand(preset)}
              disabled={loading}
            >
              {preset}
            </button>
          ))}
        </div>
      </form>

      {loading && (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>Re-scoring recorded evidence for "{priceBand.trim()}"...</span>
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
