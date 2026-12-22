import { Suspense, lazy, useCallback, useEffect, useRef, useState } from "react";

import {
  checkHealth,
  getCurrentUser,
  listAnalyses,
  logoutUser,
  setUnauthorizedHandler,
  getAnalysis,
  updateAnalysisWeights,
} from "./api/client";
import { AnalysisForm } from "./components/AnalysisForm";
import { ApprovalPanel } from "./components/ApprovalPanel";
import { CommentsPanel } from "./components/CommentsPanel";
import { LandingPage } from "./components/LandingPage";
import { LiveTraceView } from "./components/LiveTraceView";
import { NotFoundPage } from "./components/NotFoundPage";
import { OnboardingChecklist } from "./components/OnboardingChecklist";
import { ReportView } from "./components/ReportView";
import { ScoreTable } from "./components/ScoreTable";
import { ToastContainer } from "./components/ToastContainer";
import { WhatIfPricing } from "./components/WhatIfPricing";
import { getErrorMessage } from "./utils/errors";

const THEME_STORAGE_KEY = "terravyn_theme";

function getInitialTheme() {
  if (typeof window === "undefined") return "light";
  try {
    const saved = window.localStorage.getItem(THEME_STORAGE_KEY);
    if (saved === "light" || saved === "dark") return saved;
  } catch {
    // Ignore storage access errors.
  }
  return window.matchMedia?.("(prefers-color-scheme: dark)").matches ? "dark" : "light";
}

const HistoryPage = lazy(() =>
  import("./components/HistoryPage").then((mod) => ({ default: mod.HistoryPage }))
);

const ObservabilityPage = lazy(() =>
  import("./components/ObservabilityPage").then((mod) => ({
    default: mod.ObservabilityPage,
  }))
);

const AccountPage = lazy(() =>
  import("./components/AccountPage").then((mod) => ({
    default: mod.AccountPage,
  }))
);

const LegalPage = lazy(() =>
  import("./components/LegalPage").then((mod) => ({
    default: mod.LegalPage,
  }))
);

const DemoSandboxPage = lazy(() =>
  import("./components/DemoSandboxPage").then((mod) => ({
    default: mod.DemoSandboxPage,
  }))
);

const SharedReportPage = lazy(() =>
  import("./components/SharedReportPage").then((mod) => ({
    default: mod.SharedReportPage,
  }))
);

