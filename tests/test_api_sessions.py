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
        api_server._PAIR_ATTEMPTS.clear()
        self.client = TestClient(api_server.app)

    def tearDown(self):
        self.client.close()
        api_server.bot.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_pair_code_is_single_use_and_session_can_be_revoked(self):
        code = "48151623"
        now = datetime.now(timezone.utc)
        with api_server.bot.db() as conn:
            conn.execute(
                "INSERT INTO app_pair_codes(code_hash,user_id,expires_at,created_at) VALUES(?,?,?,?)",
                (
                    hashlib.sha256(code.encode()).hexdigest(),
                    123456,
                    (now + timedelta(minutes=5)).isoformat(),
                    now.isoformat(),
                ),
            )

        paired = self.client.post("/v1/auth/pair", json={"code": code})
        self.assertEqual(paired.status_code, 200, paired.text)
        token = paired.json()["access_token"]
        headers = {"Authorization": f"Bearer {token}"}
        self.assertEqual(self.client.get("/v1/me", headers=headers).status_code, 200)

        replay = self.client.post("/v1/auth/pair", json={"code": code})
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


if __name__ == "__main__":
    unittest.main()
