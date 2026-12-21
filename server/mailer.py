"""Optional SMTP email sender for account verification and password resets."""

import logging
import os
import smtplib
from email.message import EmailMessage

logger = logging.getLogger(__name__)


def _smtp_configured() -> bool:
    return bool(os.getenv("SMTP_HOST", "").strip())


def get_public_app_url() -> str:
    """Return configured public frontend URL used in email links."""
    return (
        os.getenv("PUBLIC_APP_URL", "http://localhost:5173").strip().rstrip("/")
        or "http://localhost:5173"
    )


def should_expose_dev_tokens() -> bool:
    """Expose action tokens in responses only when explicitly enabled outside production."""
    env = os.getenv("APP_ENV", "development").strip().lower()
    if env in {"prod", "production"}:
        return False
    return os.getenv("AUTH_DEV_EXPOSE_TOKENS", "false").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def send_auth_email(*, to_email: str, subject: str, body: str) -> bool:
    """Send a transactional auth email via SMTP, or log safely when SMTP is unset."""
    host = os.getenv("SMTP_HOST", "").strip()
    if not host:
        logger.info("SMTP not configured; skipping outbound auth email (%s)", subject)
        return False

    port = int(os.getenv("SMTP_PORT", "587").strip() or "587")
    username = os.getenv("SMTP_USERNAME", "").strip()
    password = os.getenv("SMTP_PASSWORD", "")
    sender = os.getenv("SMTP_FROM", "no-reply@terravyn.local").strip() or "no-reply@terravyn.local"
    use_tls = os.getenv("SMTP_USE_TLS", "true").strip().lower() in {"1", "true", "yes", "on"}

    message = EmailMessage()
    message["From"] = sender
    message["To"] = to_email
    message["Subject"] = subject
    message.set_content(body)

    with smtplib.SMTP(host, port, timeout=10) as smtp:
        if use_tls:
            smtp.starttls()
        if username:
            smtp.login(username, password)
        smtp.send_message(message)
    return True
