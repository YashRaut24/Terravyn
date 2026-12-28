import json
import threading
import time
import unittest
from copy import deepcopy
from datetime import UTC, datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import patch

from fastapi.testclient import TestClient
from pymongo import ReturnDocument
from backend.middleware.auth import create_session, create_user_account
from backend.main import app
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.analyses import save_analysis
from backend.models.schemas import Analysis, RegisterRequest, UserPublic


class FakeCursor:
    def __init__(self, docs: list[dict[str, object]]) -> None:
        self._docs = docs

    @staticmethod
    def _sort_key(doc: dict[str, object], field: str) -> tuple[int, object]:
        val = doc.get(field)
        if isinstance(val, (int, float)):
            return (0, float(val))
        if isinstance(val, datetime):
            normalized = val.replace(tzinfo=UTC) if val.tzinfo is None else val.astimezone(UTC)
            return (1, normalized.timestamp())
        return (2, str(val or ""))

    def sort(self, field: str | list[tuple[str, int]], direction: int = 1) -> "FakeCursor":
        pairs = field if isinstance(field, list) else [(field, direction)]
        docs = list(self._docs)
        for sort_field, sort_dir in reversed(pairs):
            docs = sorted(
                docs,
                key=lambda doc, f=sort_field: self._sort_key(doc, f),
                reverse=sort_dir < 0,
            )
        self._docs = docs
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

    @classmethod
    def _match_field(cls, actual: object, expected: object) -> bool:
        if isinstance(expected, dict):
            for op, target in expected.items():
                if op == "$gt":
                    if actual is None or not (actual > target):
                        return False
                elif op == "$gte":
                    if actual is None or not (actual >= target):
                        return False
                elif op == "$lt":
                    if actual is None or not (actual < target):
                        return False
                elif op == "$lte":
                    if actual is None or not (actual <= target):
                        return False
                elif op == "$ne":
                    if actual == target:
                        return False
                elif op == "$in":
                    if actual not in target:
                        return False
                else:
                    return False
            return True
        return actual == expected

    @classmethod
    def _matches(cls, doc: dict[str, object], query: dict[str, object]) -> bool:
        for key, value in query.items():
            if key == "$or":
                if not any(cls._matches(doc, branch) for branch in value):
                    return False
            elif not cls._match_field(doc.get(key), value):
                return False
        return True

    @staticmethod
    def _apply_update(doc: dict[str, object], update: dict[str, object]) -> None:
        for key, val in update.get("$set", {}).items():
            doc[key] = deepcopy(val)
        for key, inc in update.get("$inc", {}).items():
            current = doc.get(key, 0)
            doc[key] = (current if isinstance(current, (int, float)) else 0) + inc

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

    def update_one(
        self,
        filter_query: dict[str, object],
        update: dict[str, object],
        upsert: bool = False,
    ) -> SimpleNamespace:
        with self._lock:
            for doc in self._docs:
                if self._matches(doc, filter_query):
                    self._apply_update(doc, update)
                    return SimpleNamespace(matched_count=1, modified_count=1)
            if upsert:
                new_doc = {
                    key: deepcopy(val)
                    for key, val in filter_query.items()
                    if not key.startswith("$") and not isinstance(val, dict)
                }
                self._apply_update(new_doc, update)
                self._docs.append(new_doc)
                return SimpleNamespace(matched_count=0, modified_count=0)
        return SimpleNamespace(matched_count=0, modified_count=0)

    def find_one_and_update(
        self,
        filter_query: dict[str, object],
        update: dict[str, object],
        *,
        upsert: bool = False,
        sort: list[tuple[str, int]] | None = None,
        return_document: object = ReturnDocument.BEFORE,
    ) -> dict[str, object] | None:
        with self._lock:
            candidates = [
                (idx, doc) for idx, doc in enumerate(self._docs) if self._matches(doc, filter_query)
            ]
            if candidates:
                if sort:
                    sort_field, sort_dir = sort[0]
                    candidates.sort(
                        key=lambda pair: FakeCursor._sort_key(pair[1], sort_field),
                        reverse=sort_dir < 0,
                    )
                _, target = candidates[0]
                before = deepcopy(target)
                self._apply_update(target, update)
                if return_document == ReturnDocument.AFTER:
                    return deepcopy(target)
                return before
            if not upsert:
                return None
            new_doc = {
                key: deepcopy(val)
                for key, val in filter_query.items()
                if not key.startswith("$") and not isinstance(val, dict)
            }
            self._apply_update(new_doc, update)
            self._docs.append(new_doc)
            return deepcopy(new_doc) if return_document == ReturnDocument.AFTER else None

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

    def find_one_and_delete(self, filter_query: dict[str, object]) -> dict[str, object] | None:
        with self._lock:
            for index, doc in enumerate(self._docs):
                if self._matches(doc, filter_query):
                    return deepcopy(self._docs.pop(index))
        return None

    def delete_many(self, filter_query: dict[str, object]) -> SimpleNamespace:
        with self._lock:
            kept = [doc for doc in self._docs if not self._matches(doc, filter_query)]
            deleted = len(self._docs) - len(kept)
            self._docs = kept
        return SimpleNamespace(deleted_count=deleted)

    def find_one(
        self,
        filter_query: dict[str, object],
        projection: dict[str, int] | None = None,
    ) -> dict[str, object] | None:
        with self._lock:
            for doc in self._docs:
                if self._matches(doc, filter_query):
                    return self._project_doc(doc, projection)
        return None

    @classmethod
    def _project_doc(
        cls,
        doc: dict[str, object],
        projection: dict[str, int] | None,
    ) -> dict[str, object]:
        if not projection:
            return deepcopy(doc)
        include_paths = [path for path, flag in projection.items() if flag]
        if not include_paths:
            result = deepcopy(doc)
            for path, flag in projection.items():
                if not flag:
                    result.pop(path, None)
            return result

        result: dict[str, object] = {}
        if projection.get("_id", 1) != 0 and "_id" in doc:
            result["_id"] = deepcopy(doc["_id"])
        for path in include_paths:
            parts = path.split(".")
            cls._copy_projected_path(doc, result, parts)
        return result

    @classmethod
    def _copy_projected_path(
        cls,
        src: object,
        dst: dict[str, object],
        parts: list[str],
    ) -> None:
        if not isinstance(src, dict) or not parts:
            return
        head = parts[0]
        if head not in src:
            return
        if len(parts) == 1:
            dst[head] = deepcopy(src[head])
            return
        val = src[head]
        if isinstance(val, dict):
            target_sub = dst.setdefault(head, {})
            if isinstance(target_sub, dict):
                cls._copy_projected_path(val, target_sub, parts[1:])
        elif isinstance(val, list):
            target_list = dst.setdefault(head, [{} for _ in val])
            if isinstance(target_list, list):
                for idx, elem in enumerate(val):
                    if isinstance(elem, dict) and isinstance(target_list[idx], dict):
                        cls._copy_projected_path(elem, target_list[idx], parts[1:])

    def find(
        self,
        query: dict[str, object] | None = None,
        projection: dict[str, int] | None = None,
    ) -> FakeCursor:
        query = query or {}
        with self._lock:
            matches = [
                self._project_doc(doc, projection)
                for doc in self._docs
                if self._matches(doc, query)
            ]
        return FakeCursor(matches)

    def count_documents(self, query: dict[str, object] | None = None) -> int:
        query = query or {}
        with self._lock:
            return sum(1 for doc in self._docs if self._matches(doc, query))

    @classmethod
    def _eval_agg_expr(cls, doc: dict[str, object], expr: object) -> object:
        if isinstance(expr, str) and expr.startswith("$"):
            current: object = doc
            for part in expr[1:].split("."):
                if not isinstance(current, dict) or part not in current:
                    return None
                current = current[part]
            return current
        if isinstance(expr, dict):
            if "$ifNull" in expr:
                val_expr, default_expr = expr["$ifNull"]
                val = cls._eval_agg_expr(doc, val_expr)
                return cls._eval_agg_expr(doc, default_expr) if val is None else val
            if "$cond" in expr:
                cond, then_expr, else_expr = expr["$cond"]
                return (
                    cls._eval_agg_expr(doc, then_expr)
                    if cls._eval_agg_expr(doc, cond)
                    else cls._eval_agg_expr(doc, else_expr)
                )
            if "$in" in expr:
                item_expr, list_expr = expr["$in"]
                item = cls._eval_agg_expr(doc, item_expr)
                items = cls._eval_agg_expr(doc, list_expr)
                return item in items if isinstance(items, list) else False
            if "$eq" in expr:
                left, right = expr["$eq"]
                return cls._eval_agg_expr(doc, left) == cls._eval_agg_expr(doc, right)
            if "$gt" in expr:
                left, right = expr["$gt"]
                lv = cls._eval_agg_expr(doc, left)
                rv = cls._eval_agg_expr(doc, right)
                return lv is not None and rv is not None and lv > rv
        return expr

    def aggregate(self, pipeline: list[dict[str, object]]) -> list[dict[str, object]]:
        with self._lock:
            docs = [deepcopy(doc) for doc in self._docs]
        for stage in pipeline:
            if "$match" in stage:
                match_q = stage["$match"]
                docs = [doc for doc in docs if self._matches(doc, match_q)]
            elif "$group" in stage:
                group_spec = stage["$group"]
                if not docs:
                    return []
                buckets: dict[object, dict[str, object]] = {}
                for doc in docs:
                    group_id = self._eval_agg_expr(doc, group_spec.get("_id"))
                    acc = buckets.setdefault(group_id, {"_id": group_id})
                    for field, op in group_spec.items():
                        if field == "_id":
                            continue
                        if isinstance(op, dict) and "$sum" in op:
                            val = self._eval_agg_expr(doc, op["$sum"])
                            numeric = val if isinstance(val, (int, float)) else 0
                            acc[field] = acc.get(field, 0) + numeric
                docs = list(buckets.values())
        return docs


