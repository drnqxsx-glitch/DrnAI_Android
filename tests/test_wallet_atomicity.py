import importlib.util
import os
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

# The production module validates the configured administrator at import time.
os.environ.setdefault("ADMIN_ID", "999999999")


ROOT = Path(__file__).resolve().parents[1]
BOT_PATH = ROOT / "bot_source_3.7.18" / "bot.py"
SPEC = importlib.util.spec_from_file_location("drnai_bot_under_test", BOT_PATH)
bot = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(bot)


class WalletAtomicityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        bot.DB_PATH = str(Path(self.tmp.name) / "test.sqlite3")
        bot.init_db()

    def tearDown(self):
        self.tmp.cleanup()

    def balance(self, user_id):
        row = bot.wallet_balance(user_id)
        return int(row["balance_tenths"]), int(row["purchased_tenths"])

    def test_credit_is_idempotent(self):
        with bot.db() as conn:
            first = bot._wallet_credit_once(conn, 1001, 25, "test payment", "payment:42")
        with bot.db() as conn:
            second = bot._wallet_credit_once(conn, 1001, 25, "test payment", "payment:42")
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(self.balance(1001), (250, 250))
        with bot.db() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM wallet_transactions WHERE user_id=1001"
            ).fetchone()[0], 1)

    def test_credit_rolls_back_with_outer_transaction(self):
        with self.assertRaises(RuntimeError):
            with bot.db() as conn:
                bot._wallet_credit_once(conn, 1002, 10, "rollback test", "rollback:1")
                raise RuntimeError("force rollback")
        self.assertEqual(self.balance(1002), (0, 0))
        with bot.db() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM wallet_credit_events WHERE idempotency_key='rollback:1'"
            ).fetchone()[0], 0)

    def test_settlement_is_idempotent(self):
        with bot.db() as conn:
            bot._wallet_credit_once(conn, 1004, 100, "seed", "seed:settlement")
        first = bot.wallet_settle(1004, 50, 70, "text", "first settlement", settlement_key="settle:1")
        second = bot.wallet_settle(1004, 50, 70, "text", "retry settlement", settlement_key="settle:1")
        self.assertEqual(first, (True, 0))
        self.assertEqual(second, first)
        self.assertEqual(self.balance(1004), (980, 1000))
        with bot.db() as conn:
            self.assertEqual(conn.execute(
                "SELECT COUNT(*) FROM wallet_transactions WHERE user_id=1004 AND kind='settlement'"
            ).fetchone()[0], 1)

    def test_promo_redemption_and_credit_are_atomic_and_once(self):
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO promo_codes(code,tokens,max_uses,used_count,active,created_at) "
                "VALUES('ONCE',7,1,0,1,'2026-01-01T00:00:00+00:00')"
            )
        ok, _ = bot.redeem_promo_code(1003, "once")
        again, _ = bot.redeem_promo_code(1003, "once")
        self.assertTrue(ok)
        self.assertFalse(again)
        self.assertEqual(self.balance(1003), (70, 70))
        with bot.db() as conn:
            self.assertEqual(conn.execute(
                "SELECT used_count FROM promo_codes WHERE code='ONCE'"
            ).fetchone()[0], 1)

    def test_referral_reward_is_atomic_and_once(self):
        bot.REFERRAL_BONUS_TOKENS = 4
        bot.attach_referral(2002, 2001)
        self.assertEqual(bot.grant_referral_on_first_approval(2002), 2001)
        self.assertIsNone(bot.grant_referral_on_first_approval(2002))
        self.assertEqual(self.balance(2001), (40, 40))


if __name__ == "__main__":
    unittest.main()
