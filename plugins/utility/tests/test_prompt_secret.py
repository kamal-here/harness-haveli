import json
import os
import subprocess
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import PLUGIN, clean_env, run_hook  # noqa: E402

# Fake keys are built at runtime so this file never holds a scannable secret.
AKIA = "AKI" + "A" + "ABCDEFGHIJKLMNOP"
ANT = "sk-" + "ant-" + "abcdefghijklmnopqrstuvwx"
PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"
GENERIC = 'password = "' + "hunter2hunter2hunter2" + '"'


class PromptSecretTests(unittest.TestCase):
    def setUp(self):
        self.t = tempfile.TemporaryDirectory()
        self.data = self.t.name

    def tearDown(self):
        self.t.cleanup()

    def run_ps(self, prompt):
        ev = {"hook_event_name": "UserPromptSubmit", "prompt": prompt, "session_id": "t"}
        return run_hook("prompt_secret.py", ev, self.data)

    def test_high_confidence_blocks_without_echo(self):
        for secret, rid in ((AKIA, "aws-access-key"), (ANT, "anthropic-key"), (PEM, "private-key")):
            rc, out, err = self.run_ps("please use %s now" % secret)
            self.assertEqual(rc, 0)
            o = json.loads(out)
            self.assertEqual(o["decision"], "block")
            self.assertIn(rid, o["reason"])
            self.assertIn("env var", o["reason"])
            self.assertNotIn(secret, out + err)
            self.assertNotIn(secret[:8], out + err)

    def test_generic_warns(self):
        rc, out, err = self.run_ps("config: " + GENERIC)
        o = json.loads(out)
        self.assertNotIn("decision", o)
        self.assertIn("additionalContext", o["hookSpecificOutput"])
        self.assertNotIn("hunter2", out + err)

    def test_normal_prompt_silent(self):
        self.assertEqual(self.run_ps("fix the failing test in foo.py")[:2], (0, ""))

    def test_fail_closed(self):
        p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(PLUGIN, "hooks", "prompt_secret.py"),
                            "--data", self.data], input="not json", capture_output=True, text=True, env=clean_env())
        self.assertEqual(p.returncode, 0)
        self.assertEqual(json.loads(p.stdout)["decision"], "block")

    def test_registered_as_guard(self):
        g = json.load(open(os.path.join(PLUGIN, "data", "guards.json")))
        self.assertIn("prompt_secret", g["guards"])


if __name__ == "__main__":
    unittest.main()
