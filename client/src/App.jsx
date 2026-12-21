import { Suspense, lazy, useCallback, useEffect, useState } from "react";

import {
  checkHealth,
  getCurrentUser,
  listAnalyses,
  logoutUser,
  setUnauthorizedHandler,
  getAnalysis,
} from "./api/client";
import { AnalysisForm } from "./components/AnalysisForm";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { AuthForm } from "./components/AuthForm";
import { LiveTraceView } from "./components/LiveTraceView";
import { NotFoundPage } from "./components/NotFoundPage";
import { ReportView } from "./components/ReportView";
import { ScoreTable } from "./components/ScoreTable";
import { WhatIfPricing } from "./components/WhatIfPricing";
import { getErrorMessage } from "./utils/errors";

const HistoryPage = lazy(() =>
  import("./components/HistoryPage").then((mod) => ({ default: mod.HistoryPage }))
);

const ObservabilityPage = lazy(() =>
  import("./components/ObservabilityPage").then((mod) => ({
    default: mod.ObservabilityPage,
  }))
);

function normalizePathname(pathname) {
  const raw = String(pathname || "/").trim();
  if (!raw || raw === "/") return "/";
  return raw.replace(/\/+$/, "") || "/";
}

export function parseAppRoute(pathname) {
  const normalized = normalizePathname(pathname);
  if (normalized === "/") {
    return { page: "workspace", analysisId: null };
  }
  if (normalized === "/history") {
    return { page: "history", analysisId: null };
  }
  if (normalized === "/usage" || normalized === "/observability") {
    return { page: "usage", analysisId: null };
  }
  const match = normalized.match(/^\/analyses\/([^/]+)$/);
  if (match) {
    try {
      const decoded = decodeURIComponent(match[1]).trim();
      if (decoded) {
        return { page: "workspace", analysisId: decoded };
      }
    } catch {
      return { page: "not_found", analysisId: null };
    }
  }
  return { page: "not_found", analysisId: null };
}

function buildAnalysisPath(analysisId) {
  return `/analyses/${encodeURIComponent(analysisId)}`;
}

function navigateHistory(path, { replace = false } = {}) {
  if (typeof window === "undefined") return;
  const target = normalizePathname(path);
  const current = normalizePathname(window.location.pathname);
  if (target === current) return;
  if (replace) {
    window.history.replaceState({}, "", target);
  } else {
    window.history.pushState({}, "", target);
  }
}

