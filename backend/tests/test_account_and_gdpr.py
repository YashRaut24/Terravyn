import os
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.models import (
    ANALYSES_COLLECTION,
    AUTH_TOKENS_COLLECTION,
    SESSIONS_COLLECTION,
    TRACES_COLLECTION,
    USERS_COLLECTION,
    ensure_indexes,
    save_analysis,
    save_trace_event,
)
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.schemas import Analysis, TraceEvent
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class AccountVerificationResetAndGdprTests(unittest.TestCase):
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

    def _register(self, name: str, email: str, password: str = "SecretPass123!") -> dict:
        res = self.client.post(
            "/api/v1/auth/register",
            json={"name": name, "email": email, "password": password},
        )
        self.assertEqual(res.status_code, 201)
        return res.json()

    def test_ensure_indexes_creates_auth_tokens_indexes(self) -> None:
        ensure_indexes(self.db)
        indexes = self.db[AUTH_TOKENS_COLLECTION].indexes
        keys = [spec for spec, _kwargs in indexes]
        self.assertIn([("token_hash", 1)], keys)
        self.assertIn([("user_id", 1), ("purpose", 1)], keys)
        self.assertIn([("expires_at", 1)], keys)

    def test_email_verification_flow_is_single_use(self) -> None:
        auth = self._register("Alice User", "alice@example.com")
        headers = {"Authorization": f"Bearer {auth['token']}"}
        self.assertFalse(auth["user"]["email_verified"])

        with patch.dict(
            os.environ,
            {"APP_ENV": "development", "AUTH_DEV_EXPOSE_TOKENS": "true"},
        ):
            req_res = self.client.post(
                "/api/v1/auth/request-email-verification",
                headers=headers,
            )
        self.assertEqual(req_res.status_code, 200)
        token = req_res.json()["dev_token"]
        self.assertIsNotNone(token)

        verify_res = self.client.post(
            "/api/v1/auth/verify-email",
            json={"token": token},
        )
        self.assertEqual(verify_res.status_code, 200)
        self.assertTrue(verify_res.json()["email_verified"])
        self.assertIsNotNone(verify_res.json()["email_verified_at"])

        # Replaying the consumed token fails.
        replay = self.client.post(
            "/api/v1/auth/verify-email",
            json={"token": token},
        )
        self.assertEqual(replay.status_code, 400)

        already = self.client.post(
            "/api/v1/auth/request-email-verification",
            headers=headers,
        )
        self.assertEqual(already.status_code, 200)
        self.assertEqual(already.json()["status"], "already_verified")

    def test_forgot_and_reset_password_avoids_enumeration_and_revokes_sessions(self) -> None:
        auth = self._register("Bob User", "bob@example.com")
        old_token = auth["token"]

        with patch.dict(
            os.environ,
            {"APP_ENV": "development", "AUTH_DEV_EXPOSE_TOKENS": "true"},
        ):
            missing = self.client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "nobody@example.com"},
            )
            self.assertEqual(missing.status_code, 200)
            self.assertIsNone(missing.json()["dev_token"])

            existing = self.client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "bob@example.com"},
            )
            self.assertEqual(existing.status_code, 200)
            reset_token = existing.json()["dev_token"]
            self.assertIsNotNone(reset_token)

        # In production, dev_token must never be exposed.
        with patch.dict(
            os.environ,
            {"APP_ENV": "production", "AUTH_DEV_EXPOSE_TOKENS": "true"},
        ):
            prod_req = self.client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "bob@example.com"},
            )
            self.assertEqual(prod_req.status_code, 200)
            self.assertIsNone(prod_req.json()["dev_token"])
            # Grab the latest token generated? Re-issue in dev for the reset check.

        with patch.dict(
            os.environ,
            {"APP_ENV": "development", "AUTH_DEV_EXPOSE_TOKENS": "true"},
        ):
            reissued = self.client.post(
                "/api/v1/auth/forgot-password",
                json={"email": "bob@example.com"},
            )
            active_reset = reissued.json()["dev_token"]

        reset_res = self.client.post(
            "/api/v1/auth/reset-password",
            json={"token": active_reset, "new_password": "NewStrongPassword123!"},
        )
        self.assertEqual(reset_res.status_code, 200)

        # Old session must be revoked.
        me_old = self.client.get(
            "/api/v1/auth/me",
            headers={"Authorization": f"Bearer {old_token}"},
        )
        self.assertEqual(me_old.status_code, 401)

        # Old password rejected, new password accepted.
        bad_login = self.client.post(
            "/api/v1/auth/login",
            json={"email": "bob@example.com", "password": "SecretPass123!"},
        )
        self.assertEqual(bad_login.status_code, 401)
        good_login = self.client.post(
            "/api/v1/auth/login",
            json={"email": "bob@example.com", "password": "NewStrongPassword123!"},
        )
        self.assertEqual(good_login.status_code, 200)

    def test_gdpr_export_and_cascade_account_deletion(self) -> None:
        alice = self._register("Alice GDPR", "alice.gdpr@example.com")
        bob = self._register("Bob Other", "bob.other@example.com")
        alice_id = alice["user"]["id"]
        bob_id = bob["user"]["id"]

        alice_run = Analysis(
            id="alice-run-1",
            owner_id=alice_id,
            product="Smart Kettle",
            price_band="mid-range",
            target_customer="Home cooks",
            regions=["North America"],
            status="approved",
        )
        bob_run = Analysis(
            id="bob-run-1",
            owner_id=bob_id,
            product="Solar Tent",
            price_band="premium",
            target_customer="Campers",
            regions=["Western Europe"],
            status="approved",
        )
        save_analysis(self.db, alice_run)
        save_analysis(self.db, bob_run)
        save_trace_event(
            self.db,
            "alice-run-1",
            TraceEvent(
                seq=1,
                kind="plan",
                stage="research_plan",
                summary="Alice trace",
            ),
        )
        save_trace_event(
            self.db,
            "bob-run-1",
            TraceEvent(
                seq=1,
                kind="plan",
                stage="research_plan",
                summary="Bob trace",
            ),
        )

        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        export_res = self.client.get("/api/v1/auth/export", headers=alice_headers)
        self.assertEqual(export_res.status_code, 200)
        self.assertIn("attachment", export_res.headers.get("content-disposition", ""))
        exported = export_res.json()
        self.assertEqual(exported["user"]["email"], "alice.gdpr@example.com")
        self.assertNotIn("password_hash", exported["user"])
        self.assertEqual([item["id"] for item in exported["analyses"]], ["alice-run-1"])
        self.assertEqual([item["summary"] for item in exported["traces"]], ["Alice trace"])

        # Wrong password cannot delete the account.
        wrong_del = self.client.post(
            "/api/v1/auth/delete-account",
            json={"password": "WrongPassword!"},
            headers=alice_headers,
        )
        self.assertEqual(wrong_del.status_code, 403)
        self.assertIsNotNone(self.db[USERS_COLLECTION].find_one({"id": alice_id}))

        # Correct password deletes Alice and all her data while preserving Bob.
        ok_del = self.client.post(
            "/api/v1/auth/delete-account",
            json={"password": "SecretPass123!"},
            headers=alice_headers,
        )
        self.assertEqual(ok_del.status_code, 200)
        self.assertIsNone(self.db[USERS_COLLECTION].find_one({"id": alice_id}))
        self.assertIsNone(self.db[ANALYSES_COLLECTION].find_one({"id": "alice-run-1"}))
        self.assertIsNone(self.db[TRACES_COLLECTION].find_one({"analysis_id": "alice-run-1"}))
        self.assertIsNone(self.db[SESSIONS_COLLECTION].find_one({"user_id": alice_id}))

        self.assertIsNotNone(self.db[USERS_COLLECTION].find_one({"id": bob_id}))
        self.assertIsNotNone(self.db[ANALYSES_COLLECTION].find_one({"id": "bob-run-1"}))
        self.assertIsNotNone(self.db[TRACES_COLLECTION].find_one({"analysis_id": "bob-run-1"}))


if __name__ == "__main__":
    unittest.main()
