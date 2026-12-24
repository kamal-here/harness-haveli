import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SYNC = os.path.join(REPO, "scripts", "sync_shared.py")
PYRUN = os.path.join(REPO, "plugins", "utility", "scripts", "pyrun")


class SyncTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "shared"))
        for m in ("frontmatter", "ruleengine", "hookio"):
            shutil.copy(os.path.join(REPO, "shared", m + ".py"), os.path.join(self.root, "shared", m + ".py"))
        lib = os.path.join(self.root, "plugins", "p", "lib")
        os.makedirs(lib)
        json.dump({"modules": ["ruleengine"]}, open(os.path.join(lib, "vendor.json"), "w"))
        self.vendor = os.path.join(lib, "_vendor")

    def tearDown(self):
        self.tmp.cleanup()

    def run_sync(self, *args):
        return subprocess.run([sys.executable, "-I", SYNC, "--root", self.root] + list(args),
                              capture_output=True, text=True)

    def test_sync_pulls_dependencies_and_header(self):
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(self.vendor)), ["__init__.py", "frontmatter.py", "ruleengine.py"])
        first = open(os.path.join(self.vendor, "ruleengine.py")).readline()
        import hashlib
        digest = hashlib.sha256(open(os.path.join(self.root, "shared", "ruleengine.py"), "rb").read()).hexdigest()
        self.assertEqual(first.strip(), "# vendored-from: shared/ruleengine.py sha256=" + digest)

    def test_check_detects_missing_drift_extra(self):
        self.assertEqual(self.run_sync("--check").returncode, 1)  # missing
        self.run_sync()
        self.assertEqual(self.run_sync("--check").returncode, 0)
        p = os.path.join(self.vendor, "frontmatter.py")
        with open(p, "ab") as f:
            f.write(b"#")
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("drifted", r.stdout)
        self.run_sync()
        self.assertEqual(self.run_sync("--check").returncode, 0)
        open(os.path.join(self.vendor, "stray.py"), "w").close()
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("extra", r.stdout)
        self.assertTrue(os.path.exists(os.path.join(self.vendor, "stray.py")))  # check changes nothing
        self.run_sync()
        self.assertFalse(os.path.exists(os.path.join(self.vendor, "stray.py")))

    def test_unknown_module_errors(self):
        json.dump({"modules": ["nonexistent"]}, open(os.path.join(self.root, "plugins", "p", "lib", "vendor.json"), "w"))
        self.assertNotEqual(self.run_sync().returncode, 0)

    def test_real_manifests_sync_clean_in_temp_root(self):
        """Real vendor.json manifests sync and then check clean in a temp copy of the repo.
        (Drift of the committed _vendor/ copies is checked by running scripts/sync_shared.py --check.)"""
        with tempfile.TemporaryDirectory() as root:
            shutil.copytree(os.path.join(REPO, "shared"), os.path.join(root, "shared"),
                            ignore=shutil.ignore_patterns("__pycache__", "tests"))
            pdir = os.path.join(REPO, "plugins")
            for name in os.listdir(pdir):
                vj = os.path.join(pdir, name, "lib", "vendor.json")
                if os.path.isfile(vj):
                    os.makedirs(os.path.join(root, "plugins", name, "lib"))
                    shutil.copy(vj, os.path.join(root, "plugins", name, "lib", "vendor.json"))
            base = [sys.executable, "-I", SYNC, "--root", root]
            self.assertEqual(subprocess.run(base, capture_output=True, text=True).returncode, 0)
            r = subprocess.run(base + ["--check"], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)

    def test_vendored_hookio_importable_as_package(self):
        code = ("import sys; sys.path.insert(0, %r); from _vendor import hookio, ruleengine, frontmatter; "
                "hookio.pre_tool_decision('deny','t')" % os.path.join(REPO, "plugins", "utility", "lib"))
        r = subprocess.run([sys.executable, "-I", "-c", code], capture_output=True, text=True)
        self.assertEqual(json.loads(r.stdout)["hookSpecificOutput"]["permissionDecision"], "deny", r.stderr)