export function App() {
  const [initialRoute] = useState(() =>
    parseAppRoute(typeof window !== "undefined" ? window.location.pathname : "/")
  );
  const [connection, setConnection] = useState("checking");
  const [isOnline, setIsOnline] = useState(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true
  );
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [sessionNotice, setSessionNotice] = useState(null);
  const [signingOut, setSigningOut] = useState(false);
  const [analyses, setAnalyses] = useState([]);
  const [totalAnalysesCount, setTotalAnalysesCount] = useState(null);
  const [selectedId, setSelectedId] = useState(initialRoute.analysisId);
  const [page, setPage] = useState(initialRoute.page);
  const [currentPath, setCurrentPath] = useState(() =>
    typeof window !== "undefined" ? window.location.pathname : "/"
  );
  const [initialLoading, setInitialLoading] = useState(false);
  const [initialError, setInitialError] = useState(null);
  const [loadingSelection, setLoadingSelection] = useState(false);
  const [selectionError, setSelectionError] = useState(null);

  const loadUserAnalyses = useCallback(async () => {
    setInitialLoading(true);
    setInitialError(null);
    setSelectionError(null);
    const route = parseAppRoute(window.location.pathname);
    setPage(route.page);
    setCurrentPath(window.location.pathname);

    try {
      const pageData = await listAnalyses({ limit: 20 });
      const items = pageData?.items ?? [];
      setAnalyses(items);
      setTotalAnalysesCount(
        typeof pageData?.total === "number" ? pageData.total : null
      );

      const targetId =
        route.page === "workspace"
          ? (route.analysisId ?? items[0]?.id ?? null)
          : (items[0]?.id ?? null);

      setSelectedId(targetId);

      if (route.page === "workspace" && !route.analysisId && targetId) {
        navigateHistory(buildAnalysisPath(targetId), { replace: true });
      }

      if (targetId) {
        try {
          const full = await getAnalysis(targetId);
          setAnalyses((prev) => {
            const exists = prev.some((item) => item.id === full.id);
            if (!exists) {
              return [full, ...prev];
            }
            return prev.map((item) => (item.id === full.id ? full : item));
          });
        } catch (detailErr) {
          if (route.analysisId) {
            setSelectedId(null);
          }
          setSelectionError(
            getErrorMessage(detailErr, "Failed to load selected analysis details.")
          );
        }
      }
    } catch (err) {
      if (err?.response?.status !== 401) {
        setInitialError(getErrorMessage(err, "Unable to load your saved analyses."));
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

      const me = await getCurrentUser();
      setUser(me);
      setSessionNotice(null);
      await loadUserAnalyses();
    } catch (err) {
      if (err?.response?.status === 401) {
        setUser(null);
        setAnalyses([]);
        setSelectedId(null);
      } else {
        setConnection("disconnected");
        setInitialError(getErrorMessage(err, "Unable to connect to the Terravyn API."));
      }
    } finally {
      setAuthChecking(false);
    }
  }, [loadUserAnalyses]);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setAnalyses([]);
      setTotalAnalysesCount(null);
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

  useEffect(() => {
    function handleOnline() {
      setIsOnline(true);
      if (user) {
        void checkHealth()
          .then(() => {
            setConnection("connected");
            setInitialError(null);
          })
          .catch(() => {
            setConnection("disconnected");
          });
      } else {
        void loadInitialState();
      }
    }

    function handleOffline() {
      setIsOnline(false);
      setConnection("disconnected");
    }

    window.addEventListener("online", handleOnline);
    window.addEventListener("offline", handleOffline);
    return () => {
      window.removeEventListener("online", handleOnline);
      window.removeEventListener("offline", handleOffline);
    };
  }, [loadInitialState, user]);

  const handleAuthenticated = useCallback(
    async (authData) => {
      const route = parseAppRoute(window.location.pathname);
      setUser(authData.user);
      setSessionNotice(null);
      setInitialError(null);
      setSelectionError(null);
      setConnection("connected");
      setCurrentPath(window.location.pathname);
      setPage(route.page);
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
      setTotalAnalysesCount(null);
      setSelectedId(null);
      setPage("workspace");
      setCurrentPath("/");
      navigateHistory("/", { replace: true });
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
    setTotalAnalysesCount((prev) => (prev === null ? null : prev + 1));
    setSelectedId(analysis.id);
    setPage("workspace");
    navigateHistory(buildAnalysisPath(analysis.id));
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

  const handleTraceEvent = useCallback((analysisId, traceEvent) => {
    setAnalyses((prev) =>
      prev.map((item) => {
        if (item.id !== analysisId) return item;
        const existing = item.trace ?? [];
        if (existing.some((ev) => ev.seq === traceEvent.seq)) {
          return item;
        }
        return {
          ...item,
          trace: [...existing, traceEvent].sort((a, b) => a.seq - b.seq),
        };
      })
    );
  }, []);

  const handleAnalysesLoaded = useCallback((items, replaceAll, total) => {
    if (typeof total === "number") {
      setTotalAnalysesCount(total);
    }
    const mergeItem = (existing, incoming) => {
      if (!existing) return incoming;
      const incomingTraceLen = incoming.trace?.length ?? 0;
      const existingTraceLen = existing.trace?.length ?? 0;
      const incomingIsSummary =
        incoming.agent_states === undefined &&
        incoming.report === undefined &&
        incoming.trace === undefined;
      const preserveHydrated =
        incomingIsSummary ||
        (existingTraceLen > incomingTraceLen && existing.status === incoming.status);
      if (preserveHydrated) {
        return {
          ...existing,
          ...incoming,
          agent_states:
            Object.keys(incoming.agent_states ?? {}).length > 0
              ? incoming.agent_states
              : existing.agent_states,
          region_scores:
            Object.keys(incoming.region_scores ?? {}).length > 0
              ? incoming.region_scores
              : existing.region_scores,
          comparison: incoming.comparison ?? existing.comparison,
          report: incoming.report ?? existing.report,
          trace:
            incomingTraceLen >= existingTraceLen
              ? (incoming.trace ?? existing.trace)
              : existing.trace,
        };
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
    async (analysisId, { pushRoute = true } = {}) => {
      setSelectedId(analysisId);
      setPage("workspace");
      if (pushRoute) {
        navigateHistory(buildAnalysisPath(analysisId));
      }
      setSelectionError(null);
      setLoadingSelection(true);
      try {
        const fresh = await getAnalysis(analysisId);
        handleAnalysisUpdate(fresh);
      } catch (err) {
        setSelectionError(getErrorMessage(err, "Failed to refresh selected analysis."));
      } finally {
        setLoadingSelection(false);
      }
    },
    [handleAnalysisUpdate]
  );

  const handleAnalysisDeleted = useCallback((deletedId) => {
    setTotalAnalysesCount((prev) => (prev === null ? null : Math.max(0, prev - 1)));
    setAnalyses((prev) => {
      const remaining = prev.filter((item) => item.id !== deletedId);
      setSelectedId((prevSelected) => {
        if (prevSelected !== deletedId) return prevSelected;
        const fallbackId = remaining[0]?.id ?? null;
        if (parseAppRoute(window.location.pathname).page === "workspace") {
          navigateHistory(fallbackId ? buildAnalysisPath(fallbackId) : "/", {
            replace: true,
          });
        }
        return fallbackId;
      });
      return remaining;
    });
  }, []);

  const handleSelectFromHistory = useCallback(
    (analysis) => {
      handleAnalysisUpdate(analysis);
      setSelectedId(analysis.id);
      setSelectionError(null);
      setPage("workspace");
      navigateHistory(buildAnalysisPath(analysis.id));
    },
    [handleAnalysisUpdate]
  );

  const openWorkspaceTab = useCallback(() => {
    const nextPath = selectedId ? buildAnalysisPath(selectedId) : "/";
    setPage("workspace");
    setCurrentPath(nextPath);
    navigateHistory(nextPath);
  }, [selectedId]);

  const openHistoryTab = useCallback(() => {
    setPage("history");
    setCurrentPath("/history");
    navigateHistory("/history");
  }, []);

  const openUsageTab = useCallback(() => {
    setPage("usage");
    setCurrentPath("/usage");
    navigateHistory("/usage");
  }, []);

  useEffect(() => {
    function handlePopState() {
      const nextPath = window.location.pathname;
      const route = parseAppRoute(nextPath);
      setCurrentPath(nextPath);
      setPage(route.page);
      setSelectionError(null);
      if (route.page === "workspace" && route.analysisId) {
        void handleSelectAnalysis(route.analysisId, { pushRoute: false });
      }
    }

    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, [handleSelectAnalysis]);

  const selectedAnalysis = analyses.find((item) => item.id === selectedId) ?? null;

  const pillClass = !isOnline
    ? "status-pill status-pill--error"
    : connection === "connected"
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
                onClick={openWorkspaceTab}
              >
                Workspace
              </button>
              <button
                type="button"
                className={`nav-tab ${page === "history" ? "nav-tab--active" : ""}`}
                onClick={openHistoryTab}
              >
                History ({totalAnalysesCount ?? analyses.length})
              </button>
              <button
                type="button"
                className={`nav-tab ${page === "usage" ? "nav-tab--active" : ""}`}
                onClick={openUsageTab}
              >
                Usage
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
            {!isOnline
              ? "Offline"
              : connection === "connected"
                ? "API connected"
                : connection === "disconnected"
                  ? "API offline"
                  : "Connecting..."}
          </span>
        </div>
      </header>

      {!isOnline && (
        <div className="offline-banner" role="status" aria-live="polite">
          <span>
            You are offline. Live research updates and changes are paused until your
            connection returns.
          </span>
        </div>
      )}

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

      {page === "not_found" && !authChecking ? (
        <NotFoundPage
          pathname={currentPath}
          authenticated={Boolean(user)}
          onGoHome={openWorkspaceTab}
        />
      ) : !user ? (
        authChecking ? (
          <section className="card">
            <div className="state-banner state-banner--loading" role="status">
              <span className="spinner" aria-hidden="true" />
              <span>Checking authentication session...</span>
            </div>
          </section>
        ) : (
          <AuthForm onAuthenticated={handleAuthenticated} notice={sessionNotice} />
        )
      ) : page === "history" ? (
        <Suspense
          fallback={
            <section className="card">
              <div className="state-banner state-banner--loading" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Loading history view...</span>
              </div>
            </section>
          }
        >
          <HistoryPage
            analyses={analyses}
            selectedId={selectedId}
            onAnalysesLoaded={handleAnalysesLoaded}
            onSelectAnalysis={handleSelectFromHistory}
            onAnalysisUpdated={handleAnalysisUpdate}
            onAnalysisDeleted={handleAnalysisDeleted}
          />
        </Suspense>
      ) : page === "usage" ? (
        <Suspense
          fallback={
            <section className="card">
              <div className="state-banner state-banner--loading" role="status">
                <span className="spinner" aria-hidden="true" />
                <span>Loading usage view...</span>
              </div>
            </section>
          }
        >
          <ObservabilityPage />
        </Suspense>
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
              <ApprovalPanel
                analysis={selectedAnalysis}
                onApproved={handleAnalysisUpdate}
                onDeleted={handleAnalysisDeleted}
              />
              <ScoreTable analysis={selectedAnalysis} />
              <WhatIfPricing
                analysis={selectedAnalysis}
                onAnalysisSaved={handleAnalysisUpdate}
              />
              <ReportView analysis={selectedAnalysis} />
              <LiveTraceView
                analysis={selectedAnalysis}
                onAnalysisUpdate={handleAnalysisUpdate}
                onTraceEvent={handleTraceEvent}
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
              <button type="button" className="btn-secondary" onClick={openHistoryTab}>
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
