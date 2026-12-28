import unittest
from datetime import UTC, datetime, timedelta

from fastapi.testclient import TestClient
from backend.models import (
    SHARE_LINKS_COLLECTION,
    ensure_indexes,
    save_analysis,
)
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.shares import hash_share_token
from backend.models.schemas import AgentState, Analysis, Finding, MarketEntryPlan, RegionEntryPlan
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class ShareLinksTests(unittest.TestCase):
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

    def _seed_analysis(self, owner_id: str, analysis_id: str = "share-run-1") -> Analysis:
        analysis = Analysis(
            id=analysis_id,
            owner_id=owner_id,
            product="Smart Air Purifier",
            price_band="mid-range",
            target_customer="Urban renters",
            regions=["North America"],
            status="approved",
            approved_region="North America",
            agent_states={
                "North America": AgentState(
                    region="North America",
                    status="completed",
                    findings=[
                        Finding(
                            id="f-1",
                            region="North America",
                            topic="demand",
                            claim="Rising demand in urban apartments.",
                            evidence="Sample benchmark growth.",
                            source_url="https://example.com/report",
                            confidence="high",
                        )
                    ],
                )
            },
            report=MarketEntryPlan(
                executive_summary="Strong launch readiness in North America.",
                recommended_region="North America",
                region_plans=[
                    RegionEntryPlan(
                        region="North America",
                        rank=1,
                        overall_score=80.0,
                        recommendation="Launch via DTC.",
                    )
                ],
                markdown="## Summary",
            ),
        )
        save_analysis(self.db, analysis)
        return analysis

    def test_ensure_indexes_creates_share_links_indexes(self) -> None:
        ensure_indexes(self.db)
        keys = [spec for spec, _kwargs in self.db[SHARE_LINKS_COLLECTION].indexes]
        self.assertIn([("token_hash", 1)], keys)
        self.assertIn([("analysis_id", 1), ("owner_id", 1)], keys)
        self.assertIn([("expires_at", 1)], keys)

    def test_share_lifecycle_public_snapshot_isolation_and_expiry(self) -> None:
        alice = self._register("Alice Owner", "alice.share@example.com")
        bob = self._register("Bob Other", "bob.share@example.com")
        self._seed_analysis(alice["user"]["id"])

        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        # Create share link as Alice.
        created_res = self.client.post(
            "/api/v1/analyses/share-run-1/share",
            json={"expires_in_hours": 24},
            headers=alice_headers,
        )
        self.assertEqual(created_res.status_code, 201)
        created = created_res.json()
        raw_token = created["token"]
        share_id = created["id"]

        # Raw token must NOT be persisted in MongoDB.
        stored = self.db[SHARE_LINKS_COLLECTION].find_one(
            {"token_hash": hash_share_token(raw_token)}
        )
        self.assertIsNotNone(stored)
        self.assertNotIn("token", stored)

        # Public client (no auth) can view the snapshot without owner_id leakage.
        public_client = TestClient(app)
        snap_res = public_client.get(f"/api/v1/shared/{raw_token}")
        self.assertEqual(snap_res.status_code, 200)
        self.assertEqual(snap_res.headers.get("cache-control"), "no-store")
        snap = snap_res.json()
        self.assertEqual(snap["product"], "Smart Air Purifier")
        self.assertNotIn("owner_id", snap)

        # Bob cannot list or revoke Alice's share links.
        bob_list = self.client.get("/api/v1/analyses/share-run-1/shares", headers=bob_headers)
        self.assertEqual(bob_list.status_code, 403)
        bob_del = self.client.delete(
            f"/api/v1/analyses/share-run-1/shares/{share_id}",
            headers=bob_headers,
        )
        self.assertEqual(bob_del.status_code, 403)

        # Alice can list and revoke her share link.
        alice_list = self.client.get("/api/v1/analyses/share-run-1/shares", headers=alice_headers)
        self.assertEqual(alice_list.status_code, 200)
        self.assertEqual(len(alice_list.json()), 1)

        revoked = self.client.delete(
            f"/api/v1/analyses/share-run-1/shares/{share_id}",
            headers=alice_headers,
        )
        self.assertEqual(revoked.status_code, 200)
        self.assertEqual(public_client.get(f"/api/v1/shared/{raw_token}").status_code, 404)

        # Expired share tokens return 404 and are cleaned up.
        second = self.client.post(
            "/api/v1/analyses/share-run-1/share",
            json={"expires_in_hours": 1},
            headers=alice_headers,
        ).json()
        second_hash = hash_share_token(second["token"])
        doc = self.db[SHARE_LINKS_COLLECTION].find_one({"token_hash": second_hash})
        doc["expires_at"] = datetime.now(UTC) - timedelta(minutes=2)
        self.db[SHARE_LINKS_COLLECTION].replace_one({"token_hash": second_hash}, doc)

        self.assertEqual(public_client.get(f"/api/v1/shared/{second['token']}").status_code, 404)
        self.assertIsNone(self.db[SHARE_LINKS_COLLECTION].find_one({"token_hash": second_hash}))

    def test_deleting_analysis_cascades_share_links(self) -> None:
        alice = self._register("Alice Del", "alice.del@example.com")
        self._seed_analysis(alice["user"]["id"], analysis_id="del-share-1")
        headers = {"Authorization": f"Bearer {alice['token']}"}

        created = self.client.post(
            "/api/v1/analyses/del-share-1/share",
            json={"expires_in_hours": 24},
            headers=headers,
        ).json()
        del_res = self.client.delete("/api/v1/analyses/del-share-1", headers=headers)
        self.assertEqual(del_res.status_code, 200)
        self.assertEqual(
            self.client.get(f"/api/v1/shared/{created['token']}").status_code,
            404,
        )


if __name__ == "__main__":
    unittest.main()
