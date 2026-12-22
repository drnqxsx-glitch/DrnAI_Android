import asyncio
import hashlib
import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi import HTTPException
from starlette.requests import Request

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
_tmp = tempfile.TemporaryDirectory(prefix="drnai-v38-api-tests-")
os.environ["DB_PATH"] = str(Path(_tmp.name) / "bootstrap.sqlite3")
os.environ.setdefault("ADMIN_ID", "999999999")

import bot
from android_backend import api_server as api


def request_from(host="127.0.0.1"):
    return Request({
        "type": "http",
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": "/v1/auth/pair",
        "raw_path": b"/v1/auth/pair",
        "query_string": b"",
        "headers": [],
        "client": (host, 12345),
        "server": ("127.0.0.1", 8765),
    })


class ApiSecurityTests(unittest.TestCase):
    def setUp(self):
        bot.DB_PATH = str(Path(_tmp.name) / f"{self.id().split('.')[-1]}.sqlite3")
        bot.init_db()
        api.init_app_conversations()

    def test_expired_pair_code_is_deleted_and_cannot_be_reused(self):
        code = "12345678"
        digest = hashlib.sha256(code.encode()).hexdigest()
        expired = (datetime.now(timezone.utc) - timedelta(minutes=1)).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO app_pair_codes(code_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (digest, 101, expired, expired),
            )
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(api.pair(api.PairRequest(code=code), request_from()))
        self.assertEqual(ctx.exception.status_code, 400)
        with bot.db() as conn:
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM app_pair_codes WHERE code_hash=?", (digest,)
            ).fetchone())

    def test_pairing_code_is_single_use(self):
        code = "87654321"
        digest = hashlib.sha256(code.encode()).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        expiry = (datetime.now(timezone.utc) + timedelta(minutes=5)).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO app_pair_codes(code_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (digest, 101, expiry, now),
            )
        result = asyncio.run(api.pair(api.PairRequest(code=code), request_from("127.0.0.2")))
        self.assertEqual(result["user_id"], 101)
        self.assertGreaterEqual(len(result["access_token"]), 30)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(api.pair(api.PairRequest(code=code), request_from("127.0.0.2")))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_pairing_attempts_are_rate_limited(self):
        host = "127.0.0.3"
        for _ in range(10):
            with self.assertRaises(HTTPException) as ctx:
                asyncio.run(api.pair(api.PairRequest(code="00000000"), request_from(host)))
            self.assertEqual(ctx.exception.status_code, 400)
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(api.pair(api.PairRequest(code="00000000"), request_from(host)))
        self.assertEqual(ctx.exception.status_code, 429)

    def test_idle_or_absolute_expired_session_is_rejected(self):
        token = "test-session-token-" + ("x" * 40)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        created = (datetime.now(timezone.utc) - timedelta(days=100)).isoformat()
        now = datetime.now(timezone.utc).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",
                (token_hash, 101, created, now),
            )
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(api.current_user("Bearer " + token))
        self.assertEqual(ctx.exception.status_code, 401)
        with bot.db() as conn:
            self.assertIsNone(conn.execute(
                "SELECT 1 FROM app_sessions WHERE token_hash=?", (token_hash,)
            ).fetchone())

    def test_logout_revokes_the_server_session(self):
        token = "logout-session-token-" + ("y" * 40)
        token_hash = hashlib.sha256(token.encode()).hexdigest()
        now = datetime.now(timezone.utc).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO app_sessions(token_hash,user_id,created_at,last_used_at) VALUES(?,?,?,?)",
                (token_hash, 101, now, now),
            )
        uid = asyncio.run(api.current_user("Bearer " + token))
        result = asyncio.run(api.logout(uid, "Bearer " + token))
        self.assertTrue(result["ok"])
        with self.assertRaises(HTTPException) as ctx:
            asyncio.run(api.current_user("Bearer " + token))
        self.assertEqual(ctx.exception.status_code, 401)

    def test_concurrent_invoice_verification_credits_wallet_once(self):
        now = datetime.now(timezone.utc).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO payment_requests(user_id,tokens,amount_rial,status,reference,created_at) "
                "VALUES(101,50,50000,'awaiting_payment','',?)",
                (now,),
            )
            invoice_id = conn.execute("SELECT last_insert_rowid()").fetchone()[0]

        async def fake_verify(*args):
            await asyncio.sleep(0.05)
            return True, "gateway-ref-1", None

        original = bot.gateway_verify_payment
        bot.gateway_verify_payment = fake_verify
        try:
            results = asyncio.run(asyncio.gather(
                api.verify_invoice(invoice_id, 101),
                api.verify_invoice(invoice_id, 101),
            )) if False else None

            async def run_both():
                return await asyncio.gather(
                    api.verify_invoice(invoice_id, 101),
                    api.verify_invoice(invoice_id, 101),
                )
            results = asyncio.run(run_both())
        finally:
            bot.gateway_verify_payment = original

        self.assertTrue(all(result["ok"] for result in results))
        with bot.db() as conn:
            wallet = conn.execute(
                "SELECT balance_tenths,purchased_tenths FROM wallets WHERE user_id=101"
            ).fetchone()
            credits = conn.execute(
                "SELECT COUNT(*) FROM wallet_transactions WHERE user_id=101 AND description LIKE ?",
                (f"%{invoice_id}%",),
            ).fetchone()[0]
        self.assertEqual(tuple(wallet), (500, 500))
        self.assertEqual(credits, 1)


if __name__ == "__main__":
    unittest.main()
