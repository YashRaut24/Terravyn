import { useEffect, useMemo, useState } from "react";

import {
  DEFAULT_WEIGHTS,
  WEIGHT_PRESETS,
  extractInitialWeights,
  normalizeWeights,
  toPercentMap,
  weightsEqual,
} from "../../utils/scoringWeights";
import "./ScoreTable.css";

const TOPICS = [
  { key: "demand", label: "Demand" },
  { key: "competitors", label: "Competitors" },
  { key: "regulations", label: "Regulations" },
  { key: "distribution", label: "Distribution" },
];

function buildComparisonModel(analysis, normalizedWeights, isCustomActive) {
  const regionScores = analysis.region_scores ?? {};
  const agentStates = analysis.agent_states ?? {};

  if (
    !isCustomActive &&
    analysis.comparison &&
    analysis.comparison.regions?.length > 0
  ) {
    return {
      rows: analysis.comparison.regions,
      recommendedRegion: analysis.comparison.recommended_region,
      runnerUpRegion: analysis.comparison.runner_up_region,
      leaderMargin: analysis.comparison.leader_margin,
      scoreSpread: analysis.comparison.score_spread,
      topicLeaders: analysis.comparison.topic_leaders ?? {},
      isFinal: true,
    };
  }

  const scoredRegions = Object.keys(regionScores);
  if (scoredRegions.length === 0) {
    return null;
  }

  const ordered = [...analysis.regions]
    .filter((region) => Boolean(regionScores[region]))
    .map((region) => {
      const scoreObj = regionScores[region];
      const topicScores = {};
      let overall = 0;
      for (const { key } of TOPICS) {
        const val = scoreObj.topic_scores?.[key]?.score ?? 0;
        topicScores[key] = val;
        overall += val * normalizedWeights[key];
      }
      return {
        region,
        overall_score: isCustomActive
          ? Number(overall.toFixed(2))
          : (scoreObj.overall_score ?? Number(overall.toFixed(2))),
        topic_scores: topicScores,
        stateObj: agentStates[region],
        scoreObj,
      };
    })
    .sort((a, b) => {
      const diff = b.overall_score - a.overall_score;
      if (diff !== 0) return diff;
      const findingDiff =
        (b.stateObj?.findings?.length ?? 0) - (a.stateObj?.findings?.length ?? 0);
      if (findingDiff !== 0) return findingDiff;
      return analysis.regions.indexOf(a.region) - analysis.regions.indexOf(b.region);
    });

  const rows = ordered.map((item, index) => ({
    region: item.region,
    rank: index + 1,
    status: item.stateObj?.status ?? "completed",
    overall_score: item.overall_score,
    topic_scores: item.topic_scores,
    finding_count: item.stateObj?.findings?.length ?? 0,
    open_gap_count: item.stateObj?.open_gaps?.length ?? 0,
    cited_finding_ids: item.scoreObj.cited_finding_ids ?? [],
  }));

  const topicLeaders = {};
  for (const { key } of TOPICS) {
    const sortedByTopic = [...rows].sort(
      (a, b) => b.topic_scores[key] - a.topic_scores[key] || a.rank - b.rank
    );
    const topScore = sortedByTopic[0]?.topic_scores[key] ?? 0;
    topicLeaders[key] = {
      topic: key,
      leader_region: topScore > 0 ? sortedByTopic[0].region : null,
      top_score: topScore,
      runner_up_region: sortedByTopic[1]?.region ?? null,
      margin:
        sortedByTopic.length >= 2
          ? Number((topScore - sortedByTopic[1].topic_scores[key]).toFixed(2))
          : 0,
    };
  }

  const hasEvidence = rows.some(
    (row) => row.overall_score > 0 || row.finding_count > 0
  );
  return {
    rows,
    recommendedRegion: hasEvidence ? rows[0].region : null,
    runnerUpRegion: rows[1]?.region ?? null,
    leaderMargin:
      rows.length >= 2
        ? Number((rows[0].overall_score - rows[1].overall_score).toFixed(2))
        : 0,
    scoreSpread:
      rows.length >= 2
        ? Number(
            (rows[0].overall_score - rows[rows.length - 1].overall_score).toFixed(2)
          )
        : 0,
    topicLeaders,
    isFinal: Boolean(analysis.comparison),
  };
}

