import threading
import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient
from backend.services.agent import AnalysisCancelledError, run_analysis
from backend.models import (
    ANALYSIS_JOBS_COLLECTION,
    load_analysis,
    load_traces,
    save_analysis,
)
from backend.main import app
from backend.services.prompts import build_planner_prompt, build_research_prompt
from backend.services.job_queue import enqueue_analysis_job
from backend.services import AnalysisEventBroker, execute_analysis
from backend.models.schemas import Analysis, TraceEvent
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth


class HitlLifecycleTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        self.broker = AnalysisEventBroker(db=self.db)
        app.state.database = self.db
        app.state.event_broker = self.broker
        app.state.rate_limiter = None
        self.user, headers, _ = create_test_auth(self.db)
        self.other_user, other_headers, _ = create_test_auth(
            self.db,
            name="Other User",
            email="other@terravyn.dev",
        )
        self.client = TestClient(app)
        self.client.headers.update(headers)
        self.other_headers = other_headers

    def tearDown(self) -> None:
        app.state.database = None
        app.state.event_broker = None
        app.state.rate_limiter = None

    def test_reject_analysis_transitions_status_and_validates_state_and_owner(self):
        awaiting = Analysis(
            id="reject-ready-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        save_analysis(self.db, awaiting)

        forbidden = self.client.post(
            "/api/analyses/reject-ready-1/reject",
            headers=self.other_headers,
            json={"reason": "Unauthorized attempt"},
        )
        self.assertEqual(forbidden.status_code, 403)

        rejected = self.client.post(
            "/api/analyses/reject-ready-1/reject",
            json={"reason": "Need stronger regulatory evidence"},
        )
        self.assertEqual(rejected.status_code, 200)
        body = rejected.json()
        self.assertEqual(body["status"], "rejected")
        self.assertEqual(
            body["rejection_reason"],
            "Need stronger regulatory evidence",
        )
        self.assertIsNotNone(body["rejected_at"])
        self.assertEqual(body["trace"][-1]["stage"], "user_rejected")

        repeat = self.client.post("/api/analyses/reject-ready-1/reject")
        self.assertEqual(repeat.status_code, 409)

    def test_cancel_active_analysis_marks_cancelled_and_stops_execution_cooperatively(self):
        running = Analysis(
            id="cancel-active-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
        )
        save_analysis(self.db, running)
        enqueue_analysis_job(self.db, running.id)

        forbidden = self.client.post(
            "/api/analyses/cancel-active-1/cancel",
            headers=self.other_headers,
        )
        self.assertEqual(forbidden.status_code, 403)

        cancelled = self.client.post("/api/analyses/cancel-active-1/cancel")
        self.assertEqual(cancelled.status_code, 200)
        body = cancelled.json()
        self.assertEqual(body["status"], "cancelled")
        self.assertEqual(body["error_code"], "USER_CANCELLED")
        self.assertEqual(body["trace"][-1]["stage"], "user_cancelled")

        job = self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": "cancel-active-1"})
        self.assertEqual(job["last_error_code"], "USER_CANCELLED")
        self.assertEqual(job["status"], "failed")

        # Cooperative check inside execute_analysis & run_analysis respects cancelled state.
        result = execute_analysis("cancel-active-1", self.db, self.broker)
        self.assertEqual(result.status, "cancelled")

        with (
            patch.dict("os.environ", {"GROQ_API_KEY": "k", "GROQ_MODEL": "m"}),
            patch("backend.services.agent.Groq"),
        ):
            with self.assertRaises(AnalysisCancelledError):
                run_analysis(running, should_cancel=lambda: True)

        # Terminal runs cannot be cancelled again.
        again = self.client.post("/api/analyses/cancel-active-1/cancel")
        self.assertEqual(again.status_code, 409)

    @patch("backend.services.analysis_runner.run_analysis")
    def test_rerun_with_feedback_resets_state_and_passes_feedback_into_prompts(
        self,
        run_analysis_mock,
    ):
        rejected = Analysis(
            id="rerun-1",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="rejected",
            rejection_reason="Missing retail distribution details",
            trace=[
                TraceEvent(
                    seq=1,
                    kind="decision",
                    stage="user_rejected",
                    summary="Rejected",
                )
            ],
        )
        save_analysis(self.db, rejected)

        blank_feedback = self.client.post(
            "/api/analyses/rerun-1/rerun",
            json={"feedback": "   "},
        )
        self.assertEqual(blank_feedback.status_code, 422)

        def complete_rerun(analysis: Analysis, on_progress=None, should_cancel=None):
            self.assertEqual(
                analysis.feedback,
                "Focus on corporate gifting and retail wholesale",
            )
            self.assertIn("user_feedback", build_planner_prompt(analysis))
            self.assertIn(
                "Focus on corporate gifting and retail wholesale",
                build_research_prompt(analysis, "North America", "demand", "Q?"),
            )
            analysis.status = "awaiting_approval"
            return analysis

        run_analysis_mock.side_effect = complete_rerun

        rerun_resp = self.client.post(
            "/api/analyses/rerun-1/rerun",
            json={"feedback": "Focus on corporate gifting and retail wholesale"},
        )
        self.assertEqual(rerun_resp.status_code, 200)
        self.assertEqual(
            rerun_resp.json()["feedback"],
            "Focus on corporate gifting and retail wholesale",
        )
        run_analysis_mock.assert_called_once()

        persisted = load_analysis(self.db, "rerun-1")
        self.assertEqual(persisted.status, "awaiting_approval")
        self.assertIsNone(persisted.rejection_reason)
        self.assertTrue(any(e.stage == "user_rerun_requested" for e in persisted.trace))

    def test_delete_analysis_cascades_and_blocks_active_or_unauthorized_deletes(self):
        active = Analysis(
            id="delete-active",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="running",
        )
        terminal = Analysis(
            id="delete-done",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="cancelled",
            trace=[TraceEvent(seq=1, kind="decision", stage="user_cancelled", summary="Cancelled")],
        )
        save_analysis(self.db, active)
        save_analysis(self.db, terminal)
        enqueue_analysis_job(self.db, terminal.id)

        self.assertEqual(
            self.client.delete("/api/analyses/delete-active").status_code,
            409,
        )
        self.assertEqual(
            self.client.delete(
                "/api/analyses/delete-done",
                headers=self.other_headers,
            ).status_code,
            403,
        )

        deleted = self.client.delete("/api/analyses/delete-done")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(deleted.json(), {"status": "deleted", "id": "delete-done"})
        self.assertIsNone(load_analysis(self.db, "delete-done"))
        self.assertEqual(load_traces(self.db, "delete-done"), [])
        self.assertIsNone(
            self.db[ANALYSIS_JOBS_COLLECTION].find_one({"analysis_id": "delete-done"})
        )
        self.assertEqual(
            self.client.get("/api/analyses/delete-done").status_code,
            404,
        )

    def test_concurrent_approve_and_reject_only_one_wins(self):
        analysis = Analysis(
            id="race-approve-reject",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="awaiting_approval",
        )
        save_analysis(self.db, analysis)

        barrier = threading.Barrier(2)
        results: list[tuple[str, int]] = []
        results_lock = threading.Lock()

        def call_endpoint(action: str) -> None:
            client = TestClient(app)
            client.headers.update(self.client.headers)
            barrier.wait()
            resp = client.post(f"/api/analyses/race-approve-reject/{action}")
            with results_lock:
                results.append((action, resp.status_code))

        t1 = threading.Thread(target=call_endpoint, args=("approve",))
        t2 = threading.Thread(target=call_endpoint, args=("reject",))
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        codes = sorted(code for _, code in results)
        self.assertEqual(codes, [200, 409])
        persisted = load_analysis(self.db, "race-approve-reject")
        self.assertIn(persisted.status, {"approved", "rejected"})
        decision_traces = [
            t
            for t in load_traces(self.db, "race-approve-reject")
            if t.stage in {"user_approved", "user_rejected"}
        ]
        self.assertEqual(len(decision_traces), 1)

    def test_concurrent_delete_only_one_succeeds(self):
        analysis = Analysis(
            id="race-delete",
            owner_id=self.user.id,
            product="Bottle",
            price_band="mid-range",
            target_customer="commuters",
            regions=["North America"],
            status="failed",
        )
        save_analysis(self.db, analysis)

        barrier = threading.Barrier(2)
        codes: list[int] = []
        lock = threading.Lock()

        def call_delete() -> None:
            client = TestClient(app)
            client.headers.update(self.client.headers)
            barrier.wait()
            resp = client.delete("/api/analyses/race-delete")
            with lock:
                codes.append(resp.status_code)

        t1 = threading.Thread(target=call_delete)
        t2 = threading.Thread(target=call_delete)
        t1.start()
        t2.start()
        t1.join(timeout=10)
        t2.join(timeout=10)

        self.assertEqual(sorted(codes), [200, 404])
        self.assertIsNone(load_analysis(self.db, "race-delete"))


if __name__ == "__main__":
    unittest.main()
