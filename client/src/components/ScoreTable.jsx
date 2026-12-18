import { useMemo, useState } from "react";

const TOPICS = [
  { key: "demand", label: "Demand", weightPct: "35%", weight: 0.35 },
  { key: "competitors", label: "Competitors", weightPct: "25%", weight: 0.25 },
  { key: "regulations", label: "Regulations", weightPct: "20%", weight: 0.2 },
  { key: "distribution", label: "Distribution", weightPct: "20%", weight: 0.2 },
];

function buildComparisonModel(analysis) {
  const regionScores = analysis.region_scores ?? {};
  const agentStates = analysis.agent_states ?? {};

  if (analysis.comparison && analysis.comparison.regions?.length > 0) {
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
    .sort((a, b) => {
      const diff =
        (regionScores[b]?.overall_score ?? 0) -
        (regionScores[a]?.overall_score ?? 0);
      if (diff !== 0) return diff;
      return analysis.regions.indexOf(a) - analysis.regions.indexOf(b);
    });

  const rows = ordered.map((region, index) => {
    const scoreObj = regionScores[region];
    const stateObj = agentStates[region];
    return {
      region,
      rank: index + 1,
      status: stateObj?.status ?? "completed",
      overall_score: scoreObj.overall_score,
      topic_scores: {
        demand: scoreObj.topic_scores?.demand?.score ?? 0,
        competitors: scoreObj.topic_scores?.competitors?.score ?? 0,
        regulations: scoreObj.topic_scores?.regulations?.score ?? 0,
        distribution: scoreObj.topic_scores?.distribution?.score ?? 0,
      },
      finding_count: stateObj?.findings?.length ?? 0,
      open_gap_count: stateObj?.open_gaps?.length ?? 0,
      cited_finding_ids: scoreObj.cited_finding_ids ?? [],
    };
  });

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
            (rows[0].overall_score - rows[rows.length - 1].overall_score).toFixed(
              2
            )
          )
        : 0,
    topicLeaders,
    isFinal: false,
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

export function ScoreTable({ analysis }) {
  const [showRationales, setShowRationales] = useState(false);

  const model = useMemo(() => buildComparisonModel(analysis), [analysis]);

  if (!model) {
    const isRunning =
      analysis.status === "pending" || analysis.status === "running";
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
              Researching regions and calculating weighted scores (35% Demand,
              25% Competitors, 20% Regulations, 20% Distribution)...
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
  const isRunning =
    analysis.status === "pending" || analysis.status === "running";
  const pendingRegions = (analysis.regions ?? []).filter(
    (region) => !regionScores[region]
  );

  return (
    <section className="card" aria-label="Region score comparison">
      <div className="score-header">
        <div>
          <h2>Side-by-Side Region Score Comparison</h2>
          <p className="muted-text">
            Weighted formula: 35% Demand + 25% Competitors + 20% Regulations + 20% Distribution (0–100 scale)
          </p>
        </div>
        {Object.keys(regionScores).length > 0 && (
          <button
            type="button"
            className="btn-secondary"
            onClick={() => setShowRationales((prev) => !prev)}
          >
            {showRationales ? "Hide Rationales" : "Show Rationales & Citations"}
          </button>
        )}
      </div>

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
            <strong className="metric-value">
              {model.runnerUpRegion ?? "—"}
            </strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Leader Margin</span>
            <strong className="metric-value">
              {model.leaderMargin.toFixed(2)} pts
            </strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Score Spread</span>
            <strong className="metric-value">
              {model.scoreSpread.toFixed(2)} pts
            </strong>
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
                      {isRecommended && (
                        <span className="leader-badge">Top Pick</span>
                      )}
                      <span className={`badge badge--${row.status}`}>
                        {row.status}
                      </span>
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

            {TOPICS.map(({ key, label, weightPct, weight }) => {
              const leaderRegion = model.topicLeaders[key]?.leader_region;
              return (
                <tr key={key}>
                  <th scope="row">
                    {label}{" "}
                    <span className="score-weight">({weightPct})</span>
                  </th>
                  {model.rows.map((row) => {
                    const topicScore = row.topic_scores[key] ?? 0;
                    const weighted =
                      regionScores[row.region]?.topic_scores?.[key]
                        ?.weighted_score ?? topicScore * weight;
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
                    model.recommendedRegion === row.region
                      ? "score-col-leader"
                      : ""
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
                    model.recommendedRegion === row.region
                      ? "score-col-leader"
                      : ""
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
                  #{row.rank} {row.region} —{" "}
                  {row.overall_score.toFixed(2)} / 100
                </h3>
                {scoreObj?.summary && (
                  <p className="muted-text">{scoreObj.summary}</p>
                )}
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
