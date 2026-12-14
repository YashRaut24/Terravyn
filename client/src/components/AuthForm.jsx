import { useState } from "react";

import { loginUser, registerUser } from "../api/client";
import { getErrorMessage } from "../utils/errors";

export function AuthForm({ onAuthenticated, notice = null }) {
  const [mode, setMode] = useState("login");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState(null);

  function switchMode(nextMode) {
    setMode(nextMode);
    setError(null);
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

        <div className="auth-tabs" role="tablist" aria-label="Auth mode">
          <button
            type="button"
            role="tab"
            aria-selected={mode === "login"}
            className={`nav-tab ${mode === "login" ? "nav-tab--active" : ""}`}
            onClick={() => switchMode("login")}
          >
            Sign In
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={mode === "register"}
            className={`nav-tab ${mode === "register" ? "nav-tab--active" : ""}`}
            onClick={() => switchMode("register")}
          >
            Create Account
          </button>
        </div>
      </div>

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

        <div className="auth-submit-row">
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
    </section>
  );
}
