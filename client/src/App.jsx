import { Suspense, lazy, useCallback, useEffect, useState } from "react";

import { listAnalyses, updateAnalysisWeights } from "./api/client";
import "./App.css";
import { Footer } from "./components/Footer";
import { Navbar } from "./components/Navbar";
import { ToastContainer } from "./components/ToastContainer";
import { AuthProvider, useAuth } from "./context/AuthContext";
import { ThemeProvider } from "./context/ThemeContext";
import { ToastProvider, useToast } from "./context/ToastContext";
import {
  RouterProvider,
  buildAnalysisPath,
  parseAppRoute,
  useRouter,
} from "./router/Router";
import { getErrorMessage } from "./utils/errors";

export { parseAppRoute };

const LandingPage = lazy(() =>
  import("./pages/LandingPage").then((mod) => ({ default: mod.LandingPage }))
);
const LoginPage = lazy(() =>
  import("./pages/LoginPage").then((mod) => ({ default: mod.LoginPage }))
);
const SignupPage = lazy(() =>
  import("./pages/SignupPage").then((mod) => ({ default: mod.SignupPage }))
);
const ForgotPasswordPage = lazy(() =>
  import("./pages/ForgotPasswordPage").then((mod) => ({
    default: mod.ForgotPasswordPage,
  }))
);
const DemoSandboxPage = lazy(() =>
  import("./pages/DemoSandboxPage").then((mod) => ({ default: mod.DemoSandboxPage }))
);
const SharedReportPage = lazy(() =>
  import("./pages/SharedReportPage").then((mod) => ({
    default: mod.SharedReportPage,
  }))
);
const LegalPage = lazy(() =>
  import("./pages/LegalPage").then((mod) => ({ default: mod.LegalPage }))
);
const NotFoundPage = lazy(() =>
  import("./pages/NotFoundPage").then((mod) => ({ default: mod.NotFoundPage }))
);
const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((mod) => ({ default: mod.DashboardPage }))
);
const NewAnalysisPage = lazy(() =>
  import("./pages/NewAnalysisPage").then((mod) => ({ default: mod.NewAnalysisPage }))
);
const AnalysisDetailPage = lazy(() =>
  import("./pages/AnalysisDetailPage").then((mod) => ({
    default: mod.AnalysisDetailPage,
  }))
);
const HistoryPage = lazy(() =>
  import("./pages/HistoryPage").then((mod) => ({ default: mod.HistoryPage }))
);
const ComparePage = lazy(() =>
  import("./pages/ComparePage").then((mod) => ({ default: mod.ComparePage }))
);
const DocumentsPage = lazy(() =>
  import("./pages/DocumentsPage").then((mod) => ({ default: mod.DocumentsPage }))
);
const WorkspacesPage = lazy(() =>
  import("./pages/WorkspacesPage").then((mod) => ({ default: mod.WorkspacesPage }))
);
const ObservabilityPage = lazy(() =>
  import("./pages/ObservabilityPage").then((mod) => ({
    default: mod.ObservabilityPage,
  }))
);
const AccountPage = lazy(() =>
  import("./pages/AccountPage").then((mod) => ({ default: mod.AccountPage }))
);

function RouteFallback({ label = "Loading view..." }) {
  return (
    <section className="card">
      <div className="state-banner state-banner--loading" role="status">
        <span className="spinner" aria-hidden="true" />
        <span>{label}</span>
      </div>
    </section>
  );
}

