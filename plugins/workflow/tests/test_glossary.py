"""wf-glossary: scan candidates (exact, deterministic, skips) and check a GLOSSARY.md."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _glossary_helpers import EXPECTED, TREE, WF_GLOSSARY, wf_glossary

import wf_glossary as g  # noqa: E402  (lib/ is on sys.path through _helpers)

HEADER = "| Term | Meaning | Use in code as | Avoid |\n|---|---|---|---|\n"


def summary(cands):
    return [(c["term"], c["count"], [f["path"] for f in c["files"]]) for c in cands]


class ScanTests(unittest.TestCase):
    def test_exact_candidates_on_the_fixture_tree(self):
        cands = g.scan(TREE)["candidates"]
        self.assertEqual(summary(cands), [
            ("order", 8, ["src/ledger.py", "src/billing.js", "docs/notes.md"]),
            ("ledger", 7, ["src/ledger.py", "docs/notes.md", "src/billing.js"]),
            ("entry", 4, ["src/ledger.py", "src/billing.js"]),
            ("settle", 2, ["src/billing.js", "src/ledger.py"]),
        ])
        self.assertEqual(cands[0]["files"][0], {"path": "src/ledger.py", "count": 4})

    def test_stop_words_and_short_parts_never_appear(self):
        terms = [c["term"] for c in g.scan(TREE)["candidates"]]
        for bad in ("test", "case", "id", "notes", "total"):
            self.assertNotIn(bad, terms)

    def test_limit_keeps_the_top(self):
        self.assertEqual([c["term"] for c in g.scan(TREE, limit=2)["candidates"]], ["order", "ledger"])

    def test_skipped_dirs_binaries_and_big_files_never_appear(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "tree")
            shutil.copytree(TREE, root)
            for d in (".git", "dump", "WORKDIR", "node_modules", "pkg/_vendor", "pkg/__pycache__"):
                os.makedirs(os.path.join(root, d))
                with open(os.path.join(root, d, "x.py"), "w") as fh:
                    fh.write("poison_pill poison_pill poison_pill\n")
            with open(os.path.join(root, "big.txt"), "w") as fh:
                fh.write("poison_pill " * 100000)  # 1.2 MB
            with open(os.path.join(root, "bin.dat"), "wb") as fh:
                fh.write(b"poison_pill poison_pill\0\0")
            with open(os.path.join(root, "latin.txt"), "wb") as fh:
                fh.write(b"poison_pill \xff\xfe poison_pill")
            out = g.scan(root)
            self.assertEqual(out, g.scan(TREE))
            self.assertNotIn("poison", json.dumps(out))

    def test_a_builder_worktree_copy_under_dot_claude_is_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = os.path.join(tmp, "tree")
            shutil.copytree(TREE, root)
            copy = os.path.join(root, ".claude", "worktrees", "agent-1")
            shutil.copytree(TREE, copy)
            with open(os.path.join(copy, "x.py"), "w") as fh:
                fh.write("poison_pill poison_pill poison_pill\n")
            out = g.scan(root)
            self.assertEqual(out, g.scan(TREE))
            self.assertNotIn("poison", json.dumps(out))

    def test_a_file_just_under_one_megabyte_is_read_and_one_over_is_not(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.txt"), "w") as fh:
                fh.write("pay_cycle " * (1024 * 1024 // 10))
            self.assertLessEqual(os.path.getsize(os.path.join(tmp, "a.txt")), 1024 * 1024)
            self.assertEqual(g.scan(tmp)["candidates"][0]["term"], "cycle")
            with open(os.path.join(tmp, "b.txt"), "w") as fh:
                fh.write("pay_cycle " * (1024 * 1024 // 10 + 10))
            self.assertEqual(g.scan(tmp)["files_scanned"], 1)

    def test_a_file_of_exactly_one_megabyte_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.txt"), "w") as fh:
                fh.write("pay_cycle " * (1024 * 1024 // 10) + "x" * (1024 * 1024 % 10))
            self.assertEqual(os.path.getsize(os.path.join(tmp, "a.txt")), 1024 * 1024)
            self.assertEqual(g.scan(tmp)["files_scanned"], 1)

    def test_tied_files_sort_by_path_not_by_walk_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            os.makedirs(os.path.join(tmp, "a"))
            for rel in ("m.txt", "a/y.txt"):
                with open(os.path.join(tmp, rel), "w") as fh:
                    fh.write("pay_cycle\n")
            self.assertEqual(summary(g.scan(tmp)["candidates"])[0], ("cycle", 2, ["a/y.txt", "m.txt"]))

    def test_symlinks_are_never_followed(self):
        with tempfile.TemporaryDirectory() as tmp:
            outside = os.path.join(tmp, "outside")
            root = os.path.join(tmp, "root")
            os.makedirs(outside)
            os.makedirs(root)
            with open(os.path.join(outside, "x.txt"), "w") as fh:
                fh.write("poison_pill poison_pill\n")
            with open(os.path.join(root, "a.txt"), "w") as fh:
                fh.write("pay_cycle pay_cycle\n")
            os.symlink(os.path.join(outside, "x.txt"), os.path.join(root, "file_link.txt"))
            os.symlink(outside, os.path.join(root, "dir_link"))
            os.symlink(".", os.path.join(root, "loop"))
            os.symlink("nowhere", os.path.join(root, "dangling"))
            out = g.scan(root)
            self.assertEqual(out["files_scanned"], 1)
            self.assertEqual(sorted(c["term"] for c in out["candidates"]), ["cycle", "pay"])

    def test_a_named_pipe_does_not_hang_the_scan(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("no mkfifo")
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "a.txt"), "w") as fh:
                fh.write("pay_cycle pay_cycle\n")
            os.mkfifo(os.path.join(tmp, "pipe"))
            try:
                p = subprocess.run(["sh", WF_GLOSSARY, "scan", "--root", tmp, "--json"], capture_output=True,
                                   text=True, timeout=15)
            except subprocess.TimeoutExpired:
                self.fail("scan blocked on a named pipe")
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertEqual(json.loads(p.stdout)["files_scanned"], 1)


class ScanCliTests(unittest.TestCase):
    def test_json_matches_the_committed_file_and_is_stable(self):
        rc, out, _ = wf_glossary("scan", "--root", TREE, "--json")
        self.assertEqual(rc, 0)
        with open(EXPECTED, encoding="utf-8") as fh:
            self.assertEqual(out, fh.read())
        self.assertEqual(wf_glossary("scan", "--root", TREE, "--json")[1], out)

    def test_text_output_lists_terms(self):
        rc, out, _ = wf_glossary("scan", "--root", TREE)
        self.assertEqual(rc, 0)
        self.assertIn("order", out.splitlines()[1])
        self.assertIn("src/ledger.py", out)

    def test_bad_root_and_limit_exit_2(self):
        self.assertEqual(wf_glossary("scan", "--root", "/no/such/dir")[0], 2)
        self.assertEqual(wf_glossary("scan", "--root", TREE, "--limit", "0")[0], 2)
        self.assertEqual(wf_glossary("frob")[0], 2)


class CheckTests(unittest.TestCase):
    def check(self, text):
        with tempfile.TemporaryDirectory() as tmp:
            p = os.path.join(tmp, "GLOSSARY.md")
            with open(p, "w", encoding="utf-8") as fh:
                fh.write(text)
            return wf_glossary("check", p)

    def test_good_file_passes(self):
        rc, out, _ = self.check("# Glossary\n\n" + HEADER + "| Slice | One vertical piece | slice | task |\n"
                                "| Gate | The check script | gate | |\n")
        self.assertEqual(rc, 0, out)

    def test_header_only_passes(self):
        self.assertEqual(self.check(HEADER)[0], 0)

    def test_duplicate_term_is_rejected(self):
        rc, out, _ = self.check(HEADER + "| Slice | a | s | |\n| slice | b | s | |\n")
        self.assertEqual(rc, 1)
        self.assertIn("duplicate term", out)

    def test_empty_meaning_is_rejected(self):
        rc, out, _ = self.check(HEADER + "| Slice |   | s | |\n")
        self.assertEqual(rc, 1)
        self.assertIn("empty Meaning", out)

    def test_missing_header_and_bad_columns(self):
        self.assertEqual(self.check("| Term | Meaning |\n|---|---|\n| a | b |\n")[0], 1)
        rc, out, _ = self.check(HEADER + "| Slice | a | s |\n")
        self.assertEqual(rc, 1)
        self.assertIn("4 columns", out)

    def test_missing_file_exits_2(self):
        self.assertEqual(wf_glossary("check", "/no/such/GLOSSARY.md")[0], 2)


if __name__ == "__main__":
    unittest.main()
