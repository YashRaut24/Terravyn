import logging
import os
import re
import time
from collections.abc import Callable, Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from typing import Any

import httpx
from groq import Groq
from backend.services.telemetry import TelemetryTracker, extract_usage, get_current_tracker

logger = logging.getLogger(__name__)

DEFAULT_LLM_TIMEOUT_SECONDS = 60.0
DEFAULT_LLM_MAX_RETRIES = 4
DEFAULT_LLM_RETRY_BASE_SECONDS = 2.0
DEFAULT_LLM_MAX_RETRY_AFTER_SECONDS = 60.0
_RETRY_IN_RE = re.compile(r"try again in\s+(\d+(?:\.\d+)?)\s*(ms|s)", re.IGNORECASE)
DEFAULT_ANALYSIS_MAX_DURATION_SECONDS = 300.0
DEFAULT_ANALYSIS_MAX_TOKENS = 150_000
DEFAULT_ANALYSIS_MAX_COST_USD = 1.0


class BudgetExceededError(RuntimeError):
    """Raised when an analysis exceeds its wall-clock, token, or cost budget."""

    def __init__(self, reason: str, message: str) -> None:
        super().__init__(message)
        self.reason = reason
        self.code = "BUDGET_EXCEEDED"


def _parse_float_env(name: str, default: float, *, allow_zero: bool = False) -> float:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = float(raw)
    except ValueError:
        return default
    if allow_zero:
        return max(0.0, value)
    return value if value > 0 else default


def _parse_int_env(name: str, default: int, *, allow_zero: bool = False) -> int:
    raw = os.getenv(name, "").strip()
    if not raw:
        return default
    try:
        value = int(raw)
    except ValueError:
        return default
    if allow_zero:
        return max(0, value)
    return value if value > 0 else default


def get_llm_timeout_seconds() -> float:
    """Return configured per-request LLM timeout in seconds."""
    return _parse_float_env("LLM_REQUEST_TIMEOUT_SECONDS", DEFAULT_LLM_TIMEOUT_SECONDS)


def get_llm_max_retries() -> int:
    """Return configured max retry attempts per model on transient 429/5xx errors."""
    return _parse_int_env("LLM_MAX_RETRIES", DEFAULT_LLM_MAX_RETRIES, allow_zero=True)


def get_llm_retry_base_seconds() -> float:
    """Return base backoff delay in seconds for exponential retry backoff."""
    return _parse_float_env(
        "LLM_RETRY_BASE_SECONDS",
        DEFAULT_LLM_RETRY_BASE_SECONDS,
        allow_zero=True,
    )


def get_llm_max_retry_after_seconds() -> float:
    """Return max seconds to honor from Retry-After / provider wait hints."""
    return _parse_float_env(
        "LLM_MAX_RETRY_AFTER_SECONDS",
        DEFAULT_LLM_MAX_RETRY_AFTER_SECONDS,
        allow_zero=True,
    )


def _extract_retry_delay_seconds(exc: BaseException, fallback_delay: float) -> float:
    """Honor HTTP Retry-After or Groq 'try again in Xs' hints when present."""
    cap = get_llm_max_retry_after_seconds()
    hint: float | None = None

    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers is not None:
        raw_header = headers.get("retry-after") or headers.get("Retry-After")
        if raw_header:
            try:
                parsed = float(str(raw_header).strip())
                if parsed > 0:
                    hint = parsed + 0.25
            except ValueError:
                pass

    if hint is None:
        match = _RETRY_IN_RE.search(str(exc))
        if match:
            amount = float(match.group(1))
            unit = match.group(2).lower()
            seconds = amount / 1000.0 if unit == "ms" else amount
            if seconds > 0:
                hint = seconds + 0.25

    if hint is None:
        return fallback_delay
    if cap > 0:
        return min(max(hint, fallback_delay), cap)
    return max(hint, fallback_delay)


