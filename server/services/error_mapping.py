import json

import httpx
from pydantic import ValidationError

from server.llm import BudgetExceededError


def sanitize_analysis_error(exc: Exception) -> tuple[str, str]:
    """Map internal exceptions to safe public (error_code, message) pairs."""
    if isinstance(exc, BudgetExceededError):
        return (
            "BUDGET_EXCEEDED",
            "The analysis exceeded its configured time, token, or cost budget.",
        )
    if isinstance(exc, (httpx.TimeoutException, TimeoutError)):
        return (
            "UPSTREAM_TIMEOUT",
            "The research run timed out while contacting an external service. Please try again.",
        )
    if isinstance(exc, httpx.HTTPStatusError):
        if exc.response.status_code == 429:
            return (
                "UPSTREAM_RATE_LIMITED",
                "An external research service is temporarily rate-limited. Please try again shortly.",
            )
        return (
            "UPSTREAM_SERVICE_ERROR",
            "An external research service returned an error. Please try again later.",
        )
    if isinstance(exc, (httpx.HTTPError, ConnectionError)):
        return (
            "UPSTREAM_SERVICE_ERROR",
            "An external research service is temporarily unavailable. Please try again later.",
        )
    exc_module = type(exc).__module__
    exc_name = type(exc).__name__.lower()
    if exc_module.startswith("groq"):
        if "ratelimit" in exc_name:
            return (
                "UPSTREAM_RATE_LIMITED",
                "The AI analysis provider is temporarily rate-limited. Please try again shortly.",
            )
        if "timeout" in exc_name:
            return (
                "UPSTREAM_TIMEOUT",
                "The AI analysis provider timed out. Please try again.",
            )
        return (
            "UPSTREAM_SERVICE_ERROR",
            "The AI analysis provider is temporarily unavailable. Please try again later.",
        )
    if isinstance(exc, RuntimeError) and "missing from the repository-root .env file" in str(exc):
        return (
            "CONFIGURATION_ERROR",
            "Analysis service configuration is incomplete. Please contact the administrator.",
        )
    if isinstance(exc, (json.JSONDecodeError, ValidationError, ValueError)):
        return (
            "PROCESSING_ERROR",
            "The research agent could not complete structured analysis outputs. Please try again.",
        )
    return (
        "ANALYSIS_FAILED",
        "An internal error stopped the analysis. Please try again later.",
    )
