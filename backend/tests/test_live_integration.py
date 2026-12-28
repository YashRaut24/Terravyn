import os
import unittest
from uuid import uuid4

from pymongo import MongoClient
from backend.services.agent import run_analysis
from backend.models import (
    ANALYSES_COLLECTION,
    ANALYSIS_EVENTS_COLLECTION,
    ANALYSIS_JOBS_COLLECTION,
    SEARCH_CACHE_COLLECTION,
    TRACES_COLLECTION,
    delete_analysis_from_db,
    ensure_indexes,
    get_observability_summary_from_db,
    list_analysis_summaries_from_db,
    load_analysis,
    save_analysis,
    save_trace_event,
)
from backend.services.fetch_tools import FetchPageInput, fetch_page
from backend.services.job_queue import (
    claim_next_analysis_job,
    complete_job,
    enqueue_analysis_job,
)
from backend.models.schemas import Analysis, TraceEvent, UsageMetrics
from backend.services.web_tools import (
    SearchCache,
    WebSearchInput,
    clear_search_cache,
    search_cache_context,
    web_search,
)


def _truthy(name: str) -> bool:
    return os.getenv(name, "").strip().lower() in {"1", "true", "yes", "on"}


def _live_mongo_uri() -> str:
    return (os.getenv("LIVE_MONGODB_URI") or os.getenv("MONGODB_URI") or "").strip()


def _live_mongo_enabled() -> bool:
    return (_truthy("RUN_LIVE_MONGODB_TESTS") or _truthy("RUN_LIVE_TESTS")) and bool(
        _live_mongo_uri()
    )


def _live_tavily_enabled() -> bool:
    return _truthy("RUN_LIVE_TESTS") and bool(os.getenv("SEARCH_API_KEY", "").strip())


def _live_groq_enabled() -> bool:
    return (
        _truthy("RUN_LIVE_TESTS")
        and bool(os.getenv("GROQ_API_KEY", "").strip())
        and bool(os.getenv("GROQ_MODEL", "").strip())
    )


@unittest.skipUnless(
    _live_mongo_enabled(),
    "Set RUN_LIVE_MONGODB_TESTS=true (or RUN_LIVE_TESTS=true) with LIVE_MONGODB_URI/MONGODB_URI to run live MongoDB integration tests.",
)
class LiveMongoIntegrationTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        cls.client = MongoClient(_live_mongo_uri(), serverSelectionTimeoutMS=5000)
        cls.client.admin.command("ping")
        cls.db_name = f"terravyn_live_test_{uuid4().hex[:12]}"
        cls.db = cls.client[cls.db_name]
        ensure_indexes(cls.db)

    @classmethod
    def tearDownClass(cls) -> None:
        if hasattr(cls, "client"):
            if hasattr(cls, "db_name"):
                cls.client.drop_database(cls.db_name)
            cls.client.close()

    def test_live_mongodb_persistence_indexes_queue_cache_and_delete(self) -> None:
        index_names = {
            name: set(self.db[name].index_information().keys())
            for name in (
                ANALYSES_COLLECTION,
                TRACES_COLLECTION,
                ANALYSIS_JOBS_COLLECTION,
                ANALYSIS_EVENTS_COLLECTION,
                SEARCH_CACHE_COLLECTION,
            )
        }
        self.assertIn("expires_at_ttl", index_names[ANALYSES_COLLECTION])
        self.assertIn("search_cache_expires_ttl", index_names[SEARCH_CACHE_COLLECTION])

        analysis = Analysis(
            id=f"live-{uuid4().hex[:8]}",
            owner_id="live-user-1",
            product="Live Solar Bottle",
            price_band="mid-range",
            target_customer="Hikers",
            regions=["North America"],
            status="awaiting_approval",
            metrics=UsageMetrics(
                llm_calls=3,
                prompt_tokens=300,
                completion_tokens=150,
                total_tokens=450,
                estimated_cost_usd=0.000296,
                total_duration_ms=420.5,
            ),
        )
        save_analysis(self.db, analysis)
        save_trace_event(
            self.db,
            analysis.id,
            TraceEvent(
                seq=1,
                kind="plan",
                stage="research_plan",
                summary="Live MongoDB trace event.",
            ),
        )

        loaded = load_analysis(self.db, analysis.id)
        self.assertIsNotNone(loaded)
        self.assertEqual(loaded.product, "Live Solar Bottle")
        self.assertEqual(len(loaded.trace), 1)
        self.assertEqual(loaded.metrics.total_tokens, 450)

        page = list_analysis_summaries_from_db(self.db, owner_id="live-user-1")
        self.assertEqual(len(page.items), 1)
        self.assertEqual(page.items[0].total_tokens, 450)

        obs = get_observability_summary_from_db(self.db, owner_id="live-user-1")
        self.assertEqual(obs.total_analyses, 1)
        self.assertEqual(obs.total_tokens, 450)

        enqueue_analysis_job(self.db, analysis.id)
        claimed_a = claim_next_analysis_job(self.db, "worker-a")
        claimed_b = claim_next_analysis_job(self.db, "worker-b")
        self.assertIsNotNone(claimed_a)
        self.assertIsNone(claimed_b)
        complete_job(self.db, analysis.id, "worker-a")

        cache_writer = SearchCache(shared_db_getter=lambda: self.db)
        cache_reader = SearchCache(shared_db_getter=lambda: self.db)
        cache_writer.set(
            "solar bottle market",
            2,
            [{"title": "Report", "snippet": "Growing 12%", "url": "https://example.com"}],
        )
        shared_hit = cache_reader.get("solar bottle market", 2)
        self.assertIsNotNone(shared_hit)
        self.assertEqual(shared_hit[0]["title"], "Report")

        deleted = delete_analysis_from_db(self.db, analysis.id)
        self.assertTrue(deleted)
        self.assertIsNone(load_analysis(self.db, analysis.id))


