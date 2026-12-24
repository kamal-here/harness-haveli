"""export_path: the SessionStart hook that replaces bin/ on the PATH (issue #1)."""
import os
import shutil
import subprocess
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HOOK = os.path.join(PLUGIN, "hooks", "export_path.sh")


def helper_name():
    return sorted(n for n in os.listdir(os.path.join(PLUGIN, "scripts")) if n != "pyrun")[0]


class ExportPath(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = tmp.name
        self.env_file = os.path.join(self.tmp, "env")

    def run_hook(self, hook=HOOK, env_file=True):
        env = {"PATH": "/usr/bin:/bin"}
        if env_file:
            env["CLAUDE_ENV_FILE"] = self.env_file
        return subprocess.run(["/bin/sh", hook], capture_output=True, text=True, env=env)

    def test_has_no_bin_folder(self):
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "bin")))

    def test_writes_one_export_and_prints_nothing(self):
        r = self.run_hook()
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        lines = open(self.env_file).read().splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn(os.path.join(PLUGIN, "scripts"), lines[0])

    def test_a_shell_that_sources_the_file_finds_the_helpers_by_bare_name(self):
        self.run_hook()
        name = helper_name()
        r = subprocess.run(["/bin/sh", "-c", '. "$1"; command -v "$2"', "sh", self.env_file, name],
                           capture_output=True, text=True, env={"PATH": "/usr/bin:/bin"})
        self.assertEqual(r.stdout.strip(), os.path.join(PLUGIN, "scripts", name), r.stderr)

    def test_appends_and_keeps_what_other_hooks_wrote(self):
        with open(self.env_file, "w") as fh:
            fh.write("export OTHER=1\n")
        self.run_hook()
        text = open(self.env_file).read()
        self.assertTrue(text.startswith("export OTHER=1\n"))
        self.assertEqual(len(text.splitlines()), 2)

    def test_without_an_env_file_it_does_nothing(self):
        r = self.run_hook(env_file=False)
        self.assertEqual((r.returncode, r.stdout, r.stderr), (0, "", ""))
        self.assertFalse(os.path.exists(self.env_file))

    def test_an_unsafe_path_is_never_written(self):
        for odd in ("it's", "has space", "dollar$x"):
            root = os.path.join(self.tmp, odd)
            os.makedirs(os.path.join(root, "hooks"))
            os.makedirs(os.path.join(root, "scripts"))
            hook = os.path.join(root, "hooks", "export_path.sh")
            shutil.copyfile(HOOK, hook)
            r = self.run_hook(hook=hook)
            self.assertEqual(r.returncode, 0, odd)
            self.assertFalse(os.path.exists(self.env_file), odd)

    def test_hooks_json_runs_it_on_session_start_with_a_timeout(self):
        import json
        with open(os.path.join(PLUGIN, "hooks", "hooks.json")) as fh:
            groups = json.load(fh)["hooks"]["SessionStart"]
        found = [h for g in groups for h in g["hooks"] if "export_path.sh" in " ".join(h.get("args", []))]
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0]["command"], "/bin/sh")
        self.assertEqual(found[0]["args"], ["${CLAUDE_PLUGIN_ROOT}/hooks/export_path.sh"])
        self.assertGreater(found[0]["timeout"], 0)


if __name__ == "__main__":
    unittest.main()
