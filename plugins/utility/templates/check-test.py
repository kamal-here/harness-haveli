"""Unit test for checks/{{module}}.py."""
import os
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(ROOT, "checks"))

import {{module}}  # noqa: E402


class Test{{classname}}(unittest.TestCase):
    def test_clean_text_has_no_findings(self):
        self.assertEqual({{module}}.check_text("ok\n", "x.txt"), [])


if __name__ == "__main__":
    unittest.main()
