from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
import os
import threading
import time

from server.schemas import UsageMetrics

# Standard Groq token pricing (USD per 1M input / output tokens).
MODEL_PRICING_PER_1M_TOKENS: dict[str, tuple[float, float]] = {
    "llama-3.3-70b-versatile": (0.59, 0.79),
    "llama-3.3-70b-specdec": (0.59, 0.99),
    "llama-3.1-70b-versatile": (0.59, 0.79),
    "llama-3.1-8b-instant": (0.05, 0.08),
    "llama3-70b-8192": (0.59, 0.79),
    "llama3-8b-8192": (0.05, 0.08),
    "mixtral-8x7b-32768": (0.24, 0.24),
    "gemma2-9b-it": (0.20, 0.20),
    "qwen-qwq-32b": (0.29, 0.39),
    "deepseek-r1-distill-llama-70b": (0.75, 0.99),
}
DEFAULT_MODEL_PRICING_PER_1M = (0.59, 0.79)

_active_tracker: ContextVar["TelemetryTracker | None"] = ContextVar(
    "terravyn_telemetry_tracker",
    default=None,
)


def _env_float(name: str) -> float | None:
    raw = os.getenv(name, "").strip()
    if not raw:
        return None
    try:
        value = float(raw)
        return value if value >= 0 else None
    except ValueError:
        return None


def get_model_pricing(model: str | None) -> tuple[float, float]:
    """Return (input_usd_per_1m, output_usd_per_1m) for a model or env override."""
    override_in = _env_float("GROQ_INPUT_COST_PER_1M")
    override_out = _env_float("GROQ_OUTPUT_COST_PER_1M")
    if override_in is not None and override_out is not None:
        return (override_in, override_out)

    key = (model or "").strip().lower()
    if key in MODEL_PRICING_PER_1M_TOKENS:
        base = MODEL_PRICING_PER_1M_TOKENS[key]
    else:
        matched = next(
            (
                rates
                for name, rates in MODEL_PRICING_PER_1M_TOKENS.items()
                if name in key
            ),
            DEFAULT_MODEL_PRICING_PER_1M,
        )
        base = matched
    return (
        override_in if override_in is not None else base[0],
        override_out if override_out is not None else base[1],
    )


def estimate_cost_usd(
    model: str | None,
    prompt_tokens: int,
    completion_tokens: int,
) -> float:
    """Estimate USD cost for a single LLM call from token usage."""
    in_rate, out_rate = get_model_pricing(model)
    cost = (
        (max(0, prompt_tokens) * in_rate) + (max(0, completion_tokens) * out_rate)
    ) / 1_000_000.0
    return round(cost, 6)


def _read_usage_int(usage: object, field: str) -> int:
    if usage is None:
        return 0
    if isinstance(usage, dict):
        raw = usage.get(field, 0)
    else:
        raw = getattr(usage, field, 0)
    try:
        val = int(raw or 0)
        return val if val >= 0 else 0
    except (TypeError, ValueError):
        return 0


def extract_usage(response: object) -> tuple[int, int, int]:
    """Safely extract (prompt_tokens, completion_tokens, total_tokens) from a response."""
    usage = getattr(response, "usage", None)
    if usage is None and isinstance(response, dict):
        usage = response.get("usage")
    if usage is None:
        return (0, 0, 0)

    prompt_tokens = _read_usage_int(usage, "prompt_tokens")
    completion_tokens = _read_usage_int(usage, "completion_tokens")
    total_tokens = _read_usage_int(usage, "total_tokens")
    if total_tokens == 0 and (prompt_tokens > 0 or completion_tokens > 0):
        total_tokens = prompt_tokens + completion_tokens
    return (prompt_tokens, completion_tokens, total_tokens)


