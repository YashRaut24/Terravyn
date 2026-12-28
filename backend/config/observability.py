"""Optional Sentry error-tracking and tracing bootstrap for Terravyn API and worker."""

import logging
import os

logger = logging.getLogger(__name__)


def _parse_sample_rate(env_name: str, default: float = 0.0) -> float:
    raw = os.getenv(env_name, str(default)).strip()
    try:
        value = float(raw)
    except ValueError:
        return default
    return max(0.0, min(1.0, value))


def init_sentry(*, service: str = "api") -> bool:
    """Initialize Sentry SDK when SENTRY_DSN is configured; return True if active."""
    dsn = os.getenv("SENTRY_DSN", "").strip()
    if not dsn:
        return False

    try:
        import sentry_sdk
    except ImportError:
        logger.warning("SENTRY_DSN is set but sentry-sdk is not installed; skipping Sentry init.")
        return False

    environment = os.getenv("SENTRY_ENVIRONMENT") or os.getenv("APP_ENV", "development")
    traces_sample_rate = _parse_sample_rate("SENTRY_TRACES_SAMPLE_RATE", 0.1)
    release = os.getenv("APP_RELEASE") or os.getenv("RENDER_GIT_COMMIT") or None

    integrations: list[object] = []
    if service == "api":
        try:
            from sentry_sdk.integrations.fastapi import FastApiIntegration
            from sentry_sdk.integrations.starlette import StarletteIntegration

            integrations.extend([StarletteIntegration(), FastApiIntegration()])
        except ImportError:
            pass

    sentry_sdk.init(
        dsn=dsn,
        environment=environment,
        release=release,
        traces_sample_rate=traces_sample_rate,
        send_default_pii=False,
        integrations=integrations,
    )
    sentry_sdk.set_tag("service", service)
    logger.info("Sentry initialized for service=%s environment=%s", service, environment)
    return True


def capture_exception(exc: BaseException, *, request_id: str | None = None) -> None:
    """Forward an exception to Sentry when configured, without raising on failure."""
    if not os.getenv("SENTRY_DSN", "").strip():
        return
    try:
        import sentry_sdk

        with sentry_sdk.push_scope() as scope:
            if request_id:
                scope.set_tag("request_id", request_id)
            sentry_sdk.capture_exception(exc)
    except Exception:
        logger.debug("Failed forwarding exception to Sentry", exc_info=True)
