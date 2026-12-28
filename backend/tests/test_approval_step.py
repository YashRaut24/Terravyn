import json
import os
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from backend.models import load_analysis, load_traces, save_analysis
from backend.main import app
from backend.services.prompts import unwrap_untrusted_evidence
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.schemas import (
    Analysis,
    MarketEntryPlan,
    RegionEntryPlan,
    TraceEvent,
)
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


def _completion(content: str | None = None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=None)
    message.model_dump = Mock(return_value={"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class ApprovalStepTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        app.state.database = self.db
        app.state.event_broker = self.broker
        self.user, headers, _ = create_test_auth(self.db)
        self.client = TestClient(app)
        self.client.headers.update(headers)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_analysis_remains_awaiting_approval_until_user_approves(
        self,
        groq_factory,
        router_factory,
    ):
        plan = {
            "regions": [
                {
                    "region": "North America",
                    "questions": [
                        {"topic": topic, "question": f"Research {topic}"}
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                }
            ]
        }

        def fake_create(**kwargs):
            content = kwargs["messages"][-1]["content"]
            if "Plan focused market-entry research" in content:
                return _completion(json.dumps(plan))
            if "Topic: " in content:
                topic = next(
                    line.split("Topic: ", 1)[1].strip()
                    for line in content.splitlines()
                    if line.startswith("Topic: ")
                )
                return _completion(
                    json.dumps(
                        {
                            "claim": f"{topic} claim",
                            "evidence": f"{topic} evidence",
                            "source_url": f"https://example.com/{topic}",
                            "confidence": "high",
                            "open_gaps": [],
                        }
                    )
                )
            if "Topic Weights" in content:
                findings_section = content.split("Findings:\n", 1)[1].split("\n\nOpen Gaps:", 1)[0]
                recorded = json.loads(unwrap_untrusted_evidence(findings_section))
                by_topic = {item["topic"]: item["id"] for item in recorded}
                return _completion(
                    json.dumps(
                        {
                            topic: {
                                "score": 82,
                                "rationale": f"Scored {topic}",
                                "finding_ids": [by_topic[topic]],
                            }
                            for topic in ("demand", "competitors", "regulations", "distribution")
                        }
                        | {"summary": "North America summary"}
                    )
                )
            regions_section = content.split("Region Research & Scores:\n", 1)[1].split(
                "\n\nReturn only valid JSON", 1
            )[0]
            findings = json.loads(unwrap_untrusted_evidence(regions_section))[0]["findings"]
            return _completion(
                json.dumps(
                    {
                        "executive_summary": "Ready for review.",
                        "recommended_region": "North America",
                        "key_claims": [
                            {
                                "statement": findings[0]["claim"],
                                "finding_id": findings[0]["id"],
                                "confidence": "high",
                            }
                        ],
                        "region_plans": [
                            {
                                "region": "North America",
                                "recommendation": "Launch pilot.",
                                "claims": [
                                    {
                                        "statement": f["claim"],
                                        "finding_id": f["id"],
                                        "confidence": "high",
                                    }
                                    for f in findings
                                ],
                                "next_steps": ["Confirm distribution."],
                            }
                        ],
                    }
                )
            )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []

        analysis = Analysis(
            id="approve-flow-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
        )
        save_analysis(self.db, analysis)

        execute_analysis(analysis.id, self.db, self.broker)

        before_approval = self.client.get("/api/analyses/approve-flow-1")
        self.assertEqual(before_approval.status_code, 200)
        self.assertEqual(before_approval.json()["status"], "awaiting_approval")
        self.assertIsNone(before_approval.json()["approved_at"])

        approved = self.client.post(
            "/api/analyses/approve-flow-1/approve",
            json={"note": "Approved for pilot"},
        )
        self.assertEqual(approved.status_code, 200)
        approved_body = approved.json()
        self.assertEqual(approved_body["status"], "approved")
        self.assertEqual(approved_body["approved_region"], "North America")
        self.assertEqual(approved_body["approval_note"], "Approved for pilot")
        self.assertIsNotNone(approved_body["approved_at"])

        persisted = load_analysis(self.db, "approve-flow-1")
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.status, "approved")
        traces = load_traces(self.db, "approve-flow-1", kind="decision")
        self.assertEqual(traces[-1].stage, "user_approved")
        self.assertEqual(traces[-1].region, "North America")

    def test_approve_supports_region_override_and_rejects_unknown_region(self):
        analysis = Analysis(
            id="approve-override-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
            status="awaiting_approval",
            report=MarketEntryPlan(
                executive_summary="Western Europe ranked higher, North America is viable.",
                recommended_region="Western Europe",
                key_claims=[],
                region_plans=[
                    RegionEntryPlan(
                        region="Western Europe",
                        rank=1,
                        overall_score=82.0,
                        recommendation="Enter EU.",
                    ),
                    RegionEntryPlan(
                        region="North America",
                        rank=2,
                        overall_score=76.0,
                        recommendation="Enter NA.",
                    ),
                ],
                markdown="# Report",
            ),
            trace=[
                TraceEvent(
                    seq=1,
                    kind="decision",
                    stage="report_completed",
                    summary="Report ready.",
                )
            ],
        )
        save_analysis(self.db, analysis)

        invalid_region = self.client.post(
            "/api/analyses/approve-override-1/approve",
            json={"approved_region": "South America"},
        )
        self.assertEqual(invalid_region.status_code, 422)
        still_waiting = load_analysis(self.db, "approve-override-1")
        self.assertEqual(still_waiting.status, "awaiting_approval")

        override = self.client.post(
            "/api/analyses/approve-override-1/approve",
            json={"approved_region": "North America", "note": "Prefer domestic launch"},
        )
        self.assertEqual(override.status_code, 200)
        body = override.json()
        self.assertEqual(body["status"], "approved")
        self.assertEqual(body["approved_region"], "North America")
        self.assertEqual(body["trace"][-1]["seq"], 2)
        self.assertEqual(body["trace"][-1]["stage"], "user_approved")

    def test_approve_without_body_succeeds_and_rejects_non_awaiting_statuses(self):
        for status_value in ("pending", "running", "failed", "approved"):
            analysis = Analysis(
                id=f"status-{status_value}",
                owner_id=self.user.id,
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
                status=status_value,
            )
            save_analysis(self.db, analysis)
            response = self.client.post(f"/api/analyses/status-{status_value}/approve")
            self.assertEqual(response.status_code, 409)

        ready = Analysis(
            id="status-awaiting",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        save_analysis(self.db, ready)

        response = self.client.post("/api/analyses/status-awaiting/approve")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "approved")
        self.assertIsNone(response.json()["approval_note"])


if __name__ == "__main__":
    unittest.main()