class TelemetryTracker:
    """Thread-safe accumulator for token usage, estimated cost, and stage latency."""

    def __init__(self, initial: UsageMetrics | None = None) -> None:
        self._lock = threading.Lock()
        self._started_perf = time.perf_counter()
        self._finished_perf: float | None = None
        base = initial or UsageMetrics()
        self._llm_calls = base.llm_calls
        self._prompt_tokens = base.prompt_tokens
        self._completion_tokens = base.completion_tokens
        self._total_tokens = base.total_tokens
        self._estimated_cost_usd = base.estimated_cost_usd
        self._tool_calls = base.tool_calls
        self._search_cache_hits = base.search_cache_hits
        self._prior_duration_ms = base.total_duration_ms
        self._llm_latency_ms = base.llm_latency_ms
        self._stage_durations_ms: dict[str, float] = dict(base.stage_durations_ms)
        self._model_usage: dict[str, dict[str, int | float]] = {
            k: dict(v) for k, v in base.model_usage.items()
        }

    @contextmanager
    def stage(self, name: str) -> Iterator[None]:
        start = time.perf_counter()
        try:
            yield
        finally:
            elapsed_ms = (time.perf_counter() - start) * 1000.0
            with self._lock:
                self._stage_durations_ms[name] = round(
                    self._stage_durations_ms.get(name, 0.0) + elapsed_ms,
                    2,
                )

    def record_llm_call(
        self,
        model: str | None,
        prompt_tokens: int,
        completion_tokens: int,
        total_tokens: int,
        latency_ms: float,
    ) -> float:
        call_cost = estimate_cost_usd(model, prompt_tokens, completion_tokens)
        model_key = (model or "unknown").strip() or "unknown"
        with self._lock:
            self._llm_calls += 1
            self._prompt_tokens += prompt_tokens
            self._completion_tokens += completion_tokens
            self._total_tokens += total_tokens
            self._estimated_cost_usd = round(
                self._estimated_cost_usd + call_cost,
                6,
            )
            self._llm_latency_ms = round(self._llm_latency_ms + latency_ms, 2)
            entry = self._model_usage.setdefault(
                model_key,
                {
                    "calls": 0,
                    "prompt_tokens": 0,
                    "completion_tokens": 0,
                    "total_tokens": 0,
                    "estimated_cost_usd": 0.0,
                    "latency_ms": 0.0,
                },
            )
            entry["calls"] = int(entry["calls"]) + 1
            entry["prompt_tokens"] = int(entry["prompt_tokens"]) + prompt_tokens
            entry["completion_tokens"] = (
                int(entry["completion_tokens"]) + completion_tokens
            )
            entry["total_tokens"] = int(entry["total_tokens"]) + total_tokens
            entry["estimated_cost_usd"] = round(
                float(entry["estimated_cost_usd"]) + call_cost,
                6,
            )
            entry["latency_ms"] = round(float(entry["latency_ms"]) + latency_ms, 2)
        return call_cost

    def record_tool_call(self, duration_ms: float) -> None:
        with self._lock:
            self._tool_calls += 1
            self._stage_durations_ms["tool_execution"] = round(
                self._stage_durations_ms.get("tool_execution", 0.0) + duration_ms,
                2,
            )

    def record_cache_hit(self) -> None:
        with self._lock:
            self._search_cache_hits += 1

    def finish(self) -> UsageMetrics:
        with self._lock:
            if self._finished_perf is None:
                self._finished_perf = time.perf_counter()
        return self.snapshot()

    def snapshot(self) -> UsageMetrics:
        with self._lock:
            end_perf = (
                self._finished_perf
                if self._finished_perf is not None
                else time.perf_counter()
            )
            elapsed_ms = (end_perf - self._started_perf) * 1000.0
            return UsageMetrics(
                llm_calls=self._llm_calls,
                prompt_tokens=self._prompt_tokens,
                completion_tokens=self._completion_tokens,
                total_tokens=self._total_tokens,
                estimated_cost_usd=round(self._estimated_cost_usd, 6),
                tool_calls=self._tool_calls,
                search_cache_hits=self._search_cache_hits,
                total_duration_ms=round(self._prior_duration_ms + elapsed_ms, 2),
                llm_latency_ms=round(self._llm_latency_ms, 2),
                stage_durations_ms=dict(self._stage_durations_ms),
                model_usage={k: dict(v) for k, v in self._model_usage.items()},
            )


def get_current_tracker() -> TelemetryTracker | None:
    return _active_tracker.get()


@contextmanager
def telemetry_context(tracker: TelemetryTracker | None) -> Iterator[TelemetryTracker | None]:
    token = _active_tracker.set(tracker)
    try:
        yield tracker
    finally:
        _active_tracker.reset(token)


def tracked_chat_completion(client: object, *, stage: str | None = None, **kwargs):
    """Execute Groq chat.completions.create while recording tokens, cost, and latency."""
    tracker = get_current_tracker()
    model = kwargs.get("model")
    start = time.perf_counter()
    if tracker is not None and stage:
        with tracker.stage(stage):
            response = client.chat.completions.create(**kwargs)
    else:
        response = client.chat.completions.create(**kwargs)
    latency_ms = (time.perf_counter() - start) * 1000.0
    if tracker is not None:
        prompt_tokens, completion_tokens, total_tokens = extract_usage(response)
        tracker.record_llm_call(
            model=str(model) if model else None,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=total_tokens,
            latency_ms=latency_ms,
        )
    return response