class SyncPyrunTests(unittest.TestCase):
    """sync_shared.py copies shared/pyrun to plugins/<p>/bin/pyrun (mode 0755) and --check reports a bad copy."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = tmp.name
        os.makedirs(os.path.join(self.root, "shared"))
        shutil.copyfile(os.path.join(REPO, "shared", "pyrun"), os.path.join(self.root, "shared", "pyrun"))
        for name in ("a", "b"):
            os.makedirs(os.path.join(self.root, "plugins", name, "bin"))
        os.makedirs(os.path.join(self.root, "plugins", "nobin", "skills"))  # no bin/: gets no pyrun
        self.copy = lambda n: os.path.join(self.root, "plugins", n, "bin", "pyrun")

    def run_sync(self, *args):
        return subprocess.run([sys.executable, "-I", SYNC, "--root", self.root] + list(args),
                              capture_output=True, text=True)

    def test_sync_writes_an_executable_copy_for_every_plugin_with_a_bin_folder(self):
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        shared = open(os.path.join(self.root, "shared", "pyrun"), "rb").read()
        for n in ("a", "b"):
            self.assertEqual(open(self.copy(n), "rb").read(), shared)
            self.assertEqual(os.stat(self.copy(n)).st_mode & 0o777, 0o755)
        self.assertFalse(os.path.exists(os.path.join(self.root, "plugins", "nobin", "bin")))
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_a_plugin_with_a_scripts_folder_gets_its_copy_there_and_no_bin_folder(self):
        """claude.ai and Cowork refuse a plugin with bin/, so a plugin may keep pyrun in scripts/ instead."""
        shutil.rmtree(os.path.join(self.root, "plugins", "a", "bin"))
        os.makedirs(os.path.join(self.root, "plugins", "a", "scripts"))
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        placed = os.path.join(self.root, "plugins", "a", "scripts", "pyrun")
        self.assertEqual(os.stat(placed).st_mode & 0o777, 0o755)
        self.assertFalse(os.path.exists(os.path.join(self.root, "plugins", "a", "bin")))
        self.assertTrue(os.path.isfile(self.copy("b")))
        self.assertEqual(self.run_sync("--check").returncode, 0)
        os.remove(placed)
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("plugins/a/scripts/pyrun", r.stdout + r.stderr)

    def test_check_reports_a_missing_copy_and_changes_nothing(self):
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("missing: plugins/a/bin/pyrun", r.stdout)
        self.assertIn("missing: plugins/b/bin/pyrun", r.stdout)
        self.assertFalse(os.path.exists(self.copy("a")))

    def test_check_reports_a_drifted_copy_and_sync_repairs_it(self):
        self.run_sync()
        with open(self.copy("a"), "ab") as fh:
            fh.write(b"# edited by hand\n")
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("drifted: plugins/a/bin/pyrun", r.stdout)
        self.assertNotIn("plugins/b/", r.stdout)
        self.assertTrue(open(self.copy("a"), "rb").read().endswith(b"# edited by hand\n"))  # check changes nothing
        self.assertEqual(self.run_sync().returncode, 0)
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_check_reports_a_non_executable_copy_and_sync_repairs_it(self):
        self.run_sync()
        os.chmod(self.copy("b"), 0o644)
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("not executable: plugins/b/bin/pyrun", r.stdout)
        self.assertEqual(os.stat(self.copy("b")).st_mode & 0o777, 0o644)  # check changes nothing
        self.run_sync()
        self.assertEqual(os.stat(self.copy("b")).st_mode & 0o777, 0o755)
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_a_symlinked_copy_is_reported_and_replaced_by_a_file(self):
        self.run_sync()
        os.remove(self.copy("a"))
        os.symlink(os.path.join(self.root, "shared", "pyrun"), self.copy("a"))
        r = self.run_sync("--check")
        self.assertEqual(r.returncode, 1)
        self.assertIn("a/bin/pyrun", r.stdout)
        self.run_sync()
        self.assertFalse(os.path.islink(self.copy("a")))
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_a_symlinked_plugin_or_bin_folder_is_never_written_through(self):
        outside = os.path.join(self.root, "outside")
        for label in ("bin", "plugin"):
            with self.subTest(link=label):
                target = os.path.join(outside, label)
                os.makedirs(os.path.join(target, "bin") if label == "plugin" else target)
                if label == "bin":
                    os.makedirs(os.path.join(self.root, "plugins", "evil"))
                    os.symlink(target, os.path.join(self.root, "plugins", "evil", "bin"))
                else:
                    os.symlink(target, os.path.join(self.root, "plugins", "evil"))
                r = self.run_sync("--check")
                self.assertEqual(r.returncode, 1)
                self.assertIn("unsafe: plugins/evil/bin", r.stdout)
                r = self.run_sync()
                self.assertEqual(r.returncode, 1)
                self.assertIn("unsafe: plugins/evil/bin", r.stderr)
                written = [os.path.join(d, f) for d, _, fs in os.walk(outside) for f in fs]
                self.assertEqual(written, [])
                self.assertTrue(os.path.exists(self.copy("a")))  # the safe plugins are still synced
                p = os.path.join(self.root, "plugins", "evil")
                os.remove(p) if label == "plugin" else shutil.rmtree(p)
                shutil.rmtree(outside)

    def test_plugin_option_limits_the_pyrun_copy(self):
        self.assertEqual(self.run_sync("--plugin", "a").returncode, 0)
        self.assertTrue(os.path.exists(self.copy("a")))
        self.assertFalse(os.path.exists(self.copy("b")))

    def test_a_missing_shared_pyrun_is_an_error_when_a_plugin_has_a_bin_folder(self):
        os.remove(os.path.join(self.root, "shared", "pyrun"))
        r = self.run_sync()
        self.assertEqual(r.returncode, 2)
        self.assertIn("shared/pyrun", r.stderr)

    def test_roots_without_any_bin_folder_need_no_shared_pyrun(self):
        shutil.rmtree(os.path.join(self.root, "plugins", "a", "bin"))
        shutil.rmtree(os.path.join(self.root, "plugins", "b", "bin"))
        os.remove(os.path.join(self.root, "shared", "pyrun"))
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_the_committed_plugin_copies_equal_shared_pyrun(self):
        shared = open(os.path.join(REPO, "shared", "pyrun"), "rb").read()
        pdir = os.path.join(REPO, "plugins")
        found = 0
        for name in sorted(os.listdir(pdir)):
            for d in ("scripts", "bin"):
                p = os.path.join(pdir, name, d, "pyrun")
                if os.path.isdir(os.path.join(pdir, name, d)):
                    found += 1
                    self.assertEqual(open(p, "rb").read(), shared, name)
                    self.assertTrue(os.access(p, os.X_OK), name)
                    break
        self.assertGreaterEqual(found, 5)


class PyrunTests(unittest.TestCase):
    def test_runs_python(self):
        r = subprocess.run(["sh", PYRUN, "-c", "import sys; print(sys.version_info[:2] >= (3, 9))"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "True")

    def test_no_python_exits_zero_or_127(self):
        env = {"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent"}  # pyrun tries /usr/bin and /bin first
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True, env=env,
                           stdin=subprocess.DEVNULL)
        self.assertEqual(r.returncode, 0)
        self.assertEqual((r.stdout, r.stderr), ("", ""))  # a hook (stdin not a terminal) hears nothing; see test_pyrun_silent.py
        env["PYRUN_STRICT"] = "1"
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 127)

    def test_executable_and_syntax(self):
        self.assertTrue(os.access(PYRUN, os.X_OK))
        self.assertEqual(subprocess.run(["sh", "-n", PYRUN]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
