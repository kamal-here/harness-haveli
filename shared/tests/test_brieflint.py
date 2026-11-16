import json
import os
import subprocess
import sys
import tempfile
import unittest

from shared import brieflint as bl

GOOD = """## OBJECTIVE
Ship the parser module with tests.

## CONTEXT
The parser feeds every plugin, so it must stay dependency free and fast.
- Design lives in `plan.md`.

## DONE-WHEN
- [ ] `python3 -m unittest` exits 0
- [ ] file `src/parser.py` exists
- [ ] Report evidence: paste the test output tail
"""

TIERS = {"builder": {"model": "sonnet", "effort": "medium"}, "scout": {"model": "haiku", "effort": "low"}}


def codes(issues, level=None):
    return sorted({i.code for i in issues if level is None or i.level == level})


def replace_section(text, name, new_body):
    out, skip = [], False
    for line in text.splitlines():
        if line.startswith("## "):
            skip = line == "## " + name
            if skip:
                out.append(line)
                out.extend(new_body.splitlines())
                continue
        if not skip:
            out.append(line)
    return "\n".join(out) + "\n"


class ErrorCodeFixtures(unittest.TestCase):
    def test_good_brief_clean(self):
        self.assertEqual(bl.lint(GOOD, "plan"), [])

    def test_l1_missing_header(self):
        text = GOOD.replace("## CONTEXT", "## NOTES")
        self.assertIn("L1", codes(bl.lint(text, "plan"), "error"))

    def test_l1_duplicate_header(self):
        self.assertIn("L1", codes(bl.lint(GOOD + "\n## OBJECTIVE\nAgain.\n", "plan"), "error"))

    def test_l1_headers_in_code_fence_do_not_count(self):
        text = "```\n" + GOOD + "```\n"
        self.assertIn("L1", codes(bl.lint(text, "plan"), "error"))

    def test_l2_placeholder_section(self):
        for placeholder in ("<one sentence>", "TBD", "TODO", "..."):
            with self.subTest(p=placeholder):
                text = replace_section(GOOD, "CONTEXT", placeholder)
                self.assertIn("L2", codes(bl.lint(text, "plan"), "error"))

    def test_l2_empty_section(self):
        text = replace_section(GOOD, "OBJECTIVE", "")
        self.assertIn("L2", codes(bl.lint(text, "plan"), "error"))

    def test_l4_no_checkbox(self):
        text = replace_section(GOOD, "DONE-WHEN", "Tests pass with `python3 -m unittest`.")
        self.assertIn("L4", codes(bl.lint(text, "plan"), "error"))

    def test_l4_no_checkable_pattern(self):
        text = replace_section(GOOD, "DONE-WHEN", "- [ ] The module is finished\n- [ ] Report back")
        self.assertIn("L4", codes(bl.lint(text, "plan"), "error"))

    def test_l5_vague_item(self):
        text = replace_section(GOOD, "DONE-WHEN", "- [ ] `true` exits 0\n- [ ] the code works correctly\n- [ ] report evidence")
        found = [i for i in bl.lint(text, "plan") if i.code == "L5"]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].level, "error")
        self.assertEqual(found[0].line, 10)

    def test_l5_vague_with_checkable_ok(self):
        text = replace_section(GOOD, "DONE-WHEN", "- [ ] works correctly: `make test` exits 0\n- [ ] report evidence")
        self.assertNotIn("L5", codes(bl.lint(text, "plan")))

    def test_l8_bad_model(self):
        for model in ("gpt/high", "sonnet", "sonnet/extreme", "sonnet-medium"):
            with self.subTest(m=model):
                text = GOOD + "\n## MODEL\n" + model + "\n"
                self.assertIn("L8", codes(bl.lint(text, "plan"), "error"))

    def test_l8_formats_without_tiers(self):
        for model in ("sonnet/medium", "`opus/max`", "builder / sonnet-medium", "haiku/low"):
            with self.subTest(m=model):
                text = GOOD + "\n## MODEL\n" + model + "\n"
                self.assertNotIn("L8", codes(bl.lint(text, "plan")))

    def test_l8_with_tiers(self):
        ok = ["builder/medium", "builder / sonnet-medium", "sonnet/medium", "scout/low", "haiku/low"]
        bad = ["builder/high", "builder / opus-medium", "opus/medium", "ghost/low", "sonnet/high"]
        for m in ok:
            with self.subTest(ok=m):
                self.assertNotIn("L8", codes(bl.lint(GOOD + "\n## MODEL\n" + m + "\n", "plan", TIERS)))
        for m in bad:
            with self.subTest(bad=m):
                self.assertIn("L8", codes(bl.lint(GOOD + "\n## MODEL\n" + m + "\n", "plan", TIERS), "error"))

    def test_l8_reviewer_escalation(self):
        tiers = dict(TIERS, reviewer={"model": "sonnet", "effort": "high",
                                      "escalate": {"model": "opus", "effort": "high", "when": "x"}})
        tiers["builder"] = dict(TIERS["builder"])
        for m, bad in (("reviewer / opus-high", False), ("reviewer / sonnet-high", False),
                       ("reviewer / opus-max", True), ("builder / opus-high", True)):
            with self.subTest(m=m):
                got = codes(bl.lint(GOOD + "\n## MODEL\n" + m + "\n", "plan", tiers), "error")
                self.assertEqual("L8" in got, bad)

    def test_l10_slice_needs_type(self):
        self.assertIn("L10", codes(bl.lint(GOOD, "slice"), "error"))

    def test_l10_type_in_section_or_frontmatter(self):
        a = GOOD + "\n## BLOCKED-BY\nnone\nTYPE: AFK\n"
        b = "---\nid: S1\ntype: HITL\nblocked-by: []\n---\n" + GOOD
        for text in (a, b):
            self.assertNotIn("L10", codes(bl.lint(text, "slice")))

    def test_l10_bad_type(self):
        text = GOOD + "\n## BLOCKED-BY\nTYPE: MAYBE\n"
        self.assertIn("L10", codes(bl.lint(text, "slice"), "error"))

    def test_l10_unknown_id_and_self_reference(self):
        text = "---\nid: S2\ntype: AFK\nblocked-by: [S9]\n---\n" + GOOD
        self.assertIn("L10", codes(bl.lint(text, "slice", known_ids={"S1", "S2"}), "error"))
        text = "---\nid: S2\ntype: AFK\nblocked-by: [S2]\n---\n" + GOOD
        self.assertIn("L10", codes(bl.lint(text, "slice"), "error"))

    def test_check_dag(self):
        self.assertEqual(bl.check_dag({"A": [], "B": ["A"], "C": ["A", "B"]}), [])
        issues = bl.check_dag({"A": ["C"], "B": ["A"], "C": ["B"]})
        self.assertEqual(codes(issues, "error"), ["L10"])
        issues = bl.check_dag({"A": ["Z"]})
        self.assertEqual(codes(issues, "error"), ["L10"])

    def test_l10_not_applied_to_other_kinds(self):
        self.assertNotIn("L10", codes(bl.lint(GOOD, "plan")))


