import base64
import unittest

from fastapi.testclient import TestClient
from backend.models import (
    DOCUMENT_CHUNKS_COLLECTION,
    DOCUMENTS_COLLECTION,
    ensure_indexes,
)
from backend.models.documents import (
    SearchPrivateDocumentsInput,
    private_docs_context,
    search_private_documents,
)
from backend.main import app
from backend.middleware.rate_limit import SlidingWindowRateLimiter
from backend.services.event_broker import AnalysisEventBroker
from backend.tests.test_analysis_routes import FakeDatabase


def _b64(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


class PrivateDocumentsRagTests(unittest.TestCase):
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

    def test_ensure_indexes_creates_document_indexes(self) -> None:
        ensure_indexes(self.db)
        doc_keys = [spec for spec, _kwargs in self.db[DOCUMENTS_COLLECTION].indexes]
        chunk_keys = [spec for spec, _kwargs in self.db[DOCUMENT_CHUNKS_COLLECTION].indexes]
        self.assertIn([("id", 1)], doc_keys)
        self.assertIn([("owner_id", 1), ("created_at", -1)], doc_keys)
        self.assertIn([("owner_id", 1), ("document_id", 1), ("chunk_index", 1)], chunk_keys)

    def test_upload_csv_search_isolation_tool_handler_and_delete(self) -> None:
        alice = self._register("Alice Doc", "alice.doc@example.com")
        bob = self._register("Bob Doc", "bob.doc@example.com")
        alice_headers = {"Authorization": f"Bearer {alice['token']}"}
        bob_headers = {"Authorization": f"Bearer {bob['token']}"}

        csv_body = (
            "region,quarterly_revenue,avg_price\n"
            "Western Europe,420000,49\n"
            "North America,310000,45\n"
        )
        upload_res = self.client.post(
            "/api/v1/documents",
            json={"filename": "sales_q4.csv", "content_base64": _b64(csv_body)},
            headers=alice_headers,
        )
        self.assertEqual(upload_res.status_code, 201)
        doc_id = upload_res.json()["id"]
        self.assertEqual(upload_res.json()["file_type"], "csv")
        self.assertGreaterEqual(upload_res.json()["chunk_count"], 1)

        # Unsupported extension rejected.
        bad_ext = self.client.post(
            "/api/v1/documents",
            json={"filename": "malware.exe", "content_base64": _b64("nope")},
            headers=alice_headers,
        )
        self.assertEqual(bad_ext.status_code, 400)

        # Alice finds her Western Europe revenue row.
        search_res = self.client.post(
            "/api/v1/documents/search",
            json={"query": "Western Europe revenue 420000", "top_k": 3},
            headers=alice_headers,
        )
        self.assertEqual(search_res.status_code, 200)
        hits = search_res.json()
        self.assertEqual(len(hits), 1)
        self.assertIn("420000", hits[0]["content"])

        # Tool handler under private_docs_context returns owner-scoped evidence.
        with private_docs_context(self.db, alice["user"]["id"], [doc_id]):
            tool_out = search_private_documents(
                SearchPrivateDocumentsInput(query="Western Europe 420000", top_k=2)
            )
            self.assertEqual(tool_out["source_type"], "private_document")
            self.assertEqual(len(tool_out["results"]), 1)

        # Bob cannot list, search, attach, or delete Alice's document.
        self.assertEqual(
            self.client.get("/api/v1/documents", headers=bob_headers).json(),
            [],
        )
        self.assertEqual(
            self.client.post(
                "/api/v1/documents/search",
                json={"query": "420000"},
                headers=bob_headers,
            ).json(),
            [],
        )
        attach_res = self.client.post(
            "/api/v1/analyses",
            json={
                "product": "Water Bottle",
                "price_band": "mid-range",
                "target_customer": "Commuters",
                "regions": ["Western Europe"],
                "document_ids": [doc_id],
            },
            headers=bob_headers,
        )
        self.assertEqual(attach_res.status_code, 404)
        self.assertEqual(
            self.client.delete(f"/api/v1/documents/{doc_id}", headers=bob_headers).status_code,
            404,
        )

        # Alice deletes her document and chunks cascade.
        del_res = self.client.delete(f"/api/v1/documents/{doc_id}", headers=alice_headers)
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(
            self.db[DOCUMENT_CHUNKS_COLLECTION].find_one({"document_id": doc_id})
        )

    def test_account_deletion_cascades_documents_and_chunks(self) -> None:
        alice = self._register("Alice DelDoc", "alice.deldoc@example.com")
        headers = {"Authorization": f"Bearer {alice['token']}"}
        self.client.post(
            "/api/v1/documents",
            json={"filename": "memo.md", "content_base64": _b64("Pricing memo for EU.")},
            headers=headers,
        )
        del_res = self.client.post(
            "/api/v1/auth/delete-account",
            json={"password": "SecretPass123!"},
            headers=headers,
        )
        self.assertEqual(del_res.status_code, 200)
        self.assertIsNone(
            self.db[DOCUMENTS_COLLECTION].find_one({"owner_id": alice["user"]["id"]})
        )
        self.assertIsNone(
            self.db[DOCUMENT_CHUNKS_COLLECTION].find_one({"owner_id": alice["user"]["id"]})
        )


if __name__ == "__main__":
    unittest.main()
