import datetime
import html
import os
import sys
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), "lib"))

import vl_html  # noqa: E402
import vl_payoff  # noqa: E402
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


ALL_KEYS = ("input", "output", "cache_read", "cache_creation", "cache_write_5m", "cache_write_1h")


class ZeroTokenEdges(unittest.TestCase):
    def test_each_usage_key_with_tokens_and_no_price_is_unknown(self):
        for k in ALL_KEYS:
            for others in ({}, {j: 0 for j in ALL_KEYS if j != k}):
                u = dict(others, **{k: 1})
                self.assertIsNone(vl_prices.cost("<synthetic>", u, T, "2026-03-01"), msg=k)
                self.assertIsNone(vl_prices.cost("<synthetic>", u, T, "2025-01-01"), msg=k)
                self.assertIsNone(vl_prices.cost("model-b", u, T, "2026-03-01"), msg=k)
                self.assertIsNone(vl_prices.cost("<synthetic>", u, {"currency": "USD", "tables": []}, "2026-03-01"), msg=k)

    def test_one_zero_key_is_not_enough_for_zero(self):
        self.assertIsNone(vl_prices.cost("<synthetic>", {"input": 0, "output": 3}, T, "2026-03-01"))

    def test_partial_zero_keys_cost_zero_but_no_keys_is_unknown(self):
        for k in ALL_KEYS:
            self.assertEqual(vl_prices.cost("<synthetic>", {k: 0}, T, "2026-03-01"), Decimal(0), msg=k)
        self.assertEqual(vl_prices.cost("<synthetic>", {"input": 0, "cache_write_1h": 0, "other": 9}, T, "2026-03-01"),
                         Decimal(0))
        self.assertIsNone(vl_prices.cost("<synthetic>", {}, T, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("<synthetic>", {"other": 0}, T, "2026-03-01"))

    def test_corrupt_count_stays_unknown_even_when_the_others_are_zero(self):
        for bad in (True, False, 1.0, 0.0, "0", None, -1, [], 10 ** 40 * -1):
            for k in ALL_KEYS:
                u = {j: 0 for j in ALL_KEYS}
                u[k] = bad
                self.assertIsNone(vl_prices.cost("<synthetic>", u, T, "2026-03-01"), msg=(k, bad))
                self.assertIsNone(vl_prices.cost("model-a", u, T, "2026-03-01"), msg=(k, bad))

    def test_bad_day_still_raises_for_a_zero_row(self):
        for day in ("2026-02-30", "x", "", None, 20260301, datetime.datetime(2026, 3, 1)):
            with self.assertRaises(vl_prices.PriceError, msg=repr(day)):
                vl_prices.cost("<synthetic>", ZERO, T, day)
        self.assertEqual(vl_prices.cost("<synthetic>", ZERO, T, datetime.date(2026, 3, 1)), Decimal(0))

    def test_invalid_price_table_still_raises_for_a_zero_row(self):
        for bad in (None, {}, {"currency": "USD"}, {"currency": "USD", "tables": "x"},
                    {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"m": {"input": 1}}}]},
                    {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"m": dict(
                        input=-1, output=1, cache_read=1, cache_write_5m=1, cache_write_1h=1)}}]}):
            with self.assertRaises(vl_prices.PriceError, msg=repr(bad)):
                vl_prices.cost("<synthetic>", ZERO, bad, "2026-03-01")

    def test_non_dict_usage_is_unknown(self):
        for u in (None, [], "0", 0, [("input", 0)]):
            self.assertIsNone(vl_prices.cost("<synthetic>", u, T, "2026-03-01"), msg=repr(u))
            self.assertIsNone(vl_prices.cost("model-a", u, T, "2026-03-01"), msg=repr(u))

    def test_zero_tokens_cost_zero_whatever_the_model_value(self):
        for m in (None, "", 5, b"x", ["model-a"], "<synthetic>", "model-a"):
            self.assertEqual(vl_prices.cost(m, ZERO, T, "2026-03-01"), Decimal(0), msg=repr(m))

    def test_bad_model_with_tokens_is_unknown(self):
        for m in (None, "", 5):
            self.assertIsNone(vl_prices.cost(m, {"input": 1}, T, "2026-03-01"), msg=repr(m))

    def test_cache_tier_assumed(self):
        d = vl_prices.cost_detail("<synthetic>", ZERO, T, "2026-03-01")
        self.assertEqual(d, {"usd": Decimal(0), "cache_tier_assumed": False})
        d = vl_prices.cost_detail("model-a", ZERO, T, "2026-03-01")
        self.assertEqual(d, {"usd": Decimal(0), "cache_tier_assumed": False})
        d = vl_prices.cost_detail("model-a", {"cache_creation": 1000000}, T, "2026-03-01")
        self.assertEqual(d, {"usd": Decimal(4), "cache_tier_assumed": True})
        d = vl_prices.cost_detail("model-a", {"cache_write_5m": 1000000}, T, "2026-03-01")
        self.assertEqual(d["cache_tier_assumed"], False)
        d = vl_prices.cost_detail("<synthetic>", {"cache_creation": 1}, T, "2026-03-01")
        self.assertEqual(d, {"usd": None, "cache_tier_assumed": False})


