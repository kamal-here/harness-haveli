"""Tests for sm-new: each kind scaffolds an item that passes sm-validate, with provenance, and never overwrites."""
import json
import os
import shutil
import subprocess
import sys
import unittest

import sm_helpers as H

import sm_new  # noqa: E402
import sm_validate  # noqa: E402


class ScaffoldBase(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plugin = H.copy_valid(self.tmp)
        os.environ["SM_DATE"] = "2026-01-02"
        self.addCleanup(os.environ.pop, "SM_DATE", None)

    def read(self, rel):
        with open(os.path.join(self.plugin, rel), encoding="utf-8") as fh:
            return fh.read()

    def errors(self):
        return [i for i in sm_validate.validate_plugin(self.plugin) if i.level == "error"]


class Skills(ScaffoldBase):
    def test_user_invoked_skill_is_default_and_validates(self):
        created = sm_new.scaffold("skill", "demo-skill", self.plugin)
        self.assertEqual(created, [os.path.join(self.plugin, "skills", "demo-skill", "SKILL.md")])
        text = self.read("skills/demo-skill/SKILL.md")
        self.assertIn("disable-model-invocation: true", text)
        self.assertIn("created_by: skill-manager", text)
        self.assertIn("created: 2026-01-02", text)
        self.assertEqual(self.errors(), [])

    def test_model_invoked_skill_has_trigger_first_description(self):
        sm_new.scaffold("skill", "fires-alone", self.plugin, model_invoked=True)
        text = self.read("skills/fires-alone/SKILL.md")
        self.assertNotIn("disable-model-invocation", text)
        self.assertIn("description: Use when", text)
        self.assertEqual(self.errors(), [])

    def test_cli_creates_skill_and_validates_copy(self):
        code, out, err = H.run_bin("sm-new", "skill", "demo-skill", "--plugin", self.plugin)
        self.assertEqual(code, 0, out + err)
        self.assertTrue(os.path.isfile(os.path.join(self.plugin, "skills", "demo-skill", "SKILL.md")))
        code, out, _ = H.run_bin("sm-validate", self.plugin)
        self.assertEqual(code, 0, out)

    def test_refuses_to_overwrite(self):
        sm_new.scaffold("skill", "twice", self.plugin)
        before = self.read("skills/twice/SKILL.md")
        with self.assertRaises(sm_new.SmNewError):
            sm_new.scaffold("skill", "twice", self.plugin)
        code, _, err = H.run_bin("sm-new", "skill", "twice", "--plugin", self.plugin)
        self.assertEqual(code, 1)
        self.assertIn("overwrite", err)
        self.assertEqual(self.read("skills/twice/SKILL.md"), before)

    def test_bad_name_and_bad_plugin_are_rejected(self):
        with self.assertRaises(sm_new.SmNewError):
            sm_new.scaffold("skill", "Bad_Name", self.plugin)
        with self.assertRaises(sm_new.SmNewError):
            sm_new.scaffold("skill", "ok-name", self.tmp)


class Agents(ScaffoldBase):
    def test_agent_takes_model_and_effort_from_tier(self):
        sm_new.scaffold("agent", "my-planner", self.plugin, tier="planner")
        text = self.read("agents/my-planner.md")
        self.assertIn("model: opus", text)
        self.assertIn("effort: high", text)
        self.assertNotIn("Edit", text)  # planner is read-only
        self.assertEqual(self.errors(), [])

    def test_default_tier_is_builder(self):
        sm_new.scaffold("agent", "my-builder", self.plugin)
        text = self.read("agents/my-builder.md")
        self.assertIn("model: sonnet", text)
        self.assertIn("effort: medium", text)
        self.assertEqual(self.errors(), [])

    def test_unknown_tier_is_rejected(self):
        with self.assertRaises(sm_new.SmNewError):
            sm_new.scaffold("agent", "x", self.plugin, tier="nope")


class Hooks(ScaffoldBase):
    def test_hook_adds_script_test_and_handler(self):
        created = sm_new.scaffold("hook", "my-hook", self.plugin, event="Stop")
        self.assertTrue(any(p.endswith("hooks/my_hook.py") for p in created))
        self.assertTrue(any(p.endswith("tests/test_hook_my_hook.py") for p in created))
        data = json.loads(self.read("hooks/hooks.json"))
        handler = data["hooks"]["Stop"][0]["hooks"][0]
        self.assertEqual(handler["command"], "/bin/sh")
        self.assertIn("timeout", handler)
        self.assertNotIn("onFailure", handler)
        self.assertEqual(self.errors(), [])

    def test_guard_hook_fails_closed_and_is_listed(self):
        sm_new.scaffold("hook", "my-guard", self.plugin, event="UserPromptSubmit", guard=True)
        data = json.loads(self.read("hooks/hooks.json"))
        self.assertEqual(data["hooks"]["UserPromptSubmit"][0]["hooks"][0]["onFailure"], "block")
        self.assertIn("my_guard", json.loads(self.read("data/guards.json"))["guards"])
        self.assertEqual(self.errors(), [])

    def test_new_hook_creates_hooks_json_and_pyrun_in_bare_plugin(self):
        bare = os.path.join(self.tmp, "bare")
        os.makedirs(os.path.join(bare, ".claude-plugin"))
        with open(os.path.join(bare, ".claude-plugin", "plugin.json"), "w") as fh:
            json.dump({"name": "bare", "version": "0.1.0", "license": "MIT"}, fh)
        with open(os.path.join(bare, "README.md"), "w") as fh:
            fh.write("# bare\n")
        sm_new.scaffold("hook", "first", bare)
        # claude.ai and Cowork refuse a plugin with bin/, so a new plugin gets scripts/ (issue #1)
        self.assertTrue(os.path.isfile(os.path.join(bare, "scripts", "pyrun")))
        self.assertFalse(os.path.exists(os.path.join(bare, "bin")))
        with open(os.path.join(bare, "hooks", "hooks.json")) as fh:
            self.assertIn("${CLAUDE_PLUGIN_ROOT}/scripts/pyrun", fh.read())
        issues = sm_validate.validate_plugin(bare)
        self.assertEqual([i for i in issues if i.level == "error"], [])

    def test_generated_hook_test_passes_when_vendor_present(self):
        shutil.copytree(os.path.join(H.PLUGIN, "lib", "_vendor"), os.path.join(self.plugin, "lib", "_vendor"))
        sm_new.scaffold("hook", "runs-ok", self.plugin)
        proc = subprocess.run([sys.executable, "-I", os.path.join(self.plugin, "tests", "test_hook_runs_ok.py")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        self.assertIn("OK", proc.stderr)


class Rules(ScaffoldBase):
    def test_guard_rule_passes_its_own_tests(self):
        sm_new.scaffold("guard-rule", "no-foo", self.plugin)
        text = self.read("rules/no-foo.md")
        self.assertIn("kind: guard", text)
        self.assertIn("created_by: skill-manager", text)
        self.assertEqual(self.errors(), [])
        code, out, _ = H.run_bin("sm-rule-test", os.path.join(self.plugin, "rules", "no-foo.md"))
        self.assertEqual(code, 0, out)

    def test_context_rule_validates(self):
        sm_new.scaffold("context-rule", "keep-small", self.plugin)
        self.assertIn("kind: context", self.read("rules/keep-small.md"))
        self.assertEqual(self.errors(), [])


class Checks(ScaffoldBase):
    def test_check_creates_script_and_test_and_both_run(self):
        sm_new.scaffold("check", "no-tabs", self.plugin)
        script = os.path.join(self.plugin, "checks", "no_tabs.py")
        self.assertTrue(os.access(script, os.X_OK))
        self.assertEqual(self.errors(), [])
        proc = subprocess.run([sys.executable, "-I", os.path.join(self.plugin, "tests", "test_check_no_tabs.py")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stderr)
        proc = subprocess.run([sys.executable, "-I", script, os.path.join(self.plugin, "README.md")],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout)


if __name__ == "__main__":
    unittest.main()
