import { useEffect, useMemo, useState } from "react";

import {
  cancelAnalysis,
  deleteAnalysis,
  getAnalysis,
  listAnalyses,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import { CompareAnalysesView } from "../../components/CompareAnalysesView/CompareAnalysesView";
import "./HistoryPage.css";

const STATUS_OPTIONS = [
  "all",
  "awaiting_approval",
  "approved",
  "rejected",
  "cancelled",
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
    analysis.recommended_region ||
    analysis.report?.recommended_region ||
    analysis.comparison?.recommended_region;
  if (!recommended) return null;
  const score =
    typeof analysis.recommended_score === "number"
      ? analysis.recommended_score
      : analysis.region_scores?.[recommended]?.overall_score;
  return {
    region: recommended,
    score: typeof score === "number" ? score.toFixed(1) : null,
  };
}

const HISTORY_PAGE_SIZE = 20;

export function HistoryPage({
  analyses,
  selectedId,
  onAnalysesLoaded,
  onSelectAnalysis,
  onAnalysisUpdated,
  onAnalysisDeleted,
}) {
  const [statusFilter, setStatusFilter] = useState("all");
  const [search, setSearch] = useState("");
  const [loading, setLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [nextCursor, setNextCursor] = useState(null);
  const [hasMore, setHasMore] = useState(false);
  const [openingId, setOpeningId] = useState(null);
  const [busyId, setBusyId] = useState(null);
  const [confirmDeleteId, setConfirmDeleteId] = useState(null);
  const [compareIds, setCompareIds] = useState([]);
  const [showCompare, setShowCompare] = useState(false);
  const [error, setError] = useState(null);

  function toggleCompareSelection(analysisId) {
    setCompareIds((prev) => {
      if (prev.includes(analysisId)) {
        return prev.filter((id) => id !== analysisId);
      }
      if (prev.length >= 2) {
        return [prev[1], analysisId];
      }
      return [...prev, analysisId];
    });
  }

  async function refreshHistory(nextStatus = statusFilter) {
    setLoading(true);
    setError(null);
    try {
      const params =
        nextStatus === "all"
          ? { limit: HISTORY_PAGE_SIZE }
          : { status: nextStatus, limit: HISTORY_PAGE_SIZE };
      const page = await listAnalyses(params);
      const items = page?.items ?? [];
      setNextCursor(page?.next_cursor ?? null);
      setHasMore(Boolean(page?.has_more));
      if (nextStatus === "all" && typeof page?.total === "number") {
        onAnalysesLoaded(items, nextStatus === "all", page.total);
      } else {
        onAnalysesLoaded(items, nextStatus === "all");
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to load analysis history."));
    } finally {
      setLoading(false);
    }
  }

  async function loadMoreHistory() {
    if (!hasMore || !nextCursor || loadingMore) return;
    setLoadingMore(true);
    setError(null);
    try {
      const params = {
        limit: HISTORY_PAGE_SIZE,
        cursor: nextCursor,
        ...(statusFilter !== "all" ? { status: statusFilter } : {}),
      };
      const page = await listAnalyses(params);
      const items = page?.items ?? [];
      setNextCursor(page?.next_cursor ?? null);
      setHasMore(Boolean(page?.has_more));
      if (statusFilter === "all" && typeof page?.total === "number") {
        onAnalysesLoaded(items, false, page.total);
      } else {
        onAnalysesLoaded(items, false);
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to load more analyses."));
    } finally {
      setLoadingMore(false);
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
    } catch (err) {
      const fallback = analyses.find((item) => item.id === analysisId);
      if (fallback) {
        onSelectAnalysis(fallback);
      } else {
        setError(getErrorMessage(err, "Failed to open analysis details."));
      }
    } finally {
      setOpeningId(null);
    }
  }

  async function handleCancel(analysisId) {
    setBusyId(analysisId);
    setError(null);
    try {
      const updated = await cancelAnalysis(analysisId);
      if (onAnalysisUpdated) {
        onAnalysisUpdated(updated);
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to cancel active run."));
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(analysisId) {
    setBusyId(analysisId);
    setError(null);
    try {
      await deleteAnalysis(analysisId);
      setConfirmDeleteId(null);
      if (onAnalysisDeleted) {
        onAnalysisDeleted(analysisId);
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to delete analysis."));
    } finally {
      setBusyId(null);
    }
  }

  if (showCompare && analyses.length >= 2) {
    return (
      <CompareAnalysesView
        analyses={analyses}
        initialLeftId={compareIds[0] ?? analyses[1]?.id}
        initialRightId={compareIds[1] ?? analyses[0]?.id}
        onClose={() => setShowCompare(false)}
      />
    );
  }

  return (
    <section className="card" aria-label="Analysis history">
      <div className="history-header">
        <div>
          <h2>Analysis History</h2>
          <p className="muted-text">
            Browse saved analyses, filter by approval status, and reopen or compare any
            two runs.
          </p>
        </div>
        <div className="compare-header-actions">
          {analyses.length >= 2 && (
            <button
              type="button"
              className="btn-secondary"
              onClick={() => setShowCompare(true)}
            >
              {compareIds.length === 2 ? "Compare Selected (2)" : "Compare Runs"}
            </button>
          )}
          <button
            type="button"
            className="btn-secondary"
            onClick={() => void refreshHistory(statusFilter)}
            disabled={loading}
          >
            {loading ? "Refreshing..." : "Refresh"}
          </button>
        </div>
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
        <div className="form-error error-banner" role="alert">
          <span>{error}</span>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => void refreshHistory(statusFilter)}
            disabled={loading}
          >
            Retry
          </button>
        </div>
      )}

      {loading && visibleAnalyses.length === 0 ? (
        <div className="state-banner state-banner--loading" role="status">
          <span className="spinner" aria-hidden="true" />
          <span>Loading saved analyses...</span>
        </div>
      ) : visibleAnalyses.length === 0 ? (
        statusFilter !== "all" || search.trim() ? (
          <div className="empty-state-row">
            <p className="empty-state">No analyses match the selected filters.</p>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => {
                setStatusFilter("all");
                setSearch("");
              }}
            >
              Reset Filters
            </button>
          </div>
        ) : (
          <p className="empty-state">
            No analyses have been saved yet. Start a new analysis from the Workspace
            tab.
          </p>
        )
      ) : (
        <>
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

                  <div className="history-card-actions">
                    {analyses.length >= 2 && (
                      <button
                        type="button"
                        aria-pressed={compareIds.includes(item.id)}
                        className={`chip ${compareIds.includes(item.id) ? "chip--selected" : ""}`}
                        onClick={() => toggleCompareSelection(item.id)}
                      >
                        {compareIds.includes(item.id) ? "Selected" : "Diff"}
                      </button>
                    )}
                    <button
                      type="button"
                      className="btn-primary"
                      onClick={() => void handleOpen(item.id)}
                      disabled={openingId === item.id || busyId === item.id}
                    >
                      {openingId === item.id ? "Opening..." : "Open Analysis"}
                    </button>
                    {item.status === "pending" || item.status === "running" ? (
                      <button
                        type="button"
                        className="btn-danger btn-sm"
                        onClick={() => void handleCancel(item.id)}
                        disabled={busyId === item.id}
                      >
                        {busyId === item.id ? "Cancelling..." : "Cancel"}
                      </button>
                    ) : confirmDeleteId === item.id ? (
                      <div className="inline-confirm">
                        <button
                          type="button"
                          className="btn-danger btn-sm"
                          onClick={() => void handleDelete(item.id)}
                          disabled={busyId === item.id}
                        >
                          {busyId === item.id ? "Deleting..." : "Confirm"}
                        </button>
                        <button
                          type="button"
                          className="btn-secondary btn-sm"
                          onClick={() => setConfirmDeleteId(null)}
                          disabled={busyId === item.id}
                        >
                          Keep
                        </button>
                      </div>
                    ) : (
                      <button
                        type="button"
                        className="btn-secondary btn-sm"
                        onClick={() => setConfirmDeleteId(item.id)}
                        disabled={busyId === item.id}
                      >
                        Delete
                      </button>
                    )}
                  </div>
                </li>
              );
            })}
          </ul>
          {hasMore && (
            <div className="form-actions">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void loadMoreHistory()}
                disabled={loadingMore}
              >
                {loadingMore ? "Loading more..." : "Load More Analyses"}
              </button>
            </div>
          )}
        </>
      )}
    </section>
  );
}
