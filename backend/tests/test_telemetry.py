import os
import unittest
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from backend.services.agent import run_analysis
from backend.models import get_database, save_analysis
from backend.main import app
from backend.services.prompts import unwrap_untrusted_evidence
from backend.models.schemas import Analysis, UsageMetrics
from backend.services.telemetry import (
    TelemetryTracker,
    estimate_cost_usd,
    extract_usage,
    telemetry_context,
    tracked_chat_completion,
)
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


class TelemetryTests(unittest.TestCase):
    def test_extract_usage_and_cost_estimation(self):
        resp_obj = SimpleNamespace(
            usage=SimpleNamespace(prompt_tokens=1000, completion_tokens=500, total_tokens=1500)
        )
        self.assertEqual(extract_usage(resp_obj), (1000, 500, 1500))
        self.assertEqual(extract_usage(SimpleNamespace()), (0, 0, 0))

        cost = estimate_cost_usd("llama-3.3-70b-versatile", 1000, 500)
        # (1000 * 0.59 + 500 * 0.79) / 1_000_000 = 0.000985
        self.assertEqual(cost, 0.000985)

    def test_tracked_chat_completion_records_tokens_latency_and_stage(self):
        client = Mock()
        client.chat.completions.create.return_value = SimpleNamespace(
            choices=[SimpleNamespace(message=SimpleNamespace(content="ok", tool_calls=None))],
            usage=SimpleNamespace(prompt_tokens=200, completion_tokens=100, total_tokens=300),
        )
        tracker = TelemetryTracker()
        with telemetry_context(tracker):
            with tracker.stage("planning"):
                tracked_chat_completion(
                    client,
                    stage="planning",
                    model="llama-3.1-8b-instant",
                    messages=[],
                )
            tracker.record_tool_call(12.5)
            tracker.record_cache_hit()
            metrics = tracker.finish()

        self.assertEqual(metrics.llm_calls, 1)
        self.assertEqual(metrics.prompt_tokens, 200)
        self.assertEqual(metrics.completion_tokens, 100)
        self.assertEqual(metrics.total_tokens, 300)
        self.assertEqual(metrics.tool_calls, 1)
        self.assertEqual(metrics.search_cache_hits, 1)
        self.assertGreater(metrics.estimated_cost_usd, 0.0)
        self.assertIn("planning", metrics.stage_durations_ms)
        self.assertIn("llama-3.1-8b-instant", metrics.model_usage)

    @patch.dict(
        os.environ,
        {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "llama-3.3-70b-versatile"},
        clear=False,
    )
    @patch("backend.services.agent.Groq")
    def test_run_analysis_records_usage_metrics_and_observability_endpoint(
        self,
        agent_groq_cls,
    ):
        import json

        def make_msg(content: str):
            msg = SimpleNamespace(content=content, tool_calls=None)
            msg.model_dump = Mock(return_value={"role": "assistant", "content": content})
            return SimpleNamespace(
                choices=[SimpleNamespace(message=msg)],
                usage=SimpleNamespace(prompt_tokens=120, completion_tokens=60, total_tokens=180),
            )

        plan_json = (
            '{"regions":[{"region":"North America","questions":['
            '{"topic":"demand","question":"Q1"},'
            '{"topic":"competitors","question":"Q2"},'
            '{"topic":"regulations","question":"Q3"},'
            '{"topic":"distribution","question":"Q4"}]}]}'
        )
        obs_json = (
            '{"claim":"Strong buyer adoption","evidence":"18% growth benchmark",'
            '"source_url":null,"confidence":"high","open_gaps":[]}'
        )

        def fake_create(**kwargs):
            user_prompt = next(
                (msg.get("content", "") for msg in kwargs["messages"] if msg.get("role") == "user"),
                "",
            )
            if "Plan focused market-entry research" in user_prompt:
                return make_msg(plan_json)
            if "Topic Weights" in user_prompt:
                findings_raw = user_prompt.split("Findings:\n", 1)[1].split("\n\nOpen Gaps:", 1)[0]
                by_topic = {
                    f["topic"]: f["id"] for f in json.loads(unwrap_untrusted_evidence(findings_raw))
                }
                return make_msg(
                    json.dumps(
                        {
                            t: {"score": 80, "rationale": "Solid", "finding_ids": [by_topic[t]]}
                            for t in ("demand", "competitors", "regulations", "distribution")
                        }
                        | {"summary": "Strong market."}
                    )
                )
            if "Region Research & Scores:" in user_prompt:
                region_data = json.loads(
                    unwrap_untrusted_evidence(
                        user_prompt.split("Region Research & Scores:\n", 1)[1].split(
                            "\n\nReturn only valid JSON", 1
                        )[0]
                    )
                )
                f_id = region_data[0]["findings"][0]["id"]
                return make_msg(
                    json.dumps(
                        {
                            "executive_summary": "Enter North America.",
                            "recommended_region": "North America",
                            "key_claims": [
                                {
                                    "statement": "Strong demand",
                                    "finding_id": f_id,
                                    "confidence": "high",
                                }
                            ],
                            "region_plans": [
                                {
                                    "region": "North America",
                                    "recommendation": "Launch now",
                                    "claims": [
                                        {
                                            "statement": "Strong demand",
                                            "finding_id": f_id,
                                            "confidence": "high",
                                        }
                                    ],
                                    "next_steps": ["Partner with resellers"],
                                }
                            ],
                        }
                    )
                )
            return make_msg(obs_json)

        agent_client = Mock()
        agent_client.chat.completions.create.side_effect = fake_create
        agent_groq_cls.return_value = agent_client

        analysis = Analysis(
            id="obs-run-1",
            owner_id="user-1",
            product="Bottle",
            price_band="mid-range",
            target_customer="Commuters",
            regions=["North America"],
        )
        run_analysis(analysis)

        self.assertEqual(analysis.status, "awaiting_approval")
        self.assertGreaterEqual(analysis.metrics.llm_calls, 7)
        self.assertEqual(analysis.metrics.total_tokens, analysis.metrics.llm_calls * 180)
        self.assertGreater(analysis.metrics.estimated_cost_usd, 0.0)
        self.assertGreater(analysis.metrics.total_duration_ms, 0.0)
        self.assertIn("planning", analysis.metrics.stage_durations_ms)
        self.assertIn("scoring", analysis.metrics.stage_durations_ms)
        self.assertIn("report", analysis.metrics.stage_durations_ms)

        fake_db = FakeDatabase()
        user, auth_headers, _ = create_test_auth(
            fake_db,
            name="Owner",
            email="owner@example.com",
        )
        analysis.owner_id = user.id
        save_analysis(fake_db, analysis)
        save_analysis(
            fake_db,
            Analysis(
                id="obs-other-user",
                owner_id="user-2",
                product="Other",
                price_band="budget",
                target_customer="All",
                regions=["South Asia"],
                status="approved",
                metrics=UsageMetrics(llm_calls=99, total_tokens=99999, estimated_cost_usd=5.0),
            ),
        )

        app.dependency_overrides[get_database] = lambda: fake_db
        try:
            test_client = TestClient(app)
            resp = test_client.get(
                "/api/analyses/observability",
                headers=auth_headers,
            )
            self.assertEqual(resp.status_code, 200)
            body = resp.json()
            self.assertEqual(body["total_analyses"], 1)
            self.assertEqual(body["completed_analyses"], 1)
            self.assertEqual(body["total_tokens"], analysis.metrics.total_tokens)
            self.assertAlmostEqual(
                body["total_estimated_cost_usd"],
                analysis.metrics.estimated_cost_usd,
                places=6,
            )
        finally:
            app.dependency_overrides.clear()


if __name__ == "__main__":
    unittest.main()
