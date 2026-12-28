import { useEffect, useState } from "react";

import {
  getNotificationPreferences,
  sendTestNotification,
  updateNotificationPreferences,
} from "../../api/client";
import { getErrorMessage } from "../../utils/errors";
import "./NotificationsPanel.css";

export function NotificationsPanel({ onNotify }) {
  const [emailOnComplete, setEmailOnComplete] = useState(false);
  const [emailOnFailure, setEmailOnFailure] = useState(false);
  const [webhookUrl, setWebhookUrl] = useState("");
  const [webhookSecret, setWebhookSecret] = useState("");
  const [hasWebhookSecret, setHasWebhookSecret] = useState(false);
  const [clearSecret, setClearSecret] = useState(false);
  const [webhookEvents, setWebhookEvents] = useState(["awaiting_approval", "failed"]);
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [testing, setTesting] = useState(false);
  const [message, setMessage] = useState(null);
  const [error, setError] = useState(null);

  useEffect(() => {
    let cancelled = false;
    setLoading(true);
    void getNotificationPreferences()
      .then((prefs) => {
        if (cancelled || !prefs) return;
        setEmailOnComplete(Boolean(prefs.email_on_complete));
        setEmailOnFailure(Boolean(prefs.email_on_failure));
        setWebhookUrl(prefs.webhook_url ?? "");
        setHasWebhookSecret(Boolean(prefs.has_webhook_secret));
        setWebhookEvents(
          Array.isArray(prefs.webhook_events) && prefs.webhook_events.length > 0
            ? prefs.webhook_events
            : ["awaiting_approval", "failed"]
        );
      })
      .catch(() => {
        // Leave defaults silently if unavailable.
      })
      .finally(() => {
        if (!cancelled) setLoading(false);
      });
    return () => {
      cancelled = true;
    };
  }, []);

  function toggleEvent(ev) {
    setWebhookEvents((prev) =>
      prev.includes(ev) ? prev.filter((item) => item !== ev) : [...prev, ev]
    );
  }

  async function handleSave(event) {
    event.preventDefault();
    setSaving(true);
    setError(null);
    setMessage(null);
    try {
      const saved = await updateNotificationPreferences({
        email_on_complete: emailOnComplete,
        email_on_failure: emailOnFailure,
        webhook_url: webhookUrl.trim() || null,
        webhook_secret: webhookSecret.trim() || null,
        clear_webhook_secret: clearSecret,
        webhook_events: webhookEvents,
      });
      setWebhookUrl(saved.webhook_url ?? "");
      setHasWebhookSecret(Boolean(saved.has_webhook_secret));
      setWebhookSecret("");
      setClearSecret(false);
      setMessage("Notification preferences saved.");
      onNotify?.("Notification settings saved.", "success");
    } catch (err) {
      setError(getErrorMessage(err, "Unable to save notification settings."));
    } finally {
      setSaving(false);
    }
  }

  async function handleSendTest() {
    setTesting(true);
    setError(null);
    setMessage(null);
    try {
      const res = await sendTestNotification();
      const parts = [];
      if (res.email_sent) parts.push("email sent");
      if (res.webhook_sent) parts.push("webhook sent");
      if (parts.length > 0) {
        setMessage(`Test notification delivered (${parts.join(", ")}).`);
      }
      if (res.errors?.length > 0) {
        setError(res.errors.join(" "));
      } else if (parts.length === 0) {
        setMessage("Enable email alerts or add a webhook URL first.");
      }
    } catch (err) {
      setError(getErrorMessage(err, "Failed to send test notification."));
    } finally {
      setTesting(false);
    }
  }

  return (
    <section className="card" aria-label="Notification preferences">
      <h3>Notifications</h3>
      <p className="muted-text">
        Get optional email or signed webhook alerts when a multi-region analysis hits{" "}
        <strong>awaiting_approval</strong> or fails.
      </p>

      {loading ? (
        <p className="muted-text">Loading notification preferences...</p>
      ) : (
        <form className="account-inline-form" onSubmit={handleSave} noValidate>
          <div className="what-if-options">
            <label className="what-if-checkbox">
              <input
                type="checkbox"
                checked={emailOnComplete}
                onChange={(e) => setEmailOnComplete(e.target.checked)}
                disabled={saving}
              />
              Email me when analysis is ready for approval
            </label>
            <label className="what-if-checkbox">
              <input
                type="checkbox"
                checked={emailOnFailure}
                onChange={(e) => setEmailOnFailure(e.target.checked)}
                disabled={saving}
              />
              Email me if an analysis fails
            </label>
          </div>

          <div className="form-grid">
            <div className="form-field">
              <label htmlFor="webhook-url-input">Webhook URL (optional)</label>
              <input
                id="webhook-url-input"
                type="url"
                placeholder="https://hooks.example.com/terravyn"
                value={webhookUrl}
                onChange={(e) => setWebhookUrl(e.target.value)}
                disabled={saving}
              />
            </div>
            <div className="form-field">
              <label htmlFor="webhook-secret-input">
                Signing Secret {hasWebhookSecret ? "(configured)" : "(optional)"}
              </label>
              <input
                id="webhook-secret-input"
                type="password"
                placeholder={
                  hasWebhookSecret
                    ? "Leave blank to keep existing"
                    : "Used for X-Terravyn-Signature"
                }
                value={webhookSecret}
                onChange={(e) => setWebhookSecret(e.target.value)}
                disabled={saving || clearSecret}
              />
            </div>
          </div>

          {hasWebhookSecret && (
            <label className="what-if-checkbox">
              <input
                type="checkbox"
                checked={clearSecret}
                onChange={(e) => setClearSecret(e.target.checked)}
                disabled={saving}
              />
              Remove saved signing secret
            </label>
          )}

          <div className="what-if-options" role="group" aria-label="Webhook events">
            <label className="what-if-checkbox">
              <input
                type="checkbox"
                checked={webhookEvents.includes("awaiting_approval")}
                onChange={() => toggleEvent("awaiting_approval")}
                disabled={saving}
              />
              Webhook on awaiting_approval
            </label>
            <label className="what-if-checkbox">
              <input
                type="checkbox"
                checked={webhookEvents.includes("failed")}
                onChange={() => toggleEvent("failed")}
                disabled={saving}
              />
              Webhook on failed
            </label>
          </div>

          <div className="account-actions-row">
            <button type="submit" className="btn-primary" disabled={saving}>
              {saving ? "Saving..." : "Save Notifications"}
            </button>
            <button
              type="button"
              className="btn-secondary"
              onClick={() => void handleSendTest()}
              disabled={testing || saving}
            >
              {testing ? "Sending Test..." : "Send Test"}
            </button>
          </div>
        </form>
      )}

      {message && (
        <p className="account-notice" role="status">
          {message}
        </p>
      )}
      {error && (
        <p className="form-error" role="alert">
          {error}
        </p>
      )}
    </section>
  );
}

export default NotificationsPanel;
