import { useRef, useState } from "react";

import {
  confirmPasswordReset,
  loginUser,
  registerUser,
  requestPasswordReset,
} from "../api/client";
import { getErrorMessage } from "../utils/errors";

const AUTH_MODES = ["login", "register"];

function readInitialResetToken() {
  if (typeof window === "undefined") return "";
  try {
    return new URLSearchParams(window.location.search).get("reset_token") || "";
  } catch {
    return "";
  }
}

export function AuthForm({ onAuthenticated, notice = null, onOpenLegal = null }) {
  const initialResetToken = readInitialResetToken();
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);
  const [resetOpen, setResetOpen] = useState(Boolean(initialResetToken));
  const [resetEmail, setResetEmail] = useState("");
  const [resetToken, setResetToken] = useState(initialResetToken);
  const [newPassword, setNewPassword] = useState("");
  const [resetNotice, setResetNotice] = useState(null);
  const [resetError, setResetError] = useState(null);
  const [resetSubmitting, setResetSubmitting] = useState(false);
  const tabRefs = useRef({});

  function switchMode(nextMode) {
    setMode(nextMode);
    setError(null);
    setResetOpen(false);
    setResetError(null);
    setResetNotice(null);
  }

  async function handleRequestReset(event) {
    event.preventDefault();
    setResetError(null);
    setResetNotice(null);
    const trimmed = resetEmail.trim();
    if (!trimmed || !trimmed.includes("@")) {
      setResetError("Please enter a valid email address.");
      return;
    }
    setResetSubmitting(true);
    try {
      const data = await requestPasswordReset(trimmed);
      setResetNotice(
        data.dev_token ? `${data.message} Dev token: ${data.dev_token}` : data.message
      );
      if (data.dev_token) {
        setResetToken(data.dev_token);
      }
    } catch (err) {
      setResetError(
        getErrorMessage(err, "Unable to request a password reset right now.")
      );
    } finally {
      setResetSubmitting(false);
    }
  }

  async function handleConfirmReset(event) {
    event.preventDefault();
    setResetError(null);
    setResetNotice(null);
    const cleanedToken = resetToken.trim();
    if (!cleanedToken) {
      setResetError("Please enter your password reset token.");
      return;
    }
    if (newPassword.length < 8) {
      setResetError("New password must be at least 8 characters long.");
      return;
    }
    setResetSubmitting(true);
    try {
      const data = await confirmPasswordReset({
        token: cleanedToken,
        newPassword,
      });
      setResetToken("");
      setNewPassword("");
      setResetOpen(false);
      setResetNotice(data.message);
      setError(null);
    } catch (err) {
      setResetError(getErrorMessage(err, "Invalid or expired reset token."));
    } finally {
      setResetSubmitting(false);
    }
  }

  function handleTabKeyDown(event) {
    const currentIndex = AUTH_MODES.indexOf(mode);
    let nextIndex = -1;
    if (event.key === "ArrowRight") {
      nextIndex = (currentIndex + 1) % AUTH_MODES.length;
    } else if (event.key === "ArrowLeft") {
      nextIndex = (currentIndex - 1 + AUTH_MODES.length) % AUTH_MODES.length;
    } else if (event.key === "Home") {
      nextIndex = 0;
    } else if (event.key === "End") {
      nextIndex = AUTH_MODES.length - 1;
    }
    if (nextIndex === -1) return;
    event.preventDefault();
    const nextMode = AUTH_MODES[nextIndex];
    switchMode(nextMode);
    tabRefs.current[nextMode]?.focus();
  }

  async function handleSubmit(event) {
    event.preventDefault();
    setError(null);

    const trimmedEmail = email.trim();
    const trimmedName = name.trim();

    if (mode === "register" && trimmedName.length < 2) {
      setError("Please enter your full name (at least 2 characters).");
      return;
    }
    if (!trimmedEmail || !trimmedEmail.includes("@")) {
      setError("Please enter a valid email address.");
      return;
    }
    if (mode === "register" && password.length < 8) {
      setError("Password must be at least 8 characters long.");
      return;
    }
    if (!password) {
      setError("Please enter your password.");
      return;
    }

    setSubmitting(true);
    try {
      const authData =
        mode === "register"
          ? await registerUser({
              name: trimmedName,
              email: trimmedEmail,
              password,
            })
          : await loginUser({
              email: trimmedEmail,
              password,
            });
      onAuthenticated(authData);
    } catch (err) {
      setError(
        getErrorMessage(
          err,
          mode === "register"
            ? "Could not create account. Please try again."
            : "Could not sign in. Check your email and password."
        )
      );
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <div className="auth-layout">
      <aside className="card landing-panel" aria-label="About Terravyn">
        <span className="landing-eyebrow">Multi-Region Market Entry</span>
        <h2 className="landing-title">
          Compare global markets with evidence-backed research.
        </h2>
        <p className="muted-text">
          Terravyn coordinates AI research across demand, competitors, regulations, and
          distribution—keeping every claim linked to verifiable sources.
        </p>

        <ul className="landing-features">
          <li>
            <strong>Grounded reports &amp; citations</strong>
            <span>Every recommendation traces back to recorded evidence and gaps.</span>
          </li>
          <li>
            <strong>Live agent trace</strong>
            <span>
              Watch planning, tool calls, retries, and scoring stream in real time.
            </span>
          </li>
          <li>
            <strong>Weighted scoring &amp; what-if pricing</strong>
            <span>Stress-test price bands and approve or rerun with feedback.</span>
          </li>
        </ul>

        <div className="landing-steps" aria-label="How it works">
          <div className="landing-step">
            <span className="landing-step-num">1</span>
            <span>Define product &amp; regions</span>
          </div>
          <div className="landing-step">
            <span className="landing-step-num">2</span>
            <span>Inspect live trace &amp; scores</span>
          </div>
          <div className="landing-step">
            <span className="landing-step-num">3</span>
            <span>Approve or iterate</span>
          </div>
        </div>
      </aside>

      <section className="card auth-card" aria-label="Authentication">
        <div className="auth-header">
          <div>
            <h2>
              {mode === "register" ? "Create Your Account" : "Sign In to Terravyn"}
            </h2>
            <p className="muted-text">
              {mode === "register"
                ? "Each account keeps its own private market-entry analyses and approval history."
                : "Access your saved market-entry analyses and launch new regional runs."}
            </p>
          </div>

          <div
            className="auth-tabs"
            role="tablist"
            aria-label="Auth mode"
            onKeyDown={handleTabKeyDown}
          >
            <button
              ref={(el) => {
                tabRefs.current.login = el;
              }}
              id="auth-tab-login"
              type="button"
              role="tab"
              aria-selected={mode === "login"}
              aria-controls="auth-tabpanel"
              tabIndex={mode === "login" ? 0 : -1}
              className={`nav-tab ${mode === "login" ? "nav-tab--active" : ""}`}
              onClick={() => switchMode("login")}
            >
              Sign In
            </button>
            <button
              ref={(el) => {
                tabRefs.current.register = el;
              }}
              id="auth-tab-register"
              type="button"
              role="tab"
              aria-selected={mode === "register"}
              aria-controls="auth-tabpanel"
              tabIndex={mode === "register" ? 0 : -1}
              className={`nav-tab ${mode === "register" ? "nav-tab--active" : ""}`}
              onClick={() => switchMode("register")}
            >
              Create Account
            </button>
          </div>
        </div>

        <div
          id="auth-tabpanel"
          role="tabpanel"
          aria-labelledby={mode === "login" ? "auth-tab-login" : "auth-tab-register"}
        >
          {notice && !error && (
            <div className="form-error" role="status">
              {notice}
            </div>
          )}

          {error && (
            <div className="form-error" role="alert">
              {error}
            </div>
          )}

          {resetNotice && !resetOpen && !error && (
            <div className="account-notice" role="status">
              {resetNotice}
            </div>
          )}

          {resetOpen ? (
            <div className="reset-panel">
              <h3>Reset Your Password</h3>
              {resetNotice && (
                <p className="account-notice" role="status">
                  {resetNotice}
                </p>
              )}
              {resetError && (
                <p className="form-error" role="alert">
                  {resetError}
                </p>
              )}

              <form className="auth-form" onSubmit={handleRequestReset} noValidate>
                <div className="field">
                  <label htmlFor="reset-email">Account Email</label>
                  <input
                    id="reset-email"
                    type="email"
                    autoComplete="email"
                    placeholder="alex@company.com"
                    value={resetEmail}
                    onChange={(event) => setResetEmail(event.target.value)}
                    disabled={resetSubmitting}
                  />
                </div>
                <div className="auth-submit-row">
                  <button
                    type="submit"
                    className="btn-secondary"
                    disabled={resetSubmitting}
                  >
                    {resetSubmitting ? "Sending..." : "Send Reset Link"}
                  </button>
                </div>
              </form>

              <form
                className="auth-form reset-confirm-form"
                onSubmit={handleConfirmReset}
                noValidate
              >
                <div className="field">
                  <label htmlFor="reset-token">Reset Token</label>
                  <input
                    id="reset-token"
                    type="text"
                    placeholder="Paste reset token"
                    value={resetToken}
                    onChange={(event) => setResetToken(event.target.value)}
                    disabled={resetSubmitting}
                  />
                </div>
                <div className="field">
                  <label htmlFor="reset-new-password">New Password</label>
                  <input
                    id="reset-new-password"
                    type="password"
                    autoComplete="new-password"
                    placeholder="At least 8 characters"
                    value={newPassword}
                    onChange={(event) => setNewPassword(event.target.value)}
                    disabled={resetSubmitting}
                  />
                </div>
                <div className="auth-submit-row reset-actions-row">
                  <button
                    type="button"
                    className="btn-secondary"
                    onClick={() => {
                      setResetOpen(false);
                      setResetError(null);
                    }}
                  >
                    Back to Sign In
                  </button>
                  <button
                    type="submit"
                    className="btn-primary"
                    disabled={resetSubmitting}
                  >
                    {resetSubmitting ? "Resetting..." : "Update Password"}
                  </button>
                </div>
              </form>
            </div>
          ) : (
            <form className="auth-form" onSubmit={handleSubmit} noValidate>
              {mode === "register" && (
                <div className="field">
                  <label htmlFor="auth-name">Full Name</label>
                  <input
                    id="auth-name"
                    type="text"
                    autoComplete="name"
                    placeholder="Alex Rivera"
                    value={name}
                    onChange={(event) => setName(event.target.value)}
                    disabled={submitting}
                  />
                </div>
              )}

              <div className="field">
                <label htmlFor="auth-email">Email</label>
                <input
                  id="auth-email"
                  type="email"
                  autoComplete="email"
                  placeholder="alex@company.com"
                  value={email}
                  onChange={(event) => setEmail(event.target.value)}
                  disabled={submitting}
                />
              </div>

              <div className="field">
                <label htmlFor="auth-password">Password</label>
                <input
                  id="auth-password"
                  type="password"
                  autoComplete={
                    mode === "register" ? "new-password" : "current-password"
                  }
                  placeholder={
                    mode === "register"
                      ? "At least 8 characters"
                      : "Enter your password"
                  }
                  value={password}
                  onChange={(event) => setPassword(event.target.value)}
                  disabled={submitting}
                />
              </div>

              <div className="auth-submit-row auth-submit-row--split">
                {mode === "login" ? (
                  <button
                    type="button"
                    className="link-button"
                    onClick={() => {
                      setResetOpen(true);
                      setResetEmail(email);
                      setResetError(null);
                      setResetNotice(null);
                    }}
                  >
                    Forgot password?
                  </button>
                ) : (
                  <span />
                )}
                <button type="submit" className="btn-primary" disabled={submitting}>
                  {submitting
                    ? mode === "register"
                      ? "Creating account..."
                      : "Signing in..."
                    : mode === "register"
                      ? "Create Account"
                      : "Sign In"}
                </button>
              </div>
            </form>
          )}

          {onOpenLegal && (
            <p className="auth-legal-note muted-text">
              By continuing, you agree to our{" "}
              <button
                type="button"
                className="link-button"
                onClick={() => onOpenLegal("terms")}
              >
                Terms of Service
              </button>{" "}
              and{" "}
              <button
                type="button"
                className="link-button"
                onClick={() => onOpenLegal("privacy")}
              >
                Privacy Policy
              </button>
              .
            </p>
          )}
        </div>
      </section>
    </div>
  );
}
