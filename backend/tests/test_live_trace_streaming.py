import json
import os
import threading
import time
import unittest
from types import SimpleNamespace
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from backend.services.agent import run_analysis
from backend.main import app
from backend.services.prompts import unwrap_untrusted_evidence
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.analyses import save_analysis
from backend.models.schemas import Analysis, TraceEvent
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


def _completion(content: str | None = None, tool_calls=None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=tool_calls)
    message.model_dump = Mock(
        return_value={
            "role": "assistant",
            "tool_calls": [
                {
                    "id": item.id,
                    "type": "function",
                    "function": {
                        "name": item.function.name,
                        "arguments": item.function.arguments,
                    },
                }
                for item in (tool_calls or [])
            ],
        }
    )
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


def _parse_sse_with_ids(body: str) -> list[tuple[str | None, str, dict[str, object]]]:
    frames: list[tuple[str | None, str, dict[str, object]]] = []
    for chunk in body.strip().split("\n\n"):
        if not chunk.strip() or chunk.startswith(":"):
            continue
        event_id: str | None = None
        event_name = "message"
        data_raw = ""
        for line in chunk.splitlines():
            if line.startswith("id: "):
                event_id = line[len("id: ") :].strip()
            elif line.startswith("event: "):
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_raw = line[len("data: ") :].strip()
        if data_raw:
            frames.append((event_id, event_name, json.loads(data_raw)))
    return frames


