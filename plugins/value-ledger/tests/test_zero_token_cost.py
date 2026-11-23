import os
import sys
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import vl_prices  # noqa: E402
import vl_report  # noqa: E402

T = {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {
    "model-a": {"input": 1, "output": 2, "cache_read": 3, "cache_write_5m": 4, "cache_write_1h": 5}}}]}
ZERO = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0}


def row(model, **kw):
    r = {"ts": "2026-03-01T00:00:00Z", "model": model, "input": 0, "output": 0, "cache_read": 0,
         "cache_creation": 0, "agent": "a1", "agent_type": "worker", "session": "s1"}
    r.update(kw)
    return r


class ZeroTokenCost(unittest.TestCase):
    def test_zero_tokens_unpriced_model_costs_zero(self):
        self.assertEqual(vl_prices.cost("<synthetic>", ZERO, T, "2026-03-01"), Decimal(0))

    def test_zero_tokens_no_table_or_bad_model_costs_zero(self):
        self.assertEqual(vl_prices.cost("<synthetic>", ZERO, T, "2025-01-01"), Decimal(0))
        self.assertEqual(vl_prices.cost(None, ZERO, {"currency": "USD", "tables": []}, "2026-03-01"), Decimal(0))

    def test_tokens_with_unpriced_model_stay_unknown(self):
        for k in ZERO:
            u = dict(ZERO, **{k: 1})
            self.assertIsNone(vl_prices.cost("<synthetic>", u, T, "2026-03-01"), msg=k)
        self.assertIsNone(vl_prices.cost("<synthetic>", {"input": 5}, T, "2026-03-01"))

    def test_corrupt_or_missing_counts_stay_unknown(self):
        self.assertIsNone(vl_prices.cost("<synthetic>", {"input": 0, "output": -1}, T, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("<synthetic>", {"input": "0"}, T, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("<synthetic>", {}, T, "2026-03-01"))

    def test_priced_model_unchanged(self):
        self.assertEqual(vl_prices.cost("model-a", {"input": 1000000}, T, "2026-03-01"), Decimal(1))

    def test_report_exact_total_with_synthetic_zero_row(self):
        rows = [row("model-a", input=1000000), row("<synthetic>")]
        out = vl_report.render_report(rows, T)
        self.assertIn("$1.0000", out)
        self.assertNotIn("some unknown", out)

    def test_report_still_flags_synthetic_row_with_tokens(self):
        rows = [row("model-a", input=1000000), row("<synthetic>", output=7)]
        self.assertIn("some unknown", vl_report.render_report(rows, T))


if __name__ == "__main__":
    unittest.main()
