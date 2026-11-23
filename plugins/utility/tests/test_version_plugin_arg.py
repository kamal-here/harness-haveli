"""Tests for `sm-version check <plugin>`: a release gate for one plugin ignores the others."""
import json
import os
import shutil
import unittest

import sm_helpers as H


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


class PluginArgTests(unittest.TestCase):
    """Marketplace with alpha (clean) and beta (one unreleased fragment)."""

    def setUp(self):
        self.root = H.tempdir()
        self.addCleanup(shutil.rmtree, self.root, True)
        entries = []
        for name in ("alpha", "beta"):
            write(os.path.join(self.root, "plugins", name, ".claude-plugin", "plugin.json"),
                  json.dumps({"name": name, "version": "1.0.0"}))
            entries.append({"name": name, "source": "./plugins/" + name, "version": "1.0.0"})
        write(os.path.join(self.root, ".claude-plugin", "marketplace.json"),
              json.dumps({"name": "m", "owner": {"name": "x"}, "plugins": entries}))
        self.add_fragment("beta")

    def add_fragment(self, plugin):
        write(os.path.join(self.root, ".changes", plugin, "2026-01-01-a.md"),
              "---\ntype: fixed\nbump: patch\n---\nFixed a thing.\n")

    def check(self, *a):
        return H.run_bin("sm-version", "check", *a, "--root", self.root)

    def test_clean_plugin_passes_while_another_has_a_fragment(self):
        code, out, _ = self.check("alpha")
        self.assertEqual(code, 0, out)
        self.assertIn("ok", out)

    def test_plugin_with_fragment_fails(self):
        code, out, _ = self.check("beta")
        self.assertEqual(code, 1)
        self.assertIn("beta: 1 change fragment", out)

    def test_other_plugins_are_ignored(self):
        code, out, _ = self.check("alpha")
        self.assertEqual(code, 0)
        self.assertNotIn("beta", out)
        # a version mismatch in another plugin is ignored too
        write(os.path.join(self.root, "plugins", "beta", ".claude-plugin", "plugin.json"),
              json.dumps({"name": "beta", "version": "9.9.9"}))
        self.assertEqual(self.check("alpha")[0], 0)

    def test_unknown_plugin_exits_2_with_one_line(self):
        code, out, err = self.check("nope")
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertIn("unknown plugin", err)
        self.assertIn("nope", err)

    def test_no_argument_checks_every_plugin_as_before(self):
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("beta: 1 change fragment", out)
        self.assertNotIn("alpha:", out)

    def test_no_argument_clean_marketplace_passes(self):
        os.remove(os.path.join(self.root, ".changes", "beta", "2026-01-01-a.md"))
        code, out, _ = self.check()
        self.assertEqual(code, 0)
        self.assertEqual(out.strip(), "sm-version: ok")

    def test_plugin_flag_still_works_and_matches_positional(self):
        self.assertEqual(self.check("--plugin", "alpha")[0], 0)
        self.assertEqual(self.check("--plugin", "beta")[0], 1)
        self.assertEqual(self.check("--plugin", "nope")[0], 2)

    def test_conflicting_positional_and_flag_exit_2(self):
        code, _, err = self.check("alpha", "--plugin", "beta")
        self.assertEqual(code, 2)
        self.assertEqual(len(err.strip().splitlines()), 1)

    def assert_usage_error(self, *a):
        code, out, err = self.check(*a)
        self.assertEqual(code, 2, (a, out, err))
        self.assertEqual(out, "", a)
        self.assertEqual(len(err.strip().splitlines()), 1, (a, err))
        return err

    def test_named_plugin_with_version_mismatch_fails(self):
        write(os.path.join(self.root, "plugins", "alpha", ".claude-plugin", "plugin.json"),
              json.dumps({"name": "alpha", "version": "9.9.9"}))
        code, out, _ = self.check("alpha")
        self.assertEqual(code, 1)
        self.assertIn("alpha: plugin.json version 9.9.9 differs", out)

    def test_other_spellings_of_a_failing_plugin_never_pass(self):
        for name in ("Beta", "BETA", "beta/", "plugins/beta", "./beta", "../beta", " beta", "beta ", ""):
            with self.subTest(name=name):
                err = self.assert_usage_error(name)
                self.assertIn("unknown plugin %r" % name, err)

    def test_empty_plugin_flag_is_unknown_not_all(self):
        self.assertIn("unknown plugin ''", self.assert_usage_error("--plugin", ""))

    def test_leading_dash_is_a_usage_error(self):
        code, out, err = self.check("-beta")  # argparse: unrecognized option, usage on stderr
        self.assertEqual((code, out), (2, ""))
        self.assertIn("-beta", err)
        code, out, err = H.run_bin("sm-version", "check", "--root", self.root, "--", "-beta")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err.strip(), "sm-version: unknown plugin '-beta'; see .claude-plugin/marketplace.json")

    def test_path_outside_the_root_is_never_read(self):
        outside = H.tempdir()
        self.addCleanup(shutil.rmtree, outside, True)
        write(os.path.join(outside, ".claude-plugin", "plugin.json"), json.dumps({"name": "x", "version": "1.0.0"}))
        rel = os.path.relpath(outside, os.path.join(self.root, "plugins"))
        for name in (rel, outside):
            with self.subTest(name=name):
                err = self.assert_usage_error(name)
                self.assertNotIn(self.root, err)
                self.assertNotIn("plugin.json", err)

    def test_error_line_echoes_only_the_plugin_name(self):
        err = self.assert_usage_error("nope")
        self.assertNotIn("alpha", err)
        self.assertNotIn("beta", err)
        self.assertNotIn(self.root, err)

    def test_control_bytes_in_a_name_are_escaped(self):
        bad = "x\x1b[2Jy\nz"
        for a in ((bad,), ("alpha", "--plugin", bad)):
            with self.subTest(a=a):
                err = self.assert_usage_error(*a)
                self.assertNotIn("\x1b", err)
                self.assertIn(repr(bad), err)

    def test_abbreviated_flag_matches_positional(self):
        self.assertEqual(self.check("--plug", "alpha")[0], 0)
        self.assertEqual(self.check("--plug", "beta")[0], 1)
        self.assertEqual(self.check("alpha", "--plug", "alpha")[0], 0)
        self.assertEqual(self.check("beta", "--plug", "beta")[0], 1)

    def test_repeated_flag_with_another_plugin_cannot_hide_the_first(self):
        for a in (("--plugin", "beta", "--plug", "alpha"), ("--plugin", "beta", "--plugin", "alpha"),
                  ("beta", "--plugin", "alpha", "--plugin", "beta")):
            with self.subTest(a=a):
                self.assertIn("different plugins given", self.assert_usage_error(*a))
        self.assertEqual(self.check("--plugin", "beta", "--plugin", "beta")[0], 1)
        self.assertEqual(self.check("--plugin", "alpha", "--plugin", "alpha")[0], 0)


if __name__ == "__main__":
    unittest.main()
