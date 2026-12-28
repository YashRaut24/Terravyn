"""Best-effort email and SSRF-guarded webhook notifications for analysis events."""

import hashlib
import hmac
import json
import logging
from datetime import UTC, datetime
from typing import Literal, cast

import httpx
from pymongo.database import Database
from backend.services.fetch_tools import _validate_public_url
from backend.services.mailer import get_public_app_url, send_auth_email
from backend.config.database import USERS_COLLECTION
from backend.models.schemas import (
    Analysis,
    NotificationPreferencesRequest,
    NotificationPreferencesResponse,
    NotificationTestResponse,
    UserPublic,
)

logger = logging.getLogger(__name__)
WEBHOOK_TIMEOUT_SECONDS = 8.0
DEFAULT_WEBHOOK_EVENTS: list[Literal["awaiting_approval", "failed"]] = [
    "awaiting_approval",
    "failed",
]


def _normalize_webhook_url(url: str | None) -> str | None:
    if url is None:
        return None
    cleaned = url.strip()
    if not cleaned:
        return None
    # Reuse the project's SSRF validator (blocks private, loopback, metadata IPs).
    _validate_public_url(cleaned)
    return cleaned


def _read_raw_prefs(db: Database, user_id: str) -> dict[str, object]:
    doc = db[USERS_COLLECTION].find_one({"id": user_id})
    if not doc:
        return {}
    raw = doc.get("notification_prefs")
    return dict(raw) if isinstance(raw, dict) else {}


def get_notification_preferences(
    db: Database,
    user_id: str,
) -> NotificationPreferencesResponse:
    """Return user notification settings without exposing webhook_secret."""
    raw = _read_raw_prefs(db, user_id)
    events_raw = raw.get("webhook_events")
    events: list[Literal["awaiting_approval", "failed"]] = (
        [
            cast(Literal["awaiting_approval", "failed"], item)
            for item in events_raw
            if item in {"awaiting_approval", "failed"}
        ]
        if isinstance(events_raw, list)
        else list(DEFAULT_WEBHOOK_EVENTS)
    )
    return NotificationPreferencesResponse(
        email_on_complete=bool(raw.get("email_on_complete", False)),
        email_on_failure=bool(raw.get("email_on_failure", False)),
        webhook_url=str(raw["webhook_url"]) if raw.get("webhook_url") else None,
        has_webhook_secret=bool(raw.get("webhook_secret")),
        webhook_events=events,
    )


def save_notification_preferences(
    db: Database,
    user_id: str,
    payload: NotificationPreferencesRequest,
) -> NotificationPreferencesResponse:
    """Validate and persist per-user email/webhook notification settings."""
    validated_url = _normalize_webhook_url(payload.webhook_url)
    existing = _read_raw_prefs(db, user_id)

    secret: str | None
    if payload.clear_webhook_secret:
        secret = None
    elif payload.webhook_secret is not None and payload.webhook_secret.strip():
        secret = payload.webhook_secret.strip()
    else:
        existing_secret = existing.get("webhook_secret")
        secret = str(existing_secret) if existing_secret else None

    unique_events = list(dict.fromkeys(payload.webhook_events))
    stored = {
        "email_on_complete": payload.email_on_complete,
        "email_on_failure": payload.email_on_failure,
        "webhook_url": validated_url,
        "webhook_secret": secret,
        "webhook_events": unique_events,
    }
    db[USERS_COLLECTION].update_one(
        {"id": user_id},
        {"$set": {"notification_prefs": stored}},
    )
    return get_notification_preferences(db, user_id)


