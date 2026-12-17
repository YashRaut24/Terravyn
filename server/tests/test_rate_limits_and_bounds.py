import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from pydantic import ValidationError

from server.db import save_analysis
from server.main import app
from server.rate_limit import SlidingWindowRateLimiter
from server.routes import AnalysisEventBroker
from server.schemas import (
    MAX_REGIONS_PER_ANALYSIS,
    AgentState,
    Analysis,
    CreateAnalysisRequest,
    Finding,
    RegionScore,
    TopicScore,
)
from server.scoring import TOPIC_WEIGHTS
from server.tests.test_analysis_routes import FakeDatabase, create_test_auth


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
            "RATE_LIMIT_WINDOW_SECONDS": "60",
            "RATE_LIMIT_CREATE_USER": "2",
            "RATE_LIMIT_CREATE_IP": "3",
        },
    )
    @patch("server.routes.run_analysis", side_effect=lambda analysis, on_progress=None: analysis)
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
            "RATE_LIMIT_WINDOW_SECONDS": "120",
            "RATE_LIMIT_WHATIF_USER": "1",
            "RATE_LIMIT_WHATIF_IP": "2",
        },
    )
    @patch("server.routes.simulate_what_if_pricing")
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


if __name__ == "__main__":
    unittest.main()