class FakeDatabase:
    def __init__(self) -> None:
        self._collections: dict[str, FakeCollection] = {}

    def command(self, name: str) -> dict[str, object]:
        if name == "ping":
            return {"ok": 1.0}
        raise ValueError(f"Unsupported fake command: {name!r}")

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
                event_name = line[len("event: ") :].strip()
            elif line.startswith("data: "):
                data_raw = line[len("data: ") :].strip()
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

    @patch("backend.services.analysis_runner.run_analysis")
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
        "backend.services.analysis_runner.run_analysis",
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

        def spy_publish(
            analysis_id: str,
            event_type: str,
            data: dict[str, object],
            db=None,
        ) -> None:
            received_events.append((event_type, data))
            original_publish(analysis_id, event_type, data, db=db)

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
            (
                ConnectionError("Failed to connect to internal-service.local"),
                "UPSTREAM_SERVICE_ERROR",
            ),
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
            with patch("backend.services.analysis_runner.run_analysis", side_effect=exc):
                execute_analysis(analysis.id, self.db, self.broker)

            fetched = self.client.get(f"/api/analyses/{analysis.id}").json()
            self.assertEqual(fetched["status"], "failed")
            self.assertEqual(fetched["error_code"], expected_code)
            self.assertNotIn("10.0.0.42", fetched["error"])
            self.assertNotIn("internal-service.local", fetched["error"])
            self.assertNotIn("/srv/app/agent.py", fetched["error"])
            self.assertNotIn("GROQ_API_KEY", fetched["error"])

    def test_list_and_get_analyses_order_filter_and_404(self):
        now = datetime.now(UTC)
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
        listed_body = listed.json()
        self.assertEqual(
            [item["id"] for item in listed_body["items"]],
            ["analysis-new", "analysis-old"],
        )
        self.assertFalse(listed_body["has_more"])
        self.assertIsNone(listed_body["next_cursor"])
        for summary_item in listed_body["items"]:
            self.assertNotIn("trace", summary_item)
            self.assertNotIn("agent_states", summary_item)
            self.assertNotIn("report", summary_item)
            self.assertNotIn("plan", summary_item)

        with patch(
            "backend.models.analyses.load_traces",
            side_effect=AssertionError("N+1 load_traces called!"),
        ):
            page1 = self.client.get("/api/analyses?limit=1")
            self.assertEqual(page1.status_code, 200)
            page1_body = page1.json()
            self.assertEqual([item["id"] for item in page1_body["items"]], ["analysis-new"])
            self.assertTrue(page1_body["has_more"])
            self.assertIsNotNone(page1_body["next_cursor"])

            page2 = self.client.get(f"/api/analyses?limit=1&cursor={page1_body['next_cursor']}")
            self.assertEqual(page2.status_code, 200)
            page2_body = page2.json()
            self.assertEqual([item["id"] for item in page2_body["items"]], ["analysis-old"])
            self.assertFalse(page2_body["has_more"])
            self.assertIsNone(page2_body["next_cursor"])

        bad_cursor = self.client.get("/api/analyses?cursor=not-a-valid-cursor")
        self.assertEqual(bad_cursor.status_code, 422)

        filtered = self.client.get("/api/analyses?status=approved&limit=1")
        self.assertEqual(filtered.status_code, 200)
        self.assertEqual(
            [item["id"] for item in filtered.json()["items"]],
            ["analysis-old"],
        )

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

        subscribed = threading.Event()
        original_subscribe = self.broker.subscribe

        def spy_subscribe(analysis_id: str, loop):
            queue = original_subscribe(analysis_id, loop)
            if analysis_id == analysis.id:
                subscribed.set()
            return queue

        def publish_updates() -> None:
            subscribed.wait(timeout=2.0)
            time.sleep(0.02)
            analysis.status = "running"
            save_analysis(self.db, analysis)
            self.broker.publish(
                analysis.id,
                "region_started",
                {"id": analysis.id, "status": "running", "region": "North America"},
            )
            time.sleep(0.02)
            analysis.status = "awaiting_approval"
            save_analysis(self.db, analysis)
            self.broker.publish(
                analysis.id,
                "report_completed",
                {"id": analysis.id, "status": "awaiting_approval"},
            )

        with patch.object(self.broker, "subscribe", side_effect=spy_subscribe):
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
