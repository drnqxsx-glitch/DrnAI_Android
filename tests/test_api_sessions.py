import base64
import hashlib
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest.mock import patch, AsyncMock

os.environ.setdefault("ADMIN_ID", "999999999")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import api_server
from fastapi.testclient import TestClient


class ApiSessionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = api_server.bot.DB_PATH
        api_server.bot.DB_PATH = str(Path(self.tmp.name) / "api.sqlite3")
        api_server.bot.init_db()
        api_server.bot.init_lang_db()
        api_server.bot.init_admin_db()
        api_server.init_api_schema()
        api_server._PAIR_ATTEMPTS.clear()
        api_server._last_request.clear()
        api_server._chat_locks.clear()
        api_server._image_last_request.clear()
        api_server._image_locks.clear()
        self.client = TestClient(api_server.app)

    def tearDown(self):
        self.client.close()
        api_server.bot.DB_PATH = self.old_db
        self.tmp.cleanup()

    def pair_user(self, user_id=123458, code="12345678"):
        now = datetime.now(timezone.utc)
        with api_server.bot.db() as conn:
            conn.execute(
                "INSERT INTO app_pair_codes(code_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (hashlib.sha256(code.encode()).hexdigest(), user_id,
                 (now + timedelta(minutes=5)).isoformat(), now.isoformat()),
            )
        response = self.client.post("/v1/auth/pair", json={"code": code})
        self.assertEqual(response.status_code, 200, response.text)
        return {"Authorization": f"Bearer {response.json()['access_token']}"}

    def _paired_headers(self):
        return self.pair_user()

    def test_pair_code_is_single_use_and_session_can_be_revoked(self):
        headers = self._paired_headers()
        self.assertEqual(self.client.get("/v1/me", headers=headers).status_code, 200)
        replay = self.client.post("/v1/auth/pair", json={"code": "12345678"})
        self.assertEqual(replay.status_code, 400)
        revoked = self.client.delete("/v1/auth/session", headers=headers)
        self.assertEqual(revoked.status_code, 200, revoked.text)
        self.assertEqual(self.client.get("/v1/me", headers=headers).status_code, 401)

    def test_expired_session_is_deleted(self):
        token = "x" * 48
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        old = (datetime.now(timezone.utc) - timedelta(days=40)).isoformat()
        with api_server.bot.db() as conn:
            conn.execute(
                "INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",
                (token_hash, 123457, old, old),
            )
        response = self.client.get("/v1/me", headers={"Authorization": f"Bearer {token}"})
        self.assertEqual(response.status_code, 401)
        with api_server.bot.db() as conn:
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM app_sessions WHERE token_hash=?", (token_hash,)
            ).fetchone())

    def test_model_selection_rejects_unapproved_provider(self):
        headers = self._paired_headers()
        response = self.client.post(
            "/v1/models", headers=headers,
            json={"provider": "kaya", "model": "openai/gpt-6.3-astra"},
        )
        self.assertEqual(response.status_code, 400)
        self.assertEqual(api_server.bot.selected_provider(123458), "inferway")

    def test_model_selection_validates_against_live_catalog(self):
        headers = self._paired_headers()
        with patch.object(api_server.bot, "fetch_provider_models", new=AsyncMock(return_value=[
            ("safe-model", "Safe Model", "free", "", 0)
        ])):
            response = self.client.post(
                "/v1/models", headers=headers,
                json={"provider": "inferway", "model": "safe-model"},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(api_server.bot.selected_provider(123458), "inferway")
        self.assertEqual(api_server.bot.selected_model(123458, "inferway"), "safe-model")

    def test_free_image_route_records_success_and_usage(self):
        headers = self._paired_headers()
        with (
            patch.object(api_server.bot, "selected_image_provider", return_value="horde"),
            patch.object(api_server.bot, "selected_image_model", return_value=""),
            patch.object(api_server.bot, "free_daily_left", return_value=2),
            patch.object(api_server.bot, "image_generate", new=AsyncMock(return_value=("https://images.example/test.png", "job-1"))),
            patch.object(api_server.bot, "record_usage") as record,
            patch.object(api_server.bot, "free_usage_add") as add_usage,
            patch.object(api_server.bot, "finish_horde_job") as finish,
        ):
            response = self.client.post("/v1/images", headers=headers, json={"prompt": "A calm mountain lake"})
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["job_id"], "job-1")
        record.assert_called_once()
        add_usage.assert_called_once_with(123458, "image")
        finish.assert_called_once()

    def test_support_ticket_is_private_and_rate_limited(self):
        headers = self._paired_headers()
        created = self.client.post(
            "/v1/support", headers=headers,
            json={"subject": "Login issue", "message": "The app cannot reconnect after network loss."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        ticket_id = created.json()["ticket_id"]
        listed = self.client.get("/v1/support", headers=headers)
        self.assertEqual(listed.status_code, 200)
        self.assertEqual(listed.json()["tickets"][0]["id"], ticket_id)
        self.assertEqual(self.client.get("/v1/admin/support", headers=headers).status_code, 403)

    def test_admin_can_reply_to_support_ticket(self):
        user_headers = self._paired_headers()
        created = self.client.post(
            "/v1/support", headers=user_headers,
            json={"subject": "App issue", "message": "The chat screen does not refresh."},
        )
        self.assertEqual(created.status_code, 200, created.text)
        ticket_id = created.json()["ticket_id"]
        admin_headers = self.pair_user(api_server.bot.ADMIN_ID, "87654321")
        reply = self.client.post(
            "/v1/admin/support/reply", headers=admin_headers,
            json={"ticket_id": ticket_id, "reply": "Please update the app and retry.", "status": "answered"},
        )
        self.assertEqual(reply.status_code, 200, reply.text)
        tickets = self.client.get("/v1/support", headers=user_headers).json()["tickets"]
        self.assertEqual(tickets[0]["admin_reply"], "Please update the app and retry.")

    def test_invoice_verification_credits_wallet_once(self):
        headers = self._paired_headers()
        with patch.object(api_server.bot, "gateway_create_payment", new=AsyncMock(return_value=("https://pay.example/invoice", None))):
            invoice = self.client.post("/v1/wallet/invoice/50", headers=headers, json={})
        self.assertEqual(invoice.status_code, 200, invoice.text)
        invoice_id = invoice.json()["invoice_id"]
        with (
            patch.object(api_server.bot, "gateway_verify_payment", new=AsyncMock(return_value=(True, "ref-50", None))),
            patch.object(api_server.bot, "grant_referral_on_first_approval"),
        ):
            first = self.client.post(f"/v1/wallet/invoice/{invoice_id}/verify", headers=headers, json={})
            second = self.client.post(f"/v1/wallet/invoice/{invoice_id}/verify", headers=headers, json={})
        self.assertEqual(first.status_code, 200, first.text)
        self.assertEqual(second.status_code, 200, second.text)
        self.assertEqual(api_server.bot.wallet_balance(123458)["balance_tenths"], 500)

    def test_android_conversations_are_isolated(self):
        headers = self._paired_headers()
        created = self.client.post(
            "/v1/conversations", headers=headers,
            json={"title": "Project notes"},
        )
        self.assertEqual(created.status_code, 200, created.text)
        conversation_id = created.json()["conversation_id"]
        with (
            patch.object(api_server.bot, "free_daily_left", return_value=3),
            patch.object(api_server.bot, "chat_with_failover", new=AsyncMock(return_value=(
                "Project response", {"total_tokens": 12}, "safe-model", {}, "inferway"
            ))),
            patch.object(api_server.bot, "record_usage"),
            patch.object(api_server.bot, "free_usage_add"),
        ):
            response = self.client.post(
                "/v1/chat", headers=headers,
                json={"message": "Summarize this project", "conversation_id": conversation_id},
            )
        self.assertEqual(response.status_code, 200, response.text)
        selected_history = self.client.get(
            f"/v1/history?conversation_id={conversation_id}", headers=headers
        ).json()["messages"]
        default_history = self.client.get("/v1/history", headers=headers).json()["messages"]
        self.assertEqual(len(selected_history), 2)
        self.assertEqual(default_history, [])
        deleted = self.client.delete(f"/v1/conversations/{conversation_id}", headers=headers)
        self.assertEqual(deleted.status_code, 200, deleted.text)
        self.assertEqual(
            self.client.get(f"/v1/history?conversation_id={conversation_id}", headers=headers).json()["messages"],
            [],
        )

    def test_android_document_upload_and_chat_attachment(self):
        headers = self._paired_headers()
        raw = b"Project Alpha uses SQLite and FastAPI."
        uploaded = self.client.post(
            "/v1/documents", headers=headers,
            json={"filename": "project.txt", "content_base64": base64.b64encode(raw).decode()},
        )
        self.assertEqual(uploaded.status_code, 200, uploaded.text)
        document_id = uploaded.json()["document_id"]
        captured = {}

        async def fake_chat(provider, messages, model, uid, max_tokens, allow_failover):
            captured["content"] = messages[-1]["content"]
            return ("Document summary", {"total_tokens": 20}, "safe-model", {}, provider)

        with (
            patch.object(api_server.bot, "free_daily_left", return_value=3),
            patch.object(api_server.bot, "chat_with_failover", new=AsyncMock(side_effect=fake_chat)),
            patch.object(api_server.bot, "record_usage"),
            patch.object(api_server.bot, "free_usage_add"),
        ):
            response = self.client.post(
                "/v1/chat", headers=headers,
                json={"message": "Summarize the document", "document_id": document_id},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("Project Alpha uses SQLite and FastAPI.", captured["content"])
        with api_server.bot.db() as conn:
            self.assertIsNone(conn.execute("SELECT 1 FROM app_documents WHERE id=?", (document_id,)).fetchone())

    def test_document_upload_rejects_unsupported_type(self):
        headers = self._paired_headers()
        response = self.client.post(
            "/v1/documents", headers=headers,
            json={"filename": "malware.exe", "content_base64": base64.b64encode(b"no").decode()},
        )
        self.assertEqual(response.status_code, 400)

    def test_admin_overview_requires_admin_session(self):
        user_headers = self._paired_headers()
        self.assertEqual(self.client.get("/v1/admin/overview", headers=user_headers).status_code, 403)
        admin_headers = self.pair_user(api_server.bot.ADMIN_ID, "99887766")
        response = self.client.get("/v1/admin/overview", headers=admin_headers)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("users_total", response.json())


if __name__ == "__main__":
    unittest.main()
