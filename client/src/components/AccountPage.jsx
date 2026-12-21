import { useState } from "react";

import {
  deleteUserAccount,
  exportUserData,
  requestEmailVerification,
  verifyEmailToken,
} from "../api/client";
import { getErrorMessage } from "../utils/errors";

function formatDate(iso) {
  if (!iso) return "—";
  const parsed = new Date(iso);
  if (Number.isNaN(parsed.getTime())) return String(iso);
  return parsed.toLocaleString();
}

export function AccountPage({ user, onUserUpdated, onAccountDeleted, onNotify }) {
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

  return (
    <div className="account-page">
      <section className="card" aria-label="Account profile and verification">
        <div className="section-header">
          <h2>Account Settings</h2>
          <p className="muted-text">
            Manage email verification, export your personal data, or permanently delete
            your account.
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
