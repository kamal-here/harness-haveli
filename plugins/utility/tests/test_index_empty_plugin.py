import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import PLUGIN  # noqa: E402

sys.path.insert(0, os.path.join(PLUGIN, "lib"))
import sm_index  # noqa: E402


class EmptyPluginTests(unittest.TestCase):
    def test_plugin_without_skills_gets_no_heading(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.realpath(tmp)
            os.makedirs(os.path.join(root, ".claude-plugin"))
            os.makedirs(os.path.join(root, "plugins", "utility"))
            os.makedirs(os.path.join(root, "plugins", "bare"))
            sk = os.path.join(root, "plugins", "full", "skills", "go")
            os.makedirs(sk)
            with open(os.path.join(sk, "SKILL.md"), "w", encoding="utf-8") as fh:
                fh.write("---\nname: go\ndescription: Does the thing.\n---\nbody\n")
            plugins = [{"name": n, "source": "./plugins/" + n} for n in ("utility", "bare", "full")]
            with open(os.path.join(root, ".claude-plugin", "marketplace.json"), "w", encoding="utf-8") as fh:
                json.dump({"plugins": plugins}, fh)
            text = sm_index._which(os.path.join(root, "plugins", "utility"), {})
        self.assertNotIn("## bare", text)
        self.assertNotIn("## utility", text)
        self.assertIn("## full", text)
        self.assertIn("`/full:go`", text)


if __name__ == "__main__":
    unittest.main()
