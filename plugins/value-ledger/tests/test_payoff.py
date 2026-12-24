"""V8: vl-report --payoff shows cost per outcome kind, untagged spend and the top untagged sessions."""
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
import vl_payoff  # noqa: E402
import vl_report  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "payoff", "SKILL.md")
AGENT = os.path.join(PLUGIN, "agents", "value-analyst.md")
TODAY = datetime.date(2026, 11, 20)
# obviously fake prices, USD per million tokens: 1 million input tokens cost exactly $1
FAKE = {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"model-alpha": {
    "input": 1, "output": 2, "cache_read": 3, "cache_write_5m": 4, "cache_write_1h": 5}}}]}
M = 1000000


def row(session="s1", model="model-alpha", ts="2026-11-20T12:00:00.000Z", i=M, **extra):
    d = {"ts": ts, "session": session, "project": "p", "request_id": "r", "model": model, "effort": "",
         "input": i, "output": 0, "cache_read": 0, "cache_creation": 0}
    d.update(extra)
    return d


def out(session="s1", kind="revenue", est="10", unit="USD", conf="low", ts="2026-11-20T10:00:00Z", **extra):
    d = {"ts": ts, "session": session, "kind": kind, "estimate": est, "unit": unit, "confidence": conf, "note": ""}
    if kind == "none":
        d.update(estimate=None, unit=None)
    d.update(extra)
    return d


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)

    def ledger(self, rows, outcomes=None, raw=None):
        with open(os.path.join(self.data, "rows.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        if outcomes is not None or raw is not None:
            with open(os.path.join(self.data, "outcomes.jsonl"), "w") as f:
                for o in outcomes or []:
                    f.write(json.dumps(o) + "\n")
                f.write(raw or "")

    def prices(self, raw=None):
        p = os.path.join(self.tmp, "prices.json")
        with open(p, "w") as f:
            f.write(raw if raw is not None else json.dumps(FAKE))
        return p

    def pay(self, *args, today=TODAY, prices=True):
        a = ["--payoff", "--data", self.data] + list(args)
        if prices:
            a += ["--prices", self.prices()]
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            try:
                code = vl_report.main(a, today=today)
            except SystemExit as x:
                code = x.code
        return code, o.getvalue(), e.getvalue()


class CostPerKind(Env):
    def test_cost_tokens_and_estimate_per_kind(self):
        self.ledger([row("s1"), row("s2", i=2 * M), row("s3", i=4 * M)],
                    [out("s1", "revenue", "10", "USD", "low"), out("s2", "time-saved", "3", "hours", "high")])
        code, text, _ = self.pay("--days", "7")
        self.assertEqual(code, 0)
        self.assertRegex(text, r"revenue\s+1\s+1000000\s+\$1\.0000\s+10\s+USD\s+low\s+1")
        self.assertRegex(text, r"time-saved\s+1\s+2000000\s+\$2\.0000\s+3\s+hours\s+high\s+1")
        self.assertLess(text.index("revenue"), text.index("time-saved"))

    def test_estimates_never_summed_across_units(self):
        self.ledger([row("s1"), row("s2")],
                    [out("s1", "reach", "5", "people", "low"), out("s2", "reach", "7", "USD", "low"),
                     out("s2", "reach", "1.5", "USD", "low"), out("s1", "reach", "2", "people", "high")])
        text = self.pay("--days", "7")[1]
        self.assertRegex(text, r"8\.5\s+USD\s+low\s+2")
        self.assertRegex(text, r"2\s+people\s+high\s+1")
        self.assertRegex(text, r"5\s+people\s+low\s+1")
        self.assertNotRegex(text, r"\b(12|15\.5|14\.5|8)\s+(USD|people)")
        self.assertEqual(len(re.findall(r"\breach\b", text.split("untagged")[0])), 1)   # kind shown once

    def test_session_counts_once_per_kind_it_carries(self):
        self.ledger([row("s1", i=3 * M)],
                    [out("s1", "revenue", "1", "USD"), out("s1", "revenue", "2", "USD"),
                     out("s1", "quality", "4", "points")])
        text = self.pay("--days", "7")[1]
        self.assertRegex(text, r"revenue\s+1\s+3000000\s+\$3\.0000\s+3\s+USD\s+low\s+2")
        self.assertRegex(text, r"quality\s+1\s+3000000\s+\$3\.0000\s+4\s+points")
        self.assertIn("untagged spend: none", text)

    def test_subagent_rows_count_in_the_session_cost(self):
        self.ledger([row("s1"), row("s1", agent="a1", agent_type="t", i=2 * M)], [out("s1")])
        self.assertRegex(self.pay("--days", "7")[1], r"revenue\s+1\s+3000000\s+\$3\.0000")

    def test_kind_none_is_tagged_and_has_no_estimate(self):
        self.ledger([row("s1")], [out("s1", "none")])
        text = self.pay("--days", "7")[1]
        self.assertRegex(text, r"none\s+1\s+1000000\s+\$1\.0000\s+-\s+-\s+-\s+-")
        self.assertIn("untagged spend: none", text)

    def test_cost_agrees_with_the_report(self):
        rows = [row("s1", i=5 * M), row("s2", i=7 * M)]
        self.ledger(rows, [out("s1")])
        text = self.pay("--days", "7")[1]
        rep = vl_report.render_report(rows, FAKE, 7, TODAY)
        for sid, c in (("s1", "$5.0000"), ("s2", "$7.0000")):
            self.assertRegex(rep, sid + r"\s+\d+\s+[\d.]+%\s+" + re.escape(c))
        self.assertIn("revenue", text)
        self.assertRegex(text, r"revenue\s+1\s+5000000\s+\$5\.0000")
        self.assertIn("total tokens 12000000, cost $12.0000", text)

    def test_payoff_and_report_agree_on_every_session_cost(self):
        rows = [row("s1", i=5 * M), row("s2", i=3), row("s3", model="model-zeta", i=7),
                row("s4", i=M), row("s4", model="model-zeta", i=M), row("s5", i=0)]
        self.ledger(rows, [])
        top = self.pay("--days", "7")[1].split("top untagged sessions")[1]
        rep = vl_report.render_report(rows, FAKE, 7, TODAY).split("top sessions")[1]
        pay = {m.group(1): (m.group(2), m.group(3)) for m in
               re.finditer(r"^(s\d)\s+(\d+)\s+(.+)$", top, re.M)}
        ref = {m.group(1): (m.group(2), m.group(3)) for m in
               re.finditer(r"^(s\d)\s+(\d+)\s+[\d.]+%\s+(.+)$", rep, re.M)}
        self.assertEqual(len(ref), 5)
        self.assertEqual(pay, ref)
        self.assertEqual(ref["s3"][1], "unknown")
        self.assertTrue(ref["s4"][1].startswith(">= $1.0000"))

    def test_huge_counts_stay_exact(self):
        big = 10 ** 15
        self.ledger([row("s1", i=big), row("s2", i=big)], [out("s1", est="999999999999.999999"),
                                                            out("s2", est="999999999999.999999")])
        text = self.pay("--days", "7")[1]
        self.assertIn("1999999999999.999998", text)
        self.assertIn("$2000000000.0000", text)


class Untagged(Env):
    def test_share_of_tokens_and_known_cost(self):
        self.ledger([row("s1", i=M), row("s2", i=M), row("s3", i=2 * M)], [out("s1")])
        text = self.pay("--days", "7")[1]
        self.assertIn("untagged spend: 2 of 3 sessions, 3000000 of 4000000 tokens (75.0%), "
                      "cost $3.0000 of $4.0000 (75.0% of known cost)", text)

    def test_share_denominators_are_the_totals(self):
        self.ledger([row("s1", i=1), row("s2", i=2)], [out("s2")])
        text = self.pay("--days", "7")[1]
        self.assertIn("untagged spend: 1 of 2 sessions, 1 of 3 tokens (33.3%), "
                      "cost $0.0000 of $0.0000 (33.3% of known cost)", text)

    def test_zero_total_never_divides_by_zero(self):
        self.ledger([row("s1", i=0), row("s2", i=0)], [out("s2")])
        code, text, err = self.pay("--days", "7")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("untagged spend: 1 of 2 sessions, 0 of 0 tokens (0.0%), cost $0.0000 of $0.0000\n", text + "\n")
        self.assertNotIn("known cost", text)

    def test_all_unknown_untagged_cost_has_no_share_of_known_cost(self):
        self.ledger([row("s1", model="model-zeta"), row("s2")], [out("s2")])
        text = self.pay("--days", "7")[1]
        self.assertIn("1 of 2 sessions, 1000000 of 2000000 tokens (50.0%), cost unknown of >= $1.0000 (some unknown)", text)
        self.assertNotIn("known cost)", text)

    def test_no_outcomes_inside_the_window_says_so(self):
        self.ledger([row("s1")], [out("s1", ts="2026-10-01T10:00:00Z")])
        text = self.pay("--days", "3")[1]
        self.assertIn("no outcomes recorded in this window: all spend is untagged", text)
        self.assertIn("untagged spend: 1 of 1 sessions", text)
        self.assertNotIn("no outcomes recorded", self.pay()[1])      # without --days the old outcome counts

    def test_top_untagged_sessions_by_cost_then_name_max_ten(self):
        rows = [row("tagged", i=50 * M)] + [row("u%02d" % n, i=(n + 1) * M) for n in range(12)]
        self.ledger(rows, [out("tagged")])
        text = self.pay("--days", "7")[1]
        sec = text.split("top untagged sessions")[1]
        names = re.findall(r"^(u\d\d)\s", sec, re.M)
        self.assertEqual(names, ["u11", "u10", "u09", "u08", "u07", "u06", "u05", "u04", "u03", "u02"])
        self.assertNotIn("tagged ", sec.replace("untagged", ""))
        self.ledger([row("b"), row("a")], [])
        sec = self.pay("--days", "7")[1].split("top untagged sessions")[1]
        self.assertLess(sec.index("\na "), sec.index("\nb "))

    def test_no_outcomes_at_all(self):
        self.ledger([row("s1")])
        code, text, _ = self.pay("--days", "7")
        self.assertEqual(code, 0)
        self.assertEqual(sum("no outcomes recorded" in l for l in text.splitlines()), 1)
        self.assertIn("untagged spend: 1 of 1 sessions, 1000000 of 1000000 tokens (100.0%)", text)
        self.assertNotIn("cost per outcome kind", text)

    def test_unknown_prices_stay_unknown(self):
        self.ledger([row("s1", model="model-zeta"), row("s2", model="model-zeta", i=2 * M)], [out("s1")])
        text = self.pay("--days", "7")[1]
        self.assertRegex(text, r"revenue\s+1\s+1000000\s+unknown")
        self.assertRegex(text, r"s2\s+2000000\s+unknown")
        self.assertIn("cost unknown of unknown", text)
        self.assertIn("unknown cost: 2 of 2 rows", text)
        self.assertNotRegex(text, r"\$0")

    def test_some_unknown_is_a_floor(self):
        self.ledger([row("s1"), row("s1", model="model-zeta")], [])
        text = self.pay("--days", "7")[1]
        self.assertIn(">= $1.0000 (some unknown)", text)

    def test_usage_without_default_price_file_works(self):
        self.ledger([row("s1")])
        code, text, _ = self.pay("--days", "7", prices=False)
        self.assertEqual(code, 0)
        self.assertIn("untagged spend", text)


class EdgeCases(Env):
    def test_empty_ledger(self):
        self.ledger([], [])
        code, text, _ = self.pay("--days", "7")
        self.assertEqual((code, text.strip()), (0, "no rows"))

    def test_outcomes_for_sessions_with_no_rows_are_counted(self):
        self.ledger([row("s1")], [out("s1"), out("ghost"), out("ghost", "reach", "2", "people"), out("ghost2")])
        code, text, _ = self.pay("--days", "7")
        self.assertEqual(code, 0)
        self.assertIn("no rows: 3 outcomes in 2 sessions", text)
        self.assertNotIn("people", text)
        self.assertIn("untagged spend: none", text)

    def test_corrupt_outcome_line_is_skipped_and_counted(self):
        self.ledger([row("s1")], [out("s1")], raw='{not json\n[1,2]\n{"session":"s1","kind":"bogus"}\n')
        code, text, _ = self.pay("--days", "7")
        self.assertEqual(code, 0)
        self.assertEqual(sum("skipped outcome lines: 3" in l for l in text.splitlines()), 1)
        self.assertRegex(text, r"revenue\s+1")

    def test_bad_estimate_is_left_out_and_counted(self):
        self.ledger([row("s1")], [out("s1", est="1e9"), out("s1", est="NaN", unit="x"), out("s1", est="4")])
        text = self.pay("--days", "7")[1]
        self.assertIn("estimates that are not a plain number: 2", text)
        self.assertRegex(text, r"4\s+USD\s+low\s+1")

    def test_days_window_applies_to_rows_and_outcomes(self):
        old = "2026-10-01T10:00:00Z"
        self.ledger([row("s1"), row("s2", ts=old)],
                    [out("s1", ts=old), out("s2", ts=old), out("s1", "reach", "2", "people")])
        text = self.pay("--days", "3")[1]
        self.assertIn("untagged spend: none", text)      # only s1 has rows in the window, and it is tagged
        self.assertNotIn("s2", text)
        self.assertNotRegex(text, r"revenue")           # the revenue outcome is before the window
        self.assertRegex(text, r"reach\s+1")
        self.assertNotIn("no rows", text)               # the old s2 outcome is outside the window, not "no rows"

    def test_window_edges_for_outcomes_and_rows(self):
        # TODAY is 2026-11-20 and --days 3 starts at 2026-11-18 00:00:00Z
        cases = (("2026-11-18T00:00:00Z", True), ("2026-11-17T23:59:59Z", False),
                 ("2026-11-18T01:00:00+02:00", False),     # 2026-11-17T23:00:00Z
                 ("2026-11-17T23:00:00-02:00", True),      # 2026-11-18T01:00:00Z
                 ("2026-11-18T00:00:00+00:00", True), ("2026-11-18", True), ("2026-11-17", False))
        for ts, inside in cases:
            self.ledger([row("s1")], [out("s1", ts=ts)])
            text = self.pay("--days", "3")[1]
            self.assertEqual(bool(re.search(r"revenue\s+1", text)), inside, ts)
            self.assertNotIn("no usable timestamp", text, ts)
        for ts, inside in cases:
            self.ledger([row("s1", ts=ts)], [out("s1")])
            self.assertEqual("no rows" not in self.pay("--days", "3")[1], inside, ts)

    def test_kind_none_ignores_a_hand_written_estimate(self):
        self.ledger([row("s1")], [out("s1", "none", estimate="9", unit="USD", confidence="high")])
        text = self.pay("--days", "7")[1]
        self.assertRegex(text, r"none\s+1\s+1000000\s+\$1\.0000\s+-\s+-\s+-\s+-")
        self.assertNotIn("USD", text)

    def test_huge_and_binary_outcome_lines_are_skipped_and_counted(self):
        raw = ('{"session":"s1","kind":"revenue","note":"' + "x" * 40000 + '"}\n').encode()
        raw += b"\xff\xfe\x00\x01\n" + bytes(b for b in range(256) if b != 10) + b"\n" + b"\n   \n"
        self.ledger([row("s1")], [out("s1")])
        with open(os.path.join(self.data, "outcomes.jsonl"), "ab") as f:
            f.write(raw)
        code, text, _ = self.pay("--days", "7")
        self.assertEqual(code, 0)
        self.assertEqual(sum("skipped outcome lines: 3" in l for l in text.splitlines()), 1)
        self.assertRegex(text, r"revenue\s+1\s+1000000")

    def test_outcomes_are_streamed(self):
        import vl_outcomes
        self.ledger([row("s1")], [out("s1")] * 3)
        it = vl_outcomes.iter_outcomes(self.data, {})
        self.assertTrue(hasattr(it, "__next__"))       # a generator, not a list

    def test_odd_names_never_break_lines_or_alignment(self):
        names = ["a\nb", "c\x1b[31m" + "z" * 120, "d\u2028e\t" + "q" * 50, "f" * 200]
        self.ledger([row(n, i=(k + 1) * M) for k, n in enumerate(names)], [])
        text = self.pay("--days", "7")[1]
        for ch in ("\r", "\x1b", "\u2028", "\t"):
            self.assertNotIn(ch, text)
        sec = text.split("top untagged sessions\n")[1].split("\n\n")[0].splitlines()
        self.assertEqual(len(sec), 5)                      # header and four sessions, no stray line breaks
        self.assertEqual(len({len(l) for l in sec}), 1)    # right aligned last column: every line equally wide
        for l in sec[1:]:
            self.assertLessEqual(len(l.split()[0]), 40)

    def test_long_unit_is_cut(self):
        self.ledger([row("s1")], [out("s1", unit="u" * 100)])
        text = self.pay("--days", "7")[1]
        self.assertIn("u" * 37 + "...", text)
        self.assertNotIn("u" * 41, text)

    def test_outcome_without_usable_ts_is_counted_when_days_is_given(self):
        self.ledger([row("s1")], [out("s1", ts="garbage"), out("s1", "reach", "2", "people")])
        text = self.pay("--days", "7")[1]
        self.assertIn("outcomes with no usable timestamp: 1", text)
        self.assertNotRegex(text, r"revenue")
        text = self.pay()[1]
        self.assertRegex(text, r"revenue\s+1")
        self.assertNotIn("no usable timestamp", text)

    def test_odd_names_are_cleaned_and_cut(self):
        self.ledger([row("s\r1" + "x" * 80)], [])
        text = self.pay("--days", "7")[1]
        self.assertNotIn("\r", text)
        self.assertIn("...", text)
        for l in text.splitlines():
            self.assertLessEqual(len(l), 200)

    def test_user_notes_are_never_printed(self):
        self.ledger([row("s1")], [out("s1", note="visible-note-text")])
        self.assertNotIn("visible-note-text", self.pay("--days", "7")[1])

    def test_no_savings_words_in_any_output(self):
        self.ledger([row("s1"), row("s2")], [out("s1"), out("s1", "time-saved", "3", "hours"), out("s2", "none")],
                    raw="garbage\n")
        text = self.pay("--days", "7")[1].lower()
        for w in ("saved", "roi", "return", "counterfactual", "savings", "per dollar", "payback"):
            self.assertNotIn(w, text.replace("time-saved", ""))

    def test_bad_price_file_exits_2_with_one_line(self):
        self.ledger([row()])
        o, e = io.StringIO(), io.StringIO()
        p = self.prices(raw="{nope")
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = vl_report.main(["--payoff", "--data", self.data, "--prices", p])
        self.assertEqual(code, 2)
        self.assertEqual(len(e.getvalue().strip().splitlines()), 1)
        self.assertIn("bad price file", e.getvalue())
        self.assertEqual(o.getvalue(), "")

    def test_missing_price_file_exits_2_with_one_line(self):
        self.ledger([row()])
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            code = vl_report.main(["--payoff", "--data", self.data, "--prices", os.path.join(self.tmp, "nope.json")])
        self.assertEqual(code, 2)
        self.assertEqual(len(e.getvalue().strip().splitlines()), 1)
        self.assertNotIn("Traceback", e.getvalue())
        self.assertEqual(o.getvalue(), "")

    def test_usage_errors_are_one_line_no_traceback(self):
        self.ledger([row()])
        for args in (["--days", "0"], ["--days", "x"], ["--days", "36501"], ["--bogus"]):
            code, text, err = self.pay(*args)
            self.assertEqual(code, 2, args)
            self.assertEqual(len(err.strip().splitlines()), 1, args)
            self.assertNotIn("Traceback", err)
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            with self.assertRaises(SystemExit) as c:
                vl_report.main(["--payoff"])
        self.assertEqual(c.exception.code, 2)
        self.assertEqual(len(e.getvalue().strip().splitlines()), 1)

    def test_outcomes_link_is_one_line_exit_2(self):
        self.ledger([row()])
        target = os.path.join(self.tmp, "t")
        open(target, "w").close()
        os.symlink(target, os.path.join(self.data, "outcomes.jsonl"))
        code, _, err = self.pay("--days", "7")
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def test_cli_runs_through_the_script(self):
        self.ledger([row("s1")], [out("s1")])
        r = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "vl-report"), "--data", self.data, "--payoff",
                            "--days", "36500", "--prices", self.prices()], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertRegex(r.stdout, r"revenue\s+1")

    def test_report_without_payoff_is_unchanged(self):
        self.ledger([row("s1")])
        o = io.StringIO()
        with contextlib.redirect_stdout(o):
            self.assertEqual(vl_report.main(["--data", self.data, "--days", "7", "--prices", self.prices()],
                                            today=TODAY), 0)
        self.assertIn("by model", o.getvalue())

    def test_docstring_states_the_once_per_kind_rule(self):
        self.assertIn("counted ONCE", vl_payoff.__doc__)


