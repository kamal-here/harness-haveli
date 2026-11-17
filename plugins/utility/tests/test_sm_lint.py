"""Tests for the brief-lint and doc-lint wrappers."""
import json
import os
import shutil
import unittest

import sm_helpers as H


class BriefLint(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def file(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def test_example_brief_passes(self):
        code, out, _ = H.run_bin("brief-lint", "--kind", "agent", os.path.join(H.PLUGIN, "templates", "examples", "brief.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("0 errors", out)

    def test_missing_sections_fail(self):
        code, out, _ = H.run_bin("brief-lint", self.file("b.md", "## OBJECTIVE\nShip it.\n"))
        self.assertEqual(code, 1)
        self.assertIn("L1", out)

    def test_model_line_is_checked_against_routing(self):
        text = "## OBJECTIVE\nShip the report file.\n\n## CONTEXT\nThe report matters because users read it every day.\n\n" \
               "## DONE-WHEN\n- [ ] `test -f report.md` exits 0.\n- [ ] Report the evidence.\n\n## MODEL\nscout / opus-max\n"
        code, out, _ = H.run_bin("brief-lint", "--kind", "agent", self.file("m.md", text))
        self.assertEqual(code, 1)
        self.assertIn("L8", out)

    def test_json_and_several_files(self):
        code, out, _ = H.run_bin("brief-lint", "--json", self.file("a.md", "x\n"), self.file("b.md", "y\n"))
        data = json.loads(out)
        self.assertEqual(code, 1)
        self.assertGreaterEqual(data["errors"], 2)

    def test_slice_file_of_this_work_passes(self):
        slice_file = os.path.normpath(os.path.join(os.path.dirname(os.path.dirname(H.PLUGIN)), "WORKDIR",
                                                   "2026-11-15-value-harness", "WORK-PLAN", "slices",
                                                   "06-u2-skill-manager-core.md"))
        if not os.path.isfile(slice_file):
            self.skipTest("WORKDIR is machine-local and absent here")
        code, out, _ = H.run_bin("brief-lint", "--kind", "slice", slice_file)
        self.assertEqual(code, 0, out)


class DocLint(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def file(self, name, text):
        p = os.path.join(self.tmp, name)
        with open(p, "w") as fh:
            fh.write(text)
        return p

    def test_clean_files_pass(self):
        a = self.file("a.md", "# A\n\nRun the check.\n")
        code, out, _ = H.run_bin("doc-lint", a, os.path.join(H.PLUGIN, "references", "writing.md"),
                                 os.path.join(H.PLUGIN, "skills", "skill-manager", "SKILL.md"))
        self.assertEqual(code, 0, out)
        self.assertIn("0 errors", out)

    def test_broken_link_fails(self):
        code, out, _ = H.run_bin("doc-lint", self.file("b.md", "See [x](missing.md).\n"))
        self.assertEqual(code, 1)
        self.assertIn("D004", out)

    def test_warnings_do_not_fail(self):
        code, out, _ = H.run_bin("doc-lint", self.file("w.md", "This is really simple.\n"))
        self.assertEqual(code, 0)
        self.assertIn("D002", out)

    def test_info_findings_need_verbose(self):
        p = self.file("p.md", "The file was changed by the tool.\n")
        _, quiet, _ = H.run_bin("doc-lint", p)
        _, loud, _ = H.run_bin("doc-lint", "-v", p)
        self.assertNotIn("D003", quiet)
        self.assertIn("D003", loud)


if __name__ == "__main__":
    unittest.main()