function AppShell() {
  const {
    user,
    setUser,
    authChecking,
    connectionError,
    isOnline,
    checkSession,
    setAuthenticated,
    clearSession,
    setSessionNotice,
  } = useAuth();
  const { toasts, pushToast, dismissToast } = useToast();
  const { pathname, search, searchParams, route, navigate } = useRouter();

  const [analyses, setAnalyses] = useState([]);
  const [totalAnalysesCount, setTotalAnalysesCount] = useState(null);
  const [analysesLoading, setAnalysesLoading] = useState(false);
  const [analysesError, setAnalysesError] = useState(null);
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
    setAnalysesLoading(true);
    setAnalysesError(null);
    try {
      const pageData = await listAnalyses({ limit: 20 });
      const items = pageData?.items ?? [];
      setAnalyses(items);
      setTotalAnalysesCount(
        typeof pageData?.total === "number" ? pageData.total : null
      );
    } catch (err) {
      if (err?.response?.status !== 401) {
        setAnalysesError(getErrorMessage(err, "Unable to load your saved analyses."));
      }
    } finally {
      setAnalysesLoading(false);
    }
  }, []);

  useEffect(() => {
    if (user) {
      void loadUserAnalyses();
    } else {
      setAnalyses([]);
      setTotalAnalysesCount(null);
      setAnalysesError(null);
    }
  }, [user, loadUserAnalyses]);

  // Route guards: protected -> /login?next=..., guest-only -> /dashboard
  useEffect(() => {
    if (authChecking) return;
    if (!user && route.isProtected) {
      const intended = `${pathname}${search}`;
      navigate(`/login?next=${encodeURIComponent(intended)}`, { replace: true });
      return;
    }
    if (user && route.isGuestOnly) {
      const nextParam = searchParams.get("next");
      const safeNext =
        nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//")
          ? nextParam
          : "/dashboard";
      navigate(safeNext, { replace: true });
    }
  }, [authChecking, user, route, pathname, search, searchParams, navigate]);

  const handleAuthenticated = useCallback(
    (authData) => {
      const nextParam = searchParams.get("next");
      const safeNext =
        nextParam && nextParam.startsWith("/") && !nextParam.startsWith("//")
          ? nextParam
          : "/dashboard";
      setAuthenticated(authData);
      navigate(safeNext, { replace: true });
    },
    [searchParams, setAuthenticated, navigate]
  );

  const handleCreated = useCallback(
    (analysis) => {
      setAnalyses((prev) => [
        analysis,
        ...prev.filter((item) => item.id !== analysis.id),
      ]);
      setTotalAnalysesCount((prev) => (prev === null ? null : prev + 1));
      navigate(buildAnalysisPath(analysis.id));
    },
    [navigate]
  );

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

  const handleAnalysisDeleted = useCallback(
    (deletedId) => {
      setTotalAnalysesCount((prev) => (prev === null ? null : Math.max(0, prev - 1)));
      setAnalyses((prev) => prev.filter((item) => item.id !== deletedId));
      if (route.page === "analysis_detail" && route.analysisId === deletedId) {
        navigate("/history", { replace: true });
      }
    },
    [route, navigate]
  );

  const handleSelectFromHistory = useCallback(
    (analysis) => {
      handleAnalysisUpdate(analysis);
      navigate(buildAnalysisPath(analysis.id));
    },
    [handleAnalysisUpdate, navigate]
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

  const handleAccountDeleted = useCallback(() => {
    clearSession();
    setAnalyses([]);
    setTotalAnalysesCount(null);
    setSessionNotice("Your account and associated data have been permanently deleted.");
    pushToast("Account permanently deleted.", "info");
    navigate("/", { replace: true });
  }, [clearSession, setSessionNotice, pushToast, navigate]);

  const activeError = connectionError || analysesError;

  function renderPage() {
    if (route.page === "landing") {
      return <LandingPage />;
    }
    if (route.page === "demo") {
      return (
        <DemoSandboxPage
          onBack={() => navigate(user ? "/dashboard" : "/")}
          onSignUp={user ? undefined : () => navigate("/signup")}
          onNotify={pushToast}
        />
      );
    }
    if (route.page === "shared" && route.shareToken) {
      return (
        <SharedReportPage
          token={route.shareToken}
          onBack={() => navigate(user ? "/dashboard" : "/")}
          onNotify={pushToast}
        />
      );
    }
    if (route.page === "terms" || route.page === "privacy") {
      return (
        <LegalPage
          doc={route.page}
          onBack={() => navigate(user ? "/dashboard" : "/")}
        />
      );
    }
    if (route.page === "not_found") {
      return (
        <NotFoundPage
          pathname={pathname}
          authenticated={Boolean(user)}
          onGoHome={() => navigate(user ? "/dashboard" : "/")}
        />
      );
    }

    if (authChecking) {
      return <RouteFallback label="Checking authentication session..." />;
    }

    if (!user) {
      if (route.page === "signup") {
        return <SignupPage onAuthenticated={handleAuthenticated} />;
      }
      if (route.page === "forgot_password") {
        return <ForgotPasswordPage onAuthenticated={handleAuthenticated} />;
      }
      return <LoginPage onAuthenticated={handleAuthenticated} />;
    }

    switch (route.page) {
      case "dashboard":
        return (
          <DashboardPage
            analyses={analyses}
            totalCount={totalAnalysesCount}
            loading={analysesLoading}
            onboardingDismissed={onboardingDismissed}
            onUseTemplate={handleUseTemplate}
            onDismissOnboarding={handleDismissOnboarding}
          />
        );
      case "new":
        return (
          <NewAnalysisPage
            prefill={formPrefill}
            showTemplates
            onUseTemplate={handleUseTemplate}
            onCreated={handleCreated}
          />
        );
      case "analysis_detail":
        return (
          <AnalysisDetailPage
            analysisId={route.analysisId}
            analyses={analyses}
            onAnalysisUpdate={handleAnalysisUpdate}
            onAnalysisDeleted={handleAnalysisDeleted}
            onTraceEvent={handleTraceEvent}
            onReportFeedback={handleReportFeedback}
            onSaveWeights={handleSaveWeights}
            onNotify={pushToast}
          />
        );
      case "history":
        return (
          <HistoryPage
            analyses={analyses}
            selectedId={null}
            onAnalysesLoaded={handleAnalysesLoaded}
            onSelectAnalysis={handleSelectFromHistory}
            onAnalysisUpdated={handleAnalysisUpdate}
            onAnalysisDeleted={handleAnalysisDeleted}
          />
        );
      case "compare":
        return <ComparePage analyses={analyses} />;
      case "documents":
        return <DocumentsPage />;
      case "workspaces":
        return (
          <WorkspacesPage
            onOpenAnalysis={handleSelectFromHistory}
            onNotify={pushToast}
          />
        );
      case "usage":
        return <ObservabilityPage />;
      case "settings":
        return (
          <AccountPage
            user={user}
            onUserUpdated={setUser}
            onAccountDeleted={handleAccountDeleted}
            onNotify={pushToast}
          />
        );
      default:
        return (
          <DashboardPage
            analyses={analyses}
            totalCount={totalAnalysesCount}
            loading={analysesLoading}
            onboardingDismissed={onboardingDismissed}
            onUseTemplate={handleUseTemplate}
            onDismissOnboarding={handleDismissOnboarding}
          />
        );
    }
  }

  return (
    <div className="app-shell">
      <a href="#main-content" className="skip-link">
        Skip to main content
      </a>

      <Navbar totalAnalysesCount={totalAnalysesCount ?? analyses.length} />

      <main id="main-content" className="app-main" tabIndex={-1}>
        {!isOnline && (
          <div className="offline-banner" role="status" aria-live="polite">
            <span>
              You are offline. Live research updates and changes are paused until your
              connection returns.
            </span>
          </div>
        )}

        {activeError && (
          <div className="form-error error-banner" role="alert">
            <span>{activeError}</span>
            <button
              type="button"
              className="btn-secondary btn-sm"
              onClick={() => void checkSession()}
              disabled={authChecking || analysesLoading}
            >
              {authChecking || analysesLoading ? "Retrying..." : "Retry Connection"}
            </button>
          </div>
        )}

        <Suspense fallback={<RouteFallback />}>{renderPage()}</Suspense>
      </main>

      <Footer />
      <ToastContainer toasts={toasts} onDismiss={dismissToast} />
    </div>
  );
}

export function App() {
  return (
    <ThemeProvider>
      <ToastProvider>
        <AuthProvider>
          <RouterProvider>
            <AppShell />
          </RouterProvider>
        </AuthProvider>
      </ToastProvider>
    </ThemeProvider>
  );
}

export default App;
