import unittest

from fastapi.testclient import TestClient
from backend.middleware.auth import SESSION_COOKIE_NAME
from backend.main import app
from backend.models.analyses import save_analysis
from backend.models.schemas import Analysis
from backend.tests.test_analysis_routes import FakeDatabase, create_test_auth
from starlette.websockets import WebSocketDisconnect


class CommentWebSocketTests(unittest.TestCase):
    def setUp(self) -> None:
        self.db = FakeDatabase()
        app.state.database = self.db
        self.client = TestClient(app)

        self.alice, self.alice_headers, alice_token = create_test_auth(
            self.db,
            name="Alice",
            email="alice@ws.test",
        )
        self.alice_ws_headers = {"cookie": f"{SESSION_COOKIE_NAME}={alice_token}"}
        self.bob, self.bob_headers, bob_token = create_test_auth(
            self.db,
            name="Bob",
            email="bob@ws.test",
        )
        self.bob_ws_headers = {"cookie": f"{SESSION_COOKIE_NAME}={bob_token}"}
        self.outsider, self.outsider_headers, outsider_token = create_test_auth(
            self.db,
            name="Eve",
            email="eve@ws.test",
        )
        self.outsider_ws_headers = {"cookie": f"{SESSION_COOKIE_NAME}={outsider_token}"}

        # Create workspace owned by Alice and invite Bob as viewer.
        ws_resp = self.client.post(
            "/api/v1/workspaces",
            json={"name": "WS Team"},
            headers=self.alice_headers,
        )
        self.assertEqual(ws_resp.status_code, 201)
        self.workspace_id = ws_resp.json()["id"]

        inv_resp = self.client.post(
            f"/api/v1/workspaces/{self.workspace_id}/members",
            json={"email": "bob@ws.test", "role": "viewer"},
            headers=self.alice_headers,
        )
        self.assertEqual(inv_resp.status_code, 200)

        self.analysis = Analysis(
            id="ws-run-1",
            owner_id=self.alice.id,
            workspace_id=self.workspace_id,
            product="Smart Solar Charger",
            price_band="mid-range",
            target_customer="Campers",
            regions=["India"],
            status="awaiting_approval",
        )
        save_analysis(self.db, self.analysis)

    def tearDown(self) -> None:
        self.client.close()
        app.state.database = None

    def test_rejects_unauthenticated_and_non_member_connections(self) -> None:
        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect("/api/v1/analyses/ws-run-1/comments/ws"):
                pass

        with self.assertRaises(WebSocketDisconnect):
            with self.client.websocket_connect(
                "/api/v1/analyses/ws-run-1/comments/ws",
                headers=self.outsider_ws_headers,
            ):
                pass

    def test_broadcasts_presence_typing_comments_and_enforces_delete_rbac(self) -> None:
        with (
            self.client.websocket_connect(
                "/api/v1/analyses/ws-run-1/comments/ws",
                headers=self.alice_ws_headers,
            ) as alice_ws,
            self.client.websocket_connect(
                "/api/v1/analyses/ws-run-1/comments/ws",
                headers=self.bob_ws_headers,
            ) as bob_ws,
        ):
            alice_connected = alice_ws.receive_json()
            self.assertEqual(alice_connected["type"], "connected")
            self.assertEqual(alice_connected["online_count"], 1)
            self.assertEqual(alice_connected["role"], "owner")

            bob_connected = bob_ws.receive_json()
            self.assertEqual(bob_connected["type"], "connected")
            self.assertEqual(bob_connected["online_count"], 2)
            self.assertEqual(bob_connected["role"], "viewer")

            alice_presence = alice_ws.receive_json()
            self.assertEqual(alice_presence, {"type": "presence", "online_count": 2})

            # Typing indicator goes to peer only.
            bob_ws.send_json({"type": "typing"})
            typing_msg = alice_ws.receive_json()
            self.assertEqual(typing_msg["type"], "typing")
            self.assertEqual(typing_msg["name"], "Bob")

            # Alice posts comment over WS -> both receive it instantly.
            alice_ws.send_json({"type": "comment", "body": "Ready for launch!"})
            alice_msg = alice_ws.receive_json()
            bob_msg = bob_ws.receive_json()
            self.assertEqual(alice_msg["type"], "comment_created")
            self.assertEqual(bob_msg["type"], "comment_created")
            comment_id = alice_msg["comment"]["id"]
            self.assertEqual(bob_msg["comment"]["body"], "Ready for launch!")

            # Viewer Bob cannot delete owner Alice's comment.
            bob_ws.send_json({"type": "delete", "comment_id": comment_id})
            err_msg = bob_ws.receive_json()
            self.assertEqual(err_msg["type"], "error")

            # Owner Alice deletes comment -> both receive deletion event.
            alice_ws.send_json({"type": "delete", "comment_id": comment_id})
            self.assertEqual(
                alice_ws.receive_json(),
                {"type": "comment_deleted", "comment_id": comment_id},
            )
            self.assertEqual(
                bob_ws.receive_json(),
                {"type": "comment_deleted", "comment_id": comment_id},
            )

            # Ping/pong health check.
            alice_ws.send_json({"type": "ping"})
            self.assertEqual(alice_ws.receive_json(), {"type": "pong"})


if __name__ == "__main__":
    unittest.main()
