import { useEffect, useMemo, useState } from "react";

import { getAnalysis } from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./CompareAnalysesView.css";

const TOPICS = [
  { key: "demand", label: "Demand" },
  { key: "competitors", label: "Competitors" },
  { key: "regulations", label: "Regulations" },
  { key: "distribution", label: "Distribution" },
];

function formatDelta(value) {
  if (value === null || value === undefined || Number.isNaN(value)) return "—";
  if (Math.abs(value) < 0.005) return "0.00";
  return `${value > 0 ? "+" : ""}${value.toFixed(2)}`;
}

function deltaClass(value) {
  if (value === null || value === undefined || Math.abs(value) < 0.005) {
    return "delta-pill";
  }
  return value > 0 ? "delta-pill delta-pill--up" : "delta-pill delta-pill--down";
}

function getRankMap(analysis) {
  const map = new Map();
  const rows = analysis?.comparison?.regions ?? [];
  for (const row of rows) {
    map.set(row.region, row.rank);
  }
  return map;
}

function getRecommended(analysis) {
  return (
    analysis?.approved_region ||
    analysis?.comparison?.recommended_region ||
    analysis?.report?.recommended_region ||
    analysis?.recommended_region ||
    null
  );
}

function getFindingCount(analysis, region) {
  const state = analysis?.agent_states?.[region];
  if (Array.isArray(state?.findings)) return state.findings.length;
  const row = analysis?.comparison?.regions?.find((item) => item.region === region);
  return row?.finding_count ?? 0;
}

function getGapCount(analysis, region) {
  const state = analysis?.agent_states?.[region];
  if (Array.isArray(state?.open_gaps)) return state.open_gaps.length;
  const row = analysis?.comparison?.regions?.find((item) => item.region === region);
  return row?.open_gap_count ?? 0;
}

function needsHydration(record) {
  return Boolean(record) && Object.keys(record.region_scores ?? {}).length === 0;
}

function formatDate(iso) {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleString();
}

