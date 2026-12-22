import os
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))

_tmp = tempfile.TemporaryDirectory(prefix="drnai-v38-telegram-tests-")
os.environ["DB_PATH"] = str(Path(_tmp.name) / "bootstrap.sqlite3")
os.environ.setdefault("ADMIN_ID", "999999999")

import bot


class WalletBillingTests(unittest.TestCase):
    def setUp(self):
        bot.DB_PATH = str(Path(_tmp.name) / f"{self.id().split('.')[-1]}.sqlite3")
        bot.init_db()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO wallets(user_id,balance_tenths,purchased_tenths,spent_tenths,text_messages,image_count) VALUES(?,?,?,?,?,?)",
                (101, 1000, 1000, 0, 0, 0),
            )

    def balance(self):
        with bot.db() as conn:
            return tuple(conn.execute(
                "SELECT balance_tenths,spent_tenths FROM wallets WHERE user_id=101"
            ).fetchone())

    def set_fx(self, stamp=None, rate=500):
        stamp = stamp or datetime.now(timezone.utc).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kaya_credit_fx(id,toman_per_credit,synced_at,status,source) VALUES(1,?,?,'ok','test')",
                (rate, stamp),
            )

    def test_settlement_key_prevents_duplicate_debit(self):
        self.assertTrue(bot.wallet_reserve(101, 100, "text", "reserve"))
        first = bot.wallet_settle(101, 100, 160, "text", "settle", settlement_key="request-101")
        after = self.balance()
        second = bot.wallet_settle(101, 100, 160, "text", "retry", settlement_key="request-101")
        self.assertEqual(first, (True, 0))
        self.assertEqual(second, (False, 0))
        self.assertEqual(after, (840, 160))
        self.assertEqual(self.balance(), after)

    def test_refund_key_prevents_duplicate_credit(self):
        self.assertTrue(bot.wallet_reserve(101, 200, "text", "reserve"))
        self.assertTrue(bot.wallet_refund(101, 200, "text", "refund", refund_key="refund-101"))
        self.assertFalse(bot.wallet_refund(101, 200, "text", "duplicate", refund_key="refund-101"))
        self.assertEqual(self.balance(), (1000, 0))

    def test_missing_and_stale_fx_fail_closed(self):
        self.assertIsNone(bot.kaya_credit_toman_rate())
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        self.set_fx(old)
        self.assertIsNone(bot.kaya_credit_toman_rate())

    def test_fresh_fx_is_accepted(self):
        self.set_fx()
        self.assertEqual(bot.kaya_credit_toman_rate(), 500.0)

    def test_missing_usage_cost_is_never_estimated(self):
        self.set_fx()
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({}))
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"usage": {"total_tokens": 1000}}))
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"cost": 0}))
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"cost": -1}))
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"cost": "NaN"}))

    def test_verified_usage_cost_uses_decimal_and_live_fx(self):
        self.set_fx(rate=500)
        # 0.25 credits * 500 Toman/credit = 125 Toman;
        # 25% gross margin => 166.666... Toman; round up to 0.1 token.
        self.assertEqual(bot.kaya_cost_to_wallet_tenths({"cost": "0.25"}), 17)
        self.assertEqual(bot.kaya_cost_to_wallet_tenths({
            "cost_details": {"upstream_inference_cost": "0.25"}
        }), 17)

    def test_model_rates_have_no_hardcoded_fallback(self):
        self.assertIsNone(bot.kaya_model_rates("unknown/model"))
        old = (datetime.now(timezone.utc) - timedelta(days=2)).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kaya_model_rates(model,input_toman_m,output_toman_m,source,synced_at) VALUES(?,?,?,?,?)",
                ("test/model", 100, 200, "test", old),
            )
        self.assertIsNone(bot.kaya_model_rates("test/model"))

    def test_fresh_model_rates_are_accepted(self):
        stamp = datetime.now(timezone.utc).isoformat()
        with bot.db() as conn:
            conn.execute(
                "INSERT OR REPLACE INTO kaya_model_rates(model,input_toman_m,output_toman_m,source,synced_at) VALUES(?,?,?,?,?)",
                ("test/model", 100, 200, "test", stamp),
            )
        self.assertEqual(bot.kaya_model_rates("test/model"), (100.0, 200.0))

    def test_gross_margin_is_25_percent_and_rounds_up(self):
        sale = bot.apply_profit(100)
        self.assertEqual(str(sale), "133.3333333333333333333333333")
        self.assertEqual(bot.toman_to_wallet_tenths(sale), 14)

    def test_provider_usage_id_can_only_be_claimed_once(self):
        self.assertTrue(bot.kaya_claim_site_id("site-101", 101, 0.25, "test/model"))
        self.assertFalse(bot.kaya_claim_site_id("site-101", 101, 0.25, "test/model"))
        with bot.db() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM kaya_billed_ids WHERE site_id='site-101'"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_wallet_credit_key_prevents_duplicate_welcome_credit(self):
        first = bot.wallet_add_tokens(101, 25, "welcome", payment_id="welcome:101")
        second = bot.wallet_add_tokens(101, 25, "welcome retry", payment_id="welcome:101")
        self.assertTrue(first)
        self.assertFalse(second)
        self.assertEqual(self.balance(), (1250, 0))
        with bot.db() as conn:
            count = conn.execute(
                "SELECT COUNT(*) FROM wallet_transactions WHERE user_id=101 AND description='welcome'"
            ).fetchone()[0]
        self.assertEqual(count, 1)

    def test_promo_redemption_and_wallet_credit_are_one_time(self):
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO promo_codes(code,tokens,max_uses,used_count,active,created_at) VALUES('ONCE',10,1,0,1,?)",
                (datetime.now(timezone.utc).isoformat(),),
            )
        first = bot.redeem_promo_code(101, "ONCE")
        second = bot.redeem_promo_code(101, "ONCE")
        self.assertTrue(first[0])
        self.assertFalse(second[0])
        self.assertEqual(self.balance(), (1100, 0))
        with bot.db() as conn:
            used = conn.execute("SELECT used_count FROM promo_codes WHERE code='ONCE'").fetchone()[0]
            credits = conn.execute(
                "SELECT COUNT(*) FROM wallet_credit_keys WHERE credit_key='promo:ONCE:101'"
            ).fetchone()[0]
        self.assertEqual(used, 1)
        self.assertEqual(credits, 1)

    def test_promo_credit_failure_rolls_back_redemption_and_quota(self):
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO promo_codes(code,tokens,max_uses,used_count,active,created_at) VALUES('ROLLBACK',10,1,0,1,?)",
                (datetime.now(timezone.utc).isoformat(),),
            )
            conn.execute("DROP TABLE wallet_transactions")
        with self.assertRaises(Exception):
            bot.redeem_promo_code(101, "ROLLBACK")
        with bot.db() as conn:
            used = conn.execute("SELECT used_count FROM promo_codes WHERE code='ROLLBACK'").fetchone()[0]
            redemptions = conn.execute(
                "SELECT COUNT(*) FROM promo_redemptions WHERE code='ROLLBACK' AND user_id=101"
            ).fetchone()[0]
            credit_keys = conn.execute(
                "SELECT COUNT(*) FROM wallet_credit_keys WHERE credit_key='promo:ROLLBACK:101'"
            ).fetchone()[0]
        self.assertEqual((used, redemptions, credit_keys), (0, 0, 0))
        self.assertEqual(self.balance(), (1000, 0))

    def test_paid_ledger_uses_decimal_cost_and_marks_unknown_profit(self):
        bot.record_paid_ledger(
            101, "text", "test/model", "usage.cost", 17,
            detail="actual_cost_toman=125.00"
        )
        with bot.db() as conn:
            row = conn.execute(
                "SELECT provider_cost_toman,sale_tenths,profit_tenths,detail FROM paid_ledger WHERE user_id=101"
            ).fetchone()
        self.assertEqual(row["provider_cost_toman"], 125.0)
        self.assertEqual(row["sale_tenths"], 17)
        self.assertEqual(row["profit_tenths"], 4)
        bot.record_paid_ledger(101, "text", "test/model", "unknown", 17, detail="no usage")
        with bot.db() as conn:
            row = conn.execute(
                "SELECT profit_tenths,detail FROM paid_ledger WHERE user_id=101 ORDER BY id DESC LIMIT 1"
            ).fetchone()
        self.assertEqual(row["profit_tenths"], 0)
        self.assertIn("profit_unverified", row["detail"])

    def test_referral_flag_and_credit_are_atomic_and_one_time(self):
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO referrals(referred_user_id,referrer_user_id,rewarded,created_at) VALUES(303,404,0,?)",
                (datetime.now(timezone.utc).isoformat(),),
            )
        first = bot.grant_referral_on_first_approval(303)
        second = bot.grant_referral_on_first_approval(303)
        self.assertEqual(first, 404)
        self.assertIsNone(second)
        with bot.db() as conn:
            wallet = conn.execute(
                "SELECT balance_tenths,purchased_tenths FROM wallets WHERE user_id=404"
            ).fetchone()
            transactions = conn.execute(
                "SELECT COUNT(*) FROM wallet_transactions WHERE user_id=404 AND description LIKE '%303%'"
            ).fetchone()[0]
        expected = bot.REFERRAL_BONUS_TOKENS * 10
        self.assertEqual(tuple(wallet), (expected, expected))
        self.assertEqual(transactions, 1)

    def test_referral_reward_rolls_back_if_ledger_write_fails(self):
        with bot.db() as conn:
            conn.execute(
                "INSERT INTO referrals(referred_user_id,referrer_user_id,rewarded,created_at) VALUES(505,606,0,?)",
                (datetime.now(timezone.utc).isoformat(),),
            )
            conn.execute("DROP TABLE wallet_transactions")
        with self.assertRaises(Exception):
            bot.grant_referral_on_first_approval(505)
        with bot.db() as conn:
            rewarded = conn.execute(
                "SELECT rewarded FROM referrals WHERE referred_user_id=505"
            ).fetchone()[0]
        self.assertEqual(rewarded, 0)


class AsyncKayaBillingTests(unittest.IsolatedAsyncioTestCase):
    async def test_duplicate_image_usage_id_is_not_billed_again(self):
        started = datetime.now(timezone.utc)
        with patch.object(bot, "kaya_site_credits", return_value=("same-id", 0.25)), \
             patch.object(bot, "kaya_actual_cost_toman", return_value=Decimal("125")), \
             patch.object(bot, "kaya_claim_site_id", return_value=False):
            amount, source, detail = await bot.resolve_kaya_image_charge(
                101, "test/image", {"_response_id": "same-id"}, started_at=started
            )
        self.assertIsNone(amount)
        self.assertEqual(source, "duplicate_site_id")
        self.assertIn("same-id", detail)


if __name__ == "__main__":
    unittest.main()
