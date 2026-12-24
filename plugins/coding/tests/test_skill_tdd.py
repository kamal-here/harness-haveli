"""C5: the tdd skill walks red, green, refactor with code-redfirst."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "tdd", "SKILL.md")


def text():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def steps(t):
    """Return the numbered step blocks of the Steps section, one string per step."""
    body = t.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


class TddSkill(unittest.TestCase):
    def test_front_matter_is_model_invoked_and_trigger_first(self):
        t = text()
        self.assertTrue(t.startswith("---\nname: tdd\n"))
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertIn("test-first", desc)
        self.assertLessEqual(len(desc), 60)  # SR8 target: 30 tokens with the name
        self.assertNotIn("disable-model-invocation", t)

    def test_calls_the_three_commands(self):
        t = text()
        for cmd in ('"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red', '"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green', "code-check"):
            self.assertIn(cmd, t)

    def test_green_reuses_the_red_command(self):
        t = text()
        self.assertRegex(t, r"(?i)same (test )?command")
        step5 = [s for s in steps(t) if '"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green' in s]
        self.assertEqual(len(step5), 1)
        self.assertRegex(step5[0], r"exactly the argv of step 3")

    def test_stops_and_asks_when_red_passes(self):
        step3 = [s for s in steps(text()) if '"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red' in s]
        self.assertEqual(len(step3), 1)
        self.assertIn("passed before", step3[0])
        self.assertIn("stop and ask", step3[0])

    def test_refactor_step_does_not_pin_a_language(self):
        t = text()
        self.assertNotIn("--lang python", t)
        step6 = [s for s in steps(t) if "code-check" in s]
        self.assertEqual(len(step6), 1)
        self.assertIn("--lang <lang>", step6[0])

    def test_allowed_tools_are_only_what_the_steps_use(self):
        t = text()
        tools = re.search(r"^allowed-tools: (.+)$", t, re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", tools)
        self.assertEqual(sorted(tools), sorted(
            ["Read", "Grep", "Glob", "Edit", "Write", 'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *)', 'Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *)']))

    def test_states_the_rules(self):
        t = text().lower()
        for phrase in ("one behaviour", "public interface", "never edit a test", "passed before"):
            self.assertIn(phrase, t)

    def test_rules_section_holds_each_rule(self):
        rules = text().split("Rules:", 1)[1].split("## Steps", 1)[0].lower()
        for phrase in ("one behaviour per cycle", "public interface", "never edit a test", "never edit a record"):
            self.assertIn(phrase, rules)

    def test_never_tells_the_user_to_edit_a_record(self):
        t = text().lower()
        self.assertNotIn("edit the record", t)
        self.assertIn("never edit a record", t)

    def test_every_step_has_a_done_when(self):
        t = text()
        blocks = steps(t)
        self.assertGreaterEqual(len(blocks), 5)
        for block in blocks:
            self.assertIn("Done when:", block, block.splitlines()[0])


if __name__ == "__main__":
    unittest.main()