class LiveTraceStreamingTests(unittest.TestCase):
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
    def test_execute_analysis_pushes_plan_action_observation_and_decision_live(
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
        tool_call = SimpleNamespace(
            id="call-search-1",
            function=SimpleNamespace(
                name="web_search",
                arguments=json.dumps({"query": "bottle demand", "max_results": 1}),
            ),
        )

        def fake_create(**kwargs):
            last_msg = kwargs["messages"][-1]
            content = last_msg.get("content", "")
            role = last_msg.get("role")
            if "Plan focused market-entry research" in content:
                return _completion(json.dumps(plan))
            if role == "tool":
                return _completion(
                    json.dumps(
                        {
                            "claim": "Strong demand for insulated bottles.",
                            "evidence": "Web search confirms steady growth.",
                            "source_url": "https://example.com/demand",
                            "confidence": "high",
                            "open_gaps": [],
                        }
                    )
                )
            if "Topic: demand" in content:
                return _completion(tool_calls=[tool_call])
            if "Topic: " in content:
                topic = next(
                    line.split("Topic: ", 1)[1].strip()
                    for line in content.splitlines()
                    if line.startswith("Topic: ")
                )
                return _completion(
                    json.dumps(
                        {
                            "claim": f"Verified {topic} claim.",
                            "evidence": f"Verified {topic} evidence.",
                            "source_url": f"https://example.com/{topic}",
                            "confidence": "medium",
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
                                "score": 80,
                                "rationale": f"Scored {topic}",
                                "finding_ids": [by_topic[topic]],
                            }
                            for topic in ("demand", "competitors", "regulations", "distribution")
                        }
                        | {"summary": "Solid North America opportunity."}
                    )
                )

            regions_section = content.split("Region Research & Scores:\n", 1)[1].split(
                "\n\nReturn only valid JSON", 1
            )[0]
            findings = json.loads(unwrap_untrusted_evidence(regions_section))[0]["findings"]
            return _completion(
                json.dumps(
                    {
                        "executive_summary": "North America is ready for entry.",
                        "recommended_region": "North America",
                        "key_claims": [
                            {
                                "statement": findings[0]["claim"],
                                "finding_id": findings[0]["id"],
                                "confidence": findings[0]["confidence"],
                            }
                        ],
                        "region_plans": [
                            {
                                "region": "North America",
                                "recommendation": "Launch commuter campaign.",
                                "claims": [
                                    {
                                        "statement": item["claim"],
                                        "finding_id": item["id"],
                                        "confidence": item["confidence"],
                                    }
                                    for item in findings
                                ],
                                "next_steps": ["Confirm retail distribution."],
                            }
                        ],
                    }
                )
            )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []
        router_factory.return_value.dispatch.return_value = {
            "query": "bottle demand",
            "results": [
                {
                    "title": "Bottle Market",
                    "snippet": "Growing",
                    "url": "https://example.com/demand",
                }
            ],
        }

        analysis = Analysis(
            id="live-trace-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, analysis)

        def run_in_background() -> None:
            time.sleep(0.05)
            execute_analysis(analysis.id, self.db, self.broker)

        worker = threading.Thread(target=run_in_background, daemon=True)
        worker.start()

        with self.client.stream("GET", f"/api/analyses/{analysis.id}/stream") as response:
            self.assertEqual(response.status_code, 200)
            payload = "".join(response.iter_text())

        worker.join(timeout=5)
        frames = _parse_sse_with_ids(payload)
        event_names = [name for _, name, _ in frames]

        self.assertEqual(event_names[0], "snapshot")
        self.assertEqual(event_names[-1], "done")
        for required_kind in ("plan", "action", "observation", "decision"):
            self.assertIn(required_kind, event_names)

        stages = [
            data.get("stage")
            for _, name, data in frames
            if name in {"plan", "action", "observation", "decision"}
        ]
        self.assertIn("research_plan", stages)
        self.assertIn("question_started", stages)
        self.assertIn("tool_call", stages)
        self.assertIn("tool_result", stages)
        self.assertIn("finding_recorded", stages)
        self.assertIn("stop_rule", stages)
        self.assertIn("region_scored", stages)
        self.assertIn("comparison_completed", stages)
        self.assertIn("report_completed", stages)

        seqs = [
            int(event_id)
            for event_id, name, _ in frames
            if event_id is not None and name in {"plan", "action", "observation", "decision"}
        ]
        self.assertEqual(seqs, list(range(1, len(seqs) + 1)))

        stored = self.client.get(f"/api/analyses/{analysis.id}").json()
        self.assertEqual(stored["status"], "awaiting_approval")
        self.assertEqual(len(stored["trace"]), len(seqs))

    def test_stream_replays_trace_and_respects_last_event_id(self):
        analysis = Analysis(
            id="replay-trace-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
            trace=[
                TraceEvent(
                    seq=1, kind="plan", stage="research_plan", summary="Planned 4 questions."
                ),
                TraceEvent(
                    seq=2,
                    kind="action",
                    stage="tool_call",
                    region="North America",
                    topic="demand",
                    summary="Calling web_search.",
                ),
                TraceEvent(
                    seq=3,
                    kind="observation",
                    stage="tool_result",
                    region="North America",
                    topic="demand",
                    summary="web_search returned evidence.",
                ),
                TraceEvent(
                    seq=4, kind="decision", stage="report_completed", summary="Completed report."
                ),
            ],
        )
        save_analysis(self.db, analysis)

        with self.client.stream(
            "GET",
            "/api/analyses/replay-trace-1/stream",
            headers={"Last-Event-ID": "2"},
        ) as response:
            self.assertEqual(response.status_code, 200)
            payload = "".join(response.iter_text())

        frames = _parse_sse_with_ids(payload)
        self.assertEqual(
            [(eid, name) for eid, name, _ in frames],
            [
                (None, "snapshot"),
                ("3", "observation"),
                ("4", "decision"),
                (None, "done"),
            ],
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.write_plan")
    @patch("backend.services.agent.score_region")
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_records_retry_decision_and_observation_in_trace(
        self,
        groq_factory,
        router_factory,
        score_region_mock,
        write_plan_mock,
    ):
        from backend.models.schemas import MarketEntryPlan, RegionEntryPlan, RegionScore, TopicScore
        from backend.services.scoring import TOPIC_WEIGHTS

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
        empty_call = SimpleNamespace(
            id="call-1",
            function=SimpleNamespace(
                name="web_search",
                arguments=json.dumps({"query": "bottle demand", "max_results": 1}),
            ),
        )
        strong = json.dumps(
            {
                "claim": "Strong demand",
                "evidence": "Verified source",
                "source_url": "https://example.com/1",
                "confidence": "high",
                "open_gaps": [],
            }
        )
        client = groq_factory.return_value
        client.chat.completions.create.side_effect = [
            _completion(json.dumps(plan)),
            _completion(tool_calls=[empty_call]),
            _completion(strong),
            _completion(strong),
            _completion(strong),
            _completion(strong),
        ]
        router_factory.return_value.list_tools.return_value = []
        router_factory.return_value.dispatch.return_value = {
            "query": "bottle demand",
            "results": [],
        }
        score_region_mock.return_value = RegionScore(
            region="North America",
            overall_score=75.0,
            summary="Summary",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=75.0,
                    weight=weight,
                    weighted_score=round(75.0 * weight, 2),
                    rationale="Rationale",
                    finding_ids=[],
                )
                for topic, weight in TOPIC_WEIGHTS.items()
            },
        )
        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="Summary",
            recommended_region="North America",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="North America",
                    rank=1,
                    overall_score=75.0,
                    recommendation="Proceed",
                )
            ],
            markdown="# Report",
        )

        emitted: list[tuple[str, dict[str, object]]] = []
        result = run_analysis(
            Analysis(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            ),
            on_progress=lambda event, _analysis, payload: emitted.append((event, payload)),
        )

        self.assertEqual(len(emitted), len(result.trace))
        self.assertTrue(
            any(
                item.kind == "decision" and item.stage == "retry_requested" for item in result.trace
            )
        )
        self.assertTrue(
            any(
                item.kind == "observation"
                and item.stage == "tool_result"
                and item.details.get("empty") is True
                for item in result.trace
            )
        )


if __name__ == "__main__":
    unittest.main()
