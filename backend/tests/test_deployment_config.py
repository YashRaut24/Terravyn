import json
import os
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.testclient import TestClient
from backend.models import (
    ANALYSIS_JOBS_COLLECTION,
    load_analysis,
    recover_stale_analyses,
    save_analysis,
)
from backend.main import app, parse_cors_origins
from backend.services import AnalysisEventBroker
from backend.routes.analysis_routes import router as analyses_router
from backend.models.schemas import Analysis
from backend.tests.test_analysis_routes import FakeDatabase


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
        origins = parse_cors_origins(" https://terravyn.vercel.app/ , http://localhost:5173/ , ")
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
        resumed_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": "stale-running"})
        self.assertIsNotNone(resumed_job)
        self.assertEqual(resumed_job["status"], "queued")

        exhausted = load_analysis(self.db, "stale-exhausted")
        self.assertEqual(exhausted.status, "failed")
        self.assertEqual(exhausted.error_code, "MAX_ATTEMPTS_EXCEEDED")

        pending_job = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": "still-pending"})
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
            Path(__file__).resolve().parent.parent.parent / "frontend" / "nginx.conf"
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

    def test_health_live_and_ready_ping_mongodb_and_return_503_on_failure(self):
        live = self.client.get("/health/live")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json(), {"status": "ok"})

        ready = self.client.get("/health/ready")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json(), {"status": "ok", "checks": {"mongodb": "ok"}})

        combined = self.client.get("/health")
        self.assertEqual(combined.status_code, 200)
        self.assertEqual(combined.json()["status"], "ok")

        with patch.object(self.db, "command", side_effect=RuntimeError("db down")):
            failed_ready = self.client.get("/health/ready")
            failed_health = self.client.get("/health")
            still_live = self.client.get("/health/live")

        self.assertEqual(failed_ready.status_code, 503)
        self.assertEqual(failed_ready.json()["checks"]["mongodb"], "unavailable")
        self.assertEqual(failed_health.status_code, 503)
        self.assertEqual(still_live.status_code, 200)

    def test_request_id_access_log_and_consistent_error_envelope(self):
        with self.assertLogs("terravyn.access", level="INFO") as captured:
            res = self.client.get(
                "/api/analyses?secret=should-not-log",
                headers={"X-Request-ID": "req-abc-123"},
            )
        self.assertEqual(res.status_code, 401)
        self.assertEqual(res.headers.get("x-request-id"), "req-abc-123")
        self.assertEqual(
            res.json(),
            {
                "error_code": "UNAUTHORIZED",
                "detail": "Authentication required",
                "request_id": "req-abc-123",
            },
        )
        self.assertIn("WWW-Authenticate", res.headers)

        log_payload = json.loads(captured.output[0].split("INFO:terravyn.access:", 1)[1])
        self.assertEqual(log_payload["request_id"], "req-abc-123")
        self.assertEqual(log_payload["path"], "/api/analyses")
        self.assertEqual(log_payload["status_code"], 401)
        self.assertNotIn("should-not-log", json.dumps(log_payload))

        # Invalid incoming request ID is replaced with a fresh generated ID.
        bad_id_res = self.client.get(
            "/health/live",
            headers={"X-Request-ID": "bad id with spaces\n"},
        )
        generated_id = bad_id_res.headers.get("x-request-id")
        self.assertTrue(generated_id)
        self.assertNotEqual(generated_id, "bad id with spaces\n")

        # Validation error envelope includes error_code, detail list, and request_id.
        val_res = self.client.post(
            "/api/auth/login",
            headers={"X-Request-ID": "req-val-1"},
            json={"email": "not-an-email", "password": ""},
        )
        self.assertEqual(val_res.status_code, 422)
        val_body = val_res.json()
        self.assertEqual(val_body["error_code"], "VALIDATION_ERROR")
        self.assertEqual(val_body["request_id"], "req-val-1")
        self.assertIsInstance(val_body["detail"], list)

        # Unhandled exception returns sanitized 500 JSON envelope with X-Request-ID.
        crash_client = TestClient(app, raise_server_exceptions=False)
        with patch("backend.main._check_mongodb_readiness", side_effect=RuntimeError("boom secret")):
            crash_res = crash_client.get(
                "/health/ready",
                headers={"X-Request-ID": "req-500-1"},
            )
        self.assertEqual(crash_res.status_code, 500)
        self.assertEqual(crash_res.headers.get("x-request-id"), "req-500-1")
        self.assertEqual(
            crash_res.json(),
            {
                "error_code": "INTERNAL_SERVER_ERROR",
                "detail": "An internal server error occurred.",
                "request_id": "req-500-1",
            },
        )

    def test_v1_api_prefix_is_canonical_and_legacy_api_alias_stays_available(self):
        reg = self.client.post(
            "/api/v1/auth/register",
            json={
                "name": "Version User",
                "email": "v1@terravyn.dev",
                "password": "StrongPassword123!",
            },
        )
        self.assertEqual(reg.status_code, 201)

        # Both canonical /api/v1 and legacy /api serve the same endpoints.
        self.assertEqual(self.client.get("/api/v1/auth/me").status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 200)
        self.assertEqual(self.client.get("/api/v1/analyses").status_code, 200)
        self.assertEqual(self.client.get("/api/analyses").status_code, 200)

        # OpenAPI schema documents /api/v1 routes only (no duplicate legacy entries).
        paths = self.client.get("/openapi.json").json()["paths"]
        self.assertIn("/api/v1/auth/login", paths)
        self.assertIn("/api/v1/analyses", paths)
        self.assertNotIn("/api/auth/login", paths)
        self.assertNotIn("/api/analyses", paths)

    def test_packaging_lockfile_and_slim_docker_configuration(self):
        repo_root = Path(__file__).resolve().parent.parent.parent
        pyproject = tomllib.loads((repo_root / "pyproject.toml").read_text(encoding="utf-8"))
        self.assertEqual(pyproject["project"]["name"], "terravyn")
        self.assertEqual(pyproject["project"]["requires-python"], ">=3.12")

        lock_lines = [
            line.strip()
            for line in (repo_root / "backend" / "requirements.lock")
            .read_text(encoding="utf-8")
            .splitlines()
            if line.strip() and not line.strip().startswith("#")
        ]
        self.assertGreaterEqual(len(lock_lines), 7)
        for line in lock_lines:
            self.assertIn("==", line, f"Unpinned dependency in requirements.lock: {line}")

        dockerignore = (repo_root / ".dockerignore").read_text(encoding="utf-8")
        self.assertIn("backend/tests", dockerignore)

        dockerfile = (repo_root / "backend" / "Dockerfile").read_text(encoding="utf-8")
        self.assertIn("requirements.lock", dockerfile)
        self.assertNotIn("COPY backend /app/backend", dockerfile)
        self.assertIn("COPY backend/config /app/backend/config", dockerfile)
        self.assertIn("COPY backend/controllers /app/backend/controllers", dockerfile)
        self.assertIn("COPY backend/middleware /app/backend/middleware", dockerfile)
        self.assertIn("COPY backend/models /app/backend/models", dockerfile)
        self.assertIn("COPY backend/routes /app/backend/routes", dockerfile)
        self.assertIn("COPY backend/services /app/backend/services", dockerfile)
        self.assertIn("COPY backend/data /app/backend/data", dockerfile)

    def test_sentry_observability_noops_cleanly_without_dsn(self):
        from backend.config.observability import capture_exception, init_sentry

        with patch.dict(os.environ, {"SENTRY_DSN": ""}, clear=False):
            self.assertFalse(init_sentry(service="api"))
            # Should not raise when DSN is unset.
            capture_exception(RuntimeError("ignored"), request_id="req-1")

    def test_staging_prod_configs_manifests_and_runbooks_exist(self):
        repo_root = Path(__file__).resolve().parent.parent.parent
        for rel_path in (
            ".env.staging.example",
            ".env.production.example",
            "docker-compose.prod.yml",
            "render.yaml",
            "frontend/vercel.json",
            ".github/workflows/cd.yml",
            "docs/operations/mongodb-atlas-backup-restore.md",
            "docs/operations/deployment.md",
        ):
            self.assertTrue((repo_root / rel_path).is_file(), f"Missing {rel_path}")

        render_yaml = (repo_root / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("terravyn-api", render_yaml)
        self.assertIn("terravyn-worker", render_yaml)
        self.assertIn("/health/ready", render_yaml)

        vercel_cfg = json.loads((repo_root / "frontend" / "vercel.json").read_text(encoding="utf-8"))
        self.assertEqual(vercel_cfg["rewrites"][0]["destination"], "/index.html")


if __name__ == "__main__":
    unittest.main()