class WarningRules(unittest.TestCase):
    def test_l3_long_objective(self):
        text = replace_section(GOOD, "OBJECTIVE", " ".join(["word"] * 41))
        found = [i for i in bl.lint(text, "plan") if i.code == "L3"]
        self.assertEqual([i.level for i in found], ["warn"])

    def test_l3_list_marker(self):
        text = replace_section(GOOD, "OBJECTIVE", "- one\n- two")
        self.assertIn("L3", codes(bl.lint(text, "plan"), "warn"))

    def test_l6_vague_verb(self):
        text = replace_section(GOOD, "OBJECTIVE", "Understand the codebase.")
        self.assertIn("L6", codes(bl.lint(text, "plan"), "warn"))
        text = replace_section(GOOD, "OBJECTIVE", "Explore the codebase and write a report listing hooks.")
        self.assertNotIn("L6", codes(bl.lint(text, "plan")))

    def test_l7_context_only_paths(self):
        text = replace_section(GOOD, "CONTEXT", "`a/b.md`\nsee above")
        self.assertIn("L7", codes(bl.lint(text, "plan"), "warn"))

    def test_l9_boundaries(self):
        self.assertIn("L9", codes(bl.lint(GOOD + "\n## BOUNDARIES\nbe careful\n", "plan"), "warn"))
        self.assertNotIn("L9", codes(bl.lint(GOOD + "\n## BOUNDARIES\nOut of scope: git.\n", "plan")))
        self.assertNotIn("L9", codes(bl.lint(GOOD + "\n## BOUNDARIES\n`src/`, `docs/`\n", "plan")))

    def test_l11_last_item(self):
        text = replace_section(GOOD, "DONE-WHEN", "- [ ] `make` exits 0\n- [ ] `ls` lists src")
        self.assertIn("L11", codes(bl.lint(text, "plan"), "warn"))

    def test_l12_agent_size(self):
        big = GOOD + "\n## INPUTS\n" + ("filler words here " * 150) + "\n"
        self.assertIn("L12", codes(bl.lint(big, "agent"), "warn"))
        self.assertNotIn("L12", codes(bl.lint(big, "plan")))
        self.assertNotIn("L12", codes(bl.lint(GOOD, "agent")))


