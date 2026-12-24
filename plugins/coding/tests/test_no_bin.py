"""Issue #1: claude.ai and Cowork refuse a plugin that has a bin/ folder, so coding keeps its helpers in scripts/."""
import os
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


class NoBinFolder(unittest.TestCase):
    def test_no_bin_folder(self):
        self.assertFalse(os.path.exists(os.path.join(PLUGIN, "bin")))

    def test_helpers_are_in_scripts_and_executable(self):
        for name in ("code-check", "code-redfirst", "pyrun"):
            path = os.path.join(PLUGIN, "scripts", name)
            self.assertTrue(os.path.isfile(path), name)
            self.assertTrue(os.access(path, os.X_OK), name)


if __name__ == "__main__":
    unittest.main()
