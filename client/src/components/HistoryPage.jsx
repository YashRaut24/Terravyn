import { useEffect, useMemo, useState } from "react";

import { getAnalysis, listAnalyses } from "../api/client";

const STATUS_OPTIONS = [
  "all",
  "awaiting_approval",
  "approved",
  "running",
  "pending",
  "failed",
];

function formatDate(iso) {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return iso;
  return parsed.toLocaleString();
}

function getTopScoreSummary(analysis) {
  const recommended =
    analysis.approved_region ||
    analysis.report?.recommended_region ||
    analysis.comparison?.recommended_region;
  if (!recommended) return null;
  const score = analysis.region_scores?.[recommended]?.overall_score;
  return {
    region: recommended,
    score: typeof score === "number" ? score.toFixed(1) : null,
  };
}

export function HistoryPage({
  analyses,
  selectedId,
  onAnalysesLoaded,
  onSelectAnalysis,
}) {
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [openingId, setOpeningId] = useState(null);
  const [error, setError] = useState(null);

  async function refreshHistory(nextStatus = statusFilter) {
    setLoading(true);
    setError(null);
    try {
      const params =
        nextStatus === "all" ? { limit: 50 } : { status: nextStatus, limit: 50 };
      const items = await listAnalyses(params);
      onAnalysesLoaded(items, nextStatus === "all");
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Failed to load analysis history."
      );
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void refreshHistory(statusFilter);
  }, [statusFilter]);

  const visibleAnalyses = useMemo(() => {
    const query = search.trim().toLowerCase();
    return analyses.filter((item) => {
      if (statusFilter !== "all" && item.status !== statusFilter) {
        return false;
      }
      if (!query) return true;
      return (
        item.product.toLowerCase().includes(query) ||
        item.target_customer.toLowerCase().includes(query) ||
        item.price_band.toLowerCase().includes(query) ||
        item.regions.some((r) => r.toLowerCase().includes(query))
      );
    });
  }, [analyses, statusFilter, search]);

  async function handleOpen(analysisId) {
    setOpeningId(analysisId);
    setError(null);
    try {
      const full = await getAnalysis(analysisId);
      onSelectAnalysis(full);
    } catch {
      const fallback = analyses.find((item) => item.id === analysisId);
      if (fallback) {
        onSelectAnalysis(fallback);
      } else {
        setError("Failed to open analysis details.");
      }
    } finally {
      setOpeningId(null);
    }
  }

  return (
    <section className="card" aria-label="Analysis history">
      <div className="history-header">
        <div>
          <h2>Analysis History</h2>
          <p className="muted-text">
            Browse saved analyses, filter by approval status, and reopen any report or trace.
          </p>
        </div>
        <button
          type="button"
          className="btn-secondary"
          onClick={() => void refreshHistory(statusFilter)}
          disabled={loading}
        >
          {loading ? "Refreshing..." : "Refresh"}
        </button>
      </div>

      <div className="history-controls">
        <div className="chip-row" role="group" aria-label="Filter by status">
          {STATUS_OPTIONS.map((option) => (
            <button
              key={option}
              type="button"
              className={`chip ${statusFilter === option ? "chip--selected" : ""}`}
              onClick={() => setStatusFilter(option)}
            >
              {option}
            </button>
          ))}
        </div>

        <input
          type="search"
          className="history-search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Search product, customer, or region..."
          aria-label="Search analyses"
        />
      </div>

      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}

      {visibleAnalyses.length === 0 ? (
        <p className="muted-text history-empty">
          {loading
            ? "Loading saved analyses..."
            : "No analyses match the selected filters."}
        </p>
      ) : (
        <ul className="history-list">
          {visibleAnalyses.map((item) => {
            const top = getTopScoreSummary(item);
            const isSelected = item.id === selectedId;
            return (
              <li
                key={item.id}
                className={`history-card ${isSelected ? "history-card--active" : ""}`}
              >
                <div className="history-card-main">
                  <div className="history-card-title-row">
                    <strong>{item.product}</strong>
                    <span className={`badge badge--${item.status}`}>
                      {item.status}
                    </span>
                  </div>
                  <p className="analysis-meta">
                    {item.price_band} · {item.target_customer} ·{" "}
                    {item.regions.join(", ")}
                  </p>
                  <div className="history-card-meta">
                    <span>Created: {formatDate(item.created_at)}</span>
                    {item.approved_at && (
                      <span>Approved: {formatDate(item.approved_at)}</span>
                    )}
                    {top && (
                      <span>
                        {item.approved_region ? "Approved" : "Recommended"}:{" "}
                        <strong>{top.region}</strong>
                        {top.score !== null ? ` (${top.score}/100)` : ""}
                      </span>
                    )}
                  </div>
                </div>

                <button
                  type="button"
                  className="btn-primary"
                  onClick={() => void handleOpen(item.id)}
                  disabled={openingId === item.id}
                >
                  {openingId === item.id ? "Opening..." : "Open Analysis"}
                </button>
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
