import os
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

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

    def test_invalid_live_model_rate_fails_closed(self):
        for row in ((0, 12), (-1, 12), (float("nan"), 12), (12, float("inf"))):
            with self.subTest(row=row):
                with patch.object(bot, "db", return_value=FakeConnection(row)):
                    self.assertIsNone(bot.kaya_model_rates("vendor/model"))

    def test_valid_live_model_rate_is_returned(self):
        with patch.object(bot, "db", return_value=FakeConnection((12.5, 25.0))):
            self.assertEqual(bot.kaya_model_rates("vendor/model"), (12.5, 25.0))

    def test_actual_cost_requires_verified_fx(self):
        with patch.object(bot, "kaya_credit_toman_rate", return_value=None):
            self.assertIsNone(bot.kaya_actual_cost_toman(2.0))

    def test_actual_cost_converts_with_verified_fx(self):
        with patch.object(bot, "kaya_credit_toman_rate", return_value=460.0):
            self.assertAlmostEqual(bot.kaya_actual_cost_toman(2.0), 920.0)

    def test_missing_usage_cost_is_not_billable(self):
        self.assertIsNone(bot.kaya_cost_to_wallet_tenths({"prompt_tokens": 10}))


if __name__ == "__main__":
    unittest.main()
