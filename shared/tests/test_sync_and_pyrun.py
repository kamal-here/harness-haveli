import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SYNC = os.path.join(REPO, "scripts", "sync_shared.py")
PYRUN = os.path.join(REPO, "plugins", "utility", "bin", "pyrun")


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


class PyrunTests(unittest.TestCase):
    def test_runs_python(self):
        r = subprocess.run(["sh", PYRUN, "-c", "import sys; print(sys.version_info[:2] >= (3, 9))"], capture_output=True, text=True)
        self.assertEqual(r.stdout.strip(), "True")

    def test_no_python_exits_zero_or_127(self):
        env = {"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent"}  # pyrun tries /usr/bin and /bin first
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        env["PYRUN_STRICT"] = "1"
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 127)

    def test_executable_and_syntax(self):
        self.assertTrue(os.access(PYRUN, os.X_OK))
        self.assertEqual(subprocess.run(["sh", "-n", PYRUN]).returncode, 0)


if __name__ == "__main__":
    unittest.main()
