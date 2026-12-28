import json
import os
import unittest
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import backend.models as db_module
from fastapi.testclient import TestClient
from backend.models import (
    ANALYSES_COLLECTION,
    ANALYSIS_EVENT_COUNTERS_COLLECTION,
    ANALYSIS_EVENTS_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    TRACES_COLLECTION,
    close_mongo_client,
    ensure_indexes,
    get_analysis_status,
    get_mongo_client,
    list_analyses_from_db,
    list_analysis_summaries_from_db,
    load_analysis,
    load_traces,
    purge_expired_analyses,
    save_analysis,
    save_stream_event,
    save_trace_event,
)
from backend.main import app
from backend.services.prompts import unwrap_untrusted_evidence
from backend.services.job_queue import enqueue_analysis_job
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.schemas import AgentState, Analysis, Finding, TraceEvent
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


def _completion(content: str | None = None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=None)
    message.model_dump = Mock(return_value={"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class DatabasePersistenceTests(unittest.TestCase):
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

    def test_ensure_indexes_configures_analyses_and_traces_indexes(self):
        ensure_indexes(self.db)

        analyses_indexes = self.db[ANALYSES_COLLECTION].indexes
        traces_indexes = self.db[TRACES_COLLECTION].indexes

        self.assertIn(([("id", 1)], {"unique": True}), analyses_indexes)
        self.assertIn(([("created_at", -1), ("id", -1)], {}), analyses_indexes)
        self.assertIn(
            ([("owner_id", 1), ("created_at", -1), ("id", -1)], {}),
            analyses_indexes,
        )
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), analyses_indexes)
        self.assertIn(([("analysis_id", 1), ("seq", 1)], {"unique": True}), traces_indexes)
        self.assertIn(([("analysis_id", 1), ("kind", 1), ("seq", 1)], {}), traces_indexes)
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), traces_indexes)
        self.assertIn(
            ([("expires_at", 1)], {"expireAfterSeconds": 0}),
            self.db[ANALYSIS_JOBS_COLLECTION].indexes,
        )

    def test_save_and_load_analysis_stores_analyses_and_traces_separately(self):
        events = [
            TraceEvent(
                seq=seq,
                kind=("plan", "action", "observation", "decision")[(seq - 1) % 4],
                stage=f"stage_{seq}",
                region="North America",
                topic="demand",
                summary=f"Trace step {seq}",
            )
            for seq in range(1, 13)
        ]
        finding = Finding(
            id="f-1",
            region="North America",
            topic="demand",
            claim="Demand claim",
            evidence="Evidence",
            confidence="high",
        )
        analysis = Analysis(
            id="db-analysis-1",
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[finding],
                )
            },
            trace=events,
        )

        save_analysis(self.db, analysis)

        raw_analysis_doc = self.db[ANALYSES_COLLECTION].find_one({"id": "db-analysis-1"})
        self.assertIsNotNone(raw_analysis_doc)
        self.assertNotIn("trace", raw_analysis_doc)

        raw_traces = list(self.db[TRACES_COLLECTION].find({"analysis_id": "db-analysis-1"}))
        self.assertEqual(len(raw_traces), 12)

        loaded = load_analysis(self.db, "db-analysis-1")
        self.assertIsNotNone(loaded)
        self.assertEqual([e.seq for e in loaded.trace], list(range(1, 13)))
        self.assertEqual(loaded.agent_states["North America"].findings[0].id, "f-1")

        with patch(
            "backend.models.analyses.load_traces",
            side_effect=AssertionError("Unexpected trace query"),
        ):
            listed = list_analyses_from_db(self.db)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0].trace, [])

            summary_page = list_analysis_summaries_from_db(self.db)
            self.assertEqual(len(summary_page.items), 1)
            self.assertEqual(summary_page.items[0].id, "db-analysis-1")
            self.assertFalse(summary_page.has_more)

        hydrated = list_analyses_from_db(self.db, include_traces=True)
        self.assertEqual(len(hydrated[0].trace), 12)

    def test_save_trace_event_upserts_and_filters_by_kind_and_seq(self):
        first = TraceEvent(seq=1, kind="plan", stage="research_plan", summary="Initial")
        updated_first = TraceEvent(
            id=first.id,
            seq=1,
            kind="plan",
            stage="research_plan",
            summary="Updated",
        )
        second = TraceEvent(seq=2, kind="decision", stage="report_completed", summary="Done")

        save_trace_event(self.db, "a-1", first)
        save_trace_event(self.db, "a-1", updated_first)
        save_trace_event(self.db, "a-1", second)

        all_traces = load_traces(self.db, "a-1")
        self.assertEqual(len(all_traces), 2)
        self.assertEqual(all_traces[0].summary, "Updated")

        decisions = load_traces(self.db, "a-1", kind="decision")
        self.assertEqual([item.seq for item in decisions], [2])

        with patch.object(
            self.db[TRACES_COLLECTION],
            "find",
            wraps=self.db[TRACES_COLLECTION].find,
        ) as find_spy:
            after_one = load_traces(self.db, "a-1", after_seq=1)
        self.assertEqual([item.seq for item in after_one], [2])
        self.assertEqual(
            find_spy.call_args.args[0],
            {"analysis_id": "a-1", "seq": {"$gt": 1}},
        )

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_execute_analysis_saves_analysis_and_traces_and_serves_traces_route(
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
                                "score": 80,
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
                        "executive_summary": "Ready for entry.",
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
                                "next_steps": ["Confirm channels."],
                            }
                        ],
                    }
                )
            )

        client = groq_factory.return_value
        client.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []

        analysis = Analysis(
            id="exec-db-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
        )
        save_analysis(self.db, analysis)

        execute_analysis(analysis.id, self.db, self.broker)

        persisted = load_analysis(self.db, "exec-db-1")
        self.assertIsNotNone(persisted)
        self.assertEqual(persisted.status, "awaiting_approval")
        self.assertGreater(len(persisted.trace), 0)

        stored_traces = load_traces(self.db, "exec-db-1")
        self.assertEqual(len(stored_traces), len(persisted.trace))

        route_traces = self.client.get("/api/analyses/exec-db-1/traces")
        self.assertEqual(route_traces.status_code, 200)
        self.assertEqual(len(route_traces.json()), len(stored_traces))

        decision_traces = self.client.get("/api/analyses/exec-db-1/traces?kind=decision")
        self.assertEqual(decision_traces.status_code, 200)
        self.assertTrue(all(item["kind"] == "decision" for item in decision_traces.json()))

        missing_traces = self.client.get("/api/analyses/missing/traces")
        self.assertEqual(missing_traces.status_code, 404)

    def test_mongo_client_is_lazy_and_closed_cleanly(self):
        from backend.config import database as mongo_repo

        self.assertIsNone(mongo_repo._client)
        mock_client = Mock()
        with (
            patch.dict(os.environ, {"MONGODB_URI": "mongodb://localhost:27017"}),
            patch("backend.config.database.MongoClient", return_value=mock_client) as client_cls,
        ):
            first = get_mongo_client()
            second = get_mongo_client()
            self.assertIs(first, mock_client)
            self.assertIs(second, mock_client)
            client_cls.assert_called_once()
            close_mongo_client()
            mock_client.close.assert_called_once()
            self.assertIsNone(mongo_repo._client)

    def test_retention_policy_sets_ttl_and_purges_only_expired_terminal_runs(self):
        now = datetime.now(UTC)
        old_approved = Analysis(
            id="expired-approved",
            owner_id=self.user.id,
            product="Old bottle",
            price_band="low",
            target_customer="students",
            regions=["North America"],
            status="approved",
            created_at=now - timedelta(days=100),
            trace=[TraceEvent(seq=1, kind="decision", stage="user_approved", summary="Done")],
        )
        old_running = Analysis(
            id="old-running",
            owner_id=self.user.id,
            product="Active bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
            created_at=now - timedelta(days=100),
        )
        fresh_approved = Analysis(
            id="fresh-approved",
            owner_id=self.user.id,
            product="Recent bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="approved",
            created_at=now - timedelta(days=5),
            trace=[TraceEvent(seq=1, kind="decision", stage="user_approved", summary="Done")],
        )

        for item in (old_approved, old_running, fresh_approved):
            save_analysis(self.db, item)
            enqueue_analysis_job(self.db, item.id)
            save_stream_event(self.db, item.id, "status_changed", {"status": item.status})

        counter_doc = self.db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one(
            {"_id": "fresh-approved"}
        )
        self.assertIsNotNone(counter_doc)
        self.assertIsInstance(counter_doc.get("expires_at"), datetime)
        ensure_indexes(self.db)
        self.assertIn(
            ([("expires_at", 1)], {"expireAfterSeconds": 0}),
            self.db[ANALYSIS_EVENT_COUNTERS_COLLECTION].indexes,
        )

        raw_fresh = self.db[ANALYSES_COLLECTION].find_one({"id": "fresh-approved"})
        self.assertIsNotNone(raw_fresh)
        self.assertIsInstance(raw_fresh.get("expires_at"), datetime)
        self.assertIsNotNone(load_analysis(self.db, "fresh-approved"))

        summary = purge_expired_analyses(self.db, retention_days=90)
        self.assertEqual(
            summary,
            {
                "analyses_deleted": 1,
                "traces_deleted": 1,
                "jobs_deleted": 1,
                "events_deleted": 1,
                "counters_deleted": 1,
            },
        )
        self.assertIsNone(load_analysis(self.db, "expired-approved"))
        self.assertEqual(load_traces(self.db, "expired-approved"), [])
        self.assertIsNone(
            self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": "expired-approved"})
        )
        self.assertEqual(
            list(self.db[ANALYSIS_EVENTS_COLLECTION].find({"analysis_id": "expired-approved"})),
            [],
        )
        self.assertIsNone(
            self.db[ANALYSIS_EVENT_COUNTERS_COLLECTION].find_one({"_id": "expired-approved"})
        )
        self.assertIsNotNone(load_analysis(self.db, "old-running"))
        self.assertIsNotNone(load_analysis(self.db, "fresh-approved"))

    def test_list_analysis_summaries_returns_total_count_across_pages(self):
        for i in range(3):
            save_analysis(
                self.db,
                Analysis(
                    id=f"page-total-{i}",
                    owner_id=self.user.id,
                    product=f"Bottle {i}",
                    price_band="mid-range",
                    target_customer="commuters",
                    regions=["North America"],
                    status="approved",
                ),
            )
        page = list_analysis_summaries_from_db(self.db, limit=1, owner_id=self.user.id)
        self.assertEqual(len(page.items), 1)
        self.assertTrue(page.has_more)
        self.assertEqual(page.total, 3)

        page2 = list_analysis_summaries_from_db(
            self.db,
            limit=1,
            cursor=page.next_cursor,
            owner_id=self.user.id,
        )
        self.assertEqual(len(page2.items), 1)
        self.assertEqual(page2.total, 3)

    def test_get_analysis_status_uses_status_projection_and_skips_traces(self):
        analysis = Analysis(
            id="status-only-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
            trace=[TraceEvent(seq=1, kind="plan", stage="research_plan", summary="Planned")],
        )
        save_analysis(self.db, analysis)

        with (
            patch.object(
                self.db[ANALYSES_COLLECTION],
                "find_one",
                wraps=self.db[ANALYSES_COLLECTION].find_one,
            ) as find_one_spy,
            patch.object(
                self.db[TRACES_COLLECTION],
                "find",
                wraps=self.db[TRACES_COLLECTION].find,
            ) as traces_find_spy,
        ):
            self.assertEqual(get_analysis_status(self.db, "status-only-1"), "running")
            self.assertIsNone(get_analysis_status(self.db, "does-not-exist"))

        self.assertEqual(
            find_one_spy.call_args_list[0].args,
            ({"id": "status-only-1"}, {"_id": 0, "status": 1}),
        )
        traces_find_spy.assert_not_called()

    @patch("backend.services.analysis_runner.run_analysis")
    def test_execute_analysis_is_cancelled_uses_lightweight_status_check(
        self,
        run_analysis_mock,
    ):
        analysis = Analysis(
            id="cancel-light-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, analysis)

        observed = []

        def fake_run(item, on_progress=None, should_cancel=None):
            observed.append(should_cancel())
            self.db[ANALYSES_COLLECTION].update_one(
                {"id": item.id},
                {"$set": {"status": "cancelled"}},
            )
            observed.append(should_cancel())
            return item

        run_analysis_mock.side_effect = fake_run

        with patch(
            "backend.services.analysis_runner.load_analysis", wraps=load_analysis
        ) as load_spy:
            execute_analysis(analysis.id, self.db, self.broker)

        self.assertEqual(observed, [False, True])
        # Once on initial load + once after cancellation return; never inside should_cancel().
        self.assertLessEqual(load_spy.call_count, 2)


if __name__ == "__main__":
    unittest.main()
