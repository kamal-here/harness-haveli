"""V5: vl-report shows tokens, share and cost by model and subagent type; unknown costs stay unknown."""
import contextlib
import datetime
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
import vl_report  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "report", "SKILL.md")
TODAY = datetime.date(2026, 11, 20)
# obviously fake prices, USD per million tokens
FAKE = {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"model-alpha": {
    "input": 1, "output": 2, "cache_read": 3, "cache_write_5m": 4, "cache_write_1h": 5}}}]}


def row(model="model-alpha", ts="2026-11-20T12:00:00.000Z", session="s1", i=1, o=2, cr=3, cc=4, **extra):
    d = {"ts": ts, "session": session, "project": "p", "request_id": "r", "model": model, "effort": "",
         "input": i, "output": o, "cache_read": cr, "cache_creation": cc}
    d.update(extra)
    return d


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)

    def ledger(self, rows):
        with open(os.path.join(self.data, "rows.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")

    def prices(self, obj=FAKE, raw=None):
        p = os.path.join(self.tmp, "prices.json")
        with open(p, "w") as f:
            f.write(raw if raw is not None else json.dumps(obj))
        return p

    def rep(self, *args, today=TODAY):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = vl_report.main(["--data", self.data] + list(args), today=today)
            except SystemExit as e:
                code = e.code
        return code, out.getvalue(), err.getvalue()


class V1Unchanged(Env):
    def test_plain_report_is_the_v1_table(self):
        self.ledger([row(), row(i=10, o=20, cr=30, cc=40), row(model="model-beta", i=1, o=1, cr=1, cc=1)])
        code, out, _ = self.rep()
        self.assertEqual(code, 0)
        lines = {l.split()[0]: l.split()[1:] for l in out.splitlines()}
        self.assertEqual(lines["model-alpha"], ["11", "22", "33", "44"])
        self.assertEqual(lines["total"], ["12", "23", "34", "45"])
        self.assertNotIn("$", out)


class Tables(Env):
    def setUp(self):
        super().setUp()
        self.ledger([
            row(session="s1"),                                                                  # main, 10 tokens
            row(session="s1", agent="a1", agent_type="reviewer-fake", i=5, o=5, cr=0, cc=0),    # 10
            row(session="s2", model="model-beta", agent="a2", agent_type="reviewer-fake", i=20, o=0, cr=0, cc=0),
            row(session="s2", model="model-beta", agent="a3", agent_type="writer-fake", i=10, o=0, cr=0, cc=0),
        ])

    def test_by_model_splits_main_and_subagent(self):
        _, out, _ = self.rep("--days", "7")
        sec = out.split("by subagent type")[0]
        self.assertRegex(sec, r"model-alpha\s+main\s+10\s+20\.0%")
        self.assertRegex(sec, r"model-alpha\s+subagent\s+10\s+20\.0%")
        self.assertRegex(sec, r"model-beta\s+subagent\s+30\s+60\.0%")

    def test_by_subagent_type_groups_agents(self):
        _, out, _ = self.rep("--days", "7")
        sec = out.split("by subagent type")[1].split("top sessions")[0]
        self.assertRegex(sec, r"reviewer-fake\s+2\s+30\s+60\.0%")
        self.assertRegex(sec, r"writer-fake\s+1\s+10\s+20\.0%")
        self.assertLess(sec.index("reviewer-fake"), sec.index("writer-fake"))

    def test_top_sessions_ordered_by_tokens_then_name(self):
        _, out, _ = self.rep("--days", "7")
        sec = out.split("top sessions")[1]
        self.assertRegex(sec, r"s2\s+30\s+60\.0%")
        self.assertRegex(sec, r"s1\s+20\s+40\.0%")
        self.assertLess(sec.index("s2"), sec.index("s1"))
        self.ledger([row(session="b"), row(session="a")])
        sec = self.rep("--days", "7")[1].split("top sessions")[1]
        self.assertLess(sec.index("\na "), sec.index("\nb "))

    def test_no_subagents_means_no_type_table(self):
        self.ledger([row()])
        _, out, _ = self.rep("--days", "7")
        self.assertNotIn("by subagent type", out)

    def test_odd_names_never_print_a_raw_newline(self):
        self.ledger([row(model="a\nb\x1b[31m", session="s\r1")])
        _, out, _ = self.rep("--days", "7")
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\r", out)
        self.assertIn("a_b_[31m", out)

    def test_very_long_name_keeps_the_columns_aligned(self):
        self.ledger([row(model="m" * 300, session="s1"), row(model="short", session="s2")])
        out = self.rep("--days", "7")[1]
        lines = out.split("top sessions")[0].strip().splitlines()[1:4]   # header and the two model rows
        self.assertEqual(len({l.index("main") if "main" in l else l.index("where") for l in lines}), 1, lines)
        self.assertLess(max(len(l) for l in out.splitlines()), 100)
        self.assertIn("m" * 37 + "...", out)

    def test_zero_total_tokens_shows_zero_share(self):
        self.ledger([row(i=0, o=0, cr=0, cc=0)])
        code, out, _ = self.rep("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("0.0%", out)

    def test_shares_add_to_100_within_rounding(self):
        self.ledger([row(session=str(n), i=n, o=0, cr=0, cc=0) for n in range(1, 8)])
        sec = self.rep("--days", "7")[1].split("by model")[1].split("top sessions")[0]
        shares = [int(a) * 10 + int(b) for a, b in re.findall(r"(\d+)\.(\d)%", sec)]
        self.assertTrue(abs(sum(shares) - 1000) <= len(shares), shares)

    def test_empty_ledger(self):
        self.ledger([])
        self.assertEqual(self.rep("--days", "7")[1].strip(), "no rows")


class Cost(Env):
    def test_shipped_prices_are_empty_so_cost_is_unknown(self):
        self.ledger([row()])
        code, out, _ = self.rep("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("total tokens 10, cost unknown", out)
        self.assertNotIn("$", out)

    def test_fixture_prices_give_an_exact_cost(self):
        self.ledger([row(i=1000000, o=0, cr=0, cc=0)])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn("total tokens 1000000, cost $1.0000", out)
        self.assertNotIn("unknown", out)

    def test_cache_write_priced_at_5m(self):
        self.ledger([row(i=0, o=0, cr=0, cc=1000000)])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn("cost $4.0000", out)

    def test_mixed_known_and_unknown(self):
        self.ledger([row(i=1000000, o=0, cr=0, cc=0), row(model="model-beta", i=5, o=0, cr=0, cc=0)])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn("cost >= $1.0000 (some unknown)", out)
        self.assertRegex(out, r"model-beta\s+main\s+5\s+\S+\s+unknown")
        self.assertIn("unknown cost: 1 of 2 rows", out)

    def test_lower_bound_rounds_down(self):
        self.ledger([row(i=999999, o=0, cr=0, cc=0), row(model="model-beta")])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn(">= $0.9999 (some unknown)", out)

    def test_assumed_cache_tier_line(self):
        self.ledger([row(i=0, o=0, cr=0, cc=10)])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn("may be an undercount", out)
        self.ledger([row(i=10, o=0, cr=0, cc=0)])
        self.assertNotIn("undercount", self.rep("--days", "7", "--prices", self.prices())[1])

    def test_all_unknown_has_no_undercount_line(self):
        self.ledger([row(cc=10)])
        self.assertNotIn("undercount", self.rep("--days", "7")[1])

    def test_price_error_for_a_row_is_counted_not_raised(self):
        self.ledger([row()])
        orig = vl_report.vl_prices.cost_detail

        def boom(*a):
            raise vl_report.vl_prices.PriceError("bad day")
        vl_report.vl_prices.cost_detail = boom
        self.addCleanup(setattr, vl_report.vl_prices, "cost_detail", orig)
        code, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertEqual(code, 0)
        self.assertIn("price errors: 1 rows", out)
        self.assertIn("cost unknown", out)

    def test_no_savings_or_counterfactual_word(self):
        self.ledger([row(i=1000000)])
        out = self.rep("--days", "7", "--prices", self.prices())[1].lower()
        for w in ("saving", "saved", "counterfactual", "would have"):
            self.assertNotIn(w, out)

    def test_sums_stay_exact_beyond_28_digits(self):
        # 1e40 tokens at $1/M is $1e34; the second row adds $0.999999, which a 28-digit sum would drop
        self.ledger([row(i=10 ** 40, o=0, cr=0, cc=0), row(i=999999, o=0, cr=0, cc=0, session="s2"),
                     row(model="model-beta", session="s3")])
        _, out, _ = self.rep("--days", "7", "--prices", self.prices())
        self.assertIn(">= $%d.9999 (some unknown)" % 10 ** 34, out)

    def test_huge_price_with_a_positive_exponent_prints(self):
        p = '{"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"model-alpha": {"input": 1e30, ' \
            '"output": 1, "cache_read": 1, "cache_write_5m": 1, "cache_write_1h": 1}}}]}'
        self.ledger([row(i=1, o=0, cr=0, cc=0)])
        code, out, _ = self.rep("--days", "7", "--prices", self.prices(raw=p))
        self.assertEqual(code, 0)
        self.assertIn("$1000000000000000000000000.0000", out)

    def test_exact_cost_rounds_half_up_to_4_places(self):
        self.ledger([row(i=1, o=0, cr=0, cc=0)])    # 1 token at $1/M = $0.000001
        self.assertIn("cost $0.0000", self.rep("--days", "7", "--prices", self.prices())[1])
        self.ledger([row(i=50, o=0, cr=0, cc=0)])   # $0.00005 rounds half up
        self.assertIn("cost $0.0001", self.rep("--days", "7", "--prices", self.prices())[1])

    def test_docstring_states_the_rounding_rule(self):
        doc = vl_report.__doc__
        self.assertIn("rounds half up", doc)
        self.assertIn("rounds DOWN", doc)

    def test_money_code_uses_no_float(self):
        with open(os.path.join(PLUGIN, "lib", "vl_report.py")) as f:
            code = f.read().split('"""', 2)[2]
        self.assertNotRegex(code, r"\bfloat\(|\bround\(|/ ?100\.")
        self.assertNotIn("%f", code)
        self.assertNotIn("%.", code)


class Days(Env):
    def test_boundary_is_utc_midnight(self):
        # today is 2026-11-20; --days 2 keeps 2026-11-19 00:00:00Z onward
        self.ledger([row(ts="2026-11-18T23:59:59.999Z", session="old"),
                     row(ts="2026-11-19T00:00:00.000Z", session="edge"),
                     row(ts="2026-11-20T23:59:59.000Z", session="new")])
        _, out, _ = self.rep("--days", "2")
        self.assertIn("edge", out)
        self.assertIn("new", out)
        self.assertNotIn("old", out)
        self.assertIn("total tokens 20", out)

    def test_days_one_is_today_only(self):
        self.ledger([row(ts="2026-11-19T23:59:59Z", session="old"), row(session="new")])
        out = self.rep("--days", "1")[1]
        self.assertNotIn("old", out)

    def test_undated_rows_are_counted_and_listed(self):
        self.ledger([row(ts=""), {k: v for k, v in row().items() if k != "ts"}, row(ts="garbage"),
                     row(ts="2026-13-45T00:00:00Z"), row(ts=5), row()])
        code, out, _ = self.rep("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("undated: 5 rows", out)
        self.assertIn("total tokens 10", out)

    def test_only_undated_rows(self):
        self.ledger([row(ts="x")])
        code, out, _ = self.rep("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("no dated rows", out)
        self.assertIn("undated: 1 rows", out)

    def test_bad_days_exit_2_with_one_line(self):
        self.ledger([row()])
        for bad in ("0", "-3", "x", "", "1.5", "36501", "10000000000", "99999999999999999999", "\u0661"):
            code, out, err = self.rep("--days", bad)
            self.assertEqual(code, 2, bad)
            self.assertEqual(out, "", bad)
            self.assertEqual(len(err.strip().splitlines()), 1, (bad, err))

    def test_largest_allowed_days_works(self):
        self.ledger([row()])
        code, out, _ = self.rep("--days", "36500")
        self.assertEqual(code, 0)
        self.assertIn("total tokens 10", out)

    def test_missing_data_arg_is_one_line(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as c:
            vl_report.main([], today=TODAY)
        self.assertEqual(c.exception.code, 2)
        self.assertEqual(len(err.getvalue().strip().splitlines()), 1)

    def test_offset_timestamps_convert_to_utc(self):
        # --days 1 on 2026-11-20 keeps 2026-11-20T00:00:00Z onward
        self.ledger([
            row(ts="2026-11-20T01:00:00+05:00", session="prev"),     # 2026-11-19T20:00Z: out
            row(ts="2026-11-19T23:30:00-02:00", session="next"),     # 2026-11-20T01:30Z: in
            row(ts="2026-11-20T05:30:00+05:30", session="edge"),     # 2026-11-20T00:00Z exactly: in
            row(ts="2026-11-20T05:29:59+0530", session="justout"),   # 2026-11-19T23:59:59Z: out
            row(ts="2026-11-20T02:00:00.123456+02", session="hour"),  # 2026-11-20T00:00:00.12Z: in
            row(ts="2026-11-20 00:00:00", session="naive"),          # no offset counts as UTC: in
            row(ts="2026-11-20", session="dateonly"),                # in
        ])
        out = self.rep("--days", "1")[1]
        for s in ("next", "edge", "hour", "naive", "dateonly"):
            self.assertRegex(out, r"(?m)^%s\s" % s)
        for s in ("prev", "justout"):
            self.assertNotRegex(out, r"(?m)^%s\s" % s)
        self.assertIn("total tokens 50", out)

    def test_bad_time_or_offset_is_undated(self):
        self.ledger([row(ts=t) for t in (
            "2026-11-20T25:00:00Z", "2026-11-20T12:60:00Z", "2026-11-20T12:00:60Z", "2026-11-20T12:00:00+25:00",
            "2026-11-20T12:00:00+05:75", "2026-11-20Tgarbage", "0001-01-01T00:00:00+05:00",
            "9999-12-31T23:59:59-05:00")] + [row()])
        code, out, _ = self.rep("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("undated: 8 rows", out)
        self.assertIn("total tokens 10", out)


class BadPrices(Env):
    def test_bad_prices_file_exits_2_with_one_line(self):
        self.ledger([row()])
        for raw in ("{not json", '{"currency": "USD"}', ""):
            code, out, err = self.rep("--days", "7", "--prices", self.prices(raw=raw))
            self.assertEqual(code, 2, raw)
            self.assertEqual(out, "")
            self.assertEqual(len(err.strip().splitlines()), 1)

    def test_missing_prices_file_exits_2(self):
        code, _, err = self.rep("--days", "7", "--prices", os.path.join(self.tmp, "nope.json"))
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_launcher_runs_end_to_end(self):
        self.ledger([row()])
        r = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "vl-report"), "--data", self.data,
                            "--days", "36500"], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("cost unknown", r.stdout)


class Skill(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as f:
            self.t = f.read()

    def test_front_matter(self):
        t = self.t
        self.assertTrue(t.startswith("---\nname: report\n"))
        self.assertNotIn("disable-model-invocation", t)
        self.assertIn("\nmodel: haiku\n", t)
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertLessEqual(len(desc), 250)
        self.assertNotIn("User-invoked", desc)
        rules = t.split("## Steps", 1)[0]
        self.assertIn("writes the ledger under the plugin data folder", rules)
        self.assertIn("ask the user to confirm; if they decline, stop", rules)
        self.assertIn("ask for it instead of failing", rules)
        self.assertIn("keep the default above", rules)
        self.assertNotIn("Claude API", desc)
        self.assertIn("Claude Code", desc)

    def test_allowed_tools_are_scoped(self):
        raw = re.search(r"^allowed-tools: (.+)$", self.t, re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", raw)
        self.assertNotIn("Bash", tools)
        self.assertEqual(sorted(tools), ["Bash(vl-ingest *)", "Bash(vl-report *)"])

    def test_ingest_runs_before_report(self):
        t = self.t
        i = t.index("vl-ingest --data")
        r = t.index("vl-report --data")
        self.assertLess(i, r)
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}"', t[i:r])
        self.assertIn("--project", t[i:r])
        self.assertIn("--days", t[r:])

    def test_no_savings_figure_and_output_unchanged(self):
        t = self.t
        self.assertIn("Never state or estimate a savings", t)
        self.assertIn("exactly as `vl-report` gives them", t)
        self.assertIsNone(re.search(r"\$\s*\d", t))

    def test_missing_projects_folder_is_told_to_the_user(self):
        step1 = self.t.split("## Steps", 1)[1].split("\n2. ", 1)[0]
        self.assertIn("does not exist", step1)
        self.assertIn("stop", step1)

    def test_every_step_has_a_done_when(self):
        body = self.t.split("## Steps", 1)[1]
        blocks = re.split(r"(?m)^(?=\d+\. )", body)[1:]
        self.assertGreaterEqual(len(blocks), 3)
        for b in blocks:
            self.assertIn("Done when:", b)


if __name__ == "__main__":
    unittest.main()
