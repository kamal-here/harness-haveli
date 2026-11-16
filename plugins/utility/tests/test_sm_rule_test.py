"""Tests for sm-rule-test: guard rules are checked against their own samples."""
import os
import shutil
import unittest

import sm_helpers as H

import sm_rule_test  # noqa: E402

RULE = """---
name: {name}
kind: guard
event: bash
action: warn
when:
  - field: command
    regex: '{regex}'
---
Message.

## Tests
```json
{tests}
```
"""


class RuleTest(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def rule(self, fname, regex="danger", tests='{"match": [{"command": "danger"}], "nomatch": [{"command": "ls"}]}'):
        p = os.path.join(self.tmp, fname)
        with open(p, "w") as fh:
            fh.write(RULE.format(name=fname[:-3], regex=regex, tests=tests))
        return p

    def test_passing_file_exits_zero(self):
        code, out, _ = H.run_bin("sm-rule-test", self.rule("good.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("ok   good", out)

    def test_failing_match_sample_exits_one(self):
        p = self.rule("bad.md", tests='{"match": [{"command": "safe"}], "nomatch": []}')
        code, out, _ = H.run_bin("sm-rule-test", p)
        self.assertEqual(code, 1)
        self.assertIn("FAIL bad: match[0] did not match", out)

    def test_nomatch_sample_that_matches_fails(self):
        p = self.rule("loose.md", tests='{"match": [{"command": "danger"}], "nomatch": [{"command": "danger zone"}]}')
        code, out, _ = H.run_bin("sm-rule-test", p)
        self.assertEqual(code, 1)
        self.assertIn("nomatch[0] matched", out)

    def test_rule_without_tests_fails(self):
        p = os.path.join(self.tmp, "none.md")
        with open(p, "w") as fh:
            fh.write("---\nname: none\nkind: guard\nevent: bash\naction: warn\nwhen:\n  - field: command\n    regex: x\n---\nMessage.\n")
        code, out, _ = H.run_bin("sm-rule-test", p)
        self.assertEqual(code, 1)

    def test_directory_runs_every_rule(self):
        self.rule("one.md")
        self.rule("two.md", regex="other", tests='{"match": [{"command": "other"}], "nomatch": []}')
        results, errors = sm_rule_test.test_path(self.tmp)
        self.assertEqual(sorted(n for n, _ in results), ["one", "two"])
        self.assertEqual(errors, [])

    def test_directory_with_one_bad_rule_exits_one(self):
        self.rule("one.md")
        self.rule("two.md", regex="other", tests='{"match": [{"command": "nope"}], "nomatch": []}')
        code, out, _ = H.run_bin("sm-rule-test", self.tmp)
        self.assertEqual(code, 1)

    def test_bad_regex_is_a_load_error(self):
        p = self.rule("broken.md", regex="(")
        code, out, _ = H.run_bin("sm-rule-test", p)
        self.assertEqual(code, 1)
        self.assertIn("ERROR", out)

    def test_context_rule_file_is_not_a_guard_rule(self):
        p = os.path.join(self.tmp, "ctx.md")
        with open(p, "w") as fh:
            fh.write("---\nname: ctx\nkind: context\n---\nText\n")
        code, out, _ = H.run_bin("sm-rule-test", p)
        self.assertEqual(code, 1)
        self.assertIn("no guard rule found", out)

    def test_missing_path_exits_one(self):
        code, _, _ = H.run_bin("sm-rule-test", os.path.join(self.tmp, "nope.md"))
        self.assertEqual(code, 1)

    def test_valid_fixture_rules_pass(self):
        code, out, _ = H.run_bin("sm-rule-test", os.path.join(H.VALID, "rules"))
        self.assertEqual(code, 0, out)


if __name__ == "__main__":
    unittest.main()
