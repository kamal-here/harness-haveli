"""DW2: the ste skill and its rules file keep their key parts."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "ste", "SKILL.md")
RULES = os.path.join(PLUGIN, "references", "ste-rules.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")

# One key word per rule, checked inside that rule's own line (not the intro or Limits).
RULE_KEYS = {
    1: "short sentence", 2: "one idea", 3: "one action", 4: "active voice", 5: "imperative",
    6: "plain verb", 7: "hedge", 8: "unit", 9: "one name", 10: "article",
}


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no frontmatter"
    out = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        if k and not k.startswith(" "):
            out[k.strip()] = v.strip()
    return out


def steps(text):
    """Return the step blocks of the ## Steps section."""
    body = text.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def rules(text):
    body = text.split("## Rules", 1)[1]
    return [m.group(0) for m in re.finditer(r"(?m)^\d+\. .*$", body)]


class SteSkill(unittest.TestCase):
    def test_frontmatter(self):
        fm = frontmatter(read(SKILL))
        self.assertEqual(fm["name"], "ste")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertFalse(fm["description"].startswith("User-invoked"))
        self.assertTrue(fm["description"].startswith("Rewrite"))
        self.assertLessEqual(len(fm["description"]), 250)

    def test_asks_for_missing_input(self):
        first = steps(read(SKILL))[0]
        self.assertIn("If there is none, ask for it", first)

    def test_allowed_tools_are_minimal(self):
        # No Edit or Write: the skill shows the rewrite and writes no file.
        tools = re.findall(r"\w+(?:\([^)]*\))?", frontmatter(read(SKILL))["allowed-tools"])
        self.assertEqual(tools, ["Read", "Bash(docs-lint *)"])

    def test_points_to_rules_and_lint(self):
        text = read(SKILL)
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md", text)
        self.assertIn("Run `docs-lint ", text)

    def test_every_step_has_its_own_done_when(self):
        blocks = steps(read(SKILL))
        self.assertGreaterEqual(len(blocks), 4)
        for block in blocks:
            self.assertEqual(block.count("Done when:"), 1, block)

    def test_final_step_carries_the_limits_note(self):
        last = steps(read(SKILL))[-1].lower()
        self.assertIn("flavoured, not certified", last)
        self.assertIn("real standard and a human", last)

    def test_rewrite_keeps_facts_and_safety_text(self):
        text = read(SKILL)
        self.assertIn("Keep every fact, number and order", text)
        self.assertIn("warnings and safety text as written", text)
        self.assertIn("Write no file", text)

    def test_no_network_or_telemetry(self):
        text = (read(SKILL) + read(RULES)).lower()
        for word in ("http://", "https://", "curl", "wget", "telemetry", "analytics"):
            self.assertNotIn(word, text, word)

    def test_prose_lints_clean(self):
        for path in (SKILL, RULES):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)


class SteRules(unittest.TestCase):
    def test_exactly_ten_rules(self):
        self.assertEqual(len(rules(read(RULES))), 10)
        self.assertIn("ten rules", read(RULES))

    def test_each_rule_keeps_its_key(self):
        lines = rules(read(RULES))
        for n, key in RULE_KEYS.items():
            self.assertIn(key, lines[n - 1].lower(), "rule %d" % n)

    def test_sentence_target_is_20_words(self):
        self.assertIn("20 words", rules(read(RULES))[0])

    def test_no_invented_values(self):
        self.assertIn("do not invent", rules(read(RULES))[7].lower())

    def test_limits(self):
        text = read(RULES)
        limits = text.split("## Limits", 1)[1].split("## Rules", 1)[0]
        self.assertIn("flavoured, not certified", text)
        self.assertIn("not for risk or nuance", limits)
        self.assertIn("real standard and a human", limits)
        self.assertIn("not the certified STE word list", limits)


if __name__ == "__main__":
    unittest.main()
