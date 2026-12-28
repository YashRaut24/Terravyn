import unittest

from fastapi.testclient import TestClient
from backend.models import (
    ANALYSIS_COMMENTS_COLLECTION,
    WORKSPACES_COLLECTION,
    ensure_indexes,
    save_analysis,
)
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.models.schemas import Analysis
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


class WorkspacesAndCommentsTests(unittest.TestCase):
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

    def _register(self, name: str, email: str) -> dict:
        res = self.client.post(
            "/api/v1/auth/register",
            json={"name": name, "email": email, "password": "SecretPass123!"},
        )
        self.assertEqual(res.status_code, 201)
        return res.json()

    def test_ensure_indexes_creates_workspace_and_comment_indexes(self) -> None:
        ensure_indexes(self.db)
        ws_keys = [spec for spec, _kwargs in self.db[WORKSPACES_COLLECTION].indexes]
        cmt_keys = [spec for spec, _kwargs in self.db[ANALYSIS_COMMENTS_COLLECTION].indexes]
        self.assertIn([("id", 1)], ws_keys)
        self.assertIn([("member_ids", 1)], ws_keys)
        self.assertIn([("analysis_id", 1), ("created_at", 1)], cmt_keys)

    def test_rbac_sharing_comments_and_approver_gate(self) -> None:
        alice = self._register("Alice Owner", "alice.ws@example.com")
        bob = self._register("Bob Viewer", "bob.ws@example.com")
        carol = self._register("Carol Approver", "carol.ws@example.com")
        dave = self._register("Dave Outsider", "dave.ws@example.com")

        h_alice = {"Authorization": f"Bearer {alice['token']}"}
        h_bob = {"Authorization": f"Bearer {bob['token']}"}
        h_carol = {"Authorization": f"Bearer {carol['token']}"}
        h_dave = {"Authorization": f"Bearer {dave['token']}"}

        # Alice creates a workspace and invites Bob (viewer) + Carol (approver).
        ws = self.client.post(
            "/api/v1/workspaces",
            json={"name": "EU Launch Team"},
            headers=h_alice,
        ).json()
        ws_id = ws["id"]
        self.assertEqual(ws["my_role"], "owner")

        self.assertEqual(
            self.client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                json={"email": "bob.ws@example.com", "role": "viewer"},
                headers=h_alice,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/workspaces/{ws_id}/members",
                json={"email": "carol.ws@example.com", "role": "approver"},
                headers=h_alice,
            ).status_code,
            200,
        )

        # Alice creates an awaiting_approval analysis and shares it to the workspace.
        save_analysis(
            self.db,
            Analysis(
                id="ws-run-1",
                owner_id=alice["user"]["id"],
                product="Smart Thermostat",
                price_band="mid-range",
                target_customer="Homeowners",
                regions=["Western Europe"],
                status="awaiting_approval",
            ),
        )
        self.assertEqual(
            self.client.post(
                f"/api/v1/workspaces/{ws_id}/analyses/ws-run-1/share",
                headers=h_alice,
            ).status_code,
            200,
        )

        # Outsider Dave is blocked from everything.
        self.assertEqual(
            self.client.get(f"/api/v1/workspaces/{ws_id}/analyses", headers=h_dave).status_code,
            403,
        )
        self.assertEqual(
            self.client.get("/api/v1/analyses/ws-run-1", headers=h_dave).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/analyses/ws-run-1/comments",
                json={"body": "Sneaking in"},
                headers=h_dave,
            ).status_code,
            403,
        )

        # Viewer Bob can read and comment, but CANNOT approve or reject.
        self.assertEqual(
            self.client.get("/api/v1/analyses/ws-run-1", headers=h_bob).status_code,
            200,
        )
        bob_comment = self.client.post(
            "/api/v1/analyses/ws-run-1/comments",
            json={"body": "Check CE compliance before approving."},
            headers=h_bob,
        )
        self.assertEqual(bob_comment.status_code, 201)
        self.assertEqual(bob_comment.json()["author_role"], "viewer")
        self.assertEqual(
            self.client.post(
                "/api/v1/analyses/ws-run-1/approve",
                json={"approved_region": "Western Europe"},
                headers=h_bob,
            ).status_code,
            403,
        )

        # Approver Carol CAN approve the shared analysis!
        approved = self.client.post(
            "/api/v1/analyses/ws-run-1/approve",
            json={"approved_region": "Western Europe", "note": "Looks solid."},
            headers=h_carol,
        )
        self.assertEqual(approved.status_code, 200)
        self.assertEqual(approved.json()["status"], "approved")
        self.assertEqual(approved.json()["approved_region"], "Western Europe")

        # Promote Bob to approver, then remove Bob.
        self.assertEqual(
            self.client.patch(
                f"/api/v1/workspaces/{ws_id}/members/{bob['user']['id']}",
                json={"role": "approver"},
                headers=h_alice,
            ).status_code,
            200,
        )
        self.assertEqual(
            self.client.delete(
                f"/api/v1/workspaces/{ws_id}/members/{bob['user']['id']}",
                headers=h_alice,
            ).status_code,
            200,
        )
        # Bob loses access after removal.
        self.assertEqual(
            self.client.get("/api/v1/analyses/ws-run-1", headers=h_bob).status_code,
            403,
        )

        # Deleting the analysis cascades comment deletion.
        self.assertEqual(
            self.client.delete("/api/v1/analyses/ws-run-1", headers=h_alice).status_code,
            200,
        )
        self.assertIsNone(
            self.db[ANALYSIS_COMMENTS_COLLECTION].find_one({"analysis_id": "ws-run-1"})
        )


if __name__ == "__main__":
    unittest.main()