export function CompareAnalysesView({
  analyses,
  initialLeftId,
  initialRightId,
  onClose,
}) {
  const [leftId, setLeftId] = useState(initialLeftId ?? analyses[1]?.id ?? "");
  const [rightId, setRightId] = useState(initialRightId ?? analyses[0]?.id ?? "");
  const [hydrated, setHydrated] = useState(() => new Map());
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState(null);

  const leftBase = useMemo(
    () => hydrated.get(leftId) ?? analyses.find((a) => a.id === leftId) ?? null,
    [analyses, hydrated, leftId]
  );
  const rightBase = useMemo(
    () => hydrated.get(rightId) ?? analyses.find((a) => a.id === rightId) ?? null,
    [analyses, hydrated, rightId]
  );

  useEffect(() => {
    const toLoad = [leftId, rightId].filter((id) => {
      if (!id) return false;
      const existing = hydrated.get(id) ?? analyses.find((a) => a.id === id);
      return needsHydration(existing) && !hydrated.has(id);
    });
    if (toLoad.length === 0) return;

    let cancelled = false;
    setLoading(true);
    setError(null);
    void Promise.all(toLoad.map((id) => getAnalysis(id)))
      .then((records) => {
        if (cancelled) return;
        setHydrated((prev) => {
          const next = new Map(prev);
          for (const rec of records) {
            if (rec?.id) next.set(rec.id, rec);
          }
          return next;
        });
      })
      .catch((err) => {
        if (!cancelled) {
          setError(getErrorMessage(err, "Failed to load analysis details for diff."));
        }
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });

    return () => {
      cancelled = true;
    };
  }, [leftId, rightId, analyses, hydrated]);

  function handleSwap() {
    setLeftId(rightId);
    setRightId(leftId);
  }

  const allRegions = useMemo(() => {
    const seen = new Set();
    const list = [];
    for (const src of [leftBase, rightBase]) {
      for (const r of src?.regions ?? []) {
        if (!seen.has(r)) {
          seen.add(r);
          list.push(r);
        }
      }
      for (const r of Object.keys(src?.region_scores ?? {})) {
        if (!seen.has(r)) {
          seen.add(r);
          list.push(r);
        }
      }
    }
    return list;
  }, [leftBase, rightBase]);

  const leftRanks = useMemo(() => getRankMap(leftBase), [leftBase]);
  const rightRanks = useMemo(() => getRankMap(rightBase), [rightBase]);
  const leftWinner = getRecommended(leftBase);
  const rightWinner = getRecommended(rightBase);
  const winnerChanged = Boolean(
    leftWinner && rightWinner && leftWinner !== rightWinner
  );
  const priceBandChanged = Boolean(
    leftBase && rightBase && leftBase.price_band !== rightBase.price_band
  );

  return (
    <section className="card compare-view" aria-label="Compare two analyses">
      <div className="history-header">
        <div>
          <h2>Compare Runs (v1 vs v2 Diff)</h2>
          <p className="muted-text">
            Inspect overall score shifts, rank changes, topic deltas, and evidence-gap
            differences between two runs.
          </p>
        </div>
        <div className="compare-header-actions">
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={handleSwap}
            disabled={!leftId || !rightId}
          >
            Swap v1 / v2
          </button>
          {onClose && (
            <button type="button" className="btn-secondary btn-sm" onClick={onClose}>
              Back to History
            </button>
          )}
        </div>
      </div>

      <div className="compare-selectors">
        <div className="form-field">
          <label htmlFor="compare-left-select">Baseline (v1)</label>
          <select
            id="compare-left-select"
            value={leftId}
            onChange={(event) => setLeftId(event.target.value)}
          >
            {analyses.map((item) => (
              <option key={item.id} value={item.id}>
                {item.product} ({item.price_band}) — {formatDate(item.created_at)}
              </option>
            ))}
          </select>
        </div>

        <div className="form-field">
          <label htmlFor="compare-right-select">Comparison (v2)</label>
          <select
            id="compare-right-select"
            value={rightId}
            onChange={(event) => setRightId(event.target.value)}
          >
            {analyses.map((item) => (
              <option key={item.id} value={item.id}>
                {item.product} ({item.price_band}) — {formatDate(item.created_at)}
              </option>
            ))}
          </select>
        </div>
      </div>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      {loading && (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>Loading full scores for comparison...</span>
        </div>
      )}

      {leftBase && rightBase && (
        <div className="comparison-metrics compare-summary-grid">
          <div className="metric-box">
            <span className="metric-label">Baseline Top Pick (v1)</span>
            <strong className="metric-value">{leftWinner ?? "None"}</strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Comparison Top Pick (v2)</span>
            <strong className="metric-value">{rightWinner ?? "None"}</strong>
            {winnerChanged && <span className="leader-badge">Winner shifted</span>}
          </div>
          <div className="metric-box">
            <span className="metric-label">Price Band</span>
            <strong className="metric-value">
              {priceBandChanged
                ? `${leftBase.price_band} → ${rightBase.price_band}`
                : leftBase.price_band}
            </strong>
          </div>
          <div className="metric-box">
            <span className="metric-label">Status</span>
            <strong className="metric-value">
              {leftBase.status} → {rightBase.status}
            </strong>
          </div>
        </div>
      )}

      {allRegions.length > 0 && leftBase && rightBase && (
        <div className="score-table-wrap">
          <table className="score-table">
            <thead>
              <tr>
                <th scope="col">Region</th>
                <th scope="col">Overall v1</th>
                <th scope="col">Overall v2</th>
                <th scope="col">Delta (v2 − v1)</th>
                <th scope="col">Rank Shift</th>
                <th scope="col">Findings Δ</th>
                <th scope="col">Gaps Δ</th>
              </tr>
            </thead>
            <tbody>
              {allRegions.map((region) => {
                const lScore = leftBase.region_scores?.[region]?.overall_score ?? null;
                const rScore = rightBase.region_scores?.[region]?.overall_score ?? null;
                const overallDelta =
                  lScore !== null && rScore !== null ? rScore - lScore : null;
                const lRank = leftRanks.get(region) ?? null;
                const rRank = rightRanks.get(region) ?? null;
                const rankShift =
                  lRank !== null && rRank !== null ? lRank - rRank : null;
                const findingDelta =
                  getFindingCount(rightBase, region) -
                  getFindingCount(leftBase, region);
                const gapDelta =
                  getGapCount(rightBase, region) - getGapCount(leftBase, region);

                return (
                  <tr key={region}>
                    <th scope="row">{region}</th>
                    <td>{lScore !== null ? lScore.toFixed(2) : "—"}</td>
                    <td>{rScore !== null ? rScore.toFixed(2) : "—"}</td>
                    <td>
                      <span className={deltaClass(overallDelta)}>
                        {formatDelta(overallDelta)}
                      </span>
                    </td>
                    <td>
                      {rankShift === null || rankShift === 0
                        ? "—"
                        : rankShift > 0
                          ? `↑ +${rankShift} (#${lRank} → #${rRank})`
                          : `↓ ${rankShift} (#${lRank} → #${rRank})`}
                    </td>
                    <td>
                      {findingDelta === 0
                        ? "0"
                        : `${findingDelta > 0 ? "+" : ""}${findingDelta}`}
                    </td>
                    <td>
                      {gapDelta === 0 ? "0" : `${gapDelta > 0 ? "+" : ""}${gapDelta}`}
                    </td>
                  </tr>
                );
              })}
            </tbody>
          </table>
        </div>
      )}

      {allRegions.length > 0 && leftBase && rightBase && (
        <div className="compare-topic-section">
          <h3>Per-Topic Score Deltas (v2 − v1)</h3>
          <div className="score-table-wrap">
            <table className="score-table">
              <thead>
                <tr>
                  <th scope="col">Region</th>
                  {TOPICS.map(({ key, label }) => (
                    <th key={key} scope="col">
                      {label}
                    </th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {allRegions.map((region) => (
                  <tr key={region}>
                    <th scope="row">{region}</th>
                    {TOPICS.map(({ key }) => {
                      const lVal =
                        leftBase.region_scores?.[region]?.topic_scores?.[key]?.score ??
                        null;
                      const rVal =
                        rightBase.region_scores?.[region]?.topic_scores?.[key]?.score ??
                        null;
                      const diff = lVal !== null && rVal !== null ? rVal - lVal : null;
                      return (
                        <td key={key}>
                          <span className={deltaClass(diff)}>{formatDelta(diff)}</span>
                        </td>
                      );
                    })}
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </div>
      )}
    </section>
  );
}

export default CompareAnalysesView;
