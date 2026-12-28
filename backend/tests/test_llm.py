import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from backend.services.llm import (
    AnalysisBudget,
    BudgetExceededError,
    budget_context,
    call_chat_completion,
    create_groq_client,
    is_retryable_llm_error,
)
from backend.services.error_mapping import (
    sanitize_analysis_error as _sanitize_analysis_error,
)
from backend.services.telemetry import TelemetryTracker, telemetry_context


class _FakeHttpError(Exception):
    def __init__(self, status_code: int, message: str = "error") -> None:
        super().__init__(message)
        self.status_code = status_code


def _ok_response(model: str = "primary", tokens: int = 100) -> SimpleNamespace:
    return SimpleNamespace(
        model=model,
        choices=[SimpleNamespace(message=SimpleNamespace(content='{"ok": true}'))],
        usage=SimpleNamespace(
            prompt_tokens=tokens // 2,
            completion_tokens=tokens // 2,
            total_tokens=tokens,
        ),
    )


class LlmResilienceTests(unittest.TestCase):
    @patch.dict(os.environ, {"LLM_REQUEST_TIMEOUT_SECONDS": "25.5"})
    def test_create_groq_client_passes_explicit_timeout_and_disables_sdk_retries(self):
        client_cls = Mock()
        create_groq_client("test-key", client_cls=client_cls)
        client_cls.assert_called_once_with(
            api_key="test-key",
            timeout=25.5,
            max_retries=0,
        )

    def test_is_retryable_classifies_429_5xx_and_timeouts(self):
        self.assertTrue(is_retryable_llm_error(_FakeHttpError(429)))
        self.assertTrue(is_retryable_llm_error(_FakeHttpError(500)))
        self.assertTrue(is_retryable_llm_error(_FakeHttpError(503)))
        self.assertTrue(is_retryable_llm_error(httpx.ReadTimeout("timeout")))
        self.assertTrue(is_retryable_llm_error(ConnectionError("reset")))
        self.assertFalse(is_retryable_llm_error(_FakeHttpError(400)))
        self.assertFalse(is_retryable_llm_error(_FakeHttpError(401)))
        self.assertFalse(is_retryable_llm_error(BudgetExceededError("tokens", "cap")))

    def test_retries_with_exponential_backoff_and_succeeds(self):
        client = Mock()
        client.chat.completions.create.side_effect = [
            _FakeHttpError(429, "rate limited"),
            _FakeHttpError(503, "unavailable"),
            _ok_response(tokens=120),
        ]
        sleeps: list[float] = []
        tracker = TelemetryTracker()

        with telemetry_context(tracker):
            resp = call_chat_completion(
                client,
                stage="planning",
                model="primary-model",
                messages=[],
                max_retries=2,
                retry_base_seconds=0.5,
                fallback_model="",
                sleep_fn=sleeps.append,
            )

        self.assertEqual(resp.usage.total_tokens, 120)
        self.assertEqual(sleeps, [0.5, 1.0])
        self.assertEqual(client.chat.completions.create.call_count, 3)
        self.assertEqual(tracker.snapshot().total_tokens, 120)

    def test_falls_back_to_groq_fallback_model_after_primary_exhausts_retries(self):
        client = Mock()
        client.chat.completions.create.side_effect = [
            _FakeHttpError(502, "bad gateway"),
            _FakeHttpError(502, "bad gateway"),
            _ok_response(model="fallback-model", tokens=80),
        ]
        sleeps: list[float] = []
        tracker = TelemetryTracker()

        with (
            patch.dict(os.environ, {"GROQ_FALLBACK_MODEL": "fallback-model"}),
            telemetry_context(tracker),
        ):
            call_chat_completion(
                client,
                stage="scoring",
                model="primary-model",
                messages=[],
                max_retries=1,
                retry_base_seconds=0.25,
                sleep_fn=sleeps.append,
            )

        models_called = [c.kwargs["model"] for c in client.chat.completions.create.call_args_list]
        self.assertEqual(models_called, ["primary-model", "primary-model", "fallback-model"])
        self.assertEqual(sleeps, [0.25])
        self.assertIn("fallback-model", tracker.snapshot().model_usage)

    def test_does_not_retry_non_retryable_4xx_errors(self):
        client = Mock()
        client.chat.completions.create.side_effect = _FakeHttpError(400, "bad request")

        with self.assertRaises(_FakeHttpError):
            call_chat_completion(
                client,
                model="primary-model",
                messages=[],
                max_retries=3,
                fallback_model="fallback-model",
                sleep_fn=lambda _s: None,
            )

        self.assertEqual(client.chat.completions.create.call_count, 1)

    def test_honors_retry_after_header_and_groq_message_hint(self):
        header_err = _FakeHttpError(429, "rate limited")
        header_err.response = SimpleNamespace(headers={"retry-after": "3.5"})
        msg_err = _FakeHttpError(429, "Rate limit reached. Please try again in 1500ms.")
        client = Mock()
        client.chat.completions.create.side_effect = [
            header_err,
            msg_err,
            _ok_response(tokens=90),
        ]
        sleeps: list[float] = []

        resp = call_chat_completion(
            client,
            stage="research",
            model="primary-model",
            messages=[],
            max_retries=2,
            retry_base_seconds=0.5,
            fallback_model="",
            sleep_fn=sleeps.append,
        )

        self.assertEqual(resp.usage.total_tokens, 90)
        self.assertEqual(sleeps, [3.75, 1.75])

    def test_fast_failover_to_fallback_model_on_long_429_wait(self):
        long_wait_err = _FakeHttpError(429, "rate limited")
        long_wait_err.response = SimpleNamespace(headers={"retry-after": "20"})
        client = Mock()
        client.chat.completions.create.side_effect = [
            long_wait_err,
            _ok_response(model="fallback-model", tokens=70),
        ]
        sleeps: list[float] = []

        resp = call_chat_completion(
            client,
            stage="research",
            model="primary-model",
            messages=[],
            max_retries=3,
            retry_base_seconds=1.0,
            fallback_model="fallback-model",
            sleep_fn=sleeps.append,
        )

        self.assertEqual(resp.usage.total_tokens, 70)
        self.assertEqual(sleeps, [])
        self.assertEqual(
            [c.kwargs["model"] for c in client.chat.completions.create.call_args_list],
            ["primary-model", "fallback-model"],
        )

    def test_budget_guards_enforce_duration_token_and_cost_caps(self):
        # Wall-clock cap
        expired_budget = AnalysisBudget(
            max_duration_seconds=1.0,
            max_tokens=0,
            max_cost_usd=0.0,
            started_monotonic=0.0,
        )
        with self.assertRaises(BudgetExceededError) as ctx:
            expired_budget.check()
        self.assertEqual(ctx.exception.reason, "duration")
        self.assertEqual(_sanitize_analysis_error(ctx.exception)[0], "BUDGET_EXCEEDED")

        # Token cap
        tracker = TelemetryTracker()
        tracker.record_llm_call("llama-3.3-70b-versatile", 600, 600, 1200, 10.0)
        token_budget = AnalysisBudget(
            max_duration_seconds=0.0,
            max_tokens=1000,
            max_cost_usd=0.0,
        )
        client = Mock()
        with telemetry_context(tracker), budget_context(token_budget):
            with self.assertRaises(BudgetExceededError) as tok_ctx:
                call_chat_completion(client, model="llama-3.3-70b-versatile", messages=[])
        self.assertEqual(tok_ctx.exception.reason, "tokens")
        client.chat.completions.create.assert_not_called()

        # Cost cap
        cost_tracker = TelemetryTracker()
        cost_tracker.record_llm_call(
            "llama-3.3-70b-versatile", 1_000_000, 1_000_000, 2_000_000, 10.0
        )
        cost_budget = AnalysisBudget(
            max_duration_seconds=0.0,
            max_tokens=0,
            max_cost_usd=0.50,
        )
        with self.assertRaises(BudgetExceededError) as cost_ctx:
            cost_budget.check(cost_tracker)
        self.assertEqual(cost_ctx.exception.reason, "cost")


if __name__ == "__main__":
    unittest.main()