class ZeroTokenTotals(unittest.TestCase):
    """A zero row must not hide an unknown one: the totals of report, payoff and html all agree."""

    OINFO = {"skipped": 0, "undated": 0, "bad_estimate": 0, "total": 0}

    def outputs(self, rows):
        return (vl_report.render_report(rows, T),
                vl_payoff.render_payoff(rows, {}, self.OINFO, T),
                html.unescape(vl_html.render_page(rows, {}, self.OINFO, T)))

    def test_zero_row_keeps_every_total_exact(self):
        for out in self.outputs([row("model-a", input=1000000), row("<synthetic>")]):
            self.assertIn("$1.0000", out)
            self.assertNotIn("some unknown", out)
            self.assertNotIn("unknown cost:", out)

    def test_unpriced_row_with_tokens_stays_unknown_in_every_total(self):
        rows = [row("model-a", input=1000000), row("<synthetic>", cache_creation=3)]
        for out in self.outputs(rows):
            self.assertIn(">= $1.0000 (some unknown)", out)
            self.assertIn("unknown cost: 1 of 2 rows", out)

    def test_only_unpriced_rows_with_tokens_print_unknown(self):
        out = vl_report.render_report([row("<synthetic>", input=2), row("<synthetic>")], T)
        self.assertIn("total tokens 2, cost >= $0.0000 (some unknown)", out)
        out = vl_report.render_report([row("<synthetic>", input=2)], T)
        self.assertIn("total tokens 2, cost unknown", out)

    def test_only_zero_rows_cost_zero(self):
        out = vl_report.render_report([row("<synthetic>")], T)
        self.assertIn("total tokens 0, cost $0.0000", out)

    def test_corrupt_counts_in_the_ledger_stay_unknown(self):
        # the report turns a corrupt count into 0 tokens, but it must not turn it into a 0 cost
        for k in ("input", "output", "cache_read", "cache_creation"):
            for bad in ("500", 7.0, -5, True, None):
                rows = [row("model-a", input=1000000), row("<synthetic>", **{k: bad})]
                for out in self.outputs(rows):
                    self.assertIn(">= $1.0000 (some unknown)", out, msg=(k, bad))

    def test_row_with_no_count_keys_stays_unknown(self):
        bare = {k: v for k, v in row("<synthetic>").items() if k not in ("input", "output", "cache_read", "cache_creation")}
        for out in self.outputs([row("model-a", input=1000000), bare]):
            self.assertIn(">= $1.0000 (some unknown)", out)


if __name__ == "__main__":
    unittest.main()
