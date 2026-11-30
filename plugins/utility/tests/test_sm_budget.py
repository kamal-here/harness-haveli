"""Tests for sm-budget: the estimate formulas, caps, exit codes and --details fallback."""
import io
import json
import os
import shutil
import unittest
from contextlib import redirect_stdout
from unittest import mock

import sm_helpers as H

import sm_budget  # noqa: E402


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class Estimate(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.p = os.path.join(self.tmp, "plugins", "alpha")
        write(os.path.join(self.p, ".claude-plugin", "plugin.json"), json.dumps({"name": "alpha", "version": "0.1.0"}))
        write(os.path.join(self.p, "skills", "m", "SKILL.md"),
              "---\nname: m\ndescription: " + "d" * 100 + "\nwhen_to_use: " + "w" * 40 + "\n---\nbody " * 50)
        write(os.path.join(self.p, "skills", "u", "SKILL.md"),
              "---\nname: u\ndescription: " + "d" * 400 + "\ndisable-model-invocation: true\n---\nbody\n")
        write(os.path.join(self.p, "agents", "a.md"), "---\nname: a\ndescription: " + "x" * 79 + "\nmodel: haiku\neffort: low\n---\nbody " * 30)
        write(os.path.join(self.p, "rules", "c.md"), "---\nname: c\nkind: context\n---\n" + "r" * 120 + "\n")
        write(os.path.join(self.p, "rules", "g.md"), "---\nname: g\nkind: guard\nevent: bash\naction: warn\n---\nm\n")
        write(os.path.join(self.tmp, ".claude-plugin", "marketplace.json"),
              json.dumps({"name": "t", "owner": {"name": "x"}, "plugins": [{"name": "alpha", "source": "./plugins/alpha"}]}))

    def test_formulas(self):
        est = sm_budget.estimate_plugin(self.p)
        by = {(i["kind"], i["name"]): i["tokens"] for i in est["items"]}
        self.assertEqual(by[("skill-M", "m")], max(20, int((1 + 100 + 40) / 2.5)))   # name + description + when_to_use
        self.assertEqual(by[("skill-U", "u")], 0)
        self.assertEqual(by[("agent", "a")], int((1 + 79) / 2.0))           # name + description
        self.assertEqual(by[("context-rule", "c")], 120 // 4)              # body only
        self.assertNotIn(("context-rule", "g"), by)                        # guard rules cost nothing
        self.assertEqual(est["total"], sum(by.values()))

    def run_cli(self, caps, *extra):
        budget = os.path.join(self.tmp, "budget.json")
        write(budget, json.dumps(caps))
        return H.run_bin("sm-budget", "--root", self.tmp, "--budget", budget, *extra)

    def test_under_cap_exits_zero_and_prints_row(self):
        code, out, _ = self.run_cli({"total": 2000, "plugins": {"alpha": 200}})
        self.assertEqual(code, 0, out)
        self.assertRegex(out, r"alpha\s+\d+\s+0\s+200\s+ok")

    def test_dynamic_tokens_add_to_estimate_in_own_column(self):
        static = sm_budget.estimate_plugin(self.p)["total"]
        code, out, _ = self.run_cli({"total": 2000, "dynamic": {"alpha": 300}, "plugins": {"alpha": 2000}}, "--json")
        row = json.loads(out)["plugins"][0]
        self.assertEqual((row["static"], row["dynamic"], row["estimate"]), (static, 300, static + 300))
        code, out, _ = self.run_cli({"total": 2000, "dynamic": {"alpha": 300}, "plugins": {"alpha": static + 299}})
        self.assertEqual(code, 1)
        self.assertRegex(out, r"alpha\s+%d\s+300\s+" % (static + 300))

    def test_over_cap_exits_one(self):
        code, out, _ = self.run_cli({"total": 2000, "plugins": {"alpha": 10}})
        self.assertEqual(code, 1)
        self.assertIn("OVER", out)

    def test_over_total_exits_one(self):
        code, out, _ = self.run_cli({"total": 5, "plugins": {"alpha": 500}})
        self.assertEqual(code, 1)

    def test_plugin_without_cap_exits_one(self):
        code, out, _ = self.run_cli({"total": 2000, "plugins": {}})
        self.assertEqual(code, 1)
        self.assertIn("NO CAP", out)

    def test_json_output(self):
        code, out, _ = self.run_cli({"total": 2000, "plugins": {"alpha": 200}}, "--json")
        data = json.loads(out)
        self.assertEqual(data["plugins"][0]["plugin"], "alpha")
        self.assertEqual(data["plugins"][0]["cap"], 200)
        self.assertTrue(data["ok"])

    def test_details_lists_items(self):
        _, out, _ = self.run_cli({"total": 2000, "plugins": {"alpha": 200}}, "--details")
        self.assertIn("skill-M", out)
        self.assertIn("claude plugin details", out)

    def test_details_labels_the_claude_number_as_a_reference(self):
        fake = mock.Mock(stdout="Always-on: ~94 tok\n", returncode=0)
        buf = io.StringIO()
        budget = os.path.join(self.tmp, "b3.json")
        write(budget, json.dumps({"total": 2000, "plugins": {"alpha": 200}}))
        with mock.patch("sm_budget.safefs.safe_which", return_value="/x/claude"), \
                mock.patch("sm_budget.subprocess.run", return_value=fake), redirect_stdout(buf):
            sm_budget.main(["--root", self.tmp, "--budget", budget, "--details"])
        self.assertIn("counts user-invoked skills, leaves out rules and hooks", buf.getvalue())

    def test_details_skips_with_a_note_when_claude_is_missing(self):
        budget = os.path.join(self.tmp, "b2.json")
        write(budget, json.dumps({"total": 2000, "plugins": {"alpha": 200}}))
        buf = io.StringIO()
        with mock.patch("sm_budget.safefs.safe_which", return_value=None), redirect_stdout(buf):
            code = sm_budget.main(["--root", self.tmp, "--budget", budget, "--details"])
        self.assertEqual(code, 0)
        self.assertIn("claude not found; skipped", buf.getvalue())

    def test_details_reads_the_always_on_number(self):
        fake = mock.Mock(stdout="Projected token cost\n  Always-on:   ~94 tok   added to every session\n", returncode=0)
        with mock.patch("sm_budget.safefs.safe_which", return_value="/x/claude"), \
                mock.patch("sm_budget.subprocess.run", return_value=fake):
            n, note = sm_budget._claude_always_on("alpha", self.p)
        self.assertEqual((n, note), (94, None))

    def test_no_marketplace_root_exits_two(self):
        code, _, err = H.run_bin("sm-budget", "--root", os.path.join(self.tmp, "nowhere"))
        self.assertEqual(code, 2)


class Calibration(unittest.TestCase):
    """The fitted constants, applied to the stored chars, land within 10 percent of /context.

    Two fixtures hold the measured /context tokens and the name + description (+ when_to_use)
    character count of each item: context-baseline.json (long descriptions, before the rewrite)
    and context-after.json (short ones, after SR12), so later trims do not change this test.
    """

    def check(self, fixture):
        with open(os.path.join(H.PLUGIN, "tests", "data", fixture), encoding="utf-8") as fh:
            data = json.load(fh)
        checked = 0
        for name, items in data.items():
            if not isinstance(items, dict) or not items:
                continue
            got = want = 0
            for key, rec in items.items():
                fn = sm_budget.skill_tokens if key.startswith("skill:") else sm_budget.agent_tokens
                got += fn(rec["chars"])
                want += rec["tokens"]
            checked += 1
            self.assertLessEqual(abs(got - want), 0.1 * want, "%s %s: estimate %d vs /context %d" % (fixture, name, got, want))
        self.assertGreaterEqual(checked, 5, fixture)

    def test_estimates_within_ten_percent_of_context_baseline(self):
        self.check("context-baseline.json")

    def test_estimates_within_ten_percent_of_context_after(self):
        self.check("context-after.json")

    def test_a_wrong_constant_fails_the_calibration(self):
        for attr, wrong in (("SKILL_CHARS_PER_TOKEN", 4.0), ("AGENT_CHARS_PER_TOKEN", 4.0), ("SKILL_MIN_TOKENS", 40)):
            for fixture in ("context-baseline.json", "context-after.json"):
                if (attr, fixture) == ("SKILL_MIN_TOKENS", "context-baseline.json"):
                    continue  # the floor does not bind on the long baseline descriptions
                with mock.patch.object(sm_budget, attr, wrong):
                    with self.assertRaises(AssertionError, msg="%s=%s passed %s" % (attr, wrong, fixture)):
                        self.check(fixture)


class OwnMarketplace(unittest.TestCase):
    def test_utility_row_is_printed_with_estimate_and_cap(self):
        root = os.path.dirname(os.path.dirname(H.PLUGIN))
        code, out, _ = H.run_bin("sm-budget", "--root", root)
        self.assertRegex(out, r"utility\s+\d+\s+300\s+\d+\s+(ok|OVER)")


if __name__ == "__main__":
    unittest.main()