const WorkspacesPage = lazy(() =>
  import("./components/WorkspacesPage").then((mod) => ({
    default: mod.WorkspacesPage,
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
  if (normalized === "/account" || normalized === "/verify-email") {
    return { page: "account", analysisId: null };
  }
  if (normalized === "/workspaces") {
    return { page: "workspaces", analysisId: null };
  }
  if (normalized === "/terms") {
    return { page: "terms", analysisId: null };
  }
  if (normalized === "/privacy") {
    return { page: "privacy", analysisId: null };
  }
  if (normalized === "/demo") {
    return { page: "demo", analysisId: null };
  }
  const sharedMatch = normalized.match(/^\/shared\/([^/]+)$/);
  if (sharedMatch) {
    try {
      const token = decodeURIComponent(sharedMatch[1]).trim();
      if (token) {
        return { page: "shared", analysisId: null, shareToken: token };
      }
    } catch {
      return { page: "not_found", analysisId: null };
    }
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
  const [theme, setTheme] = useState(getInitialTheme);
  const [toasts, setToasts] = useState([]);
  const toastSeqRef = useRef(0);
  const toastTimersRef = useRef(new Map());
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
  const [shareToken, setShareToken] = useState(initialRoute.shareToken ?? null);
  const [page, setPage] = useState(initialRoute.page);
  const [currentPath, setCurrentPath] = useState(() =>
    typeof window !== "undefined" ? window.location.pathname : "/"
  );
  const [initialLoading, setInitialLoading] = useState(false);
  const [initialError, setInitialError] = useState(null);
  const [loadingSelection, setLoadingSelection] = useState(false);
  const [selectionError, setSelectionError] = useState(null);
  const [formPrefill, setFormPrefill] = useState(null);
  const [onboardingDismissed, setOnboardingDismissed] = useState(() => {
    if (typeof window === "undefined") return false;
    try {
      return window.localStorage.getItem("terravyn_onboarding_dismissed") === "1";
    } catch {
      return false;
    }
  });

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

  const dismissToast = useCallback((id) => {
    const timer = toastTimersRef.current.get(id);
    if (timer) {
      window.clearTimeout(timer);
      toastTimersRef.current.delete(id);
    }
    setToasts((prev) => prev.filter((item) => item.id !== id));
  }, []);

  const pushToast = useCallback(
    (message, variant = "info") => {
      toastSeqRef.current += 1;
      const id = toastSeqRef.current;
      setToasts((prev) => [...prev.slice(-3), { id, message, variant }]);
      const timer = window.setTimeout(() => {
        dismissToast(id);
      }, 4000);
      toastTimersRef.current.set(id, timer);
    },
    [dismissToast]
  );

  const handleUseTemplate = useCallback(
    (template) => {
      setFormPrefill({ ...template, _seq: Date.now() });
      pushToast(`Loaded template: ${template.title}`, "info");
    },
    [pushToast]
  );

  const handleDismissOnboarding = useCallback(() => {
    setOnboardingDismissed(true);
    try {
      window.localStorage.setItem("terravyn_onboarding_dismissed", "1");
    } catch {
      // Ignore storage access errors.
    }
  }, []);

  useEffect(() => {
    if (typeof document !== "undefined") {
      document.documentElement.dataset.theme = theme;
    }
    try {
      window.localStorage.setItem(THEME_STORAGE_KEY, theme);
    } catch {
      // Ignore storage access errors.
    }
  }, [theme]);

  useEffect(() => {
    const timers = toastTimersRef.current;
    return () => {
      for (const timer of timers.values()) {
        window.clearTimeout(timer);
      }
      timers.clear();
    };
  }, []);

  const toggleTheme = useCallback(() => {
    setTheme((prev) => (prev === "dark" ? "light" : "dark"));
  }, []);

  const handleReportFeedback = useCallback(
    (vote) => {
      if (vote === "up") {
        pushToast("Thanks — marked report as helpful.", "success");
      } else if (vote === "down") {
        pushToast("Feedback saved — we'll use it to improve future runs.", "info");
      }
    },
    [pushToast]
  );

  const handleSaveWeights = useCallback(
    async (analysisId, weights) => {
      try {
        const updated = await updateAnalysisWeights(analysisId, weights);
        handleAnalysisUpdate(updated);
        pushToast("Custom scoring weights saved.", "success");
      } catch (err) {
        const message = getErrorMessage(err, "Failed to save custom scoring weights.");
        pushToast(message, "error");
        throw new Error(message);
      }
    },
    [handleAnalysisUpdate, pushToast]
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

  const openAccountTab = useCallback(() => {
    setPage("account");
    setCurrentPath("/account");
    navigateHistory("/account");
  }, []);

  const openWorkspacesTab = useCallback(() => {
    setPage("workspaces");
    setCurrentPath("/workspaces");
    navigateHistory("/workspaces");
  }, []);

  const openLegalPage = useCallback((doc) => {
    const nextPath = doc === "privacy" ? "/privacy" : "/terms";
    setPage(doc === "privacy" ? "privacy" : "terms");
    setCurrentPath(nextPath);
    navigateHistory(nextPath);
  }, []);

  const openDemoPage = useCallback(() => {
    setPage("demo");
    setCurrentPath("/demo");
    navigateHistory("/demo");
  }, []);

  const handleAccountDeleted = useCallback(() => {
    setUser(null);
    setAnalyses([]);
    setTotalAnalysesCount(null);
    setSelectedId(null);
    setPage("workspace");
    setCurrentPath("/");
    navigateHistory("/", { replace: true });
    setSessionNotice("Your account and associated data have been permanently deleted.");
    pushToast("Account permanently deleted.", "info");
  }, [pushToast]);

  useEffect(() => {
    function handlePopState() {
      const nextPath = window.location.pathname;
      const route = parseAppRoute(nextPath);
      setCurrentPath(nextPath);
      setPage(route.page);
      setShareToken(route.shareToken ?? null);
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
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>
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
              <button
                type="button"
                className={`nav-tab ${page === "workspaces" ? "nav-tab--active" : ""}`}
                onClick={openWorkspacesTab}
              >
                Team
              </button>
              <button
                type="button"
                className={`nav-tab ${page === "account" ? "nav-tab--active" : ""}`}
                onClick={openAccountTab}
              >
                Account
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

          <button
            type="button"
            className="theme-toggle"
            onClick={toggleTheme}
            aria-pressed={theme === "dark"}
            aria-label={
              theme === "dark" ? "Switch to light mode" : "Switch to dark mode"
            }
          >
            {theme === "dark" ? "☀ Light" : "🌙 Dark"}
          </button>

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

      <main id="main-content" tabIndex={-1}>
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

        {page === "shared" && shareToken ? (
          <Suspense
            fallback={
              <section className="card">
                <div className="state-banner state-banner--loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading shared report...</span>
                </div>
              </section>
            }
          >
            <SharedReportPage
              token={shareToken}
              onBack={openWorkspaceTab}
              onNotify={pushToast}
            />
          </Suspense>
        ) : page === "demo" ? (
          <Suspense
            fallback={
              <section className="card">
                <div className="state-banner state-banner--loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading guest demo sandbox...</span>
                </div>
              </section>
            }
          >
            <DemoSandboxPage
              onBack={openWorkspaceTab}
              onSignUp={user ? undefined : openWorkspaceTab}
              onNotify={pushToast}
            />
          </Suspense>
        ) : page === "terms" || page === "privacy" ? (
          <Suspense
            fallback={
              <section className="card">
                <div className="state-banner state-banner--loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading legal notice...</span>
                </div>
              </section>
            }
          >
            <LegalPage doc={page} onBack={openWorkspaceTab} />
          </Suspense>
        ) : page === "not_found" && !authChecking ? (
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
            <LandingPage
              onAuthenticated={handleAuthenticated}
              notice={sessionNotice}
              onOpenLegal={openLegalPage}
              onOpenDemo={openDemoPage}
            />
          )
        ) : page === "workspaces" ? (
          <Suspense
            fallback={
              <section className="card">
                <div className="state-banner state-banner--loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading team workspaces...</span>
                </div>
              </section>
            }
          >
            <WorkspacesPage
              onOpenAnalysis={handleSelectFromHistory}
              onNotify={pushToast}
            />
          </Suspense>
        ) : page === "account" ? (
          <Suspense
            fallback={
              <section className="card">
                <div className="state-banner state-banner--loading" role="status">
                  <span className="spinner" aria-hidden="true" />
                  <span>Loading account settings...</span>
                </div>
              </section>
            }
          >
            <AccountPage
              user={user}
              onUserUpdated={setUser}
              onAccountDeleted={handleAccountDeleted}
              onNotify={pushToast}
            />
          </Suspense>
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
            {!initialLoading &&
              !selectedAnalysis &&
              analyses.length === 0 &&
              !onboardingDismissed && (
                <OnboardingChecklist
                  onUseTemplate={handleUseTemplate}
                  onDismiss={handleDismissOnboarding}
                />
              )}
            <AnalysisForm onCreated={handleCreated} prefill={formPrefill} />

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
                <CommentsPanel
                  analysis={selectedAnalysis}
                  currentUser={user}
                  onAnalysisUpdated={handleAnalysisUpdate}
                  onNotify={pushToast}
                />
                <ScoreTable
                  analysis={selectedAnalysis}
                  canSaveWeights={Boolean(user)}
                  onSaveWeights={handleSaveWeights}
                />
                <WhatIfPricing
                  analysis={selectedAnalysis}
                  onAnalysisSaved={handleAnalysisUpdate}
                />
                <ReportView
                  analysis={selectedAnalysis}
                  onFeedback={handleReportFeedback}
                  onNotify={pushToast}
                  canShare={Boolean(user)}
                  persistFeedback={Boolean(user)}
                />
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
                <button
                  type="button"
                  className="btn-secondary"
                  onClick={openHistoryTab}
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
      <footer className="app-footer">
        <span className="muted-text">© {new Date().getFullYear()} Terravyn</span>
        <div className="footer-links">
          <button
            type="button"
            className="link-button"
            onClick={() => openLegalPage("terms")}
          >
            Terms of Service
          </button>
          <button
            type="button"
            className="link-button"
            onClick={() => openLegalPage("privacy")}
          >
            Privacy Policy
          </button>
        </div>
      </footer>
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}

export default App;
