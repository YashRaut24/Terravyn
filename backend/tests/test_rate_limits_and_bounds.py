import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError
from backend.models import RATE_LIMITS_COLLECTION, ensure_indexes, save_analysis
from backend.main import app
from backend.middleware.rate_limit import (
    MongoSlidingWindowRateLimiter,
    SlidingWindowRateLimiter,
    get_client_ip,
)
from backend.services import AnalysisEventBroker
from backend.models.schemas import (
    MAX_REGIONS_PER_ANALYSIS,
    AgentState,
    Analysis,
    CreateAnalysisRequest,
    Finding,
    RegionScore,
    TopicScore,
)
from backend.services.scoring import TOPIC_WEIGHTS
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


class RateLimitsAndBoundsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        self.now = 1000.0
        self.limiter = SlidingWindowRateLimiter(clock=lambda: self.now)
        app.state.database = self.db
        app.state.event_broker = self.broker
        app.state.rate_limiter = self.limiter
        self.user1, self.headers1, _ = create_test_auth(
            self.db,
            name="User One",
            email="user1@terravyn.dev",
        )
        self.user2, self.headers2, _ = create_test_auth(
            self.db,
            name="User Two",
            email="user2@terravyn.dev",
        )
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    def test_create_analysis_request_enforces_max_regions_and_field_lengths(self):
        five_regions = [f"Region {i}" for i in range(1, MAX_REGIONS_PER_ANALYSIS + 1)]
        valid = CreateAnalysisRequest(
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=five_regions,
        )
        self.assertEqual(len(valid.regions), MAX_REGIONS_PER_ANALYSIS)

        too_many = [f"Region {i}" for i in range(1, MAX_REGIONS_PER_ANALYSIS + 2)]
        with self.assertRaises(ValidationError):
            CreateAnalysisRequest(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=too_many,
            )

        with self.assertRaises(ValidationError):
            CreateAnalysisRequest(
                product="p" * 201,
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )

        with self.assertRaises(ValidationError):
            CreateAnalysisRequest(
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["r" * 81],
            )

        response = self.client.post(
            "/api/analyses",
            headers=self.headers1,
            json={
                "product": "Reusable bottle",
                "price_band": "mid-range",
                "target_customer": "commuters",
                "regions": too_many,
            },
        )
        self.assertEqual(response.status_code, 422)

    @patch.dict(
        os.environ,
        {
            "TRUST_PROXY_HEADERS": "true",
            "RATE_LIMIT_WINDOW_SECONDS": "60",
            "RATE_LIMIT_CREATE_USER": "2",
            "RATE_LIMIT_CREATE_IP": "3",
        },
    )
    @patch(
        "backend.services.analysis_runner.run_analysis",
        side_effect=lambda analysis, on_progress=None: analysis,
    )
    def test_create_analysis_rate_limits_per_user_and_per_ip_with_window_reset(
        self,
        _run_analysis_mock,
    ):
        payload = {
            "product": "Reusable bottle",
            "price_band": "mid-range",
            "target_customer": "commuters",
            "regions": ["North America"],
        }

        for _ in range(2):
            ok = self.client.post(
                "/api/analyses",
                headers={**self.headers1, "X-Forwarded-For": "203.0.113.10"},
                json=payload,
            )
            self.assertEqual(ok.status_code, 201)

        # User 1 hits per-user limit (2), even if calling from a different IP.
        user_limited = self.client.post(
            "/api/analyses",
            headers={**self.headers1, "X-Forwarded-For": "203.0.113.99"},
            json=payload,
        )
        self.assertEqual(user_limited.status_code, 429)
        self.assertIn("Retry-After", user_limited.headers)

        # User 2 from the first IP still succeeds once (IP count becomes 3).
        user2_ok = self.client.post(
            "/api/analyses",
            headers={**self.headers2, "X-Forwarded-For": "203.0.113.10"},
            json=payload,
        )
        self.assertEqual(user2_ok.status_code, 201)

        # Next request from IP 203.0.113.10 hits per-IP limit (3).
        ip_limited = self.client.post(
            "/api/analyses",
            headers={**self.headers2, "X-Forwarded-For": "203.0.113.10"},
            json=payload,
        )
        self.assertEqual(ip_limited.status_code, 429)
        self.assertIn("Retry-After", ip_limited.headers)

        # Advance monotonic clock past the 60s window; requests succeed again.
        self.now += 61.0
        recovered = self.client.post(
            "/api/analyses",
            headers={**self.headers1, "X-Forwarded-For": "203.0.113.10"},
            json=payload,
        )
        self.assertEqual(recovered.status_code, 201)

    @patch.dict(
        os.environ,
        {
            "TRUST_PROXY_HEADERS": "true",
            "RATE_LIMIT_WINDOW_SECONDS": "120",
            "RATE_LIMIT_WHATIF_USER": "1",
            "RATE_LIMIT_WHATIF_IP": "2",
        },
    )
    @patch("backend.controllers.analysis_controller.simulate_what_if_pricing")
    def test_what_if_rate_limits_per_user_and_per_ip(self, simulate_mock):
        finding = Finding(
            id="f-1",
            region="North America",
            topic="demand",
            claim="Demand holds",
            evidence="Survey",
            confidence="high",
        )
        for analysis_id, owner_id in (("a-u1", self.user1.id), ("a-u2", self.user2.id)):
            save_analysis(
                self.db,
                Analysis(
                    id=analysis_id,
                    owner_id=owner_id,
                    product="Bottle",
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
                    region_scores={
                        "North America": RegionScore(
                            region="North America",
                            overall_score=75.0,
                            summary="Baseline",
                            topic_scores={
                                topic: TopicScore(
                                    topic=topic,
                                    score=75.0,
                                    weight=weight,
                                    weighted_score=round(75.0 * weight, 2),
                                    rationale="Baseline",
                                    finding_ids=["f-1"],
                                )
                                for topic, weight in TOPIC_WEIGHTS.items()
                            },
                            cited_finding_ids=["f-1"],
                        )
                    },
                ),
            )

        simulate_mock.side_effect = lambda analysis, price_band, **_kwargs: (
            {
                "analysis_id": analysis.id,
                "baseline_price_band": analysis.price_band,
                "what_if_price_band": price_band,
                "regions": [],
                "comparison": {
                    "regions": [
                        {
                            "region": "North America",
                            "rank": 1,
                            "status": "completed",
                            "overall_score": 75.0,
                            "topic_scores": {topic: 75.0 for topic in TOPIC_WEIGHTS},
                            "finding_count": 1,
                            "open_gap_count": 0,
                        }
                    ],
                    "recommended_region": "North America",
                    "runner_up_region": None,
                    "score_spread": 0.0,
                    "leader_margin": 0.0,
                    "topic_leaders": {
                        topic: {
                            "topic": topic,
                            "leader_region": "North America",
                            "top_score": 75.0,
                            "runner_up_region": None,
                            "margin": 0.0,
                        }
                        for topic in TOPIC_WEIGHTS
                    },
                    "markdown_table": "| Region | Score |",
                },
            },
            analysis,
        )

        first = self.client.post(
            "/api/analyses/a-u1/what-if",
            headers={**self.headers1, "X-Forwarded-For": "198.51.100.5"},
            json={"price_band": "premium"},
        )
        self.assertEqual(first.status_code, 200)

        second_same_user = self.client.post(
            "/api/analyses/a-u1/what-if",
            headers={**self.headers1, "X-Forwarded-For": "198.51.100.6"},
            json={"price_band": "low"},
        )
        self.assertEqual(second_same_user.status_code, 429)
        self.assertIn("Retry-After", second_same_user.headers)

        second_user_same_ip = self.client.post(
            "/api/analyses/a-u2/what-if",
            headers={**self.headers2, "X-Forwarded-For": "198.51.100.5"},
            json={"price_band": "premium"},
        )
        self.assertEqual(second_user_same_ip.status_code, 200)

    def test_in_memory_rate_limiter_evicts_expired_buckets_periodically(self):
        clock = [100.0]
        limiter = SlidingWindowRateLimiter(clock=lambda: clock[0], evict_every=2)
        allowed, _ = limiter.check_and_consume([("old-key", 5)], window_seconds=10)
        self.assertTrue(allowed)
        self.assertIn("old-key", limiter._buckets)

        clock[0] = 120.0
        allowed2, _ = limiter.check_and_consume([("new-key", 5)], window_seconds=10)
        self.assertTrue(allowed2)
        # Periodic eviction removes expired 'old-key' automatically.
        self.assertNotIn("old-key", limiter._buckets)
        self.assertNotIn("old-key", limiter._bucket_windows)
        self.assertIn("new-key", limiter._buckets)

        clock[0] = 140.0
        self.assertEqual(limiter.evict_expired(), 1)
        self.assertEqual(len(limiter._buckets), 0)

    def test_get_client_ip_ignores_proxy_headers_unless_trusted(self):
        fake_request = type(
            "Req",
            (),
            {
                "headers": {
                    "x-forwarded-for": "203.0.113.99, 10.0.0.1",
                    "x-real-ip": "203.0.113.88",
                },
                "client": type("Client", (), {"host": "127.0.0.1"})(),
            },
        )()

        with patch.dict(os.environ, {"TRUST_PROXY_HEADERS": "false"}, clear=False):
            self.assertEqual(get_client_ip(fake_request), "127.0.0.1")

        with patch.dict(os.environ, {"TRUST_PROXY_HEADERS": "true"}, clear=False):
            self.assertEqual(get_client_ip(fake_request), "203.0.113.99")

    def test_mongo_rate_limiter_shares_counters_across_replicas_and_sets_ttl(self):
        ensure_indexes(self.db)
        rl_indexes = self.db[RATE_LIMITS_COLLECTION].indexes
        self.assertIn(([("bucket_key", 1)], {"unique": True}), rl_indexes)
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), rl_indexes)

        clock = [1_700_000_040.0]  # Exact start of a 60s window slot
        replica_a = MongoSlidingWindowRateLimiter(self.db, clock=lambda: clock[0])
        replica_b = MongoSlidingWindowRateLimiter(self.db, clock=lambda: clock[0])

        ok1, _ = replica_a.check_and_consume([("ip:login:1.2.3.4", 2)], 60)
        ok2, _ = replica_b.check_and_consume([("ip:login:1.2.3.4", 2)], 60)
        blocked, retry_after = replica_a.check_and_consume([("ip:login:1.2.3.4", 2)], 60)

        self.assertTrue(ok1)
        self.assertTrue(ok2)
        self.assertFalse(blocked)
        self.assertGreaterEqual(retry_after or 0, 1)

        # Stored bucket includes UTC expires_at for MongoDB TTL cleanup.
        stored = self.db[RATE_LIMITS_COLLECTION].find_one({})
        self.assertIsNotNone(stored)
        self.assertIn("expires_at", stored)

        # After sliding past the next window (2 full windows), requests are allowed again.
        clock[0] += 120.0
        recovered, _ = replica_b.check_and_consume([("ip:login:1.2.3.4", 2)], 60)
        self.assertTrue(recovered)


if __name__ == "__main__":
    unittest.main()
