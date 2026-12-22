import os
import sys
import unittest
import tempfile
from pathlib import Path
from unittest.mock import patch, AsyncMock

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("ADMIN_ID", "1")

import bot


class FakeCursor:
    def __init__(self, row):
        self.row = row

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, row):
        self.row = row

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def execute(self, *args, **kwargs):
        return FakeCursor(self.row)


class PricingPolicyTests(unittest.TestCase):
    def test_fixed_25_percent_gross_margin(self):
        self.assertAlmostEqual(bot.apply_profit(75.0), 100.0)
        self.assertAlmostEqual(bot.apply_profit(750.0), 1000.0)

    def test_negative_or_non_finite_provider_cost_is_rejected(self):
        for value in (-1, float("nan"), float("inf"), float("-inf")):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    bot.apply_profit(value)

    def test_missing_live_model_rate_fails_closed(self):
        with patch.object(bot, "db", return_value=FakeConnection(None)):
            self.assertIsNone(bot.kaya_model_rates("vendor/model"))

    def test_model_rate_requires_fresh_successful_sync_timestamp(self):
        stale = (bot.datetime.now(bot.timezone.utc) - bot.timedelta(days=2)).isoformat()
        with patch.object(bot, "db", return_value=FakeConnection((12.5, 25.0, stale))):
            self.assertIsNone(bot.kaya_model_rates("vendor/model"))

    def test_model_rate_requires_current_sync_snapshot(self):
        # The SQL join must reject rows not belonging to the current successful sync.
        with patch.object(bot, "db", return_value=FakeConnection((12.5, 25.0, bot.datetime.now(bot.timezone.utc).isoformat()))):
            self.assertEqual(bot.kaya_model_rates("vendor/model"), (12.5, 25.0))

    def test_invalid_live_model_rate_fails_closed(self):
        stamp = bot.datetime.now(bot.timezone.utc).isoformat()
        for row in ((0, 12, stamp), (-1, 12, stamp), (float("nan"), 12, stamp), (12, float("inf"), stamp)):
            with self.subTest(row=row):
                with patch.object(bot, "db", return_value=FakeConnection(row)):
                    self.assertIsNone(bot.kaya_model_rates("vendor/model"))

    def test_valid_live_model_rate_is_returned(self):
        stamp = bot.datetime.now(bot.timezone.utc).isoformat()
        with patch.object(bot, "db", return_value=FakeConnection((12.5, 25.0, stamp))):
            self.assertEqual(bot.kaya_model_rates("vendor/model"), (12.5, 25.0))

    def test_actual_cost_requires_verified_fx(self):
        with patch.object(bot, "kaya_credit_toman_rate", return_value=None):
            self.assertIsNone(bot.kaya_actual_cost_toman(2.0))

    def test_actual_cost_converts_with_verified_fx(self):
        with patch.object(bot, "kaya_credit_toman_rate", return_value=460.0):
            self.assertAlmostEqual(bot.kaya_actual_cost_toman(2.0), 920.0)

    def test_missing_usage_cost_is_not_billable(self):
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"prompt_tokens": 10}))


    def test_usage_id_is_not_claimed_when_fx_is_unavailable(self):
        async def run():
            with patch.object(bot, "kaya_site_credits", new=AsyncMock(return_value=("site-1", 2.0))), \
                 patch.object(bot, "kaya_actual_cost_toman", return_value=None), \
                 patch.object(bot, "kaya_claim_site_id") as claim:
                result = await bot.resolve_kaya_charge(7, "vendor/model", {}, bot.datetime.now(bot.timezone.utc))
                self.assertIsNone(result[0])
                claim.assert_not_called()
        import asyncio
        asyncio.run(run())

    def test_image_usage_id_is_not_claimed_when_fx_is_unavailable(self):
        async def run():
            with patch.object(bot, "kaya_site_credits", new=AsyncMock(return_value=("image-site-1", 2.0))), \
                 patch.object(bot, "kaya_actual_cost_toman", return_value=None), \
                 patch.object(bot, "kaya_claim_site_id") as claim:
                result = await bot.resolve_kaya_image_charge(7, "vendor/image", {}, started_at=bot.datetime.now(bot.timezone.utc))
                self.assertIsNone(result[0])
                claim.assert_not_called()
        import asyncio
        asyncio.run(run())

    def test_usage_id_is_claimed_only_after_valid_cost_conversion(self):
        async def run():
            with patch.object(bot, "kaya_site_credits", new=AsyncMock(return_value=("site-2", 2.0))), \
                 patch.object(bot, "kaya_actual_cost_toman", return_value=100.0), \
                 patch.object(bot, "kaya_claim_site_id", return_value=True):
                amount, source, detail, provider_ref = await bot.resolve_kaya_charge(7, "vendor/model", {}, bot.datetime.now(bot.timezone.utc))
                self.assertGreater(amount, 0)
                self.assertEqual(source, "site")
                self.assertIn("site-2", detail)
                self.assertEqual(provider_ref, ("site-2", 2.0, "vendor/model"))
        import asyncio
        asyncio.run(run())


    def test_paid_image_is_locked_without_verified_fx(self):
        with patch.object(bot, "wallet_balance", return_value={"balance_tenths": 5000}), \
             patch.object(bot, "kaya_credit_toman_rate", return_value=None):
            unlocked, balance, minimum = bot._paid_image_unlock_status(987654)
            self.assertFalse(unlocked)
            self.assertEqual(balance, 5000)
            self.assertGreater(minimum, balance)


    def test_provider_usage_claim_and_wallet_settlement_are_atomic(self):
        old_path = bot.DB_PATH
        with tempfile.TemporaryDirectory() as tmp:
            bot.DB_PATH = str(Path(tmp) / "wallet-test.sqlite3")
            try:
                bot.init_db()
                bot.wallet_add_tokens(991122, 100, "test top-up")
                self.assertTrue(bot.wallet_reserve(991122, 100, "text", "test reserve"))
                bot.wallet_settle(991122, 100, 50, "text", "first settlement",
                                  provider_usage=("usage-atomic-1", 1.25, "vendor/model"))
                with bot.db() as c:
                    first_balance = c.execute(
                        "SELECT balance_tenths FROM wallets WHERE user_id=?", (991122,)
                    ).fetchone()[0]
                    self.assertEqual(c.execute(
                        "SELECT COUNT(*) FROM kaya_billed_ids WHERE site_id='usage-atomic-1'"
                    ).fetchone()[0], 1)
                self.assertEqual(first_balance, 950)
                with self.assertRaises(RuntimeError):
                    bot.wallet_settle(991122, 0, 50, "text", "duplicate settlement",
                                      provider_usage=("usage-atomic-1", 1.25, "vendor/model"))
                with bot.db() as c:
                    after_duplicate = c.execute(
                        "SELECT balance_tenths FROM wallets WHERE user_id=?", (991122,)
                    ).fetchone()[0]
                self.assertEqual(after_duplicate, first_balance)
            finally:
                bot.DB_PATH = old_path


    def test_paid_text_is_locked_without_verified_fx(self):
        with patch.object(bot, "wallet_balance", return_value={"balance_tenths": 5000}), \
             patch.object(bot, "kaya_credit_toman_rate", return_value=None):
            unlocked, balance, minimum = bot._paid_text_unlock_status(987654)
            self.assertFalse(unlocked)
            self.assertEqual(balance, 5000)
if __name__ == "__main__":
    unittest.main()