class FrontmatterAndLines(unittest.TestCase):
    def test_frontmatter_ignored_and_lines_original(self):
        text = "---\ntitle: x\nmodel: gpt/9\n---\n" + GOOD.replace("`python3 -m unittest` exits 0", "works correctly")
        issues = bl.lint(text, "plan")
        self.assertNotIn("L8", codes(issues))
        l5 = [i for i in issues if i.code == "L5"][0]
        self.assertEqual(text.splitlines()[l5.line - 1], "- [ ] works correctly")

    SLICE_FIXTURE = """---
id: U9
title: Example slice
type: AFK
status: ready
blocked-by: []
---
# U9 - example

## OBJECTIVE
Build the shared parser module with tests.

## CONTEXT
- The parser feeds every plugin, so it must stay dependency free and fast.

## DONE-WHEN
- [ ] `python3 -I -m unittest discover` prints `OK`
- [ ] `find shared -name parser.py` lists `shared/parser.py`
- [ ] The final report gives the test count and a status line

## BOUNDARIES
In scope: `shared/**`. Out of scope: everything else.

## MODEL
builder / sonnet-medium

## BLOCKED-BY
None
"""

    def test_slice_fixture(self):
        self.assertEqual(codes(bl.lint(self.SLICE_FIXTURE, "slice"), "error"), [])

    def test_slice_file_real(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "WORKDIR", "2026-11-15-value-harness",
                            "WORK-PLAN", "slices", "05-u1-shared-core.md")
        if os.path.exists(path):   # optional extra check; the fixture test above always runs
            with open(path) as f:
                issues = bl.lint(f.read(), "slice")
            self.assertEqual(codes(issues, "error"), [])


class CliTests(unittest.TestCase):
    def run_cli(self, args, stdin=None):
        script = os.path.join(os.path.dirname(__file__), "..", "brieflint.py")
        return subprocess.run([sys.executable, "-I", script] + args, input=stdin, capture_output=True, text=True)

    def test_exit_codes(self):
        ok = self.run_cli(["--kind", "plan", "-"], GOOD)
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)
        bad = self.run_cli(["--kind", "plan", "-"], "## OBJECTIVE\nx\n")
        self.assertEqual(bad.returncode, 1)
        self.assertIn("L1", bad.stdout)

    def test_json_and_file_and_tiers(self):
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "b.md")
            t = os.path.join(d, "routing.json")
            with open(p, "w") as f:
                f.write(GOOD + "\n## MODEL\nbuilder/high\n")
            with open(t, "w") as f:
                json.dump(TIERS, f)
            r = self.run_cli(["--kind", "plan", "--tiers", t, "--json", p])
            self.assertEqual(r.returncode, 1)
            data = json.loads(r.stdout)
            self.assertEqual(data[0]["code"], "L8")
            with open(t, "w") as f:
                json.dump({"tiers": TIERS}, f)
            r = self.run_cli(["--kind", "plan", "--tiers", t, "--json", p])
            self.assertEqual(r.returncode, 1)


if __name__ == "__main__":
    unittest.main()
