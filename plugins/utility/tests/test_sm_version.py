"""Tests for sm-version (check, bump, --dry-run) and sm-ledger (add, list) in a throwaway marketplace."""
import json
import os
import shutil
import unittest

import sm_helpers as H


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def frag(root, name, typ, bump, text):
    write(os.path.join(root, ".changes", "alpha", name + ".md"), "---\ntype: %s\nbump: %s\n---\n%s\n" % (typ, bump, text))


class Base(unittest.TestCase):
    def setUp(self):
        self.root = H.tempdir()
        self.addCleanup(shutil.rmtree, self.root, True)
        self.pj = os.path.join(self.root, "plugins", "alpha", ".claude-plugin", "plugin.json")
        self.mj = os.path.join(self.root, ".claude-plugin", "marketplace.json")
        write(self.pj, json.dumps({"name": "alpha", "version": "1.2.3"}))
        write(self.mj, json.dumps({"name": "m", "owner": {"name": "x"},
                                   "plugins": [{"name": "alpha", "source": "./plugins/alpha", "version": "1.2.3"}]}))

    def versions(self):
        return (json.load(open(self.pj))["version"], json.load(open(self.mj))["plugins"][0]["version"])


class VersionTests(Base):
    def run_v(self, *a):
        return H.run_bin("sm-version", *a, "--root", self.root)

    def test_check_clean_ok(self):
        self.assertEqual(self.run_v("check")[0], 0)

    def test_check_mismatch_fails(self):
        write(self.mj, json.dumps({"plugins": [{"name": "alpha", "source": "./plugins/alpha", "version": "1.0.0"}]}))
        code, out, _ = self.run_v("check")
        self.assertEqual(code, 1)
        self.assertIn("differs", out)

    def test_check_fragments_without_bump_fails(self):
        frag(self.root, "2026-01-01-a", "fixed", "patch", "Fixed a thing.")
        code, out, _ = self.run_v("check")
        self.assertEqual(code, 1)
        self.assertIn("no version bump", out)

    def test_bump_takes_highest_and_compiles(self):
        write(os.path.join(self.root, "plugins", "alpha", "CHANGELOG.md"), "# Changelog\n\n## 1.2.3 - 2026-01-01\n\n### Added\n- old\n")
        frag(self.root, "2026-01-01-a", "fixed", "patch", "Fixed a thing.")
        frag(self.root, "2026-01-02-b", "added", "minor", "Added a thing.")
        code, out, err = self.run_v("bump", "alpha")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.versions(), ("1.3.0", "1.3.0"))
        cl = open(os.path.join(self.root, "plugins", "alpha", "CHANGELOG.md")).read()
        self.assertTrue(cl.startswith("# Changelog\n\n## 1.3.0 - "))
        self.assertLess(cl.index("1.3.0"), cl.index("1.2.3"))
        self.assertIn("- Added a thing.", cl)
        self.assertIn("- Fixed a thing.", cl)
        self.assertEqual(os.listdir(os.path.join(self.root, ".changes", "alpha")), [])
        self.assertEqual(self.run_v("check")[0], 0)

    def test_major_bump(self):
        write(os.path.join(self.root, "plugins", "alpha", "CHANGELOG.md"), "# Changelog\n")
        frag(self.root, "a", "removed", "major", "Removed a thing.")
        self.run_v("bump", "alpha")
        self.assertEqual(self.versions(), ("2.0.0", "2.0.0"))

    def test_first_release_keeps_version(self):
        frag(self.root, "a", "added", "minor", "Initial.")
        self.assertEqual(self.run_v("bump", "alpha")[0], 0)
        self.assertEqual(self.versions(), ("1.2.3", "1.2.3"))
        self.assertTrue(os.path.isfile(os.path.join(self.root, "plugins", "alpha", "CHANGELOG.md")))

    def test_dry_run_writes_nothing(self):
        write(os.path.join(self.root, "plugins", "alpha", "CHANGELOG.md"), "# Changelog\n")
        frag(self.root, "a", "added", "minor", "Added a thing.")
        code, out, _ = self.run_v("bump", "alpha", "--dry-run")
        self.assertEqual(code, 0)
        self.assertIn("1.2.3 -> 1.3.0", out)
        self.assertIn("Added a thing.", out)
        self.assertEqual(self.versions(), ("1.2.3", "1.2.3"))
        self.assertEqual(len(os.listdir(os.path.join(self.root, ".changes", "alpha"))), 1)

    def test_bump_without_fragments_errors(self):
        self.assertEqual(self.run_v("bump", "alpha")[0], 2)

    def test_bad_fragment_errors(self):
        frag(self.root, "a", "added", "huge", "Nope.")
        self.assertEqual(self.run_v("bump", "alpha")[0], 2)


class LedgerTests(Base):
    def run_l(self, *a):
        return H.run_bin("sm-ledger", *a, "--root", self.root)

    def test_add_and_list(self):
        code, out, err = self.run_l("add", "--action", "new", "--target", "plugins/alpha/skills/x/SKILL.md", "--why", "users forgot X")
        self.assertEqual(code, 0, err)
        self.run_l("add", "--action", "release", "--target", "plugins/beta", "--why", "ship", "--plugin", "beta")
        lines = [json.loads(ln) for ln in open(os.path.join(self.root, ".skill-manager", "ledger.jsonl"))]
        self.assertEqual(set(lines[0]), {"ts", "action", "target", "why", "plugin"})
        self.assertEqual((lines[0]["plugin"], lines[1]["plugin"]), ("alpha", "beta"))
        code, out, _ = self.run_l("list")
        self.assertIn("users forgot X", out)
        self.assertIn("ship", out)
        code, out, _ = self.run_l("list", "--plugin", "beta")
        self.assertNotIn("users forgot X", out)
        self.assertIn("ship", out)

    def test_bad_action_rejected(self):
        self.assertNotEqual(self.run_l("add", "--action", "zap", "--target", "t", "--why", "w")[0], 0)

    def test_empty_ledger_lists_nothing(self):
        self.assertEqual(self.run_l("list")[:2], (0, ""))


if __name__ == "__main__":
    unittest.main()
