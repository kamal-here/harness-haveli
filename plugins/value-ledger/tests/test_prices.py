import os
import sys
import tempfile
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import vl_prices  # noqa: E402


# Fake numbers only (USD per million tokens), not real prices.
def tier(i, o, cr, w5, w1):
    return {"input": i, "output": o, "cache_read": cr, "cache_write_5m": w5, "cache_write_1h": w1}


TABLE = {"currency": "USD", "tables": [
    {"from": "2026-01-01", "models": {"model-a": tier(1, 2, 3, 4, 5), "model-a-long": tier(10, 20, 30, 40, 50)}},
    {"from": "2026-06-01", "models": {"model-a": tier(100, 200, 300, 400, 500)}},
]}
M = 1000000


class CostTests(unittest.TestCase):
    def test_exact(self):
        c = vl_prices.cost("model-a", {"input": M, "output": M}, TABLE, "2026-03-01")
        self.assertEqual(c, Decimal(3))

    def test_latest_table_on_or_before_day(self):
        self.assertEqual(vl_prices.cost("model-a", {"input": M}, TABLE, "2026-06-01"), Decimal(100))
        self.assertEqual(vl_prices.cost("model-a", {"input": M}, TABLE, "2026-05-31"), Decimal(1))

    def test_prefix(self):
        c = vl_prices.cost("model-a-20261001", {"input": M}, TABLE, "2026-03-01")
        self.assertEqual(c, Decimal(1))

    def test_prefix_longest_wins_and_needs_boundary(self):
        self.assertEqual(vl_prices.cost("model-a-long-20261001", {"input": M}, TABLE, "2026-03-01"), Decimal(10))
        self.assertIsNone(vl_prices.cost("model-ax", {"input": M}, TABLE, "2026-03-01"))

    def test_exact_beats_prefix(self):
        self.assertEqual(vl_prices.cost("model-a-long", {"input": M}, TABLE, "2026-03-01"), Decimal(10))

    def test_unknown_model_is_none_not_zero(self):
        self.assertIsNone(vl_prices.cost("model-zzz", {"input": M}, TABLE, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("", {"input": M}, TABLE, "2026-03-01"))
        self.assertIsNone(vl_prices.cost(None, {"input": M}, TABLE, "2026-03-01"))

    def test_zero_tokens_known_model_is_zero(self):
        self.assertEqual(vl_prices.cost("model-a", {}, TABLE, "2026-03-01"), Decimal(0))

    def test_date_before_first_table_is_none(self):
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, TABLE, "2025-12-31"))

    def test_bad_day_is_none(self):
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, TABLE, "not-a-day"))
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, TABLE, None))

    def test_empty_tables_is_none(self):
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, {"currency": "USD", "tables": []}, "2026-03-01"))

    def test_model_missing_in_latest_table_is_none(self):
        # the table in force replaces earlier ones; no fallback to an older table
        t = {"currency": "USD", "tables": [
            {"from": "2026-01-01", "models": {"model-a": tier(1, 1, 1, 1, 1)}},
            {"from": "2026-06-01", "models": {"model-b": tier(1, 1, 1, 1, 1)}}]}
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, t, "2026-07-01"))

    def test_cache_tiers(self):
        u = {"cache_read": M, "cache_write_5m": M, "cache_write_1h": M}
        self.assertEqual(vl_prices.cost("model-a", u, TABLE, "2026-03-01"), Decimal(3 + 4 + 5))
        self.assertEqual(vl_prices.cost("model-a", {"cache_read": M}, TABLE, "2026-03-01"), Decimal(3))
        self.assertEqual(vl_prices.cost("model-a", {"cache_write_1h": M}, TABLE, "2026-03-01"), Decimal(5))

    def test_unsplit_cache_creation_priced_as_5m(self):
        self.assertEqual(vl_prices.cost("model-a", {"cache_creation": M}, TABLE, "2026-03-01"), Decimal(4))

    def test_split_wins_over_cache_creation(self):
        u = {"cache_creation": M, "cache_write_1h": M}
        self.assertEqual(vl_prices.cost("model-a", u, TABLE, "2026-03-01"), Decimal(5))

    def test_no_float_drift(self):
        t = vl_prices.validate({"currency": "USD", "tables": [
            {"from": "2026-01-01", "models": {"m": tier(0.1, 0.2, 0, 0, 0)}}]})
        u = {"input": M, "output": M}
        total = sum(vl_prices.cost("m", u, t, "2026-02-01") for _ in range(10))
        self.assertEqual(total, Decimal("3"))


class LoadTests(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp()

    def write(self, text, name="p.json"):
        p = os.path.join(self.d, name)
        with open(p, "w") as f:
            f.write(text)
        return p

    def bad(self, text):
        with self.assertRaises(vl_prices.PriceError, msg=text):
            vl_prices.load(self.write(text))

    def test_shipped_file_loads_empty(self):
        t = vl_prices.load(vl_prices.DEFAULT_PATH)
        self.assertEqual(t["tables"], [])

    def test_valid(self):
        t = vl_prices.load(self.write(
            '{"currency":"USD","tables":[{"from":"2026-01-01","models":'
            '{"m":{"input":1.5,"output":2,"cache_read":0,"cache_write_5m":1,"cache_write_1h":1}}}]}'))
        self.assertEqual(vl_prices.cost("m", {"input": M}, t, "2026-01-02"), Decimal("1.5"))

    def test_rejections(self):
        ok = '{"input":1,"output":1,"cache_read":1,"cache_write_5m":1,"cache_write_1h":1}'

        def wrap(tables):
            return '{"currency":"USD","tables":%s}' % tables

        def one(m):
            return wrap('[{"from":"2026-01-01","models":{"m":%s}}]' % m)

        self.bad("{not json")
        self.bad("[]")
        self.bad('{"currency":"USD"}')
        self.bad('{"currency":"EUR","tables":[]}')
        self.bad(wrap('{}'))
        self.bad(wrap('[{"from":"2026-01-01"}]'))
        self.bad(wrap('[{"from":"01/01/2026","models":{"m":%s}}]' % ok))
        self.bad(wrap('[{"from":"2026-13-45","models":{"m":%s}}]' % ok))
        self.bad(wrap('[{"from":"2026-01-01","models":{"m":%s}},{"from":"2026-01-01","models":{"m":%s}}]' % (ok, ok)))
        self.bad(wrap('[{"from":"2026-02-01","models":{"m":%s}},{"from":"2026-01-01","models":{"m":%s}}]' % (ok, ok)))
        self.bad(one(ok.replace('"input":1', '"input":"1"')))
        self.bad(one(ok.replace('"input":1', '"input":-1')))
        self.bad(one(ok.replace('"input":1', '"input":true')))
        self.bad(one(ok.replace('"input":1', '"input":NaN')))
        self.bad(one('{"input":1}'))
        self.bad(one(ok.replace('"input":1', '"input":1,"extra":1')))

    def test_missing_file_and_link(self):
        with self.assertRaises(vl_prices.PriceError):
            vl_prices.load(os.path.join(self.d, "nope.json"))
        real = self.write('{"currency":"USD","tables":[]}', "real.json")
        link = os.path.join(self.d, "link.json")
        os.symlink(real, link)
        with self.assertRaises(vl_prices.PriceError):
            vl_prices.load(link)

    def test_check_cli_exit_2_on_bad_file(self):
        self.assertEqual(vl_prices.main([self.write("{bad")]), 2)
        self.assertEqual(vl_prices.main([self.write('{"currency":"USD","tables":[]}', "g.json")]), 0)


if __name__ == "__main__":
    unittest.main()
