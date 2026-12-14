from copy import deepcopy
from datetime import datetime, timedelta, timezone
import json
import threading
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from server.auth import create_session, create_user_account
from server.main import app
from server.routes import AnalysisEventBroker, execute_analysis, save_analysis
from server.schemas import Analysis, RegisterRequest, UserPublic


class FakeCursor:
    def __init__(self, docs: list[dict[str, object]]) -> None:
        self._docs = docs

    def sort(self, field: str, direction: int) -> "FakeCursor":
        reverse = direction < 0
        self._docs = sorted(
            self._docs,
            key=lambda doc: (
                (0, float(val))
                if isinstance((val := doc.get(field, "")), (int, float))
                else (1, str(val))
            ),
            reverse=reverse,
        )
        return self

    def limit(self, count: int) -> "FakeCursor":
        self._docs = self._docs[:count]
        return self

    def __iter__(self):
        return iter(deepcopy(doc) for doc in self._docs)


class FakeCollection:
    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._docs: list[dict[str, object]] = []
        self.indexes: list[tuple[list[tuple[str, int]], dict[str, object]]] = []

    def create_index(self, keys: list[tuple[str, int]], **kwargs: object) -> None:
        self.indexes.append((list(keys), dict(kwargs)))

    @staticmethod
    def _matches(doc: dict[str, object], query: dict[str, object]) -> bool:
        return all(doc.get(key) == value for key, value in query.items())

    def replace_one(
        self,
        filter_query: dict[str, object],
        replacement: dict[str, object],
        upsert: bool = False,
    ) -> None:
        with self._lock:
            for index, existing in enumerate(self._docs):
                if self._matches(existing, filter_query):
                    self._docs[index] = deepcopy(replacement)
                    return
            if upsert:
                self._docs.append(deepcopy(replacement))

    def insert_one(self, document: dict[str, object]) -> SimpleNamespace:
        with self._lock:
            self._docs.append(deepcopy(document))
        return SimpleNamespace(inserted_id=document.get("id"))

    def delete_one(self, filter_query: dict[str, object]) -> SimpleNamespace:
        with self._lock:
            for index, doc in enumerate(self._docs):
                if self._matches(doc, filter_query):
                    del self._docs[index]
                    return SimpleNamespace(deleted_count=1)
        return SimpleNamespace(deleted_count=0)

    def delete_many(self, filter_query: dict[str, object]) -> SimpleNamespace:
        with self._lock:
            kept = [doc for doc in self._docs if not self._matches(doc, filter_query)]
            deleted = len(self._docs) - len(kept)
            self._docs = kept
        return SimpleNamespace(deleted_count=deleted)

    def find_one(self, filter_query: dict[str, object]) -> dict[str, object] | None:
        with self._lock:
            for doc in self._docs:
                if self._matches(doc, filter_query):
                    return deepcopy(doc)
        return None

    def find(self, query: dict[str, object] | None = None) -> FakeCursor:
        query = query or {}
        with self._lock:
            matches = [
                deepcopy(doc)
                for doc in self._docs
                if self._matches(doc, query)
            ]
        return FakeCursor(matches)


class FakeDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, FakeCollection] = {}

    def __getitem__(self, name: str) -> FakeCollection:
        if name not in self._collections:
            self._collections[name] = FakeCollection()
        return self._collections[name]


def _parse_sse_frames(body: str) -> list[tuple[str, dict[str, object]]]:
    frames: list[tuple[str, dict[str, object]]] = []
    for chunk in body.strip().split("\n\n"):
        if not chunk.strip() or chunk.startswith(":"):
            continue
        event_name = "message"
        data_raw = ""
        for line in chunk.splitlines():
            if line.startswith("event: "):
                event_name = line[len("event: "):].strip()
            elif line.startswith("data: "):
                data_raw = line[len("data: "):].strip()
        if data_raw:
            frames.append((event_name, json.loads(data_raw)))
    return frames


def create_test_auth(
    db: FakeDatabase,
    *,
    name: str = "Test User",
    email: str = "tester@terravyn.dev",
    password: str = "TestPassword123!",
) -> tuple[UserPublic, dict[str, str], str]:
    """Create a user and active session in FakeDatabase for route tests."""
    user = create_user_account(
        db,
        RegisterRequest(name=name, email=email, password=password),
    )
    token = create_session(db, user.id)
    return user, {"Authorization": f"Bearer {token}"}, token


class AnalysisRoutesTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker()
        app.state.database = self.db
        app.state.event_broker = self.broker
        self.user, headers, self.token = create_test_auth(self.db)
        self.client = TestClient(app)
        self.client.headers.update(headers)

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    @patch("server.routes.run_analysis")
    def test_create_analysis_persists_and_runs_background_task(self, run_analysis_mock):
        def complete_analysis(analysis: Analysis, on_progress=None) -> Analysis:
            analysis.status = "awaiting_approval"
            if on_progress is not None:
                on_progress("report_completed", analysis, {"recommended_region": "North America"})
            return analysis

        run_analysis_mock.side_effect = complete_analysis

        response = self.client.post(
            "/api/analyses",
            json={
                "product": "Reusable bottle",
                "price_band": "mid-range",
                "target_customer": "commuters",
                "regions": ["North America", "Western Europe"],
            },
        )

        self.assertEqual(response.status_code, 201)
        created = response.json()
        self.assertEqual(created["owner_id"], self.user.id)
        self.assertEqual(created["status"], "pending")
        self.assertEqual(created["product"], "Reusable bottle")
        run_analysis_mock.assert_called_once()

        fetched = self.client.get(f"/api/analyses/{created['id']}")
        self.assertEqual(fetched.status_code, 200)
        self.assertEqual(fetched.json()["status"], "awaiting_approval")

    def test_create_analysis_rejects_blank_or_duplicate_regions(self):
        response = self.client.post(
            "/api/analyses",
            json={
                "product": "   ",
                "price_band": "mid-range",
                "target_customer": "commuters",
                "regions": ["North America", "North America"],
            },
        )
        self.assertEqual(response.status_code, 422)

    @patch(
        "server.routes.run_analysis",
        side_effect=RuntimeError("mongodb+srv://dbuser:supersecret@cluster.example/terravyn"),
    )
    def test_execute_analysis_sanitizes_internal_errors_and_sse_frames(self, _run_analysis_mock):
        analysis = Analysis(
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
        )
        save_analysis(self.db, analysis)

        received_events: list[tuple[str, dict[str, object]]] = []
        original_publish = self.broker.publish

        def spy_publish(analysis_id: str, event_type: str, data: dict[str, object]) -> None:
            received_events.append((event_type, data))
            original_publish(analysis_id, event_type, data)

        with patch.object(self.broker, "publish", side_effect=spy_publish):
            execute_analysis(analysis.id, self.db, self.broker)

        fetched = self.client.get(f"/api/analyses/{analysis.id}")
        self.assertEqual(fetched.status_code, 200)
        body = fetched.json()
        self.assertEqual(body["status"], "failed")
        self.assertEqual(body["error_code"], "ANALYSIS_FAILED")
        self.assertNotIn("supersecret", body["error"])
        self.assertNotIn("mongodb+srv", body["error"])
        self.assertEqual(
            body["error"],
            "An internal error stopped the analysis. Please try again later.",
        )

        error_frames = [data for event_type, data in received_events if event_type == "error"]
        self.assertEqual(len(error_frames), 1)
        self.assertEqual(error_frames[0]["error_code"], "ANALYSIS_FAILED")
        self.assertEqual(error_frames[0]["error"], body["error"])
        self.assertNotIn("supersecret", error_frames[0]["error"])

    def test_execute_analysis_maps_timeouts_config_and_processing_errors_safely(self):
        cases = [
            (TimeoutError("Read timed out at 10.0.0.42:8080"), "UPSTREAM_TIMEOUT"),
            (ConnectionError("Failed to connect to internal-service.local"), "UPSTREAM_SERVICE_ERROR"),
            (ValueError("Invalid JSON at /srv/app/agent.py line 91"), "PROCESSING_ERROR"),
            (
                RuntimeError("GROQ_API_KEY is missing from the repository-root .env file"),
                "CONFIGURATION_ERROR",
            ),
        ]
        for index, (exc, expected_code) in enumerate(cases):
            analysis = Analysis(
                id=f"sanitize-case-{index}",
                owner_id=self.user.id,
                product="Reusable bottle",
                price_band="mid-range",
                target_customer="commuters",
                regions=["North America"],
            )
            save_analysis(self.db, analysis)
            with patch("server.routes.run_analysis", side_effect=exc):
                execute_analysis(analysis.id, self.db, self.broker)

            fetched = self.client.get(f"/api/analyses/{analysis.id}").json()
            self.assertEqual(fetched["status"], "failed")
            self.assertEqual(fetched["error_code"], expected_code)
            self.assertNotIn("10.0.0.42", fetched["error"])
            self.assertNotIn("internal-service.local", fetched["error"])
            self.assertNotIn("/srv/app/agent.py", fetched["error"])
            self.assertNotIn("GROQ_API_KEY", fetched["error"])

    def test_list_and_get_analyses_order_filter_and_404(self):
        now = datetime.now(timezone.utc)
        older = Analysis(
            id="analysis-old",
            owner_id=self.user.id,
            product="Old product",
            price_band="low",
            target_customer="students",
            regions=["North America"],
            status="approved",
            created_at=now - timedelta(hours=2),
        )
        newer = Analysis(
            id="analysis-new",
            owner_id=self.user.id,
            product="New product",
            price_band="mid-range",
            target_customer="commuters",
            regions=["Western Europe"],
            status="awaiting_approval",
            created_at=now,
        )
        save_analysis(self.db, older)
        save_analysis(self.db, newer)

        listed = self.client.get("/api/analyses")
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(
            [item["id"] for item in listed.json()],
            ["analysis-new", "analysis-old"],
        )

        filtered = self.client.get("/api/analyses?status=approved&limit=1")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual([item["id"] for item in filtered.json()], ["analysis-old"])

        missing = self.client.get("/api/analyses/does-not-exist")
        self.assertEqual(missing.status_code, 404)

    def test_approve_analysis_transitions_status_and_validates_state(self):
        awaiting = Analysis(
            id="analysis-ready",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        pending = Analysis(
            id="analysis-pending",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, awaiting)
        save_analysis(self.db, pending)

        approved = self.client.post(
            "/api/analyses/analysis-ready/approve",
            json={"note": "Ready for Q1 launch"},
        )
        self.assertEqual(approved.status_code, 200)
        body = approved.json()
        self.assertEqual(body["status"], "approved")
        self.assertEqual(body["approval_note"], "Ready for Q1 launch")
        self.assertIsNotNone(body["approved_at"])

        repeat = self.client.post("/api/analyses/analysis-ready/approve")
        self.assertEqual(repeat.status_code, 409)

        not_ready = self.client.post("/api/analyses/analysis-pending/approve")
        self.assertEqual(not_ready.status_code, 409)

        missing = self.client.post("/api/analyses/missing/approve")
        self.assertEqual(missing.status_code, 404)

    def test_stream_analysis_returns_snapshot_and_done_when_already_terminal(self):
        analysis = Analysis(
            id="analysis-done",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        save_analysis(self.db, analysis)

        with self.client.stream("GET", "/api/analyses/analysis-done/stream") as response:
            self.assertEqual(response.status_code, 200)
            self.assertEqual(
                response.headers["content-type"].split(";")[0],
                "text/event-stream",
            )
            payload = "".join(response.iter_text())

        frames = _parse_sse_frames(payload)
        self.assertEqual([name for name, _ in frames], ["snapshot", "done"])
        self.assertEqual(frames[0][1]["id"], "analysis-done")
        self.assertEqual(frames[1][1]["status"], "awaiting_approval")

        missing = self.client.get("/api/analyses/missing/stream")
        self.assertEqual(missing.status_code, 404)

    def test_stream_analysis_emits_live_events_until_completion(self):
        analysis = Analysis(
            id="analysis-live",
            owner_id=self.user.id,
            product="Reusable bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="pending",
        )
        save_analysis(self.db, analysis)

        def publish_updates() -> None:
            time.sleep(0.05)
            analysis.status = "running"
            save_analysis(self.db, analysis)
            self.broker.publish(
                analysis.id,
                "region_started",
                {"id": analysis.id, "status": "running", "region": "North America"},
            )
            time.sleep(0.05)
            analysis.status = "awaiting_approval"
            save_analysis(self.db, analysis)
            self.broker.publish(
                analysis.id,
                "report_completed",
                {"id": analysis.id, "status": "awaiting_approval"},
            )

        worker = threading.Thread(target=publish_updates, daemon=True)
        worker.start()

        with self.client.stream("GET", "/api/analyses/analysis-live/stream") as response:
            self.assertEqual(response.status_code, 200)
            payload = "".join(response.iter_text())

        worker.join(timeout=2)
        frames = _parse_sse_frames(payload)
        self.assertEqual(
            [name for name, _ in frames],
            ["snapshot", "region_started", "report_completed", "done"],
        )
        self.assertEqual(frames[1][1]["region"], "North America")
        self.assertEqual(frames[3][1]["status"], "awaiting_approval")


if __name__ == "__main__":
    unittest.main()
