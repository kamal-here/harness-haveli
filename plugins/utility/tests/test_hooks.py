import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import state_core as sc  # noqa: E402
from _helpers import PLUGIN, make_root, run_hook  # noqa: E402

WORK = "2026-01-01-demo"


class HookTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()
        self.dtmp = tempfile.TemporaryDirectory()
        self.data = self.dtmp.name
        os.makedirs(os.path.join(self.root, "WORKDIR", WORK, "WORK-PLAN"))
        with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")
        sc.add_event(self.root, WORK, "focus", "building the thing")
        sc.add_event(self.root, WORK, "next", "write tests")
        sc.add_event(self.root, WORK, "decision", "use jsonl")

    def tearDown(self):
        self.tmp.cleanup()
        self.dtmp.cleanup()

    def ev(self, name, **kw):
        d = {"hook_event_name": name, "session_id": "t1", "cwd": self.root}
        d.update(kw)
        return d

    def test_hooks_json(self):
        h = json.load(open(os.path.join(PLUGIN, "hooks", "hooks.json")))["hooks"]
        self.assertEqual(set(h), {"SessionStart", "PreToolUse", "PreCompact", "SubagentStart", "PostToolUse", "Stop",
                                  "UserPromptSubmit"})
        for event, groups in h.items():
            for g in groups:
                for hk in g["hooks"]:
                    if "export_path.sh" in json.dumps(hk):  # the PATH hook that replaces bin/ (issue #1)
                        self.assertEqual((event, hk["command"], hk["timeout"]), ("SessionStart", "/bin/sh", 5))
                        continue
                    self.assertEqual(hk["timeout"], 5 if event == "UserPromptSubmit" else 10)
                    if event == "UserPromptSubmit":
                        self.assertEqual(hk["onFailure"], "block")
                    self.assertEqual(hk["command"], "/bin/sh")
                    self.assertTrue(hk["args"][0].endswith("scripts/pyrun"))

    def test_session_start(self):
        rc, out, _ = run_hook("session_start.py", self.ev("SessionStart", source="compact"), self.data)
        self.assertEqual(rc, 0)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertIn("Focus", ctx)
        self.assertIn("Next", ctx)
        self.assertIn("building the thing", ctx)
        self.assertLessEqual(len(ctx), 2000)

    def test_session_start_no_workdir_and_disabled(self):
        t = tempfile.TemporaryDirectory()
        try:
            rc, out, _ = run_hook("session_start.py", {"session_id": "x", "cwd": t.name}, self.data)
            self.assertEqual(rc, 0)
            ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertTrue(ctx.startswith("Rules:"))
            self.assertNotIn("Focus", ctx)
            # WORKDIR present but no bound work: rules still injected, no STATE section
            os.makedirs(os.path.join(t.name, "WORKDIR"))
            rc, out, _ = run_hook("session_start.py", {"session_id": "x", "cwd": t.name}, self.data)
            ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
            self.assertTrue(ctx.startswith("Rules:"))
        finally:
            t.cleanup()
        rc, out, _ = run_hook("session_start.py", self.ev("SessionStart"), self.data, env_extra={"SL_REVIEW": "1"})
        self.assertEqual(out, "")
        open(os.path.join(self.data, "DISABLED"), "w").close()
        rc, out, _ = run_hook("session_start.py", self.ev("SessionStart"), self.data)
        self.assertEqual(out, "")

    def test_session_start_stale_rerenders_state(self):
        src = os.path.join(self.root, "src.txt")
        with open(src, "w") as fh:
            fh.write("one\n")
        sc.add_event(self.root, WORK, "fact", "src says one", source="src.txt:1")
        sc.write_state(self.root, WORK)
        with open(src, "w") as fh:
            fh.write("two\n")
        run_hook("session_start.py", self.ev("SessionStart", source="startup"), self.data)
        text = open(os.path.join(self.root, "WORKDIR", WORK, "STATE.md"), encoding="utf-8").read()
        self.assertIn("[stale", text)

    def test_garbage_stdin_silent(self):
        import subprocess
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(PLUGIN, "hooks", "stop.py"),
                            "--data", self.data], input="not json", capture_output=True, text=True)
        self.assertEqual((p.returncode, p.stdout, p.stderr), (0, "", ""))

    def test_precompact(self):
        rc, out, _ = run_hook("precompact.py", self.ev("PreCompact", trigger="auto"), self.data)
        self.assertEqual((rc, out), (0, ""))
        self.assertEqual(sc.load(self.root, WORK)[-1]["kind"], "compact")

    def test_subagent_start(self):
        with open(os.path.join(self.root, "WORKDIR", WORK, "WORK-PLAN", "CURRENT_SLICE"), "w") as fh:
            fh.write("slices/07-x.md\n")
        rc, out, _ = run_hook("subagent_start.py", self.ev("SubagentStart"), self.data)
        ctx = json.loads(out)["hookSpecificOutput"]["additionalContext"]
        self.assertLessEqual(len(ctx), 300)
        self.assertIn("STATE.md", ctx)
        self.assertIn("07-x.md", ctx)
        self.assertIn("util-state", ctx)

    def work_turn(self, tool="Edit", cmd=None):
        ti = {"command": cmd} if cmd else {}
        run_hook("posttool.py", self.ev("PostToolUse", tool_name=tool, tool_input=ti), self.data)

    def stop(self, **kw):
        return run_hook("stop.py", self.ev("Stop", **kw), self.data)[1]

    def test_posttool_filters(self):
        self.work_turn("Bash", "ls -la")
        self.assertEqual(self.stop(), "")
        self.work_turn("Bash", "git commit -m x")
        s = json.load(open(os.path.join(self.data, "sessions", "t1.json")))
        self.assertTrue(s["work_flag"])

    def test_stop_nudge_once_after_three(self):
        outs = []
        for _ in range(3):
            self.work_turn()
            outs.append(self.stop())
        self.assertEqual(outs[:2], ["", ""])
        self.assertEqual(json.loads(outs[2])["decision"], "block")
        for _ in range(2):
            self.work_turn()
            self.assertEqual(self.stop(), "")
        self.work_turn()
        self.assertEqual(json.loads(self.stop())["decision"], "block")

    def test_stop_hook_active_and_config_off(self):
        for _ in range(3):
            self.work_turn()
        self.assertEqual(self.stop(stop_hook_active=True), "")
        with open(os.path.join(self.root, "WORKDIR", ".config.json"), "w") as fh:
            json.dump({"state_nudge": False}, fh)
        self.assertEqual(self.stop(), "")

    def test_state_event_resets_count(self):
        for _ in range(2):
            self.work_turn()
            self.stop()
        sc.add_event(self.root, WORK, "decision", "recorded", session="t1")
        self.work_turn()
        self.assertEqual(self.stop(), "")


if __name__ == "__main__":
    unittest.main()
