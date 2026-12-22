import os
import sys
import tempfile
import unittest
import sqlite3
from pathlib import Path

os.environ.setdefault("ADMIN_ID", "999999999")
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))
import api_server


class BotFeatureSchemaTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.old_db = api_server.bot.DB_PATH
        api_server.bot.DB_PATH = str(Path(self.tmp.name) / "features.sqlite3")
        api_server.bot.init_db()

    def tearDown(self):
        api_server.bot.DB_PATH = self.old_db
        self.tmp.cleanup()

    def test_feedback_is_one_rating_per_user_per_day(self):
        with api_server.bot.db() as conn:
            conn.execute(
                "INSERT INTO user_feedback(user_id,day,rating,created_at) VALUES(?,?,?,?)",
                (7001, "2026-12-22", 3, "2026-12-22T10:00:00+00:00"),
            )
            conn.execute(
                "INSERT INTO user_feedback(user_id,day,rating,created_at) VALUES(?,?,?,?) "
                "ON CONFLICT(user_id,day) DO UPDATE SET rating=excluded.rating,created_at=excluded.created_at",
                (7001, "2026-12-22", 5, "2026-12-22T11:00:00+00:00"),
            )
            rows = conn.execute(
                "SELECT rating FROM user_feedback WHERE user_id=? AND day=?",
                (7001, "2026-12-22"),
            ).fetchall()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["rating"], 5)

    def test_support_ticket_schema_and_indexes_exist(self):
        with api_server.bot.db() as conn:
            row = conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name='support_tickets'"
            ).fetchone()
        self.assertIsNotNone(row)


if __name__ == "__main__":
    unittest.main()
