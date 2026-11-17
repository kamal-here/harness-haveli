import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import PLUGIN, run_hook  # noqa: E402

GOOD = """## OBJECTIVE
Add the flag to the tool.

## CONTEXT
The tool prints a table and scripts need JSON, so the flag matters. Entry module is lib/tool.py.

## DONE-WHEN
- [ ] `sh bin/tool --json` exits 0.
- [ ] Report the evidence and end with a status line.

## MODEL
builder / sonnet-medium
"""


def ev(prompt, **extra):
    ti = {"prompt": prompt, "description": "x"}
    ti.update(extra)
    return {"hook_event_name": "PreToolUse", "tool_name": "Agent", "session_id": "a1", "cwd": "/tmp", "tool_input": ti}


class AgentBriefTests(unittest.TestCase):
    def run_it(self, event):
        with tempfile.TemporaryDirectory() as d:
            return run_hook("agent_brief.py", event, d)

    def ctx(self, out):
        o = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(o["hookEventName"], "PreToolUse")
        self.assertNotIn("permissionDecision", o)
        self.assertLessEqual(len(o["additionalContext"]), 300)
        return o["additionalContext"]

    def test_hooks_json_matcher(self):
        h = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]["PreToolUse"]
        self.assertEqual(h[0]["matcher"], "Agent")
        self.assertTrue(h[0]["hooks"][0]["args"][1].endswith("hooks/agent_brief.py"))

    def test_complete_brief_is_silent(self):
        rc, out, _ = self.run_it(ev(GOOD, subagent_type="utility:builder"))
        self.assertEqual((rc, out), (0, ""))

    def test_missing_done_when_warns(self):
        prompt = GOOD.split("## DONE-WHEN")[0] + "## MODEL\nbuilder / sonnet-medium\n"
        rc, out, _ = self.run_it(ev(prompt, subagent_type="utility:builder"))
        self.assertEqual(rc, 0)
        self.assertIn("DONE-WHEN", self.ctx(out))

    def test_plain_prompt_names_all_missing(self):
        rc, out, _ = self.run_it(ev("find the files", subagent_type="utility:scout"))
        msg = self.ctx(out)
        for name in ("OBJECTIVE", "CONTEXT", "DONE-WHEN"):
            self.assertIn(name, msg)

    def test_untyped_without_model_warns(self):
        for ti in ({}, {"subagent_type": "general-purpose"}, {"subagent_type": "claude"}):
            rc, out, _ = self.run_it(ev(GOOD, **ti))
            self.assertIn("Untyped", self.ctx(out))

    def test_untyped_with_model_is_silent(self):
        rc, out, _ = self.run_it(ev(GOOD, subagent_type="general-purpose", model="sonnet"))
        self.assertEqual((rc, out), (0, ""))

    def test_tier_disagrees_with_subagent(self):
        rc, out, _ = self.run_it(ev(GOOD, subagent_type="utility:scout"))
        self.assertIn("scout", self.ctx(out))

    def test_garbage_input_is_quiet_and_exits_zero(self):
        rc, out, _ = self.run_it({"tool_name": "Agent"})
        self.assertEqual((rc, out), (0, ""))

    def test_other_tools_ignored(self):
        e = ev("x")
        e["tool_name"] = "Bash"
        rc, out, _ = self.run_it(e)
        self.assertEqual((rc, out), (0, ""))


if __name__ == "__main__":
    unittest.main()
