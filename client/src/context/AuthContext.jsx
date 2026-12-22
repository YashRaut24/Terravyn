import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
} from "react";

import {
  checkHealth,
  getCurrentUser,
  logoutUser,
  setUnauthorizedHandler,
} from "../api/client";
import { getErrorMessage } from "../utils/errors";

const AuthContext = createContext(null);

export function AuthProvider({ children }) {
  const [user, setUser] = useState(null);
  const [authChecking, setAuthChecking] = useState(true);
  const [connection, setConnection] = useState("checking");
  const [connectionError, setConnectionError] = useState(null);
  const [sessionNotice, setSessionNotice] = useState(null);
  const [signingOut, setSigningOut] = useState(false);
  const [isOnline, setIsOnline] = useState(() =>
    typeof navigator !== "undefined" ? navigator.onLine : true
  );

  const checkSession = useCallback(async () => {
    setAuthChecking(true);
    setConnectionError(null);
    setConnection("checking");
    try {
      await checkHealth();
      setConnection("connected");

      const me = await getCurrentUser();
      setUser(me);
      setSessionNotice(null);
    } catch (err) {
      if (err?.response?.status === 401) {
        setUser(null);
      } else {
        setConnection("disconnected");
        setConnectionError(
          getErrorMessage(err, "Unable to connect to the Terravyn API.")
        );
      }
    } finally {
      setAuthChecking(false);
    }
  }, []);

  useEffect(() => {
    setUnauthorizedHandler(() => {
      setUser(null);
      setSessionNotice("Your session expired or was revoked. Please sign in.");
    });
    return () => setUnauthorizedHandler(null);
  }, []);

  useEffect(() => {
    void checkSession();
  }, [checkSession]);

  useEffect(() => {
    function handleOnline() {
      setIsOnline(true);
      if (user) {
        void checkHealth()
          .then(() => {
            setConnection("connected");
            setConnectionError(null);
          })
          .catch(() => {
            setConnection("disconnected");
          });
      } else {
        void checkSession();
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
  }, [checkSession, user]);

  const setAuthenticated = useCallback((authData) => {
    setUser(authData.user);
    setSessionNotice(null);
    setConnectionError(null);
    setConnection("connected");
  }, []);

  const clearSession = useCallback(() => {
    setUser(null);
    setConnectionError(null);
  }, []);

  const logout = useCallback(async () => {
    setSigningOut(true);
    try {
      await logoutUser();
    } finally {
      setUser(null);
      setSessionNotice(null);
      setConnectionError(null);
      setSigningOut(false);
    }
  }, []);

  const clearSessionNotice = useCallback(() => {
    setSessionNotice(null);
  }, []);

  const value = useMemo(
    () => ({
      user,
      setUser,
      authChecking,
      connection,
      connectionError,
      sessionNotice,
      setSessionNotice,
      clearSessionNotice,
      signingOut,
      isOnline,
      checkSession,
      setAuthenticated,
      clearSession,
      logout,
    }),
    [
      user,
      authChecking,
      connection,
      connectionError,
      sessionNotice,
      clearSessionNotice,
      signingOut,
      isOnline,
      checkSession,
      setAuthenticated,
      clearSession,
      logout,
    ]
  );

  return <AuthContext.Provider value={value}>{children}</AuthContext.Provider>;
}

export function useAuth() {
  const ctx = useContext(AuthContext);
  if (!ctx) {
    throw new Error("useAuth must be used inside AuthProvider");
  }
  return ctx;
}
