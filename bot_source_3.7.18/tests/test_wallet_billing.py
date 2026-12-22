import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

# Keep all test writes isolated from any real bot database.
_tmp = tempfile.TemporaryDirectory(prefix="drnai-v38-tests-")
os.environ["DB_PATH"] = str(Path(_tmp.name) / "test.sqlite3")
os.environ.setdefault("ADMIN_ID", "999999999")

import bot


class WalletSettlementTests(unittest.TestCase):
    def setUp(self):
        bot.DB_PATH = str(Path(_tmp.name) / f"{self.id().split('.')[-1]}.sqlite3")
        bot.init_db()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO wallets(user_id,balance_tenths,purchased_tenths,spent_tenths,text_messages,image_count) "
                "VALUES(?,?,?,?,?,?)",
                (101, 1000, 1000, 0, 0, 0),
            )

    def balance(self):
        with bot.db() as conn:
            return conn.execute(
                "SELECT balance_tenths,spent_tenths FROM wallets WHERE user_id=101"
            ).fetchone()

    def test_settlement_key_prevents_duplicate_debit(self):
        self.assertTrue(bot.wallet_reserve(101, 100, "text", "test reservation"))
        first = bot.wallet_settle(
            101, 100, 160, "text", "test settlement", settlement_key="request-101"
        )
        after_first = tuple(self.balance())
        second = bot.wallet_settle(
            101, 100, 160, "text", "duplicate retry", settlement_key="request-101"
        )
        self.assertEqual(first, (True, 0))
        self.assertEqual(second, (False, 0))
        self.assertEqual(after_first, (840, 160))
        self.assertEqual(tuple(self.balance()), after_first)

    def test_refund_key_prevents_duplicate_credit(self):
        self.assertTrue(bot.wallet_reserve(101, 200, "text", "test reservation"))
        self.assertTrue(bot.wallet_refund(101, 200, "text", "refund", refund_key="refund-101"))
        self.assertFalse(bot.wallet_refund(101, 200, "text", "duplicate", refund_key="refund-101"))
        self.assertEqual(tuple(self.balance()), (1000, 0))

    def test_stale_or_missing_fx_rate_fails_closed(self):
        self.assertIsNone(bot.kaya_credit_toman_rate())
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kaya_credit_fx(id,toman_per_credit,synced_at,status,source) "
                "VALUES(1,500,?,'ok','test')",
                (old,),
            )
        self.assertIsNone(bot.kaya_credit_toman_rate())

    def test_free_quota_reservations_are_atomic_and_releasable(self):
        limit = bot.FREE_TEXT_DAILY_LIMIT
        reservations = [
            bot.free_usage_reserve(202, "text")
            for _ in range(limit)
        ]
        self.assertTrue(all(reservations))
        self.assertIsNone(bot.free_usage_reserve(202, "text"))
        bot.free_usage_release(reservations[0])
        replacement = bot.free_usage_reserve(202, "text")
        self.assertTrue(replacement)
        self.assertTrue(bot.free_usage_commit(reservations[1]))
        self.assertEqual(bot.free_usage_count(202, "text"), 1)
        self.assertFalse(bot.free_usage_commit(reservations[1]))
        bot.free_usage_release(replacement)


if __name__ == "__main__":
    unittest.main()