def get_fallback_model(primary_model: str | None) -> str | None:
    """Return optional GROQ_FALLBACK_MODEL if distinct from primary_model."""
    fallback = os.getenv("GROQ_FALLBACK_MODEL", "").strip()
    if not fallback:
        return None
    if primary_model and fallback == primary_model.strip():
        return None
    return fallback


@dataclass
class AnalysisBudget:
    """Per-analysis guardrails for wall-clock duration, total tokens, and USD cost."""

    max_duration_seconds: float = DEFAULT_ANALYSIS_MAX_DURATION_SECONDS
    max_tokens: int = DEFAULT_ANALYSIS_MAX_TOKENS
    max_cost_usd: float = DEFAULT_ANALYSIS_MAX_COST_USD
    started_monotonic: float = field(default_factory=time.monotonic)

    @classmethod
    def from_env(cls) -> "AnalysisBudget":
        return cls(
            max_duration_seconds=_parse_float_env(
                "ANALYSIS_MAX_DURATION_SECONDS",
                DEFAULT_ANALYSIS_MAX_DURATION_SECONDS,
                allow_zero=True,
            ),
            max_tokens=_parse_int_env(
                "ANALYSIS_MAX_TOKENS",
                DEFAULT_ANALYSIS_MAX_TOKENS,
                allow_zero=True,
            ),
            max_cost_usd=_parse_float_env(
                "ANALYSIS_MAX_COST_USD",
                DEFAULT_ANALYSIS_MAX_COST_USD,
                allow_zero=True,
            ),
        )

    def check(self, tracker: TelemetryTracker | None = None) -> None:
        """Raise BudgetExceededError if any configured cap has been exceeded."""
        if self.max_duration_seconds > 0:
            elapsed = time.monotonic() - self.started_monotonic
            if elapsed >= self.max_duration_seconds:
                raise BudgetExceededError(
                    "duration",
                    (
                        f"Analysis exceeded max wall-clock budget "
                        f"({elapsed:.1f}s >= {self.max_duration_seconds:.1f}s)."
                    ),
                )

        active_tracker = tracker if tracker is not None else get_current_tracker()
        if active_tracker is None:
            return
        snapshot = active_tracker.snapshot()
        if self.max_tokens > 0 and snapshot.total_tokens >= self.max_tokens:
            raise BudgetExceededError(
                "tokens",
                (
                    f"Analysis exceeded max token budget "
                    f"({snapshot.total_tokens} >= {self.max_tokens})."
                ),
            )
        if self.max_cost_usd > 0 and snapshot.estimated_cost_usd >= self.max_cost_usd:
            raise BudgetExceededError(
                "cost",
                (
                    f"Analysis exceeded max cost budget "
                    f"(${snapshot.estimated_cost_usd:.4f} >= ${self.max_cost_usd:.4f})."
                ),
            )


_active_budget: ContextVar[AnalysisBudget | None] = ContextVar(
    "terravyn_analysis_budget",
    default=None,
)


def get_current_budget() -> AnalysisBudget | None:
    return _active_budget.get()


@contextmanager
def budget_context(budget: AnalysisBudget | None) -> Iterator[AnalysisBudget | None]:
    token = _active_budget.set(budget)
    try:
        yield budget
    finally:
        _active_budget.reset(token)


def create_groq_client(
    api_key: str,
    *,
    timeout: float | None = None,
    client_cls: type[Groq] = Groq,
) -> Groq:
    """Create a Groq client with an explicit timeout and wrapper-managed retries."""
    resolved_timeout = get_llm_timeout_seconds() if timeout is None else timeout
    return client_cls(
        api_key=api_key,
        timeout=resolved_timeout,
        max_retries=0,
    )


def _extract_status_code(exc: BaseException) -> int | None:
    raw = getattr(exc, "status_code", None)
    if isinstance(raw, int):
        return raw
    response = getattr(exc, "response", None)
    if response is not None:
        resp_status = getattr(response, "status_code", None)
        if isinstance(resp_status, int):
            return resp_status
    return None


