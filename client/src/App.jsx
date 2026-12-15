import { useCallback, useEffect, useState } from "react";

import {
  checkHealth,
  clearAuthToken,
  getAuthToken,
  getCurrentUser,
  listAnalyses,
  logoutUser,
  setUnauthorizedHandler,
  getAnalysis,
} from "./api/client";
import { AnalysisForm } from "./components/AnalysisForm";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { AuthForm } from "./components/AuthForm";
import { HistoryPage } from "./components/HistoryPage";
import { LiveTraceView } from "./components/LiveTraceView";
import { ReportView } from "./components/ReportView";
import { ScoreTable } from "./components/ScoreTable";
import { WhatIfPricing } from "./components/WhatIfPricing";
import { getErrorMessage } from "./utils/errors";

export function App() {
  const [connection, setConnection] = useState("checking");
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [sessionNotice, setSessionNotice] = useState(null);
  const [signingOut, setSigningOut] = useState(false);
  const [analyses, setAnalyses] = useState([]);
  const [selectedId, setSelectedId] = useState(null);
  const [page, setPage] = useState("workspace");
  const [initialLoading, setInitialLoading] = useState(false);
  const [initialError, setInitialError] = useState(null);
  const [loadingSelection, setLoadingSelection] = useState(false);
  const [selectionError, setSelectionError] = useState(null);

  const loadUserAnalyses = useCallback(async () => {
    setInitialLoading(true);
    setInitialError(null);
    try {
      const pageData = await listAnalyses({ limit: 20 });
      const items = pageData?.items ?? [];
      setAnalyses(items);
      const nextSelectedId = items[0]?.id ?? null;
      setSelectedId((prev) =>
        prev && items.some((item) => item.id === prev) ? prev : nextSelectedId
      );
      const targetId =
        items.some((item) => item.id === nextSelectedId) ? nextSelectedId : null;
      if (targetId) {
        try {
          const full = await getAnalysis(targetId);
          setAnalyses((prev) =>
            prev.map((item) => (item.id === full.id ? full : item))
          );
        } catch (detailErr) {
          setSelectionError(
            getErrorMessage(detailErr, "Failed to load selected analysis details.")
          );
        }
      }
    } catch (err) {
      if (err?.response?.status !== 401) {
        setInitialError(
          getErrorMessage(err, "Unable to load your saved analyses.")
        );
      }
    } finally {
      setInitialLoading(false);
    }
  }, []);

  const loadInitialState = useCallback(async () => {
    setAuthChecking(true);
    setInitialError(null);
    setConnection("checking");
    try {
      await checkHealth();
      setConnection("connected");

      if (!getAuthToken()) {
        setUser(null);
        setAnalyses([]);
        setSelectedId(null);
        return;
      }

      const me = await getCurrentUser();
      setUser(me);
      setSessionNotice(null);
      await loadUserAnalyses();
    } catch (err) {
      if (err?.response?.status === 401) {
        clearAuthToken();
        setUser(null);
        setAnalyses([]);
        setSelectedId(null);
      } else {
        setConnection("disconnected");
        setInitialError(
          getErrorMessage(err, "Unable to connect to the Terravyn API.")
        );
      }
    } finally {
      setAuthChecking(false);
    }
  }, [loadUserAnalyses]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setAnalyses([]);
      setSelectedId(null);
      setPage("workspace");
      setSelectionError(null);
      setSessionNotice("Your session expired or was revoked. Please sign in.");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    void loadInitialState();
  }, [loadInitialState]);

  const handleAuthenticated = useCallback(
    async (authData) => {
      setUser(authData.user);
      setSessionNotice(null);
      setInitialError(null);
      setSelectionError(null);
      setConnection("connected");
      setPage("workspace");
      await loadUserAnalyses();
    },
    [loadUserAnalyses]
  );

  const handleLogout = useCallback(async () => {
    setSigningOut(true);
    try {
      await logoutUser();
    } finally {
      setUser(null);
      setAnalyses([]);
      setSelectedId(null);
      setPage("workspace");
      setInitialError(null);
      setSelectionError(null);
      setSessionNotice(null);
      setSigningOut(false);
    }
  }, []);

  const handleCreated = useCallback((analysis) => {
    setAnalyses((prev) => [
      analysis,
      ...prev.filter((item) => item.id !== analysis.id),
    ]);
    setSelectedId(analysis.id);
    setPage("workspace");
    setConnection("connected");
    setInitialError(null);
    setSelectionError(null);
  }, []);

  const handleAnalysisUpdate = useCallback((updated) => {
    setAnalyses((prev) => {
      const exists = prev.some((item) => item.id === updated.id);
      if (!exists) {
        return [updated, ...prev];
      }
      return prev.map((item) => (item.id === updated.id ? updated : item));
    });
  }, []);

  const handleAnalysesLoaded = useCallback((items, replaceAll) => {
    const mergeItem = (existing, incoming) => {
      if (!existing) return incoming;
      const incomingIsSummary =
        incoming.agent_states === undefined &&
        incoming.report === undefined &&
        incoming.trace === undefined;
      if (incomingIsSummary) {
        return { ...existing, ...incoming };
      }
      return incoming;
    };

    setAnalyses((prev) => {
      const existingById = new Map(prev.map((item) => [item.id, item]));
      if (replaceAll) {
        return items.map((item) => mergeItem(existingById.get(item.id), item));
      }
      for (const item of items) {
        existingById.set(item.id, mergeItem(existingById.get(item.id), item));
      }
      return Array.from(existingById.values()).sort((a, b) =>
        b.created_at.localeCompare(a.created_at)
      );
    });
  }, []);

  const handleSelectAnalysis = useCallback(
    async (analysisId) => {
      setSelectedId(analysisId);
      setSelectionError(null);
      setLoadingSelection(true);
      try {
        const fresh = await getAnalysis(analysisId);
        handleAnalysisUpdate(fresh);
      } catch (err) {
        setSelectionError(
          getErrorMessage(err, "Failed to refresh selected analysis.")
        );
      } finally {
        setLoadingSelection(false);
      }
    },
    [handleAnalysisUpdate]
  );

  const handleSelectFromHistory = useCallback(
    (analysis) => {
      handleAnalysisUpdate(analysis);
      setSelectedId(analysis.id);
      setSelectionError(null);
      setPage("workspace");
    },
    [handleAnalysisUpdate]
  );

  const selectedAnalysis =
    analyses.find((item) => item.id === selectedId) ?? null;

  const pillClass =
    connection === "connected"
      ? "status-pill status-pill--ok"
      : connection === "disconnected"
        ? "status-pill status-pill--error"
        : "status-pill";

  return (
    <main className="app-shell">
      <header className="app-header">
        <div>
          <h1 className="app-title">Terravyn</h1>
          <p className="app-subtitle">
            Evidence-backed market-entry research across target regions.
          </p>
        </div>

        <div className="header-right">
          {user && (
            <nav className="app-nav" aria-label="Main navigation">
              <button
                type="button"
                className={`nav-tab ${page === "workspace" ? "nav-tab--active" : ""}`}
                onClick={() => setPage("workspace")}
              >
                Workspace
              </button>
              <button
                type="button"
                className={`nav-tab ${page === "history" ? "nav-tab--active" : ""}`}
                onClick={() => setPage("history")}
              >
                History ({analyses.length})
              </button>
            </nav>
          )}

          {user && (
            <div className="header-user">
              <span className="user-badge" title={user.email}>
                {user.name}
              </span>
              <button
                type="button"
                className="btn-secondary btn-sm"
                onClick={() => void handleLogout()}
                disabled={signingOut}
              >
                {signingOut ? "Signing out..." : "Sign Out"}
              </button>
            </div>
          )}

          <span className={pillClass}>
            {connection === "connected"
              ? "API connected"
              : connection === "disconnected"
                ? "API offline"
                : "Connecting..."}
          </span>
        </div>
      </header>

      {initialError && (
        <div className="form-error error-banner" role="alert">
          <span>{initialError}</span>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => void loadInitialState()}
            disabled={authChecking || initialLoading}
          >
            {authChecking || initialLoading ? "Retrying..." : "Retry Connection"}
          </button>
        </div>
      )}

      {!user ? (
        authChecking ? (
          <section className="card">
            <div className="state-banner state-banner--loading" role="status">
              <span className="spinner" aria-hidden="true" />
              <span>Checking authentication session...</span>
            </div>
          </section>
        ) : (
          <AuthForm
            onAuthenticated={handleAuthenticated}
            notice={sessionNotice}
          />
        )
      ) : page === "history" ? (
        <HistoryPage
          analyses={analyses}
          selectedId={selectedId}
          onAnalysesLoaded={handleAnalysesLoaded}
          onSelectAnalysis={handleSelectFromHistory}
        />
      ) : (
        <>
          <AnalysisForm onCreated={handleCreated} />

          {selectionError && (
            <div className="form-error error-banner" role="alert">
              <span>{selectionError}</span>
            </div>
          )}

          {loadingSelection && (
            <div className="card state-banner state-banner--loading" role="status">
              <span className="spinner" aria-hidden="true" />
              <span>Loading analysis details...</span>
            </div>
          )}

          {selectedAnalysis ? (
            <>
              {selectedAnalysis.status === "failed" && (
                <section
                  className="card analysis-failed-card"
                  aria-label="Analysis failure"
                >
                  <div className="approval-header">
                    <span className="badge badge--failed">
                      {selectedAnalysis.error_code
                        ? `failed · ${selectedAnalysis.error_code}`
                        : "failed"}
                    </span>
                    <h2>Analysis Failed</h2>
                    <p className="muted-text">
                      {selectedAnalysis.error ||
                        "An unexpected error stopped the research run."}
                    </p>
                  </div>
                </section>
              )}
              <ApprovalPanel
                analysis={selectedAnalysis}
                onApproved={handleAnalysisUpdate}
              />
              <ScoreTable analysis={selectedAnalysis} />
              <WhatIfPricing analysis={selectedAnalysis} />
              <ReportView analysis={selectedAnalysis} />
              <LiveTraceView
                analysis={selectedAnalysis}
                onAnalysisUpdate={handleAnalysisUpdate}
              />
            </>
          ) : initialLoading ? (
            <section className="card">
              <div className="state-banner state-banner--loading" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Connecting and loading saved analyses...</span>
              </div>
            </section>
          ) : (
            !initialError && (
              <section className="card">
                <p className="empty-state">
                  No analyses yet. Fill out the form above to launch your first
                  market-entry research run.
                </p>
              </section>
            )
          )}

          <section className="card">
            <div className="recent-header">
              <h2>Recent Analyses</h2>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => setPage("history")}
              >
                View All History
              </button>
            </div>
            {initialLoading ? (
              <div className="state-banner state-banner--loading" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Loading recent analyses...</span>
              </div>
            ) : analyses.length === 0 ? (
              <p className="empty-state">No analyses recorded yet.</p>
            ) : (
              <ul className="analysis-list">
                {analyses.slice(0, 5).map((item) => (
                  <li
                    key={item.id}
                    className={`analysis-list-item ${
                      item.id === selectedId ? "analysis-list-item--active" : ""
                    }`}
                  >
                    <button
                      type="button"
                      className="analysis-list-button"
                      onClick={() => void handleSelectAnalysis(item.id)}
                    >
                      <div>
                        <strong>{item.product}</strong>
                        <span className="analysis-meta">
                          {item.price_band} · {item.target_customer} ·{" "}
                          {item.regions.join(", ")}
                        </span>
                      </div>
                      <span className={`badge badge--${item.status}`}>
                        {item.status}
                      </span>
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </>
      )}
    </main>
  );
}

export default App;
