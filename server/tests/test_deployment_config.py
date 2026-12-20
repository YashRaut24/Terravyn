import os
from pathlib import Path
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from server.db import (
    ANALYSIS_JOBS_COLLECTION,
    load_analysis,
    recover_stale_analyses,
    save_analysis,
)
from server.main import app, parse_cors_origins
from server.routes import AnalysisEventBroker, router as analyses_router
from server.schemas import Analysis
from server.tests.test_analysis_routes import FakeDatabase


class DeploymentConfigTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        app.state.database = self.db
        app.state.event_broker = self.broker
        self.client = TestClient(app)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None

    def test_parse_cors_origins_strips_whitespace_and_trailing_slashes(self):
        origins = parse_cors_origins(
            " https://terravyn.vercel.app/ , http://localhost:5173/ , "
        )
        self.assertEqual(
            origins,
            ["https://terravyn.vercel.app", "http://localhost:5173"],
        )

    def test_cors_middleware_allows_configured_origin(self):
        test_app = FastAPI()
        test_app.add_middleware(
            CORSMiddleware,
            allow_origins=parse_cors_origins("https://terravyn.vercel.app/"),
            allow_credentials=False,
            allow_methods=["GET", "POST", "OPTIONS"],
            allow_headers=["*"],
        )
        test_app.include_router(analyses_router)
        test_app.state.database = self.db
        test_app.state.event_broker = self.broker

        client = TestClient(test_app)
        preflight = client.options(
            "/api/analyses",
            headers={
                "Origin": "https://terravyn.vercel.app",
                "Access-Control-Request-Method": "POST",
            },
        )
        self.assertEqual(preflight.status_code, 200)
        self.assertEqual(
            preflight.headers.get("access-control-allow-origin"),
            "https://terravyn.vercel.app",
        )

    def test_recover_stale_analyses_requeues_running_records_and_fails_after_max_attempts(
        self,
    ):
        running_resumable = Analysis(
            id="stale-running",
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
        )
        running_exhausted = Analysis(
            id="stale-exhausted",
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
        )
        pending = Analysis(
            id="still-pending",
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        awaiting = Analysis(
            id="ready-awaiting",
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        for item in (running_resumable, running_exhausted, pending, awaiting):
            save_analysis(self.db, item)

        self.db[ANALYSIS_JOBS_COLLECTION].replace_one(
            {"analysis_id": "stale-exhausted"},
            {
                "analysis_id": "stale-exhausted",
                "status": "running",
                "attempt": 3,
                "max_attempts": 3,
            },
            upsert=True,
        )

        recovered_count = recover_stale_analyses(self.db, max_attempts=3)

        self.assertEqual(recovered_count, 3)
        resumed = load_analysis(self.db, "stale-running")
        self.assertEqual(resumed.status, "pending")
        self.assertIsNone(resumed.error)
        resumed_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one(
            {"analysis_id": "stale-running"}
        )
        self.assertIsNotNone(resumed_job)
        self.assertEqual(resumed_job["status"], "queued")

        exhausted = load_analysis(self.db, "stale-exhausted")
        self.assertEqual(exhausted.status, "failed")
        self.assertEqual(exhausted.error_code, "MAX_ATTEMPTS_EXCEEDED")

        pending_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one(
            {"analysis_id": "still-pending"}
        )
        self.assertIsNotNone(pending_job)
        self.assertEqual(pending_job["status"], "queued")
        self.assertEqual(
            load_analysis(self.db, "ready-awaiting").status,
            "awaiting_approval",
        )

    def test_session_auth_protects_analysis_routes_while_health_stays_public(self):
        health = self.client.get("/health")
        self.assertEqual(health.status_code, 200)

        unauthorized = self.client.get("/api/analyses")
        self.assertEqual(unauthorized.status_code, 401)

        wrong_token = self.client.get(
            "/api/analyses",
            headers={"Authorization": "Bearer wrong-token"},
        )
        self.assertEqual(wrong_token.status_code, 401)

        registered = self.client.post(
            "/api/auth/register",
            json={
                "name": "Deploy Checker",
                "email": "deploy@terravyn.dev",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(registered.status_code, 201)
        token = registered.json()["token"]

        cookie_ok = self.client.get("/api/analyses")
        self.assertEqual(cookie_ok.status_code, 200)

        bare_client = TestClient(app)
        bearer_ok = bare_client.get(
            "/api/analyses",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(bearer_ok.status_code, 200)

        query_rejected = bare_client.get(f"/api/analyses?token={token}")
        self.assertEqual(query_rejected.status_code, 401)

    def test_security_headers_and_hsts_behavior_on_api_responses(self):
        http_res = self.client.get("/health")
        self.assertEqual(http_res.status_code, 200)
        self.assertEqual(http_res.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(http_res.headers.get("x-frame-options"), "DENY")
        self.assertEqual(
            http_res.headers.get("referrer-policy"),
            "strict-origin-when-cross-origin",
        )
        self.assertEqual(
            http_res.headers.get("content-security-policy"),
            "default-src 'none'; frame-ancestors 'none'; base-uri 'none'",
        )
        self.assertEqual(
            http_res.headers.get("permissions-policy"),
            "camera=(), microphone=(), geolocation=()",
        )
        self.assertNotIn("strict-transport-security", http_res.headers)

        https_res = self.client.get(
            "/health",
            headers={"X-Forwarded-Proto": "https"},
        )
        self.assertEqual(
            https_res.headers.get("strict-transport-security"),
            "max-age=31536000; includeSubDomains",
        )

        docs_res = self.client.get("/docs")
        self.assertEqual(docs_res.status_code, 200)
        self.assertNotIn("content-security-policy", docs_res.headers)

    def test_gzip_middleware_compresses_large_responses(self):
        registered = self.client.post(
            "/api/auth/register",
            json={
                "name": "Gzip Tester",
                "email": "gzip@terravyn.dev",
                "password": "StrongPassword123!",
            },
        )
        owner_id = registered.json()["user"]["id"]
        for i in range(10):
            save_analysis(
                self.db,
                Analysis(
                    id=f"gzip-a-{i}",
                    owner_id=owner_id,
                    product=f"Insulated reusable smart bottle edition {i}",
                    price_band="mid-range",
                    target_customer="urban commuters and outdoor enthusiasts",
                    regions=["North America", "Western Europe"],
                    status="awaiting_approval",
                ),
            )

        res = self.client.get(
            "/api/analyses",
            headers={"Accept-Encoding": "gzip"},
        )
        self.assertEqual(res.status_code, 200)
        self.assertEqual(res.headers.get("content-encoding"), "gzip")

    def test_nginx_conf_sets_security_headers_and_gzip_without_sse_compression(self):
        nginx_conf = (
            Path(__file__).resolve().parent.parent.parent / "client" / "nginx.conf"
        ).read_text(encoding="utf-8")
        for directive in (
            "server_tokens off;",
            "gzip on;",
            "X-Content-Type-Options",
            "X-Frame-Options",
            "Referrer-Policy",
            "Content-Security-Policy",
            "Strict-Transport-Security",
            "proxy_buffering off;",
        ):
            self.assertIn(directive, nginx_conf)
        self.assertNotIn("text/event-stream", nginx_conf)


if __name__ == "__main__":
    unittest.main()
