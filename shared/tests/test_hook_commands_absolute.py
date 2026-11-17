"""Audit R1: hooks must not start through a binary found on PATH.

A planted `sh` in a project dir on PATH (an activated .venv/bin) would run
before pyrun's own PATH check, outside the sandbox, and the guard would
return no decision. Every hook command must be an absolute path.
"""
import glob
import json
import os
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class HookCommandsAbsolute(unittest.TestCase):
    def test_every_hook_command_is_absolute(self):
        files = glob.glob(os.path.join(ROOT, "plugins", "*", "hooks", "hooks.json"))
        self.assertTrue(files)
        bad = []
        for f in files:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            for event, groups in data.get("hooks", {}).items():
                for g in groups:
                    for h in g.get("hooks", []):
                        cmd = h.get("command", "")
                        if not (cmd.startswith("/") or cmd.startswith("${CLAUDE_PLUGIN_ROOT}")):
                            bad.append("%s %s: %r" % (os.path.relpath(f, ROOT), event, cmd))
        self.assertEqual(bad, [], "hook commands found on PATH: %s" % bad)


if __name__ == "__main__":
    unittest.main()
