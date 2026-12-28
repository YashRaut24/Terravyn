import unittest

from fastapi.testclient import TestClient
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class ProfileQuotaAndSessionsTests(unittest.TestCase):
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

    def test_profile_name_password_change_quota_and_session_revocation(self) -> None:
        reg = self.client.post(
            "/api/v1/auth/register",
            json={
                "name": "Alice Initial",
                "email": "alice.settings@example.com",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(reg.status_code, 201)
        token_device_1 = reg.json()["token"]
        headers_1 = {"Authorization": f"Bearer {token_device_1}"}

        # Login from a second device.
        login2 = self.client.post(
            "/api/v1/auth/login",
            json={
                "email": "alice.settings@example.com",
                "password": "OldPassword123!",
            },
        )
        self.assertEqual(login2.status_code, 200)
        token_device_2 = login2.json()["token"]
        headers_2 = {"Authorization": f"Bearer {token_device_2}"}

        # Update display name.
        patch_res = self.client.patch(
            "/api/v1/auth/profile",
            json={"name": "Alice Updated"},
            headers=headers_1,
        )
        self.assertEqual(patch_res.status_code, 200)
        self.assertEqual(patch_res.json()["name"], "Alice Updated")

        # List active sessions (no raw tokens leaked).
        sessions_res = self.client.get("/api/v1/auth/sessions", headers=headers_1)
        self.assertEqual(sessions_res.status_code, 200)
        sessions = sessions_res.json()
        self.assertEqual(len(sessions), 2)
        self.assertEqual(sum(1 for s in sessions if s["is_current"]), 1)
        self.assertTrue(all("token" not in s and "token_hash" not in s for s in sessions))

        # Check quota after consuming one create_analysis slot.
        self.limiter.check_and_consume(
            [(f"user:create_analysis:{reg.json()['user']['id']}", 10)],
            3600,
        )
        quota_res = self.client.get("/api/v1/auth/quota", headers=headers_1)
        self.assertEqual(quota_res.status_code, 200)
        by_scope = {b["scope"]: b for b in quota_res.json()["buckets"]}
        self.assertEqual(by_scope["create_analysis"]["used"], 1)
        self.assertEqual(by_scope["create_analysis"]["remaining"], 9)

        # Revoke device 2 specifically.
        other_sid = next(s["id"] for s in sessions if not s["is_current"])
        rev_res = self.client.delete(
            f"/api/v1/auth/sessions/{other_sid}",
            headers=headers_1,
        )
        self.assertEqual(rev_res.status_code, 200)
        self.assertEqual(
            self.client.get("/api/v1/auth/me", headers=headers_2).status_code,
            401,
        )

        # Login from device 3, then change password -> keeps device 1, revokes device 3.
        token_device_3 = self.client.post(
            "/api/v1/auth/login",
            json={
                "email": "alice.settings@example.com",
                "password": "OldPassword123!",
            },
        ).json()["token"]
        headers_3 = {"Authorization": f"Bearer {token_device_3}"}

        bad_pw = self.client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": "WrongPassword!",
                "new_password": "NewPassword456!",
            },
            headers=headers_1,
        )
        self.assertEqual(bad_pw.status_code, 403)

        ok_pw = self.client.post(
            "/api/v1/auth/change-password",
            json={
                "current_password": "OldPassword123!",
                "new_password": "NewPassword456!",
            },
            headers=headers_1,
        )
        self.assertEqual(ok_pw.status_code, 200)
        self.assertEqual(
            self.client.get("/api/v1/auth/me", headers=headers_1).status_code,
            200,
        )
        self.assertEqual(
            self.client.get("/api/v1/auth/me", headers=headers_3).status_code,
            401,
        )


if __name__ == "__main__":
    unittest.main()
