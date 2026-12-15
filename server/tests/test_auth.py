from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.auth import hash_session_token
from server.db import SESSIONS_COLLECTION, USERS_COLLECTION, ensure_indexes, save_analysis
from server.main import app
from server.routes import AnalysisEventBroker
from server.schemas import AgentState, Analysis, Finding
from server.tests.test_analysis_routes import FakeDatabase


class AuthAndIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        app.state.database = self.db
        app.state.event_broker = self.broker
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None

    def _register(
        self,
        name: str,
        email: str,
        password: str = "SecretPass123!",
    ) -> dict[str, object]:
        response = self.client.post(
            "/api/auth/register",
            json={"name": name, "email": email, "password": password},
        )
        self.assertEqual(response.status_code, 201)
        return response.json()

    def test_register_login_me_and_logout_lifecycle(self):
        created = self._register("Alice Founder", "Alice@Example.com")
        token = created["token"]
        self.assertEqual(created["user"]["email"], "alice@example.com")
        self.assertNotIn("password_hash", created["user"])

        duplicate = self.client.post(
            "/api/auth/register",
            json={
                "name": "Alice Two",
                "email": "alice@example.com",
                "password": "AnotherPassword123!",
            },
        )
        self.assertEqual(duplicate.status_code, 409)

        wrong_login = self.client.post(
            "/api/auth/login",
            json={"email": "alice@example.com", "password": "wrong-password"},
        )
        self.assertEqual(wrong_login.status_code, 401)

        me = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.json()["id"], created["user"]["id"])

        logged_out = self.client.post(
            "/api/auth/logout",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(logged_out.status_code, 200)
        self.assertEqual(logged_out.json()["status"], "logged_out")

        revoked = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(revoked.status_code, 401)

        logged_in = self.client.post(
            "/api/auth/login",
            json={"email": "ALICE@EXAMPLE.COM", "password": "SecretPass123!"},
        )
        self.assertEqual(logged_in.status_code, 200)
        new_token = logged_in.json()["token"]
        self.assertNotEqual(new_token, token)

        me_after_login = self.client.get(
            "/api/auth/me",
            headers={"Authorization": f"Bearer {new_token}"},
        )
        self.assertEqual(me_after_login.status_code, 200)

    def test_expired_session_token_is_rejected_and_removed(self):
        auth = self._register("Bob Operator", "bob@example.com")
        token = auth["token"]
        token_hash = hash_session_token(token)
        stored = self.db[SESSIONS_COLLECTION].find_one({"token_hash": token_hash})
        self.assertIsNotNone(stored)
        stored["expires_at"] = datetime.now(timezone.utc) - timedelta(minutes=5)
        self.db[SESSIONS_COLLECTION].replace_one({"token_hash": token_hash}, stored)

        response = self.client.get(
            "/api/analyses",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(response.status_code, 401)
        self.assertIsNone(
            self.db[SESSIONS_COLLECTION].find_one({"token_hash": token_hash})
        )

    def test_unauthenticated_requests_to_analysis_routes_return_401(self):
        self.assertEqual(self.client.get("/api/analyses").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/analyses",
                json={
                    "product": "Bottle",
                    "price_band": "mid-range",
                    "target_customer": "commuters",
                    "regions": ["North America"],
                },
            ).status_code,
            401,
        )
        self.assertEqual(self.client.get("/api/analyses/a-1").status_code, 401)
        self.assertEqual(self.client.get("/api/analyses/a-1/traces").status_code, 401)
        self.assertEqual(self.client.get("/api/analyses/a-1/stream").status_code, 401)
        self.assertEqual(self.client.post("/api/analyses/a-1/approve").status_code, 401)
        self.assertEqual(
            self.client.post(
                "/api/analyses/a-1/what-if",
                json={"price_band": "premium"},
            ).status_code,
            401,
        )

    @patch("server.routes.run_analysis")
    def test_per_user_isolation_blocks_listing_reading_and_mutating_other_users_analyses(
        self,
        run_analysis_mock,
    ):
        alice = self._register("Alice", "alice-iso@example.com")
        bob = self._register("Bob", "bob-iso@example.com")
        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        run_analysis_mock.side_effect = lambda analysis, on_progress=None: analysis

        created = self.client.post(
            "/api/analyses",
            headers=alice_headers,
            json={
                "product": "Alice Product",
                "price_band": "mid-range",
                "target_customer": "designers",
                "regions": ["North America"],
            },
        )
        self.assertEqual(created.status_code, 201)
        alice_id = created.json()["id"]

        bob_seed = Analysis(
            id="bob-analysis-1",
            owner_id=bob["user"]["id"],
            product="Bob Product",
            price_band="premium",
            target_customer="engineers",
            regions=["Western Europe"],
            status="awaiting_approval",
            agent_states={
                "Western Europe": AgentState(
                    region="Western Europe",
                    status="completed",
                    findings=[
                        Finding(
                            id="f-1",
                            region="Western Europe",
                            topic="demand",
                            claim="Strong demand",
                            evidence="Survey",
                            confidence="high",
                        )
                    ],
                )
            },
        )
        save_analysis(self.db, bob_seed)

        alice_list = self.client.get("/api/analyses", headers=alice_headers)
        self.assertEqual([item["id"] for item in alice_list.json()["items"]], [alice_id])

        bob_list = self.client.get("/api/analyses", headers=bob_headers)
        self.assertEqual([item["id"] for item in bob_list.json()["items"]], ["bob-analysis-1"])

        self.assertEqual(
            self.client.get(f"/api/analyses/{alice_id}", headers=bob_headers).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/api/analyses/{alice_id}/traces", headers=bob_headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.get(
                f"/api/analyses/{alice_id}/stream?token={bob['token']}"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                f"/api/analyses/{alice_id}/approve", headers=bob_headers
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/analyses/bob-analysis-1/what-if",
                headers=alice_headers,
                json={"price_band": "low"},
            ).status_code,
            403,
        )

    def test_ensure_indexes_creates_users_and_sessions_indexes(self):
        ensure_indexes(self.db)
        user_indexes = self.db[USERS_COLLECTION].indexes
        session_indexes = self.db[SESSIONS_COLLECTION].indexes

        self.assertIn(([("id", 1)], {"unique": True}), user_indexes)
        self.assertIn(([("email", 1)], {"unique": True}), user_indexes)
        self.assertIn(([("token_hash", 1)], {"unique": True}), session_indexes)
        self.assertIn(([("user_id", 1)], {}), session_indexes)
        self.assertIn(([("expires_at", 1)], {"expireAfterSeconds": 0}), session_indexes)


if __name__ == "__main__":
    unittest.main()
