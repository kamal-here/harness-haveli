import contextlib
import datetime
import decimal
import io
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


def exact(n, d):
    """n / d as a Decimal without rounding (default precision is only 28 digits)."""
    with decimal.localcontext() as c:
        c.prec = 1000
        return Decimal(n) / Decimal(d)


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

    def test_prefix_boundary_cases(self):
        for m in ("model-ax", "model-a_1", "model-a1", "model-", "model", "xmodel-a", "model-a "):
            self.assertIsNone(vl_prices.cost(m, {"input": M}, TABLE, "2026-03-01"), msg=m)
        self.assertEqual(vl_prices.cost("model-a-", {"input": M}, TABLE, "2026-03-01"), Decimal(1))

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
        self.assertEqual(vl_prices.cost("model-a", {"input": 0, "output": 0}, TABLE, "2026-03-01"), Decimal(0))

    def test_usage_without_any_token_key_is_unknown(self):
        self.assertIsNone(vl_prices.cost("model-a", {}, TABLE, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("model-a", {"other": 5}, TABLE, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("model-a", None, TABLE, "2026-03-01"))
        self.assertIsNone(vl_prices.cost("model-a", [("input", M)], TABLE, "2026-03-01"))

    def test_absent_key_counts_zero_when_another_is_present(self):
        self.assertEqual(vl_prices.cost("model-a", {"output": M}, TABLE, "2026-03-01"), Decimal(2))

    def test_bad_token_value_is_unknown_never_zero(self):
        for bad in (None, -1, 1.5, 2.0, 1e30, True, False, "7", [1], Decimal(1)):
            for key in ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h", "cache_creation"):
                u = {"input": M, key: bad}
                self.assertIsNone(vl_prices.cost("model-a", u, TABLE, "2026-03-01"), msg=repr((key, bad)))

    def test_huge_tokens_stay_exact(self):
        t = vl_prices.validate({"currency": "USD", "tables": [
            {"from": "2026-01-01", "models": {"m": tier(1, 2, 0, 0, 0)}}]})
        self.assertEqual(vl_prices.cost("m", {"input": 10**40}, t, "2026-02-01"), Decimal(10**34))
        self.assertEqual(vl_prices.cost("m", {"input": 10**30 + 1}, t, "2026-02-01"), Decimal("1" + "0" * 24 + ".000001"))
        u = {"input": 10**40 + 1, "output": 10**35 + 3}
        want = exact(10**40 + 1 + 2 * (10**35 + 3), M)
        self.assertEqual(vl_prices.cost("m", u, t, "2026-02-01"), want)
        self.assertEqual(vl_prices.cost("m", {"input": 10**400}, t, "2026-02-01"), Decimal(10**394))

    def test_huge_prices_stay_exact(self):
        t = vl_prices.validate({"currency": "USD", "tables": [
            {"from": "2026-01-01", "models": {"m": tier(10**40 + 1, 1e30, 0, 0, 0)}}]})
        self.assertEqual(vl_prices.cost("m", {"input": 10**20 + 1}, t, "2026-02-01"),
                         exact((10**40 + 1) * (10**20 + 1), M))
        self.assertEqual(vl_prices.cost("m", {"output": 3}, t, "2026-02-01"), Decimal("3E+24"))

    def test_date_before_first_table_is_none(self):
        self.assertIsNone(vl_prices.cost("model-a", {"input": M}, TABLE, "2025-12-31"))

    def test_day_accepts_string_or_date(self):
        self.assertEqual(vl_prices.cost("model-a", {"input": M}, TABLE, datetime.date(2026, 6, 1)), Decimal(100))
        self.assertEqual(vl_prices.cost("model-a", {"input": M}, TABLE, "2026-05-31"), Decimal(1))

    def test_bad_day_is_an_error_not_none(self):
        for bad in ("not-a-day", None, "", "2026-13-45", "2026-02-30", "2026-3-1", "2026-03-01 ", "2026-03-01\n",
                    "2026-03-01T10:00:00Z", "\uff12\uff10\uff12\uff16-03-01", 20260301, datetime.datetime(2026, 3, 1, 5)):
            with self.assertRaises(vl_prices.PriceError, msg=repr(bad)):
                vl_prices.cost("model-a", {"input": M}, TABLE, bad)
            with self.assertRaises(vl_prices.PriceError, msg=repr(bad)):
                vl_prices.cost("model-zzz", {"input": M}, TABLE, bad)  # the day is checked before the model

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

    def test_cache_tier_assumed_flag(self):
        d = vl_prices.cost_detail("model-a", {"input": M, "cache_creation": M}, TABLE, "2026-03-01")
        self.assertEqual(d, {"usd": Decimal(5), "cache_tier_assumed": True})
        self.assertEqual(vl_prices.cost("model-a", {"input": M, "cache_creation": M}, TABLE, "2026-03-01"), d["usd"])
        for u in ({"input": M, "cache_creation": 0}, {"input": M}, {"cache_creation": M, "cache_write_5m": 0},
                  {"cache_creation": M, "cache_write_1h": M}, {"cache_write_5m": M}):
            self.assertFalse(vl_prices.cost_detail("model-a", u, TABLE, "2026-03-01")["cache_tier_assumed"], msg=repr(u))
        # unknown results never claim an assumption
        self.assertEqual(vl_prices.cost_detail("model-zzz", {"cache_creation": M}, TABLE, "2026-03-01"),
                         {"usd": None, "cache_tier_assumed": False})

    def test_assumed_5m_can_undercount_when_1h_writes_occurred(self):
        # same tokens: priced unsplit at the 5m price (4) vs. really written for 1h (5)
        assumed = vl_prices.cost("model-a", {"cache_creation": M}, TABLE, "2026-03-01")
        real = vl_prices.cost("model-a", {"cache_write_1h": M}, TABLE, "2026-03-01")
        self.assertLess(assumed, real)

    def test_float_prices_in_a_raw_table_are_exact(self):
        raw = {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"m": tier(0.1, 0.2, 0, 0, 0)}}]}
        self.assertEqual(vl_prices.cost("m", {"input": 3 * M}, raw, "2026-02-01"), Decimal("0.3"))

    def test_raw_table_is_validated(self):
        raw = {"currency": "USD", "tables": [{"from": "2026-06-01", "models": {"m": tier(1, 1, 1, 1, 1)}},
                                             {"from": "2026-01-01", "models": {"m": tier(2, 2, 2, 2, 2)}}]}
        with self.assertRaises(vl_prices.PriceError):
            vl_prices.cost("m", {"input": M}, raw, "2026-07-01")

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

    def test_shipped_file_loads(self):
        """The user owns the prices, so this checks validity only, not emptiness or any value."""
        t = vl_prices.load(vl_prices.DEFAULT_PATH)
        self.assertEqual(t["currency"], "USD")
        self.assertGreaterEqual(len(t["tables"]), 1)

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
        self.bad(wrap('[{"from":"２０２６-01-01","models":{"m":%s}}]' % ok))
        self.bad(wrap('[{"from":"2026-01-01","models":{"":%s}}]' % ok))
        self.bad(wrap('[{"from":"2026-01-01","models":{"m":%s,"m":%s}}]' % (ok, ok)))
        self.bad(one(ok.replace('"input":1', '"input":Infinity')))
        self.bad(one(ok.replace('"input":1', '"input":1e999')))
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

    def test_size_limit(self):
        p = self.write('{"currency":"USD","tables":[],"pad":"%s"}' % ("x" * 100))
        old = vl_prices.LIMIT
        vl_prices.LIMIT = 50
        try:
            with self.assertRaises(vl_prices.PriceError):
                vl_prices.load(p)
        finally:
            vl_prices.LIMIT = old

    def test_directory_and_bad_bytes(self):
        with self.assertRaises(vl_prices.PriceError):
            vl_prices.load(self.d)
        p = os.path.join(self.d, "b.json")
        with open(p, "wb") as f:
            f.write(b'{"currency":"USD","tables":[],"x":"\xff"}')
        with self.assertRaises(vl_prices.PriceError):
            vl_prices.load(p)

    def run_cli(self, args):
        err, out = io.StringIO(), io.StringIO()
        with contextlib.redirect_stderr(err), contextlib.redirect_stdout(out):
            rc = vl_prices.main(args)
        return rc, out.getvalue(), err.getvalue()

    def test_check_cli_exit_2_on_bad_file(self):
        link = os.path.join(self.d, "ln.json")
        os.symlink(self.write('{"currency":"USD","tables":[]}', "t.json"), link)
        for args in ([self.write("{bad")], [os.path.join(self.d, "nope.json")], [self.d], [link], ["a", "b"],
                     [self.write('{"currency":"USD","tables":[],"tables":[]}', "dup.json")]):
            rc, out, err = self.run_cli(args)
            self.assertEqual(rc, 2, msg=args)
            self.assertEqual(out, "")
            self.assertEqual(len(err.splitlines()), 1, msg=err)
            self.assertTrue(err.startswith("error: "), msg=err)
        rc, out, err = self.run_cli([self.write('{"currency":"USD","tables":[]}', "g.json")])
        self.assertEqual((rc, out, err), (0, "prices ok: tables=0\n", ""))


if __name__ == "__main__":
    unittest.main()
