import os
import sys
import unittest

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _helpers import make_root, run_tool  # noqa: E402


class WorkTests(unittest.TestCase):
    def setUp(self):
        self.tmp, self.root = make_root()

    def tearDown(self):
        self.tmp.cleanup()

    def w(self, *a, sid=None):
        return run_tool("util-work", a, self.root, sid)

    def test_new_list_switch_close_path(self):
        rc, out, _ = self.w("new", "alpha", "--title", "Alpha work", sid="s1")
        self.assertEqual(rc, 0)
        wid = out.strip()
        self.assertTrue(wid.endswith("-alpha"))
        self.assertEqual(self.w("current", sid="s1")[1].strip(), wid)
        rc, out, _ = self.w("new", "beta")
        wid2 = out.strip()
        self.assertEqual(self.w("current", sid="s1")[1].strip(), wid)  # session binding wins
        self.assertEqual(self.w("current")[1].strip(), wid2)  # CURRENT
        self.assertEqual(self.w("switch", wid, sid="s1")[0], 0)
        rc, out, _ = self.w("list")
        self.assertIn("Alpha work", out)
        self.assertIn("beta", out)
        self.w("close", wid2)
        index = open(os.path.join(self.root, "WORKDIR", "INDEX.md")).read()
        self.assertIn("closed", index)
        rc, out, _ = self.w("path", "state_log", sid="s1")
        self.assertTrue(out.strip().endswith(wid + "/state-log.jsonl"))

    def test_errors(self):
        self.assertEqual(self.w("new", "Bad Slug")[0], 2)
        self.assertEqual(self.w("switch", "nope")[0], 2)
        self.assertEqual(self.w("current")[0], 2)


if __name__ == "__main__":
    unittest.main()
