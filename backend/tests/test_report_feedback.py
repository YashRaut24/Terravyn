import unittest

from fastapi.testclient import TestClient
from backend.models import (
    REPORT_FEEDBACK_COLLECTION,
    ensure_indexes,
    save_analysis,
)
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.schemas import Analysis
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class ReportFeedbackQualityMetricsTests(unittest.TestCase):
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

    def test_ensure_indexes_creates_report_feedback_indexes(self) -> None:
        ensure_indexes(self.db)
        keys = [spec for spec, _kwargs in self.db[REPORT_FEEDBACK_COLLECTION].indexes]
        self.assertIn([("owner_id", 1), ("analysis_id", 1), ("target_key", 1)], keys)
        self.assertIn([("analysis_id", 1)], keys)
        self.assertIn([("owner_id", 1)], keys)

    def test_feedback_disputes_observability_rollup_isolation_and_cascade(self) -> None:
        alice = self._register("Alice FB", "alice.fb@example.com")
        bob = self._register("Bob FB", "bob.fb@example.com")
        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        run = Analysis(
            id="fb-run-1",
            owner_id=alice["user"]["id"],
            product="Smart Bottle",
            price_band="mid-range",
            target_customer="Commuters",
            regions=["North America"],
            status="approved",
        )
        save_analysis(self.db, run)

        # Save thumbs up + two claim disputes (inaccurate, stale).
        vote_res = self.client.put(
            "/api/v1/analyses/fb-run-1/feedback",
            json={"vote": "up"},
            headers=alice_headers,
        )
        self.assertEqual(vote_res.status_code, 200)
        self.assertEqual(vote_res.json()["report_vote"], "up")

        d1 = self.client.put(
            "/api/v1/analyses/fb-run-1/claims/dispute",
            json={"finding_id": "f-1", "reason": "inaccurate"},
            headers=alice_headers,
        )
        self.assertEqual(d1.status_code, 200)
        d2 = self.client.put(
            "/api/v1/analyses/fb-run-1/claims/dispute",
            json={"finding_id": "f-2", "reason": "stale"},
            headers=alice_headers,
        )
        self.assertEqual(d2.status_code, 200)
        self.assertEqual(len(d2.json()["claim_disputes"]), 2)

        # Observability reflects quality metrics for Alice only.
        obs_alice = self.client.get(
            "/api/v1/analyses/observability",
            headers=alice_headers,
        ).json()
        self.assertEqual(obs_alice["feedback_thumbs_up"], 1)
        self.assertEqual(obs_alice["feedback_thumbs_down"], 0)
        self.assertEqual(obs_alice["disputed_claims_count"], 2)
        self.assertEqual(obs_alice["disputed_inaccurate_count"], 1)
        self.assertEqual(obs_alice["disputed_stale_count"], 1)

        obs_bob = self.client.get(
            "/api/v1/analyses/observability",
            headers=bob_headers,
        ).json()
        self.assertEqual(obs_bob["feedback_thumbs_up"], 0)
        self.assertEqual(obs_bob["disputed_claims_count"], 0)

        # Bob cannot read or mutate Alice's feedback.
        self.assertEqual(
            self.client.get("/api/v1/analyses/fb-run-1/feedback", headers=bob_headers).status_code,
            403,
        )

        # Clearing a dispute removes it from counts.
        clr = self.client.put(
            "/api/v1/analyses/fb-run-1/claims/dispute",
            json={"finding_id": "f-1", "reason": "clear"},
            headers=alice_headers,
        )
        self.assertEqual(clr.status_code, 200)
        self.assertNotIn("f-1", clr.json()["claim_disputes"])

        # Deleting the analysis cascades feedback deletion.
        self.assertEqual(
            self.client.delete("/api/v1/analyses/fb-run-1", headers=alice_headers).status_code,
            200,
        )
        self.assertIsNone(
            self.db[REPORT_FEEDBACK_COLLECTION].find_one({"analysis_id": "fb-run-1"})
        )


if __name__ == "__main__":
    unittest.main()
