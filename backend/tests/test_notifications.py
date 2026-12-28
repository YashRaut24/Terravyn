import hashlib
import hmac
import unittest
from unittest.mock import Mock, patch

from fastapi.testclient import TestClient
from backend.main import app
from backend.services.notifications import notify_analysis_event
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.schemas import Analysis
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class NotificationsTests(unittest.TestCase):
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

    def _register(self) -> dict:
        res = self.client.post(
            "/api/v1/auth/register",
            json={
                "name": "Alice Notify",
                "email": "alice.notify@example.com",
                "password": "SecretPass123!",
            },
        )
        self.assertEqual(res.status_code, 201)
        return res.json()

    def test_ssrf_blocks_private_and_loopback_webhook_urls(self) -> None:
        auth = self._register()
        headers = {"Authorization": f"Bearer {auth['token']}"}

        for bad_url in (
            "http://127.0.0.1/hook",
            "http://localhost/hook",
            "http://169.254.169.254/latest/meta-data",
        ):
            res = self.client.put(
                "/api/v1/auth/notifications",
                json={"webhook_url": bad_url},
                headers=headers,
            )
            self.assertEqual(res.status_code, 400)

    def test_save_masks_secret_and_dispatches_signed_webhook_and_email(self) -> None:
        auth = self._register()
        headers = {"Authorization": f"Bearer {auth['token']}"}

        with patch("backend.services.notifications._validate_public_url", return_value=("https", "hooks.example.com", "https://hooks.example.com/terravyn")):
            saved = self.client.put(
                "/api/v1/auth/notifications",
                json={
                    "email_on_complete": True,
                    "email_on_failure": True,
                    "webhook_url": "https://hooks.example.com/terravyn",
                    "webhook_secret": "top-secret-hmac",
                    "webhook_events": ["awaiting_approval", "failed"],
                },
                headers=headers,
            )
        self.assertEqual(saved.status_code, 200)
        body = saved.json()
        self.assertTrue(body["has_webhook_secret"])
        self.assertNotIn("webhook_secret", body)

        captured_post = {}

        def fake_post(url: str, *, content: bytes, headers: dict):
            captured_post["url"] = url
            captured_post["content"] = content
            captured_post["headers"] = headers
            resp = Mock()
            resp.raise_for_status.return_value = None
            return resp

        analysis = Analysis(
            id="notif-run-1",
            owner_id=auth["user"]["id"],
            product="Smart Bottle",
            price_band="mid-range",
            target_customer="Commuters",
            regions=["North America"],
            status="awaiting_approval",
        )

        with (
            patch("backend.services.notifications._validate_public_url", return_value=("https", "hooks.example.com", "https://hooks.example.com/terravyn")),
            patch("backend.services.notifications.send_auth_email", return_value=True) as email_mock,
            patch("backend.services.notifications.httpx.Client") as http_cls,
        ):
            http_cls.return_value.__enter__.return_value.post.side_effect = fake_post
            notify_analysis_event(self.db, analysis)

        email_mock.assert_called_once()
        self.assertEqual(captured_post["url"], "https://hooks.example.com/terravyn")
        expected_sig = (
            "sha256="
            + hmac.new(
                b"top-secret-hmac",
                captured_post["content"],
                hashlib.sha256,
            ).hexdigest()
        )
        self.assertEqual(captured_post["headers"]["X-Terravyn-Signature"], expected_sig)

        with (
            patch("backend.services.notifications._validate_public_url", return_value=("https", "hooks.example.com", "https://hooks.example.com/terravyn")),
            patch("backend.services.notifications.send_auth_email", return_value=True),
            patch("backend.services.notifications.httpx.Client") as http_cls,
        ):
            http_cls.return_value.__enter__.return_value.post.side_effect = fake_post
            test_res = self.client.post("/api/v1/auth/notifications/test", headers=headers)
        self.assertEqual(test_res.status_code, 200)
        self.assertTrue(test_res.json()["email_sent"])
        self.assertTrue(test_res.json()["webhook_sent"])


if __name__ == "__main__":
    unittest.main()