def _sign_payload(body: bytes, secret: str) -> str:
    digest = hmac.new(secret.encode("utf-8"), body, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def send_webhook_notification(
    *,
    webhook_url: str,
    payload: dict[str, object],
    secret: str | None = None,
) -> bool:
    """POST a signed JSON webhook payload to a validated public URL without redirects."""
    validated = _normalize_webhook_url(webhook_url)
    if not validated:
        return False

    body = json.dumps(payload, separators=(",", ":"), sort_keys=True).encode("utf-8")
    headers = {
        "Content-Type": "application/json",
        "User-Agent": "Terravyn-Webhook/1.0",
    }
    if secret:
        headers["X-Terravyn-Signature"] = _sign_payload(body, secret)

    with httpx.Client(
        timeout=WEBHOOK_TIMEOUT_SECONDS,
        follow_redirects=False,
    ) as client:
        response = client.post(validated, content=body, headers=headers)
        response.raise_for_status()
    return True


def notify_analysis_event(db: Database, analysis: Analysis) -> None:
    """Best-effort dispatch of email/webhook notifications for terminal/approval events."""
    if not analysis.owner_id:
        return
    if analysis.status not in {"awaiting_approval", "failed"}:
        return

    try:
        user_doc = db[USERS_COLLECTION].find_one({"id": analysis.owner_id})
        if not user_doc:
            return
        raw_prefs = user_doc.get("notification_prefs")
        if not isinstance(raw_prefs, dict):
            return

        analysis_url = f"{get_public_app_url()}/analyses/{analysis.id}"
        recommended = (
            analysis.comparison.recommended_region
            if analysis.comparison
            else (analysis.report.recommended_region if analysis.report else None)
        )

        # Optional email alert
        should_email = (
            analysis.status == "awaiting_approval" and bool(raw_prefs.get("email_on_complete"))
        ) or (analysis.status == "failed" and bool(raw_prefs.get("email_on_failure")))
        to_email = str(user_doc.get("email") or "").strip()
        if should_email and to_email:
            subject = (
                f"Terravyn: '{analysis.product}' is ready for approval"
                if analysis.status == "awaiting_approval"
                else f"Terravyn: '{analysis.product}' failed"
            )
            detail = (
                f"Recommended region: {recommended or 'None'}"
                if analysis.status == "awaiting_approval"
                else f"Error: {analysis.error or 'Unexpected failure'}"
            )
            try:
                send_auth_email(
                    to_email=to_email,
                    subject=subject,
                    body=f"{subject}\n\n{detail}\n\nReview in Terravyn: {analysis_url}\n",
                )
            except Exception:
                logger.exception("Email notification failed for analysis %s", analysis.id)

        # Optional webhook alert
        webhook_url = raw_prefs.get("webhook_url")
        webhook_events = raw_prefs.get("webhook_events") or DEFAULT_WEBHOOK_EVENTS
        if (
            isinstance(webhook_url, str)
            and webhook_url.strip()
            and analysis.status in webhook_events
        ):
            secret = raw_prefs.get("webhook_secret")
            payload: dict[str, object] = {
                "event": f"analysis.{analysis.status}",
                "analysis_id": analysis.id,
                "product": analysis.product,
                "status": analysis.status,
                "recommended_region": recommended,
                "error": analysis.error if analysis.status == "failed" else None,
                "analysis_url": analysis_url,
                "timestamp": datetime.now(UTC).isoformat(),
            }
            try:
                send_webhook_notification(
                    webhook_url=webhook_url,
                    payload=payload,
                    secret=str(secret) if secret else None,
                )
            except Exception:
                logger.exception("Webhook notification failed for analysis %s", analysis.id)
    except Exception:
        logger.exception("Unexpected notification dispatch error for analysis %s", analysis.id)


def send_test_notification(db: Database, user: UserPublic) -> NotificationTestResponse:
    """Send a test email and/or webhook using the user's saved preferences."""
    raw = _read_raw_prefs(db, user.id)
    email_sent = False
    webhook_sent = False
    errors: list[str] = []

    if raw.get("email_on_complete") or raw.get("email_on_failure"):
        try:
            email_sent = send_auth_email(
                to_email=user.email,
                subject="Terravyn test notification",
                body=(
                    f"Hello {user.name},\n\n"
                    "This is a test notification from your Terravyn Account Settings.\n"
                ),
            )
            if not email_sent:
                errors.append("SMTP is not configured on the server; email was not sent.")
        except Exception as exc:
            errors.append(f"Email delivery failed: {type(exc).__name__}")

    webhook_url = raw.get("webhook_url")
    if isinstance(webhook_url, str) and webhook_url.strip():
        try:
            secret = raw.get("webhook_secret")
            webhook_sent = send_webhook_notification(
                webhook_url=webhook_url,
                payload={
                    "event": "notification.test",
                    "user_email": user.email,
                    "timestamp": datetime.now(UTC).isoformat(),
                },
                secret=str(secret) if secret else None,
            )
        except Exception as exc:
            errors.append(f"Webhook delivery failed: {type(exc).__name__}")

    return NotificationTestResponse(
        email_sent=email_sent,
        webhook_sent=webhook_sent,
        errors=errors,
    )