function getFindingsById(analysis, region) {
  const findings = analysis.agent_states?.[region]?.findings ?? [];
  const map = new Map();
  for (const item of findings) {
    map.set(item.id, item);
  }
  return map;
}

export function ScoreTable({ analysis, canSaveWeights = false, onSaveWeights = null }) {
  const [showRationales, setShowRationales] = useState(false);
  const [showWeights, setShowWeights] = useState(false);
  const [rawWeights, setRawWeights] = useState(() => extractInitialWeights(analysis));
  const [savingWeights, setSavingWeights] = useState(false);
  const [weightError, setWeightError] = useState(null);

  useEffect(() => {
    setRawWeights(extractInitialWeights(analysis));
    setWeightError(null);
  }, [analysis?.id, analysis?.scoring_weights]);

  const normalizedWeights = useMemo(() => normalizeWeights(rawWeights), [rawWeights]);
  const pctMap = useMemo(() => toPercentMap(normalizedWeights), [normalizedWeights]);
  const baselineWeights = useMemo(() => extractInitialWeights(analysis), [analysis]);
  const isCustomActive = !weightsEqual(rawWeights, baselineWeights);
  const isDefaultActive = weightsEqual(rawWeights, DEFAULT_WEIGHTS);

  const model = useMemo(
    () => buildComparisonModel(analysis, normalizedWeights, isCustomActive),
    [analysis, normalizedWeights, isCustomActive]
  );

  async function handlePersistWeights() {
    if (!onSaveWeights) return;
    setSavingWeights(true);
    setWeightError(null);
    try {
      await onSaveWeights(analysis.id, normalizedWeights);
    } catch (err) {
      setWeightError(err?.message || "Failed to save custom scoring weights.");
    } finally {
      setSavingWeights(false);
    }
  }

  if (!model) {
    const isRunning = analysis.status === "pending" || analysis.status === "running";
    const isFailed = analysis.status === "failed";
    return (
      <section className="card" aria-label="Region score comparison">
        <div className="section-header">
          <h2>Side-by-Side Region Score Comparison</h2>
        </div>
        {isRunning ? (
          <div className="state-banner state-banner--loading" role="status">
            <span className="spinner" aria-hidden="true" />
            <span>
              Researching regions and calculating weighted scores (35% Demand, 25%
              Competitors, 20% Regulations, 20% Distribution)...
            </span>
          </div>
        ) : isFailed ? (
          <div className="form-error" role="alert">
            Scoring was not completed because the analysis failed.
            {analysis.error ? ` (${analysis.error})` : ""}
          </div>
        ) : (
          <p className="empty-state">
            No region scores are available for this analysis yet.
          </p>
        )}
      </section>
    );
  }

  const regionScores = analysis.region_scores ?? {};
  const isRunning = analysis.status === "pending" || analysis.status === "running";
  const pendingRegions = (analysis.regions ?? []).filter(
    (region) => !regionScores[region]
  );

  return (
    <section className="card" aria-label="Region score comparison">
      <div className="score-header">
        <div>
          <div className="landing-preview-title-row">
            <h2>Side-by-Side Region Score Comparison</h2>
            {isCustomActive && <span className="leader-badge">Custom weights</span>}
          </div>
          <p className="muted-text">
            Weighted formula: {pctMap.demand}% Demand + {pctMap.competitors}%
            Competitors + {pctMap.regulations}% Regulations + {pctMap.distribution}%
            Distribution (0–100 scale)
          </p>
        </div>
        {Object.keys(regionScores).length > 0 && (
          <div className="score-header-actions">
            <button
              type="button"
              className="btn-secondary"
              aria-expanded={showWeights}
              onClick={() => setShowWeights((prev) => !prev)}
            >
              {showWeights ? "Hide Weights" : "Adjust Weights"}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setShowRationales((prev) => !prev)}
            >
              {showRationales ? "Hide Rationales" : "Show Rationales & Citations"}
            </button>
          </div>
        )}
      </div>

      {showWeights && Object.keys(regionScores).length > 0 && (
        <div className="weights-panel" aria-label="Custom scoring weights">
          <div className="chip-row" role="group" aria-label="Weight presets">
            {WEIGHT_PRESETS.map((preset) => {
              const selected = weightsEqual(rawWeights, preset.weights);
              return (
                <button
                  key={preset.id}
                  type="button"
                  className={`chip ${selected ? "chip--selected" : ""}`}
                  title={preset.description}
                  onClick={() => {
                    setRawWeights({ ...preset.weights });
                    setWeightError(null);
                  }}
                >
                  {preset.label}
                </button>
              );
            })}
          </div>

          <div className="weights-slider-grid">
            {TOPICS.map(({ key, label }) => (
              <div key={key} className="weight-slider-item">
                <div className="weight-slider-head">
                  <label htmlFor={`weight-slider-${key}`}>{label}</label>
                  <span className="weight-pct-value">{pctMap[key]}%</span>
                </div>
                <input
                  id={`weight-slider-${key}`}
                  type="range"
                  min={0}
                  max={100}
                  step={5}
                  value={rawWeights[key]}
                  onChange={(event) => {
                    const nextVal = Number(event.target.value);
                    setRawWeights((prev) => ({ ...prev, [key]: nextVal }));
                    setWeightError(null);
                  }}
                />
              </div>
            ))}
          </div>

          {weightError && (
            <p className="form-error" role="alert">
              {weightError}
            </p>
          )}

          <div className="weights-actions">
            <button
              type="button"
              className="btn-secondary btn-sm"
              disabled={isDefaultActive}
              onClick={() => {
                setRawWeights({ ...DEFAULT_WEIGHTS });
                setWeightError(null);
              }}
            >
              Reset Default (35/25/20/20)
            </button>
            {canSaveWeights && onSaveWeights && (
              <button
                type="button"
                className="btn-primary btn-sm"
                disabled={savingWeights || !isCustomActive}
                onClick={() => void handlePersistWeights()}
              >
                {savingWeights ? "Saving..." : "Save Weights"}
              </button>
            )}
          </div>
        </div>
      )}

      {isRunning && pendingRegions.length > 0 && (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>
            Scoring in progress ({model.rows.length} of {analysis.regions.length}{" "}
            regions complete) — awaiting: {pendingRegions.join(", ")}
          </span>
        </div>
      )}

      {model.rows.length > 1 && (
        <div className="comparison-metrics" aria-label="Comparison summary">
          <div className="metric-box">
            <span className="metric-label">Top Region</span>
            <strong className="metric-value">
              {model.recommendedRegion ?? "None"}
            </strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Runner-up</span>
            <strong className="metric-value">{model.runnerUpRegion ?? "—"}</strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Leader Margin</span>
            <strong className="metric-value">
              {model.leaderMargin.toFixed(2)} pts
            </strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Score Spread</span>
            <strong className="metric-value">{model.scoreSpread.toFixed(2)} pts</strong>
          </div>
        </div>
      )}

      <div className="score-table-wrap">
        <table className="score-table">
          <thead>
            <tr>
              <th scope="col" className="score-col-metric">
                Dimension
              </th>
              {model.rows.map((row) => {
                const isRecommended = model.recommendedRegion === row.region;
                return (
                  <th
                    key={row.region}
                    scope="col"
                    className={isRecommended ? "score-col-leader" : ""}
                  >
                    <div className="score-col-head">
                      <span className="score-rank">#{row.rank}</span>
                      <span className="score-region-name">{row.region}</span>
                      {isRecommended && <span className="leader-badge">Top Pick</span>}
                      <span className={`badge badge--${row.status}`}>{row.status}</span>
                    </div>
                  </th>
                );
              })}
            </tr>
          </thead>

          <tbody>
            <tr className="score-row-overall">
              <th scope="row">Overall Weighted Score</th>
              {model.rows.map((row) => {
                const isRecommended = model.recommendedRegion === row.region;
                const widthPct = Math.max(0, Math.min(100, row.overall_score));
                return (
                  <td
                    key={row.region}
                    className={isRecommended ? "score-col-leader" : ""}
                  >
                    <div className="score-overall-cell">
                      <strong>{row.overall_score.toFixed(2)} / 100</strong>
                      <div className="score-bar" aria-hidden="true">
                        <div
                          className="score-bar-fill"
                          style={{ width: `${widthPct}%` }}
                        />
                      </div>
                    </div>
                  </td>
                );
              })}
            </tr>

            {TOPICS.map(({ key, label }) => {
              const weight = normalizedWeights[key];
              const weightPct = `${pctMap[key]}%`;
              const leaderRegion = model.topicLeaders[key]?.leader_region;
              return (
                <tr key={key}>
                  <th scope="row">
                    {label} <span className="score-weight">({weightPct})</span>
                  </th>
                  {model.rows.map((row) => {
                    const topicScore = row.topic_scores[key] ?? 0;
                    const weighted = topicScore * weight;
                    const isTopicLeader =
                      model.rows.length > 1 && leaderRegion === row.region;
                    return (
                      <td
                        key={row.region}
                        className={
                          model.recommendedRegion === row.region
                            ? "score-col-leader"
                            : ""
                        }
                      >
                        <div className="score-topic-cell">
                          <span>
                            <strong>{topicScore.toFixed(1)}</strong>
                            <span className="score-weighted-sub">
                              {" "}
                              (+{weighted.toFixed(1)})
                            </span>
                          </span>
                          {isTopicLeader && (
                            <span className="topic-leader-pill">Best</span>
                          )}
                        </div>
                      </td>
                    );
                  })}
                </tr>
              );
            })}

            <tr>
              <th scope="row">Recorded Findings</th>
              {model.rows.map((row) => (
                <td
                  key={row.region}
                  className={
                    model.recommendedRegion === row.region ? "score-col-leader" : ""
                  }
                >
                  {row.finding_count}{" "}
                  <span className="score-weighted-sub">
                    ({row.cited_finding_ids.length} cited)
                  </span>
                </td>
              ))}
            </tr>

            <tr>
              <th scope="row">Open Gaps</th>
              {model.rows.map((row) => (
                <td
                  key={row.region}
                  className={
                    model.recommendedRegion === row.region ? "score-col-leader" : ""
                  }
                >
                  <span
                    className={
                      row.open_gap_count > 0 ? "gap-count--warn" : "gap-count--ok"
                    }
                  >
                    {row.open_gap_count}
                  </span>
                </td>
              ))}
            </tr>
          </tbody>
        </table>
      </div>

      {showRationales && (
        <div className="rationale-grid">
          {model.rows.map((row) => {
            const scoreObj = regionScores[row.region];
            const findingsById = getFindingsById(analysis, row.region);
            return (
              <article key={row.region} className="rationale-card">
                <h3>
                  #{row.rank} {row.region} — {row.overall_score.toFixed(2)} / 100
                </h3>
                {scoreObj?.summary && <p className="muted-text">{scoreObj.summary}</p>}
                <dl className="rationale-list">
                  {TOPICS.map(({ key, label }) => {
                    const topicObj = scoreObj?.topic_scores?.[key];
                    if (!topicObj) return null;
                    return (
                      <div key={key} className="rationale-item">
                        <dt>
                          {label}: {topicObj.score.toFixed(1)}/100
                        </dt>
                        <dd>
                          <p>{topicObj.rationale}</p>
                          {topicObj.finding_ids?.length > 0 && (
                            <div className="citation-row">
                              {topicObj.finding_ids.map((fid) => {
                                const finding = findingsById.get(fid);
                                return (
                                  <span
                                    key={fid}
                                    className="citation-chip"
                                    title={finding?.claim ?? fid}
                                  >
                                    {finding
                                      ? `${finding.topic} [${finding.confidence}]: ${finding.claim}`
                                      : `finding:${fid}`}
                                  </span>
                                );
                              })}
                            </div>
                          )}
                        </dd>
                      </div>
                    );
                  })}
                </dl>
              </article>
            );
          })}
        </div>
      )}
    </section>
  );
}
