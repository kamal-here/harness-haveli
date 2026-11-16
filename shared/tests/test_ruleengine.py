import os
import tempfile
import unittest

from shared import ruleengine as re_


RULE = """---
name: env-file-write
kind: guard
enabled: true
event: file
action: ask
when:
  - field: file_path
    regex: '(^|/)\\.env(\\.[^/]*)?$'
unless:
  - field: file_path
    regex: '\\.env\\.(example|sample|template)$'
---
Writing a secrets file. Keep it gitignored.

## Tests
```json
{"match":[{"file_path":"app/.env"}],"nomatch":[{"file_path":"app/.env.example"}]}
```
"""


def write(d, name, text):
    with open(os.path.join(d, name), "w") as f:
        f.write(text)


class RuleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_load_ok(self):
        write(self.d, "a.md", RULE)
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(errors, [])
        self.assertEqual(len(rules), 1)
        self.assertEqual(rules[0].name, "env-file-write")
        self.assertEqual(rules[0].action, "ask")
        self.assertIn("secrets file", rules[0].message)
        self.assertNotIn("Tests", rules[0].message)

    def test_missing_dir(self):
        rules, errors = re_.load_rules(os.path.join(self.d, "nope"))
        self.assertEqual((rules, errors), ([], []))

    def test_evaluate(self):
        write(self.d, "a.md", RULE)
        rules, _ = re_.load_rules(self.d)
        self.assertEqual(len(re_.evaluate(rules, "file", {"file_path": "x/.env"})), 1)
        self.assertEqual(re_.evaluate(rules, "file", {"file_path": "x/.env.example"}), [])
        self.assertEqual(re_.evaluate(rules, "bash", {"file_path": "x/.env"}), [])
        self.assertEqual(re_.evaluate(rules, "file", {}), [])

    def test_disabled_rule_not_evaluated(self):
        write(self.d, "a.md", RULE.replace("enabled: true", "enabled: false"))
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(errors, [])
        self.assertEqual(re_.evaluate(rules, "file", {"file_path": ".env"}), [])

    def test_bad_regex_is_error(self):
        write(self.d, "a.md", RULE.replace("'(^|/)\\.env(\\.[^/]*)?$'", "'(unclosed'"))
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(rules, [])
        self.assertEqual(len(errors), 1)
        self.assertIn("a.md", errors[0])

    def test_allow_action_is_error(self):
        write(self.d, "a.md", RULE.replace("action: ask", "action: allow"))
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(rules, [])
        self.assertTrue(any("allow" in e for e in errors))

    def test_bad_event_and_unknown_field(self):
        write(self.d, "a.md", RULE.replace("event: file", "event: wat"))
        write(self.d, "b.md", RULE.replace("field: file_path\n    regex: '(^", "field: command\n    regex: '(^"))
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(rules, [])
        self.assertEqual({e.split(":")[0] for e in errors}, {"a.md", "b.md"})

    def test_message_too_long(self):
        write(self.d, "a.md", RULE.replace("Writing a secrets file. Keep it gitignored.", "x" * 301))
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(rules, [])
        self.assertTrue(any("300" in e for e in errors))

    def test_non_guard_skipped(self):
        write(self.d, "a.md", RULE.replace("kind: guard", "kind: context"))
        write(self.d, "README.md", "# readme\n")
        rules, errors = re_.load_rules(self.d)
        self.assertEqual((rules, errors), ([], []))

    def test_unparseable_frontmatter_is_error(self):
        write(self.d, "a.md", "---\nbroken line\n---\n")
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(rules, [])
        self.assertEqual(len(errors), 1)

    def test_strongest(self):
        mk = lambda a: re_.Rule(name=a, event="bash", action=a, when=[], unless=[], message="m")
        self.assertEqual(re_.strongest([mk("warn"), mk("block"), mk("ask")]), "block")
        self.assertEqual(re_.strongest([mk("warn"), mk("ask")]), "ask")
        self.assertEqual(re_.strongest([mk("warn")]), "warn")
        self.assertIsNone(re_.strongest([]))

    def test_self_test_pass_and_fail(self):
        write(self.d, "a.md", RULE)
        rules, _ = re_.load_rules(self.d)
        self.assertEqual(re_.self_test(rules[0]), [])
        bad = RULE.replace('"app/.env.example"', '"app/.env"').replace("name: env-file-write", "name: other-rule")
        write(self.d, "b.md", bad)
        rules, _ = re_.load_rules(self.d)
        fails = re_.self_test([r for r in rules if r.path.endswith("b.md")][0])
        self.assertEqual(len(fails), 1)

    def test_self_test_without_tests_fails(self):
        write(self.d, "a.md", RULE.split("## Tests")[0])
        rules, _ = re_.load_rules(self.d)
        self.assertTrue(re_.self_test(rules[0]))

    def test_raw_json_tests_line(self):
        raw = RULE.split("## Tests")[0] + '## Tests\n{"match":[{"file_path":"app/.env"}],"nomatch":[{"file_path":"app/.env.example"}]}\n'
        write(self.d, "a.md", raw)
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(errors, [])
        self.assertEqual(re_.self_test(rules[0]), [])
        self.assertEqual(len(rules[0].tests["match"]), 1)

    def test_bash_rule_multiple_when(self):
        text = (
            "---\nname: force-push\nkind: guard\nevent: bash\naction: block\nwhen:\n"
            "  - field: command\n    regex: 'git push'\n  - field: command\n    regex: '--force'\n---\nNo.\n\n## Tests\n"
            "```json\n{\"match\":[{\"command\":\"git push --force\"}],\"nomatch\":[{\"command\":\"git push\"}]}\n```\n"
        )
        write(self.d, "a.md", text)
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(errors, [])
        self.assertEqual(re_.self_test(rules[0]), [])
        self.assertTrue(rules[0].enabled)


if __name__ == "__main__":
    unittest.main()
