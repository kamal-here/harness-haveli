"""Issue #1: claude.ai and Cowork refuse a plugin that has a top-level bin/ folder, so no plugin may have one."""
import os
import unittest

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class NoPluginBinFolder(unittest.TestCase):
    def test_no_plugin_has_a_bin_folder(self):
        plugins = os.path.join(REPO, "plugins")
        names = sorted(n for n in os.listdir(plugins) if os.path.isdir(os.path.join(plugins, n)))
        self.assertGreaterEqual(len(names), 9)
        offenders = [n for n in names if os.path.lexists(os.path.join(plugins, n, "bin"))]
        self.assertEqual(offenders, [], "keep helpers in scripts/: the desktop app skips a plugin with bin/")

    def test_every_plugin_with_scripts_puts_them_on_the_path_at_session_start(self):
        plugins = os.path.join(REPO, "plugins")
        for n in sorted(os.listdir(plugins)):
            if os.path.isdir(os.path.join(plugins, n, "scripts")):
                self.assertTrue(os.path.isfile(os.path.join(plugins, n, "hooks", "export_path.sh")), n)


if __name__ == "__main__":
    unittest.main()
