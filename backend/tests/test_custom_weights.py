import unittest

from fastapi.testclient import TestClient
from backend.models import save_analysis
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.schemas import AgentState, Analysis, RegionScore, TopicScore
from backend.services.scoring import calculate_weighted_score
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


def _topic_score(topic: str, score: float, weight: float) -> TopicScore:
    return TopicScore(
        topic=topic,  # type: ignore[arg-type]
        score=score,
        weight=weight,
        weighted_score=round(score * weight, 2),
        rationale=f"Evidence rationale for {topic}.",
        finding_ids=[],
    )


class CustomScoringWeightsTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        self.limiter = SlidingWindowRateLimiter()
        app.state.database = self.db
        app.state.event_broker = self.broker
        app.state.rate_limiter = self.limiter
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    def _register(self, name: str, email: str) -> dict:
        res = self.client.post(
            "/api/v1/auth/register",
            json={"name": name, "email": email, "password": "SecretPass123!"},
        )
        self.assertEqual(res.status_code, 201)
        return res.json()

    def test_calculate_weighted_score_supports_custom_normalized_weights(self) -> None:
        scores = {
            "demand": 90.0,
            "competitors": 50.0,
            "regulations": 20.0,
            "distribution": 60.0,
        }
        # Regulatory-heavy preset: 20/15/50/15
        result = calculate_weighted_score(
            scores,
            weights={
                "demand": 20,
                "competitors": 15,
                "regulations": 50,
                "distribution": 15,
            },
        )
        self.assertAlmostEqual(result, 44.5, places=2)

    def test_patch_weights_reranks_regions_and_enforces_owner_isolation(self) -> None:
        alice = self._register("Alice Weight", "alice.weights@example.com")
        bob = self._register("Bob Other", "bob.weights@example.com")

        analysis = Analysis(
            id="weights-run-1",
            owner_id=alice["user"]["id"],
            product="Fintech Card",
            price_band="enterprise",
            target_customer="SMBs",
            regions=["North America", "Western Europe"],
            status="awaiting_approval",
            agent_states={
                "North America": AgentState(region="North America", status="completed"),
                "Western Europe": AgentState(region="Western Europe", status="completed"),
            },
            region_scores={
                "North America": RegionScore(
                    region="North America",
                    overall_score=74.5,
                    summary="High demand, weak regulatory readiness.",
                    topic_scores={
                        "demand": _topic_score("demand", 90, 0.35),
                        "competitors": _topic_score("competitors", 80, 0.25),
                        "regulations": _topic_score("regulations", 35, 0.20),
                        "distribution": _topic_score("distribution", 80, 0.20),
                    },
                ),
                "Western Europe": RegionScore(
                    region="Western Europe",
                    overall_score=71.0,
                    summary="Strong regulations, lower demand.",
                    topic_scores={
                        "demand": _topic_score("demand", 60, 0.35),
                        "competitors": _topic_score("competitors", 60, 0.25),
                        "regulations": _topic_score("regulations", 95, 0.20),
                        "distribution": _topic_score("distribution", 80, 0.20),
                    },
                ),
            },
        )
        save_analysis(self.db, analysis)

        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        # Bob cannot modify Alice's weights.
        forbidden = self.client.patch(
            "/api/v1/analyses/weights-run-1/weights",
            json={
                "weights": {
                    "demand": 0.2,
                    "competitors": 0.15,
                    "regulations": 0.5,
                    "distribution": 0.15,
                }
            },
            headers=bob_headers,
        )
        self.assertEqual(forbidden.status_code, 403)

        # All-zero weights rejected with 422.
        invalid = self.client.patch(
            "/api/v1/analyses/weights-run-1/weights",
            json={
                "weights": {
                    "demand": 0,
                    "competitors": 0,
                    "regulations": 0,
                    "distribution": 0,
                }
            },
            headers=alice_headers,
        )
        self.assertEqual(invalid.status_code, 422)

        # Regulatory-heavy weights flip the winner to Western Europe!
        updated_res = self.client.patch(
            "/api/v1/analyses/weights-run-1/weights",
            json={
                "weights": {
                    "demand": 20,
                    "competitors": 15,
                    "regulations": 50,
                    "distribution": 15,
                }
            },
            headers=alice_headers,
        )
        self.assertEqual(updated_res.status_code, 200)
        updated = updated_res.json()
        self.assertEqual(updated["comparison"]["recommended_region"], "Western Europe")
        self.assertEqual(updated["comparison"]["regions"][0]["region"], "Western Europe")
        self.assertGreater(
            updated["region_scores"]["Western Europe"]["overall_score"],
            updated["region_scores"]["North America"]["overall_score"],
        )


if __name__ == "__main__":
    unittest.main()
