"""Skill text that other tools depend on: the grill scout brief keeps the brief headings, to-work-plan names the real next command."""
import os
import unittest

from _helpers import PLUGIN


def skill(name):
    with open(os.path.join(PLUGIN, "skills", name, "SKILL.md"), encoding="utf-8") as fh:
        return fh.read()


class SkillTextTests(unittest.TestCase):
    def test_grill_scout_brief_uses_the_three_headings(self):
        text = skill("grill")
        for h in ("## OBJECTIVE", "## CONTEXT", "## DONE-WHEN"):
            self.assertIn(h, text)

    def test_to_work_plan_points_at_workflow_run_without_once_it_ships(self):
        text = skill("to-work-plan")
        self.assertNotIn("once it ships", text)
        self.assertIn("next command: `/workflow:run`", text)
