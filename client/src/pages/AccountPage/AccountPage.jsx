import { useCallback, useEffect, useState } from "react";

import {
  changePassword,
  deleteUserAccount,
  exportUserData,
  getUserQuota,
  listActiveSessions,
  requestEmailVerification,
  revokeOtherSessions,
  revokeSession,
  updateProfileName,
  verifyEmailToken,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import { NotificationsPanel } from "../../components/NotificationsPanel/NotificationsPanel";
import "./AccountPage.css";

function formatDate(iso) {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleString();
}

function formatScopeLabel(scope) {
  if (scope === "create_analysis") return "New Analyses & Reruns";
  if (scope === "what_if_pricing") return "What-If Pricing Simulations";
  return scope;
}

function formatWindow(seconds) {
  const s = Number(seconds ?? 3600);
  if (s >= 3600 && s % 3600 === 0) {
    const hours = s / 3600;
    return hours === 1 ? "per hour" : `per ${hours} hours`;
  }
  if (s >= 60) {
    return `per ${Math.round(s / 60)} min`;
  }
  return `per ${s}s`;
}

export function AccountPage({ user, onUserUpdated, onAccountDeleted, onNotify }) {
  const [nameInput, setNameInput] = useState(user.name ?? "");
  const [savingName, setSavingName] = useState(false);
  const [nameMessage, setNameMessage] = useState(null);
  const [nameError, setNameError] = useState(null);

  const [currentPassword, setCurrentPassword] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [savingPassword, setSavingPassword] = useState(false);
  const [passwordMessage, setPasswordMessage] = useState(null);
  const [passwordError, setPasswordError] = useState(null);

  const [quota, setQuota] = useState(null);
  const [sessions, setSessions] = useState([]);
  const [securityLoading, setSecurityLoading] = useState(false);
  const [sessionError, setSessionError] = useState(null);
  const [revokingId, setRevokingId] = useState(null);

  const [verifySending, setVerifySending] = useState(false);
  const [verifySubmitting, setVerifySubmitting] = useState(false);
  const [verifyToken, setVerifyToken] = useState("");
  const [verifyMessage, setVerifyMessage] = useState(null);
  const [verifyError, setVerifyError] = useState(null);

  const [exporting, setExporting] = useState(false);
  const [exportError, setExportError] = useState(null);

  const [deletePassword, setDeletePassword] = useState("");
  const [confirmDeleteOpen, setConfirmDeleteOpen] = useState(false);
  const [deleting, setDeleting] = useState(false);
  const [deleteError, setDeleteError] = useState(null);

  useEffect(() => {
    setNameInput(user.name ?? "");
  }, [user.name]);

  const loadQuotaAndSessions = useCallback(async () => {
    setSecurityLoading(true);
    setSessionError(null);
    try {
      const [quotaRes, sessionsRes] = await Promise.all([
        getUserQuota().catch(() => null),
        listActiveSessions().catch(() => null),
      ]);
      if (quotaRes) setQuota(quotaRes);
      if (Array.isArray(sessionsRes)) setSessions(sessionsRes);
    } finally {
      setSecurityLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadQuotaAndSessions();
  }, [loadQuotaAndSessions]);

  async function handleSaveName(event) {
    event.preventDefault();
    setNameError(null);
    setNameMessage(null);
    const cleaned = nameInput.trim();
    if (cleaned.length < 2) {
      setNameError("Name must be at least 2 characters long.");
      return;
    }
    setSavingName(true);
    try {
      const updated = await updateProfileName(cleaned);
      onUserUpdated?.(updated);
      setNameMessage("Display name updated.");
      onNotify?.("Profile name updated.", "success");
    } catch (err) {
      setNameError(getErrorMessage(err, "Unable to update display name."));
    } finally {
      setSavingName(false);
    }
  }

  async function handleChangePassword(event) {
    event.preventDefault();
    setPasswordError(null);
    setPasswordMessage(null);
    if (!currentPassword) {
      setPasswordError("Enter your current password.");
      return;
    }
    if (newPassword.length < 8) {
      setPasswordError("New password must be at least 8 characters long.");
      return;
    }
    setSavingPassword(true);
    try {
      const res = await changePassword({ currentPassword, newPassword });
      setCurrentPassword("");
      setNewPassword("");
      setPasswordMessage(res.message);
      onNotify?.("Password changed; other sessions revoked.", "success");
      await loadQuotaAndSessions();
    } catch (err) {
      setPasswordError(getErrorMessage(err, "Unable to change password."));
    } finally {
      setSavingPassword(false);
    }
  }

  async function handleRevokeSession(sessionId) {
    setRevokingId(sessionId);
    setSessionError(null);
    try {
      await revokeSession(sessionId);
      setSessions((prev) => prev.filter((item) => item.id !== sessionId));
      onNotify?.("Session revoked.", "info");
    } catch (err) {
      setSessionError(getErrorMessage(err, "Unable to revoke session."));
    } finally {
      setRevokingId(null);
    }
  }

  async function handleRevokeOthers() {
    setRevokingId("others");
    setSessionError(null);
    try {
      const res = await revokeOtherSessions();
      setSessions((prev) => prev.filter((item) => item.is_current));
      onNotify?.(res.message, "info");
    } catch (err) {
      setSessionError(getErrorMessage(err, "Unable to sign out other sessions."));
    } finally {
      setRevokingId(null);
    }
  }

  async function handleRequestVerification() {
    setVerifySending(true);
    setVerifyError(null);
    setVerifyMessage(null);
    try {
      const result = await requestEmailVerification();
      setVerifyMessage(
        result.dev_token
          ? `${result.message} Dev token: ${result.dev_token}`
          : result.message
      );
      if (result.status === "already_verified") {
        onUserUpdated?.({ ...user, email_verified: true });
      }
      onNotify?.("Verification email requested.", "success");
    } catch (err) {
      setVerifyError(
        getErrorMessage(err, "Unable to request email verification right now.")
      );
    } finally {
      setVerifySending(false);
    }
  }

  async function handleConfirmVerification(event) {
    event.preventDefault();
    const cleaned = verifyToken.trim();
    if (!cleaned) {
      setVerifyError("Please paste your verification token.");
      return;
    }
    setVerifySubmitting(true);
    setVerifyError(null);
    setVerifyMessage(null);
    try {
      const updatedUser = await verifyEmailToken(cleaned);
      setVerifyToken("");
      setVerifyMessage("Your email address has been verified.");
      onUserUpdated?.(updatedUser);
      onNotify?.("Email verified.", "success");
    } catch (err) {
      setVerifyError(getErrorMessage(err, "Invalid or expired verification token."));
    } finally {
      setVerifySubmitting(false);
    }
  }

  async function handleExport() {
    setExporting(true);
    setExportError(null);
    try {
      const payload = await exportUserData();
      const blob = new Blob([JSON.stringify(payload, null, 2)], {
        type: "application/json",
      });
      const url = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = url;
      link.download = "terravyn-data-export.json";
      document.body.appendChild(link);
      link.click();
      link.remove();
      URL.revokeObjectURL(url);
      onNotify?.("Your data export download has started.", "success");
    } catch (err) {
      setExportError(getErrorMessage(err, "Unable to export your account data."));
    } finally {
      setExporting(false);
    }
  }

  async function handleDeleteAccount(event) {
    event.preventDefault();
    setDeleteError(null);
    if (!deletePassword) {
      setDeleteError("Enter your current password to confirm permanent deletion.");
      return;
    }
    setDeleting(true);
    try {
      await deleteUserAccount(deletePassword);
      onAccountDeleted?.();
    } catch (err) {
      setDeleteError(
        getErrorMessage(err, "Could not delete account. Check your password.")
      );
      setDeleting(false);
    }
  }

  const otherSessionsCount = sessions.filter((item) => !item.is_current).length;

  return (
    <div className="account-page">
      <section className="card" aria-label="Account profile and verification">
        <div className="section-header">
          <h2>Account Settings</h2>
          <p className="muted-text">
            Manage your profile, password, usage quota, active sessions, email
            verification, and privacy controls.
          </p>
        </div>

        <dl className="account-profile-grid">
          <div>
            <dt>Name</dt>
            <dd>{user.name}</dd>
          </div>
          <div>
            <dt>Email</dt>
            <dd>
              <span>{user.email}</span>{" "}
              <span
                className={`badge ${user.email_verified ? "badge--approved" : "badge--awaiting_approval"}`}
              >
                {user.email_verified ? "Verified" : "Unverified"}
              </span>
            </dd>
          </div>
          <div>
            <dt>Member Since</dt>
            <dd>{formatDate(user.created_at)}</dd>
          </div>
        </dl>

        <form
          className="account-section account-inline-form"
          onSubmit={handleSaveName}
          noValidate
        >
          <h3>Display Name</h3>
          <label htmlFor="profile-name-input">Full Name</label>
          <div className="inline-add">
            <input
              id="profile-name-input"
              type="text"
              value={nameInput}
              onChange={(event) => setNameInput(event.target.value)}
              disabled={savingName}
            />
            <button type="submit" className="btn-primary" disabled={savingName}>
              {savingName ? "Saving..." : "Save Name"}
            </button>
          </div>
          {nameMessage && (
            <p className="account-notice" role="status">
              {nameMessage}
            </p>
          )}
          {nameError && (
            <p className="form-error" role="alert">
              {nameError}
            </p>
          )}
        </form>

        {!user.email_verified && (
          <div className="account-section">
            <h3>Email Verification</h3>
            <p className="muted-text">
              Verify your email to confirm account ownership and receive recovery
              alerts.
            </p>
            <div className="account-actions-row">
              <button
                type="button"
                className="btn-secondary"
                onClick={() => void handleRequestVerification()}
                disabled={verifySending}
              >
                {verifySending ? "Sending..." : "Send Verification Email"}
              </button>
            </div>

            <form
              className="account-inline-form"
              onSubmit={handleConfirmVerification}
              noValidate
            >
              <label htmlFor="verify-token-input">Verification Token</label>
              <div className="inline-add">
                <input
                  id="verify-token-input"
                  type="text"
                  placeholder="Paste token from email"
                  value={verifyToken}
                  onChange={(event) => setVerifyToken(event.target.value)}
                  disabled={verifySubmitting}
                />
                <button
                  type="submit"
                  className="btn-primary"
                  disabled={verifySubmitting}
                >
                  {verifySubmitting ? "Verifying..." : "Verify Email"}
                </button>
              </div>
            </form>
          </div>
        )}

        {verifyMessage && (
          <p className="account-notice" role="status">
            {verifyMessage}
          </p>
        )}
        {verifyError && (
          <p className="form-error" role="alert">
            {verifyError}
          </p>
        )}
      </section>

      <section className="card" aria-label="Change password">
        <h3>Change Password</h3>
        <p className="muted-text">
          Updating your password automatically signs out your other active sessions.
        </p>
        <form
          className="account-inline-form"
          onSubmit={handleChangePassword}
          noValidate
        >
          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="current-password-input">Current Password</label>
              <input
                id="current-password-input"
                type="password"
                autoComplete="current-password"
                value={currentPassword}
                onChange={(event) => setCurrentPassword(event.target.value)}
                disabled={savingPassword}
              />
            </div>
            <div className="form-field">
              <label htmlFor="new-password-input">New Password</label>
              <input
                id="new-password-input"
                type="password"
                autoComplete="new-password"
                placeholder="At least 8 characters"
                value={newPassword}
                onChange={(event) => setNewPassword(event.target.value)}
                disabled={savingPassword}
              />
            </div>
          </div>
          <div className="account-actions-row">
            <button type="submit" className="btn-primary" disabled={savingPassword}>
              {savingPassword ? "Updating..." : "Update Password"}
            </button>
          </div>
        </form>
        {passwordMessage && (
          <p className="account-notice" role="status">
            {passwordMessage}
          </p>
        )}
        {passwordError && (
          <p className="form-error" role="alert">
            {passwordError}
          </p>
        )}
      </section>

      <section className="card" aria-label="Usage and rate-limit quota">
        <div className="observability-header">
          <div>
            <h3>Rate-Limit Quota</h3>
            <p className="muted-text">
              Current usage against your per-account sliding-window request limits.
            </p>
          </div>
          <button
            type="button"
            className="btn-secondary btn-sm"
            onClick={() => void loadQuotaAndSessions()}
            disabled={securityLoading}
          >
            {securityLoading ? "Refreshing..." : "Refresh"}
          </button>
        </div>

        {quota?.buckets?.length > 0 ? (
          <div className="quota-grid">
            {quota.buckets.map((bucket) => {
              const pct =
                bucket.limit > 0
                  ? Math.min(100, Math.round((bucket.used / bucket.limit) * 100))
                  : 0;
              return (
                <div key={bucket.scope} className="metric-box">
                  <div className="weight-slider-head">
                    <span className="metric-label">
                      {formatScopeLabel(bucket.scope)}
                    </span>
                    <span className="metric-sub">
                      {formatWindow(bucket.window_seconds)}
                    </span>
                  </div>
                  <strong className="metric-value">
                    {bucket.used} / {bucket.limit} used ({bucket.remaining} left)
                  </strong>
                  <div className="score-bar" aria-hidden="true">
                    <div className="score-bar-fill" style={{ width: `${pct}%` }} />
                  </div>
                </div>
              );
            })}
          </div>
        ) : (
          <p className="empty-state">
            {securityLoading ? "Loading quota..." : "Quota details unavailable."}
          </p>
        )}
      </section>

      <section className="card" aria-label="Active sessions">
        <div className="observability-header">
          <div>
            <h3>Active Sessions</h3>
            <p className="muted-text">
              Manage devices currently signed in to your Terravyn account.
            </p>
          </div>
          {otherSessionsCount > 0 && (
            <button
              type="button"
              className="btn-danger btn-sm"
              onClick={() => void handleRevokeOthers()}
              disabled={revokingId !== null}
            >
              {revokingId === "others" ? "Signing out..." : "Sign Out Other Devices"}
            </button>
          )}
        </div>

        {sessionError && (
          <p className="form-error" role="alert">
            {sessionError}
          </p>
        )}

        {sessions.length === 0 ? (
          <p className="empty-state">
            {securityLoading ? "Loading sessions..." : "No active sessions found."}
          </p>
        ) : (
          <ul className="session-list">
            {sessions.map((item) => (
              <li key={item.id} className="session-item">
                <div>
                  <div className="history-card-title-row">
                    <strong>Session {item.id.slice(0, 8)}</strong>
                    {item.is_current && (
                      <span className="badge badge--approved">Current</span>
                    )}
                  </div>
                  <span className="muted-text">
                    Started {formatDate(item.created_at)} · Expires{" "}
                    {formatDate(item.expires_at)}
                  </span>
                </div>
                {!item.is_current && (
                  <button
                    type="button"
                    className="btn-secondary btn-sm"
                    onClick={() => void handleRevokeSession(item.id)}
                    disabled={revokingId !== null}
                  >
                    {revokingId === item.id ? "Revoking..." : "Revoke"}
                  </button>
                )}
              </li>
            ))}
          </ul>
        )}
      </section>

      <NotificationsPanel onNotify={onNotify} />

      <section className="card" aria-label="GDPR data export">
        <h3>Download Your Data (GDPR Export)</h3>
        <p className="muted-text">
          Export a machine-readable JSON archive containing your profile, saved
          market-entry analyses, and research traces.
        </p>
        <div className="account-actions-row">
          <button
            type="button"
            className="btn-secondary"
            onClick={() => void handleExport()}
            disabled={exporting}
          >
            {exporting ? "Preparing export..." : "Download My Data (JSON)"}
          </button>
        </div>
        {exportError && (
          <p className="form-error" role="alert">
            {exportError}
          </p>
        )}
      </section>

      <section className="card account-danger-card" aria-label="Delete account">
        <h3>Delete Account</h3>
        <p className="muted-text">
          Permanently delete your account, active sessions, saved analyses, and traces.
          This action cannot be undone.
        </p>

        {!confirmDeleteOpen ? (
          <div className="account-actions-row">
            <button
              type="button"
              className="btn-danger"
              onClick={() => {
                setConfirmDeleteOpen(true);
                setDeleteError(null);
              }}
            >
              Delete Account
            </button>
          </div>
        ) : (
          <form
            className="account-inline-form"
            onSubmit={handleDeleteAccount}
            noValidate
          >
            <label htmlFor="delete-account-password">Confirm Current Password</label>
            <input
              id="delete-account-password"
              type="password"
              autoComplete="current-password"
              placeholder="Enter your password"
              value={deletePassword}
              onChange={(event) => setDeletePassword(event.target.value)}
              disabled={deleting}
            />
            <div className="account-actions-row">
              <button type="submit" className="btn-danger" disabled={deleting}>
                {deleting ? "Deleting..." : "Confirm Permanent Deletion"}
              </button>
              <button
                type="button"
                className="btn-secondary"
                onClick={() => {
                  setConfirmDeleteOpen(false);
                  setDeletePassword("");
                  setDeleteError(null);
                }}
                disabled={deleting}
              >
                Cancel
              </button>
            </div>
          </form>
        )}

        {deleteError && (
          <p className="form-error" role="alert">
            {deleteError}
          </p>
        )}
      </section>
    </div>
  );
}

export default AccountPage;
