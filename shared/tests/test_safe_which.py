"""U9 / audit P2-2: safe_which never returns a binary that a sandboxed process or a hostile repo could have planted.

Hooks run outside the sandbox. If the user's PATH holds a directory inside the project (an activated .venv, direnv,
node_modules/.bin, or the in-place marketplace's plugins/<p>/bin), anything written there would run unsandboxed.
Temp dirs only; the "tools" are shell scripts that do nothing.
"""
import os
import tempfile
import unittest
from unittest import mock

from shared import safefs

SYSTEM_SH = next((p for p in ("/usr/bin/sh", "/bin/sh") if os.path.exists(p)), None)


class SafeWhichTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.t = t
        self.proj = os.path.join(t, "proj")
        self.venv = os.path.join(self.proj, ".venv", "bin")
        self.safe = os.path.join(t, "safe", "bin")
        self.plug = os.path.join(t, "plugin", "bin")
        for d in (self.venv, self.safe, self.plug, os.path.join(self.proj, ".git")):
            os.makedirs(d, exist_ok=True)
        self.addCleanup(self.tmp.cleanup)
        self.cwd = os.getcwd()
        self.addCleanup(os.chdir, self.cwd)

    def tool(self, d, name="mytool", mode=0o755):
        p = os.path.join(d, name)
        with open(p, "w") as fh:
            fh.write("#!/bin/sh\nexit 0\n")
        os.chmod(p, mode)
        return p

    def which(self, name, *dirs, **kw):
        kw.setdefault("project_root", self.proj)
        return safefs.safe_which(name, path=os.pathsep.join(dirs), **kw)

    def test_in_project_path_entry_is_skipped_even_when_first(self):
        self.tool(self.venv)
        safe_tool = self.tool(self.safe)
        self.assertEqual(self.which("mytool", self.venv, self.safe), safe_tool)

    def test_only_in_project_candidate_means_none(self):
        self.tool(self.venv)
        self.assertIsNone(self.which("mytool", self.venv))

    def test_fake_python3_in_the_project_never_beats_the_system_one(self):
        if not os.path.exists("/usr/bin/python3"):
            self.skipTest("no /usr/bin/python3 on this machine")
        self.tool(self.venv, "python3")
        self.assertEqual(self.which("python3", self.venv), "/usr/bin/python3")
        self.assertEqual(self.which("python3", self.venv, "/usr/bin"), "/usr/bin/python3")

    def test_system_dirs_are_preferred_over_other_safe_entries(self):
        if SYSTEM_SH is None:
            self.skipTest("no system sh")
        self.tool(self.safe, "sh")
        self.assertEqual(self.which("sh", self.safe), SYSTEM_SH)

    def test_safe_entry_outside_the_system_dirs_is_used_when_nothing_else_has_it(self):
        mine = self.tool(self.safe, "my-unique-tool-u9")
        self.assertEqual(self.which("my-unique-tool-u9", self.safe), mine)

    def test_relative_and_empty_path_entries_are_skipped(self):
        rel = os.path.join(self.t, "rel")
        os.makedirs(os.path.join(rel, "bin"))
        self.tool(os.path.join(rel, "bin"), "my-unique-tool-u9")
        self.tool(rel, "my-unique-tool-u9")
        os.chdir(rel)
        for entry in ("bin", ".", "", "./bin", "../rel/bin"):
            with self.subTest(entry=repr(entry)):
                self.assertIsNone(self.which("my-unique-tool-u9", entry, project_root=self.t + "-elsewhere"))
        self.assertIsNone(safefs.safe_which("my-unique-tool-u9", self.t + "-elsewhere", path=":bin::."))

    def test_path_dir_that_links_into_the_project_is_skipped(self):
        self.tool(self.venv, "my-unique-tool-u9")
        link = os.path.join(self.t, "safe", "linkdir")
        os.symlink(self.venv, link)
        self.assertIsNone(self.which("my-unique-tool-u9", link))

    def test_file_that_links_into_the_project_is_skipped(self):
        target = self.tool(self.venv, "my-unique-tool-u9")
        os.symlink(target, os.path.join(self.safe, "my-unique-tool-u9"))
        self.assertIsNone(self.which("my-unique-tool-u9", self.safe))

    def test_plugin_root_is_skipped(self):
        self.tool(self.plug, "my-unique-tool-u9")
        safe_tool = self.tool(self.safe, "my-unique-tool-u9")
        got = self.which("my-unique-tool-u9", self.plug, self.safe, plugin_root=os.path.dirname(self.plug))
        self.assertEqual(got, safe_tool)

    def test_plugin_root_from_the_environment(self):
        self.tool(self.plug, "my-unique-tool-u9")
        with mock.patch.dict(os.environ, {"CLAUDE_PLUGIN_ROOT": os.path.dirname(self.plug)}):
            self.assertIsNone(self.which("my-unique-tool-u9", self.plug))

    def test_project_root_defaults_to_claude_project_dir(self):
        self.tool(self.venv, "my-unique-tool-u9")
        with mock.patch.dict(os.environ, {"CLAUDE_PROJECT_DIR": self.proj}):
            self.assertIsNone(safefs.safe_which("my-unique-tool-u9", path=self.venv))

    def test_project_root_falls_back_to_the_current_directory(self):
        self.tool(self.venv, "my-unique-tool-u9")
        os.chdir(self.proj)
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PROJECT_DIR"}
        with mock.patch.dict(os.environ, env, clear=True):
            self.assertIsNone(safefs.safe_which("my-unique-tool-u9", path=self.venv))

    def test_non_executable_and_directories_are_skipped(self):
        self.tool(self.safe, "my-unique-tool-u9", mode=0o644)
        os.makedirs(os.path.join(self.safe, "my-unique-dir-u9"))
        self.assertIsNone(self.which("my-unique-tool-u9", self.safe))
        self.assertIsNone(self.which("my-unique-dir-u9", self.safe))

    def test_bad_names_and_missing_tools(self):
        for bad in ("", ".", "..", "a/b", "/usr/bin/python3", "x\0y", None, 3):
            with self.subTest(name=repr(bad)):
                self.assertIsNone(self.which(bad, self.safe))
        self.assertIsNone(self.which("no-such-tool-u9", self.safe))

    def test_result_is_absolute(self):
        mine = self.tool(self.safe, "my-unique-tool-u9")
        self.assertTrue(os.path.isabs(self.which("my-unique-tool-u9", self.safe)))
        self.assertEqual(self.which("my-unique-tool-u9", self.safe), mine)


if __name__ == "__main__":
    unittest.main()