def is_retryable_llm_error(exc: BaseException) -> bool:
    """Return True for transient 429, 5xx, timeout, or connection failures."""
    if isinstance(exc, BudgetExceededError):
        return False
    status_code = _extract_status_code(exc)
    if status_code is not None:
        return status_code == 429 or 500 <= status_code < 600
    if isinstance(
        exc,
        (
            httpx.TimeoutException,
            httpx.ConnectError,
            httpx.RemoteProtocolError,
            TimeoutError,
            ConnectionError,
        ),
    ):
        return True
    exc_name = type(exc).__name__.lower()
    return any(
        token in exc_name
        for token in (
            "ratelimit",
            "timeout",
            "connection",
            "internalserver",
            "serviceunavailable",
            "overloaded",
        )
    )


def call_chat_completion(
    client: Any,
    *,
    stage: str | None = None,
    max_retries: int | None = None,
    retry_base_seconds: float | None = None,
    fallback_model: str | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
    **kwargs,
):
    """Execute chat.completions.create with budget checks, backoff retries, fallback, and telemetry."""
    tracker = get_current_tracker()
    budget = get_current_budget()
    primary_model = kwargs.get("model")
    primary_str = str(primary_model) if primary_model else None

    resolved_retries = get_llm_max_retries() if max_retries is None else max(0, max_retries)
    resolved_base = (
        get_llm_retry_base_seconds() if retry_base_seconds is None else max(0.0, retry_base_seconds)
    )
    resolved_fallback = (
        get_fallback_model(primary_str)
        if fallback_model is None
        else (fallback_model.strip() or None)
    )

    models_to_try: list[str | None] = [primary_str]
    if resolved_fallback and resolved_fallback != primary_str:
        models_to_try.append(resolved_fallback)

    last_exc: Exception | None = None
    for model_idx, active_model in enumerate(models_to_try):
        call_kwargs = dict(kwargs)
        if active_model is not None:
            call_kwargs["model"] = active_model

        for attempt in range(resolved_retries + 1):
            if budget is not None:
                budget.check(tracker)

            start = time.perf_counter()
            try:
                if tracker is not None and stage:
                    with tracker.stage(stage):
                        response = client.chat.completions.create(**call_kwargs)
                else:
                    response = client.chat.completions.create(**call_kwargs)
            except Exception as exc:
                if not is_retryable_llm_error(exc):
                    raise
                last_exc = exc
                status_code = _extract_status_code(exc)
                if attempt < resolved_retries:
                    default_delay = resolved_base * (2**attempt)
                    delay = _extract_retry_delay_seconds(exc, default_delay)
                    # If rate-limited with a long wait and another model bucket is available,
                    # fail over immediately instead of burning wall-clock waiting on one TPM pool.
                    if (
                        status_code == 429
                        and delay > 5.0
                        and model_idx + 1 < len(models_to_try)
                    ):
                        logger.warning(
                            "LLM model %s rate-limited (wait=%.2fs); switching immediately to %s",
                            active_model,
                            delay,
                            models_to_try[model_idx + 1],
                        )
                        break
                    logger.warning(
                        "LLM call failed (model=%s, stage=%s, status=%s, attempt=%d/%d); retrying in %.2fs",
                        active_model,
                        stage,
                        status_code,
                        attempt + 1,
                        resolved_retries + 1,
                        delay,
                    )
                    if delay > 0:
                        sleep_fn(delay)
                    continue
                if model_idx + 1 < len(models_to_try):
                    logger.warning(
                        "LLM model %s exhausted retries (status=%s); falling back to %s",
                        active_model,
                        status_code,
                        models_to_try[model_idx + 1],
                    )
                    break
                raise

            latency_ms = (time.perf_counter() - start) * 1000.0
            if tracker is not None:
                prompt_tokens, completion_tokens, total_tokens = extract_usage(response)
                tracker.record_llm_call(
                    model=active_model,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    total_tokens=total_tokens,
                    latency_ms=latency_ms,
                )
            return response

    if last_exc is not None:
        raise last_exc
    raise RuntimeError("LLM completion failed without response")
