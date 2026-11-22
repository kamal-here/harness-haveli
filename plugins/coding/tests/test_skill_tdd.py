"""C5: the tdd skill walks red, green, refactor with code-redfirst."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.join(os.path.dirname(HERE), "skills", "tdd", "SKILL.md")


def text():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


class TddSkill(unittest.TestCase):
    def test_front_matter_is_model_invoked_and_trigger_first(self):
        t = text()
        self.assertTrue(t.startswith("---\nname: tdd\n"))
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertTrue(desc.startswith("Use when"))
        self.assertLessEqual(len(desc), 250)
        self.assertNotIn("disable-model-invocation", t)

    def test_calls_the_three_commands(self):
        t = text()
        for cmd in ("code-redfirst red", "code-redfirst green", "code-check"):
            self.assertIn(cmd, t)

    def test_green_reuses_the_red_command(self):
        t = text()
        self.assertRegex(t, r"(?i)same (test )?command")

    def test_states_the_rules(self):
        t = text().lower()
        for phrase in ("one behaviour", "public interface", "never edit a test", "passed before"):
            self.assertIn(phrase, t)

    def test_never_tells_the_user_to_edit_a_record(self):
        t = text().lower()
        self.assertNotIn("edit the record", t)
        self.assertIn("never edit a record", t)

    def test_every_step_has_a_done_when(self):
        t = text()
        steps = re.findall(r"^\d+\. ", t, re.M)
        self.assertGreaterEqual(len(steps), 5)
        self.assertGreaterEqual(t.count("Done when:"), len(steps) - 1)


if __name__ == "__main__":
    unittest.main()
