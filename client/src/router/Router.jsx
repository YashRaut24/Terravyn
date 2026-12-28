import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

const RouterContext = createContext(null);

export function normalizePathname(pathname) {
  const raw = String(pathname || "/").trim();
  if (!raw || raw === "/") return "/";
  return raw.replace(/\/+$/, "") || "/";
}

export function buildAnalysisPath(analysisId) {
  return `/analyses/${encodeURIComponent(analysisId)}`;
}

export function parseAppRoute(pathname) {
  const normalized = normalizePathname(pathname);

  if (normalized === "/") {
    return { page: "landing", analysisId: null, shareToken: null, isPublic: true };
  }
  if (normalized === "/login") {
    return { page: "login", analysisId: null, shareToken: null, isGuestOnly: true };
  }
  if (normalized === "/signup" || normalized === "/register") {
    return { page: "signup", analysisId: null, shareToken: null, isGuestOnly: true };
  }
  if (normalized === "/forgot-password") {
    return {
      page: "forgot_password",
      analysisId: null,
      shareToken: null,
      isGuestOnly: true,
    };
  }
  if (normalized === "/how-it-works" || normalized === "/demo") {
    return { page: "how_it_works", analysisId: null, shareToken: null, isPublic: true };
  }
  if (normalized === "/terms") {
    return { page: "terms", analysisId: null, shareToken: null, isPublic: true };
  }
  if (normalized === "/privacy") {
    return { page: "privacy", analysisId: null, shareToken: null, isPublic: true };
  }

  const sharedMatch = normalized.match(/^\/shared\/([^/]+)$/);
  if (sharedMatch) {
    try {
      const token = decodeURIComponent(sharedMatch[1]).trim();
      if (token) {
        return { page: "shared", analysisId: null, shareToken: token, isPublic: true };
      }
    } catch {
      return { page: "not_found", analysisId: null, shareToken: null, isPublic: true };
    }
  }

  if (normalized === "/dashboard") {
    return { page: "dashboard", analysisId: null, shareToken: null, isProtected: true };
  }
  if (normalized === "/new") {
    return { page: "new", analysisId: null, shareToken: null, isProtected: true };
  }
  if (normalized === "/history") {
    return { page: "history", analysisId: null, shareToken: null, isProtected: true };
  }
  if (normalized === "/compare") {
    return { page: "compare", analysisId: null, shareToken: null, isProtected: true };
  }
  if (normalized === "/documents") {
    return { page: "documents", analysisId: null, shareToken: null, isProtected: true };
  }
  if (normalized === "/workspaces" || normalized === "/team") {
    return {
      page: "workspaces",
      analysisId: null,
      shareToken: null,
      isProtected: true,
    };
  }
  if (normalized === "/usage" || normalized === "/observability") {
    return { page: "usage", analysisId: null, shareToken: null, isProtected: true };
  }
  if (
    normalized === "/settings" ||
    normalized === "/account" ||
    normalized === "/verify-email"
  ) {
    return { page: "settings", analysisId: null, shareToken: null, isProtected: true };
  }

  const analysisMatch = normalized.match(/^\/analyses\/([^/]+)$/);
  if (analysisMatch) {
    try {
      const decoded = decodeURIComponent(analysisMatch[1]).trim();
      if (decoded) {
        return {
          page: "analysis_detail",
          analysisId: decoded,
          shareToken: null,
          isProtected: true,
        };
      }
    } catch {
      return { page: "not_found", analysisId: null, shareToken: null, isPublic: true };
    }
  }

  return { page: "not_found", analysisId: null, shareToken: null, isPublic: true };
}

function readLocation() {
  if (typeof window === "undefined") {
    return { pathname: "/", search: "" };
  }
  return {
    pathname: window.location.pathname || "/",
    search: window.location.search || "",
  };
}

export function RouterProvider({ children }) {
  const [location, setLocation] = useState(readLocation);

  const navigate = useCallback((to, { replace = false } = {}) => {
    if (typeof window === "undefined") return;
    const rawTarget = String(to || "/");
    const qIndex = rawTarget.indexOf("?");
    const rawPath = qIndex >= 0 ? rawTarget.slice(0, qIndex) : rawTarget;
    const nextSearch = qIndex >= 0 ? rawTarget.slice(qIndex) : "";
    const nextPath = normalizePathname(rawPath);
    const fullTarget = `${nextPath}${nextSearch}`;
    const currentFull = `${normalizePathname(window.location.pathname)}${window.location.search || ""}`;

    if (fullTarget !== currentFull) {
      if (replace) {
        window.history.replaceState({}, "", fullTarget);
      } else {
        window.history.pushState({}, "", fullTarget);
      }
    }

    setLocation({ pathname: nextPath, search: nextSearch });
    if (!replace && typeof window.scrollTo === "function") {
      try {
        window.scrollTo({ top: 0 });
      } catch {
        // Ignore jsdom scrollTo limitations.
      }
    }
  }, []);

  useEffect(() => {
    function handlePopState() {
      setLocation(readLocation());
    }
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const value = useMemo(() => {
    const route = parseAppRoute(location.pathname);
    return {
      pathname: location.pathname,
      search: location.search,
      searchParams: new URLSearchParams(location.search),
      route,
      navigate,
    };
  }, [location, navigate]);

  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

export function useRouter() {
  const ctx = useContext(RouterContext);
  if (!ctx) {
    throw new Error("useRouter must be used inside RouterProvider");
  }
  return ctx;
}

export function Link({ to, replace = false, onClick, className, children, ...rest }) {
  const { navigate } = useRouter();

  function handleClick(event) {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      rest.target === "_blank"
    ) {
      return;
    }
    event.preventDefault();
    navigate(to, { replace });
  }

  return (
    <a href={to} onClick={handleClick} className={className} {...rest}>
      {children}
    </a>
  );
}