@unittest.skipUnless(
    _live_tavily_enabled(),
    "Set RUN_LIVE_TESTS=true and SEARCH_API_KEY to run live Tavily integration tests.",
)
class LiveTavilyIntegrationTests(unittest.TestCase):
    def test_live_tavily_web_search_and_cache(self) -> None:
        clear_search_cache()
        first = web_search(
            WebSearchInput(
                query="reusable insulated water bottle market size North America",
                max_results=2,
            )
        )
        results = first.get("results", [])
        self.assertGreaterEqual(len(results), 1)
        self.assertTrue(results[0]["url"].startswith("http"))

        second = web_search(
            WebSearchInput(
                query="reusable insulated water bottle market size North America",
                max_results=2,
            )
        )
        self.assertEqual(second["results"], results)

        fetched = fetch_page(FetchPageInput(url=results[0]["url"]))
        self.assertIn("content", fetched)


@unittest.skipUnless(
    _live_groq_enabled(),
    "Set RUN_LIVE_TESTS=true, GROQ_API_KEY, and GROQ_MODEL to run live Groq integration tests.",
)
class LiveGroqEndToEndTests(unittest.TestCase):
    def test_live_end_to_end_single_region_run_records_metrics_and_report(self) -> None:
        analysis = Analysis(
            id=f"live-e2e-{uuid4().hex[:8]}",
            product="Insulated stainless steel water bottle",
            price_band="mid-range",
            target_customer="Urban gym commuters",
            regions=["North America"],
        )
        if _live_mongo_enabled():
            client = MongoClient(_live_mongo_uri(), serverSelectionTimeoutMS=5000)
            db_name = f"terravyn_live_e2e_{uuid4().hex[:10]}"
            db = client[db_name]
            try:
                ensure_indexes(db)
                with search_cache_context(db):
                    run_analysis(analysis)
                save_analysis(db, analysis)
                reloaded = load_analysis(db, analysis.id)
                self.assertIsNotNone(reloaded)
                self.assertEqual(reloaded.status, "awaiting_approval")
            finally:
                client.drop_database(db_name)
                client.close()
        else:
            run_analysis(analysis)

        self.assertEqual(analysis.status, "awaiting_approval")
        self.assertIsNotNone(analysis.report)
        self.assertGreater(analysis.metrics.llm_calls, 0)
        self.assertGreater(analysis.metrics.total_tokens, 0)
        self.assertGreater(analysis.metrics.estimated_cost_usd, 0.0)
        self.assertGreater(analysis.metrics.total_duration_ms, 0.0)


if __name__ == "__main__":
    unittest.main()