class Skill(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as f:
            self.t = f.read()

    def test_front_matter(self):
        t = self.t
        self.assertTrue(t.startswith("---\nname: payoff\n"))
        self.assertNotIn("disable-model-invocation", t)
        self.assertIn("\nmodel: sonnet\n", t)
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

    def test_ingest_runs_before_payoff_with_default_30_days(self):
        t = self.t
        i = t.index("vl-ingest --data")
        r = t.index("vl-report --data")
        self.assertLess(i, r)
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}" --project "$HOME/.claude/projects"', t[i:r])
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}" --payoff --days N', t[r:])
        self.assertIn("use 30", t)

    def test_no_savings_claim_and_tag_hint(self):
        t = self.t
        self.assertIn("Never state or estimate a savings", t)
        self.assertIn("exactly as `vl-report --payoff` gives them", t)
        self.assertIn("/value-ledger:log", t)
        self.assertIn("`none` counts as tagged", t)
        self.assertIsNone(re.search(r"\$\s*\d", t))


class Agent(unittest.TestCase):
    def setUp(self):
        with open(AGENT, encoding="utf-8") as f:
            self.t = f.read()
        self.head = self.t.split("---\n")[1]

    def field(self, name):
        return re.search(r"^%s: (.+)$" % name, self.head, re.M).group(1)

    def test_read_only_tools_and_builder_tier(self):
        self.assertEqual([x.strip() for x in self.field("tools").split(",")], ["Read", "Grep", "Glob"])
        self.assertEqual(self.field("model"), "sonnet")
        self.assertEqual(self.field("effort"), "medium")
        for bad in ("Bash", "Edit", "Write"):
            self.assertNotIn(bad, self.field("tools"))

    def test_description_is_short(self):
        self.assertLessEqual(len(self.field("description").split()), 25)

    def test_body_rules_and_status_line(self):
        body = self.t
        self.assertIn("OBJECTIVE, CONTEXT and DONE-WHEN", body)
        self.assertIn("Never state or estimate a savings", body)
        self.assertIn("Never edit data or files", body)
        self.assertIn("recorded", body)
        self.assertIn("`none` counts as tagged", body)
        self.assertIn("`unknown`", body)
        self.assertTrue(body.rstrip().endswith("`NEEDS_CONTEXT`."))
        self.assertNotIn("generated", self.head)


if __name__ == "__main__":
    unittest.main()
