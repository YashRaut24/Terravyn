import asyncio
import json
import os
import threading
import time
import unittest
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import Mock, patch

import httpx
from fastapi.testclient import TestClient
from backend.services.agent import run_analysis
from backend.models import (
    ANALYSIS_EVENTS_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    SEARCH_CACHE_COLLECTION,
    ensure_indexes,
    save_analysis,
)
from backend.models import load_analysis as real_load_analysis
from backend.main import app
from backend.services.job_queue import (
    AnalysisQueueWorker,
    claim_next_analysis_job,
    enqueue_analysis_job,
)
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.schemas import (
    AgentState,
    Analysis,
    Finding,
    RegionPlan,
    RegionScore,
    ResearchPlan,
    ResearchQuestion,
    TopicScore,
    TraceEvent,
)
from backend.services.scoring import TOPIC_WEIGHTS
from backend.tests.test_analysis_routes import (
    FakeDatabase,
    _parse_sse_frames,
    create_test_auth,
)
from backend.services.web_tools import (
    DEFAULT_WEB_SEARCH_MAX_RESULTS,
    SearchCache,
    WebSearchInput,
    clear_search_cache,
    search_cache_context,
    web_search,
)


def _completion(content: str | None = None) -> SimpleNamespace:
    message = SimpleNamespace(content=content, tool_calls=None)
    message.model_dump = Mock(return_value={"role": "assistant"})
    return SimpleNamespace(choices=[SimpleNamespace(message=message)])


class DistributedRuntimeTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker(db=self.db)
        app.state.database = self.db
        app.state.event_broker = self.broker
        app.state.rate_limiter = None
        self.user, self.headers, _ = create_test_auth(self.db)
        self.client = TestClient(app)
        self.client.headers.update(self.headers)
        clear_search_cache()

    def tearDown(self) -> None:
        clear_search_cache()
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    def test_ensure_indexes_configures_jobs_events_and_search_cache_indexes(self):
        ensure_indexes(self.db)

        jobs_indexes = self.db[ANALYSIS_JOBS_COLLECTION].indexes
        events_indexes = self.db[ANALYSIS_EVENTS_COLLECTION].indexes
        cache_indexes = self.db[SEARCH_CACHE_COLLECTION].indexes

        self.assertIn(([("analysis_id", 1)], {"unique": True}), jobs_indexes)
        self.assertIn(([("status", 1), ("available_at", 1)], {}), jobs_indexes)
        self.assertIn(([("lease_expires_at", 1)], {}), jobs_indexes)
        self.assertIn(
            ([("analysis_id", 1), ("event_seq", 1)], {"unique": True}),
            events_indexes,
        )
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), events_indexes)
        self.assertIn(([("cache_key", 1)], {"unique": True}), cache_indexes)
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), cache_indexes)

    @patch.dict(os.environ, {"SEARCH_API_KEY": "test-key"})
    @patch("backend.services.web_tools.httpx.post")
    def test_shared_search_cache_shares_results_across_separate_worker_instances(
        self,
        post_mock,
    ):
        post_mock.return_value = httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Shared Bottle Demand",
                        "content": "Growing demand across Europe.",
                        "url": "https://example.com/shared",
                    }
                ]
            },
            request=httpx.Request("POST", "https://api.tavily.com/search"),
        )

        # Worker process 1 populates shared cache inside its DB context.
        with search_cache_context(self.db):
            first = web_search(WebSearchInput(query="Western Europe bottle demand"))
            self.assertEqual(first["results"][0]["title"], "Shared Bottle Demand")

        # Worker process 2 has a completely empty local L1 SearchCache instance.
        worker2_cache = SearchCache(shared_db_getter=lambda: self.db)
        cached = worker2_cache.get(
            "western europe   bottle demand",
            DEFAULT_WEB_SEARCH_MAX_RESULTS,
        )
        self.assertIsNotNone(cached)
        self.assertEqual(cached[0]["title"], "Shared Bottle Demand")
        self.assertEqual(post_mock.call_count, 1)

    @patch.dict(os.environ, {"SSE_POLL_INTERVAL_SECONDS": "0.05"})
    def test_cross_worker_sse_receives_events_published_by_another_worker_instance(self):
        analysis = Analysis(
            id="cross-worker-sse-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, analysis)

        # HTTP SSE request connects to worker B (app.state.event_broker).
        # Background worker A uses a completely separate broker instance with no local subscribers.
        worker_a_broker = AnalysisEventBroker(db=self.db)

        def publish_from_other_worker() -> None:
            time.sleep(0.06)
            analysis.status = "running"
            save_analysis(self.db, analysis)
            worker_a_broker.publish(
                analysis.id,
                "region_started",
                {"id": analysis.id, "status": "running", "region": "North America"},
            )
            time.sleep(0.06)
            analysis.status = "awaiting_approval"
            save_analysis(self.db, analysis)
            worker_a_broker.publish(
                analysis.id,
                "report_completed",
                {"id": analysis.id, "status": "awaiting_approval"},
            )

        thread = threading.Thread(target=publish_from_other_worker, daemon=True)
        thread.start()

        with self.client.stream("GET", f"/api/analyses/{analysis.id}/stream") as response:
            self.assertEqual(response.status_code, 200)
            payload = "".join(response.iter_text())

        thread.join(timeout=2.0)
        frames = _parse_sse_frames(payload)
        self.assertEqual(
            [name for name, _ in frames],
            ["snapshot", "region_started", "report_completed", "done"],
        )
        self.assertEqual(frames[1][1]["region"], "North America")
        self.assertEqual(frames[3][1]["status"], "awaiting_approval")

    @patch.dict(os.environ, {"WORKER_MODE": "external"})
    @patch("backend.services.analysis_runner.run_analysis")
    def test_external_worker_mode_enqueues_durable_job_claimed_exclusively_by_one_worker(
        self,
        run_analysis_mock,
    ):
        def finish_analysis(analysis: Analysis, on_progress=None) -> Analysis:
            analysis.status = "awaiting_approval"
            return analysis

        run_analysis_mock.side_effect = finish_analysis

        created = self.client.post(
            "/api/analyses",
            json={
                "product": "Reusable bottle",
                "price_band": "mid-range",
                "target_customer": "commuters",
                "regions": ["North America"],
            },
        )
        self.assertEqual(created.status_code, 201)
        analysis_id = created.json()["id"]
        run_analysis_mock.assert_not_called()

        stored_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": analysis_id})
        self.assertIsNotNone(stored_job)
        self.assertEqual(stored_job["status"], "queued")

        worker1 = AnalysisQueueWorker(
            self.db,
            lambda target_id: execute_analysis(target_id, self.db, self.broker).status,
            worker_id="worker-1",
        )
        worker2 = AnalysisQueueWorker(
            self.db,
            lambda target_id: execute_analysis(target_id, self.db, self.broker).status,
            worker_id="worker-2",
        )

        self.assertTrue(worker1.run_once())
        self.assertFalse(worker2.run_once())
        run_analysis_mock.assert_called_once()

        completed_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": analysis_id})
        self.assertEqual(completed_job["status"], "completed")

    def test_expired_worker_lease_allows_standby_worker_to_reclaim_job(self):
        analysis = Analysis(
            id="expired-lease-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
        )
        save_analysis(self.db, analysis)
        enqueue_analysis_job(self.db, analysis.id, max_attempts=3)

        first_claim = claim_next_analysis_job(self.db, "dead-worker", lease_seconds=60)
        self.assertIsNotNone(first_claim)
        self.assertEqual(first_claim["attempt"], 1)

        # Active lease prevents duplicate claim by live worker.
        self.assertIsNone(claim_next_analysis_job(self.db, "live-worker", lease_seconds=60))

        # Expire the dead worker's lease.
        expired_doc = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": analysis.id})
        expired_doc["lease_expires_at"] = datetime.now(UTC) - timedelta(seconds=5)
        self.db[ANALYSIS_JOBS_COLLECTION].replace_one(
            {"analysis_id": analysis.id},
            expired_doc,
        )

        reclaimed = claim_next_analysis_job(self.db, "live-worker", lease_seconds=60)
        self.assertIsNotNone(reclaimed)
        self.assertEqual(reclaimed["worker_id"], "live-worker")
        self.assertEqual(reclaimed["attempt"], 2)

    @patch.dict(os.environ, {"GROQ_API_KEY": "test-key", "GROQ_MODEL": "test-model"})
    @patch("backend.services.agent.write_plan")
    @patch("backend.services.agent.score_region")
    @patch("backend.services.agent.create_default_router")
    @patch("backend.services.agent.Groq")
    def test_run_analysis_resumes_from_saved_plan_and_region_checkpoint(
        self,
        groq_factory,
        router_factory,
        score_region_mock,
        write_plan_mock,
    ):
        plan = ResearchPlan(
            regions=[
                RegionPlan(
                    region="North America",
                    questions=[
                        ResearchQuestion(topic=topic, question=f"NA {topic}")
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                ),
                RegionPlan(
                    region="Western Europe",
                    questions=[
                        ResearchQuestion(topic=topic, question=f"EU {topic}")
                        for topic in ("demand", "competitors", "regulations", "distribution")
                    ],
                ),
            ]
        )
        na_finding = Finding(
            id="f-na-1",
            region="North America",
            topic="demand",
            claim="NA demand is strong.",
            evidence="NA report",
            confidence="high",
        )
        eu_demand = Finding(
            id="f-eu-1",
            region="Western Europe",
            topic="demand",
            claim="EU demand is growing.",
            evidence="EU survey",
            confidence="high",
        )
        eu_comp = Finding(
            id="f-eu-2",
            region="Western Europe",
            topic="competitors",
            claim="EU competitors are fragmented.",
            evidence="EU directory",
            confidence="high",
        )
        na_score = RegionScore(
            region="North America",
            overall_score=80.0,
            summary="NA summary",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=80.0,
                    weight=weight,
                    weighted_score=round(80.0 * weight, 2),
                    rationale=f"NA {topic}",
                    finding_ids=["f-na-1"],
                )
                for topic, weight in TOPIC_WEIGHTS.items()
            },
            cited_finding_ids=["f-na-1"],
        )

        # Simulate an interrupted run where NA completed & scored, and EU stopped at index 2.
        interrupted = Analysis(
            id="resume-checkpoint-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America", "Western Europe"],
            status="running",
            plan=plan,
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[na_finding],
                    questions=plan.regions[0].questions,
                    current_question_index=3,
                ),
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="researching",
                    findings=[eu_demand, eu_comp],
                    questions=plan.regions[1].questions,
                    current_question_index=2,
                ),
            },
            region_scores={"North America": na_score},
            trace=[
                TraceEvent(
                    seq=1,
                    kind="plan",
                    stage="research_plan",
                    summary="Planned 8 questions.",
                )
            ],
        )

        llm_calls: list[str] = []

        def fake_create(**kwargs):
            prompt = kwargs["messages"][-1]["content"]
            llm_calls.append(prompt)
            topic = next(
                line.split("Topic: ", 1)[1].strip()
                for line in prompt.splitlines()
                if line.startswith("Topic: ")
            )
            return _completion(
                json.dumps(
                    {
                        "claim": f"EU {topic} claim",
                        "evidence": f"EU {topic} evidence",
                        "source_url": f"https://example.com/{topic}",
                        "confidence": "high",
                        "open_gaps": [],
                    }
                )
            )

        groq_factory.return_value.chat.completions.create.side_effect = fake_create
        router_factory.return_value.list_tools.return_value = []
        score_region_mock.return_value = RegionScore(
            region="Western Europe",
            overall_score=85.0,
            summary="EU summary",
            topic_scores={
                topic: TopicScore(
                    topic=topic,
                    score=85.0,
                    weight=weight,
                    weighted_score=round(85.0 * weight, 2),
                    rationale=f"EU {topic}",
                    finding_ids=["f-eu-1"],
                )
                for topic, weight in TOPIC_WEIGHTS.items()
            },
            cited_finding_ids=["f-eu-1"],
        )
        from backend.models.schemas import MarketEntryPlan, RegionEntryPlan

        write_plan_mock.return_value = MarketEntryPlan(
            executive_summary="EU leads slightly.",
            recommended_region="Western Europe",
            key_claims=[],
            region_plans=[
                RegionEntryPlan(
                    region="Western Europe",
                    rank=1,
                    overall_score=85.0,
                    recommendation="Start in Western Europe.",
                ),
                RegionEntryPlan(
                    region="North America",
                    rank=2,
                    overall_score=80.0,
                    recommendation="Follow in North America.",
                ),
            ],
            markdown="# Report",
        )

        resumed = run_analysis(interrupted)

        self.assertEqual(resumed.status, "awaiting_approval")
        # Planner LLM was NOT called again, and only the 2 remaining EU topics ran!
        self.assertEqual(len(llm_calls), 2)
        self.assertIn("Topic: regulations", llm_calls[0])
        self.assertIn("Topic: distribution", llm_calls[1])
        # Only Western Europe needed scoring (North America score was preserved).
        score_region_mock.assert_called_once()
        self.assertEqual(score_region_mock.call_args.args[1].region, "Western Europe")
        self.assertEqual(len(resumed.agent_states["Western Europe"].findings), 4)
        self.assertTrue(any(event.stage == "analysis_resumed" for event in resumed.trace))
        self.assertTrue(any(event.stage == "region_resumed" for event in resumed.trace))
        # Existing trace seq=1 was preserved and subsequent events strictly increase.
        self.assertEqual(
            [event.seq for event in resumed.trace],
            list(range(1, len(resumed.trace) + 1)),
        )

    @patch.dict(os.environ, {"SSE_POLL_INTERVAL_SECONDS": "0.05"})
    def test_stream_analysis_offloads_slow_db_polls_without_blocking_event_loop(self):
        analysis = Analysis(
            id="nonblocking-sse-1",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, analysis)
        calls = {"count": 0}

        def slow_load_analysis(db, analysis_id):
            calls["count"] += 1
            time.sleep(0.20)
            if calls["count"] >= 4:
                current = real_load_analysis(db, analysis_id)
                if current is not None and current.status == "pending":
                    current.status = "awaiting_approval"
                    save_analysis(db, current)
                    return current
            return real_load_analysis(db, analysis_id)

        async def run_concurrent() -> tuple[float, float, list[tuple[str, dict[str, object]]]]:
            started = time.monotonic()
            ticker_finished_at = 0.0
            stream_finished_at = 0.0
            frames: list[tuple[str, dict[str, object]]] = []

            async def ticker() -> None:
                nonlocal ticker_finished_at
                for _ in range(6):
                    await asyncio.sleep(0.02)
                ticker_finished_at = time.monotonic() - started

            async def read_stream() -> None:
                nonlocal stream_finished_at, frames
                transport = httpx.ASGITransport(app=app)
                async with httpx.AsyncClient(
                    transport=transport,
                    base_url="http://testserver",
                ) as async_client:
                    async with async_client.stream(
                        "GET",
                        f"/api/analyses/{analysis.id}/stream",
                        headers=self.headers,
                    ) as response:
                        self.assertEqual(response.status_code, 200)
                        body = (await response.aread()).decode("utf-8")
                frames = _parse_sse_frames(body)
                stream_finished_at = time.monotonic() - started

            with (
                patch("backend.models.events.load_analysis", side_effect=slow_load_analysis),
                patch("backend.middleware.dependencies.load_analysis", side_effect=slow_load_analysis),
            ):
                await asyncio.gather(read_stream(), ticker())
            return ticker_finished_at, stream_finished_at, frames

        ticker_elapsed, stream_elapsed, frames = asyncio.run(run_concurrent())
        self.assertGreaterEqual(calls["count"], 4)
        self.assertLess(ticker_elapsed, 0.35)
        self.assertLess(ticker_elapsed, stream_elapsed)
        self.assertEqual(frames[-1][0], "done")


if __name__ == "__main__":
    unittest.main()
