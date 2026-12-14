import os
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient

from server.db import load_analysis, recover_stale_analyses, save_analysis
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

    def test_recover_stale_analyses_only_fails_running_records(self):
        running = Analysis(
            id="stale-running",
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
        for item in (running, pending, awaiting):
            save_analysis(self.db, item)

        recovered_count = recover_stale_analyses(self.db)

        self.assertEqual(recovered_count, 1)
        self.assertEqual(load_analysis(self.db, "stale-running").status, "failed")
        self.assertIn(
            "server restart",
            load_analysis(self.db, "stale-running").error,
        )
        self.assertEqual(load_analysis(self.db, "still-pending").status, "pending")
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

        bearer_ok = self.client.get(
            "/api/analyses",
            headers={"Authorization": f"Bearer {token}"},
        )
        self.assertEqual(bearer_ok.status_code, 200)

        query_ok = self.client.get(f"/api/analyses?token={token}")
        self.assertEqual(query_ok.status_code, 200)


if __name__ == "__main__":
    unittest.main()
