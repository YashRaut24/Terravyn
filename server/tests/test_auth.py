from datetime import datetime, timedelta, timezone
import hashlib
import os
import secrets
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.auth import (
    PBKDF2_ITERATIONS,
    SESSION_COOKIE_NAME,
    authenticate_user,
    hash_password,
    hash_session_token,
    verify_password,
)
from server.db import SESSIONS_COLLECTION, USERS_COLLECTION, ensure_indexes, save_analysis
from server.main import app
from server.rate_limit import SlidingWindowRateLimiter
from server.routes import AnalysisEventBroker
from server.schemas import AgentState, Analysis, Finding
from server.tests.test_analysis_routes import FakeDatabase


class AuthAndIsolationTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        self.now = 1000.0
        self.limiter = SlidingWindowRateLimiter(clock=lambda: self.now)
        app.state.database = self.db
        app.state.event_broker = self.broker
        app.state.rate_limiter = self.limiter
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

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

    @patch("server.services.analysis_runner.run_analysis")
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
                f"/api/analyses/{alice_id}/stream", headers=bob_headers
            ).status_code,
            403,
        )
        bare_client = TestClient(app)
        self.assertEqual(
            bare_client.get(
                f"/api/analyses/{alice_id}/stream?token={alice['token']}"
            ).status_code,
            401,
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

    def test_cookie_session_sets_httponly_samesite_secure_and_supports_sse_and_logout(self):
        client = TestClient(app, base_url="https://testserver")
        reg = client.post(
            "/api/auth/register",
            json={
                "name": "Cookie User",
                "email": "cookie@example.com",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(reg.status_code, 201)
        set_cookie = reg.headers.get("set-cookie", "")
        self.assertIn(f"{SESSION_COOKIE_NAME}=", set_cookie)
        self.assertIn("HttpOnly", set_cookie)
        self.assertIn("SameSite=lax", set_cookie)
        self.assertIn("Secure", set_cookie)

        token = reg.json()["token"]
        me_cookie = client.get("/api/auth/me")
        self.assertEqual(me_cookie.status_code, 200)
        self.assertEqual(me_cookie.json()["email"], "cookie@example.com")

        # Query-string bearer tokens must never authenticate.
        bare_client = TestClient(app)
        self.assertEqual(
            bare_client.get(f"/api/auth/me?token={token}").status_code,
            401,
        )

        # Logout revokes session and clears cookie.
        logged_out = client.post("/api/auth/logout")
        self.assertEqual(logged_out.status_code, 200)
        clear_cookie = logged_out.headers.get("set-cookie", "")
        self.assertIn(f"{SESSION_COOKIE_NAME}=", clear_cookie)
        self.assertIn("HttpOnly", clear_cookie)
        self.assertEqual(client.get("/api/auth/me").status_code, 401)

    def test_password_hashing_uses_600k_iterations_and_verifies_legacy_hashes(self):
        self.assertEqual(PBKDF2_ITERATIONS, 600_000)
        hashed = hash_password("StrongPass123!")
        scheme, iter_str, _salt, _digest = hashed.split("$", 3)
        self.assertEqual(scheme, "pbkdf2_sha256")
        self.assertEqual(int(iter_str), 600_000)
        self.assertTrue(verify_password("StrongPass123!", hashed))
        self.assertFalse(verify_password("WrongPass123!", hashed))

        # Legacy 260,000-iteration hash must continue to verify.
        salt = secrets.token_bytes(16)
        legacy_derived = hashlib.pbkdf2_hmac(
            "sha256",
            b"LegacyPass123!",
            salt,
            260_000,
        )
        legacy_hash = f"pbkdf2_sha256$260000${salt.hex()}${legacy_derived.hex()}"
        self.assertTrue(verify_password("LegacyPass123!", legacy_hash))

    def test_authenticate_user_runs_dummy_verify_when_email_missing(self):
        with patch("server.auth.verify_password", wraps=verify_password) as verify_spy:
            result = authenticate_user(self.db, "nobody@example.com", "AnyPass123!")
        self.assertIsNone(result)
        self.assertEqual(verify_spy.call_count, 1)
        called_password, called_hash = verify_spy.call_args.args
        self.assertEqual(called_password, "AnyPass123!")
        self.assertTrue(called_hash.startswith(f"pbkdf2_sha256${PBKDF2_ITERATIONS}$"))

    @patch.dict(
        os.environ,
        {
            "TRUST_PROXY_HEADERS": "true",
            "RATE_LIMIT_AUTH_WINDOW_SECONDS": "120",
            "RATE_LIMIT_LOGIN_IP": "3",
            "RATE_LIMIT_LOGIN_EMAIL": "2",
            "RATE_LIMIT_REGISTER_IP": "3",
            "RATE_LIMIT_REGISTER_EMAIL": "2",
        },
    )
    def test_auth_endpoints_rate_limit_by_email_and_ip(self):
        # Register per-email limit (2) and per-IP limit (3).
        r1 = self.client.post(
            "/api/auth/register",
            headers={"X-Forwarded-For": "198.51.100.1"},
            json={
                "name": "First",
                "email": "one@example.com",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(r1.status_code, 201)

        r2 = self.client.post(
            "/api/auth/register",
            headers={"X-Forwarded-For": "198.51.100.2"},
            json={
                "name": "Dup",
                "email": "ONE@example.com",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(r2.status_code, 409)

        # Third attempt for the same email hits per-email limit even from a new IP.
        r_email_limited = self.client.post(
            "/api/auth/register",
            headers={"X-Forwarded-For": "198.51.100.3"},
            json={
                "name": "Dup2",
                "email": "one@example.com",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(r_email_limited.status_code, 429)
        self.assertIn("Retry-After", r_email_limited.headers)

        # Fill remaining IP allowance on 198.51.100.1 (currently 1/3).
        for idx in (2, 3):
            ok = self.client.post(
                "/api/auth/register",
                headers={"X-Forwarded-For": "198.51.100.1"},
                json={
                    "name": f"User {idx}",
                    "email": f"u{idx}@example.com",
                    "password": "StrongPassword123!",
                },
            )
            self.assertEqual(ok.status_code, 201)

        r_ip_limited = self.client.post(
            "/api/auth/register",
            headers={"X-Forwarded-For": "198.51.100.1"},
            json={
                "name": "User 4",
                "email": "u4@example.com",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(r_ip_limited.status_code, 429)

        # Login per-email limit (2) across different IPs.
        for ip in ("203.0.113.10", "203.0.113.11"):
            bad = self.client.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": ip},
                json={"email": "one@example.com", "password": "wrong"},
            )
            self.assertEqual(bad.status_code, 401)

        login_email_limited = self.client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": "203.0.113.12"},
            json={"email": "ONE@example.com", "password": "wrong"},
        )
        self.assertEqual(login_email_limited.status_code, 429)
        self.assertIn("Retry-After", login_email_limited.headers)

        # Login per-IP limit (3) across different emails.
        for idx in range(3):
            bad = self.client.post(
                "/api/auth/login",
                headers={"X-Forwarded-For": "203.0.113.50"},
                json={"email": f"ipuser{idx}@example.com", "password": "wrong"},
            )
            self.assertEqual(bad.status_code, 401)

        login_ip_limited = self.client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": "203.0.113.50"},
            json={"email": "ipuser9@example.com", "password": "wrong"},
        )
        self.assertEqual(login_ip_limited.status_code, 429)

        # Advance past auth rate-limit window; login succeeds again.
        self.now += 121.0
        recovered = self.client.post(
            "/api/auth/login",
            headers={"X-Forwarded-For": "203.0.113.50"},
            json={"email": "one@example.com", "password": "StrongPassword123!"},
        )
        self.assertEqual(recovered.status_code, 200)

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
