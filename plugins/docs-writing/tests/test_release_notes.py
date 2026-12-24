"""DW3: docs-release-notes compiles .changes fragments into grouped text, read-only."""
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
BIN = os.path.join(os.path.dirname(HERE), "scripts", "docs-release-notes")


def frag(type_, text, bump="minor"):
    return "---\ntype: %s\nbump: %s\n---\n%s\n" % (type_, bump, text)


def snapshot(root):
    out = {}
    for base, dirs, files in os.walk(root):
        for n in dirs + files:
            p = os.path.join(base, n)
            if os.path.isdir(p):
                out[p] = None
            else:
                with open(p, "rb") as fh:
                    out[p] = (os.path.getmtime(p), fh.read())
    return out


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root = os.path.realpath(t.name)
        self.dir = os.path.join(self.root, ".changes", "demo")
        os.makedirs(self.dir)

    def put(self, name, text):
        with open(os.path.join(self.dir, name), "wb") as fh:
            fh.write(text if isinstance(text, bytes) else text.encode("utf-8"))

    def run_rn(self, *args, root=None):
        r = self.root if root is None else root
        p = subprocess.run(["sh", BIN, "--root", r] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def notes(self, text):
        self.put("a.md", frag("added", text))
        code, out, err = self.run_rn("demo")
        self.assertEqual(code, 0, err)
        return out


class ReleaseNotes(Base):
    def test_help(self):
        p = subprocess.run(["sh", BIN, "--help"], capture_output=True, text=True)
        self.assertEqual(p.returncode, 0)

    def test_groups_by_type_in_order(self):
        self.put("a.md", frag("removed", "Dropped old."))
        self.put("b.md", frag("fixed", "Fixed a crash."))
        self.put("c.md", frag("changed", "Changed it."))
        self.put("d.md", frag("added", "New thing."))
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertEqual(out, "Added\n- New thing.\n\nChanged\n- Changed it.\n\nFixed\n- Fixed a crash.\n\nRemoved\n- Dropped old.\n\n")

    def test_empty_and_missing_folder(self):
        for name in ("demo", "nope"):
            code, out, _ = self.run_rn(name)
            self.assertEqual((code, out), (0, "no changes for %s\n" % name))

    def test_missing_root_is_usage_error(self):
        code, out, err = self.run_rn("demo", root=os.path.join(self.root, "missing"))
        self.assertEqual(code, 2)
        self.assertEqual(out, "")
        self.assertIn("--root", err)

    def test_bad_fragments_skipped_by_name(self):
        self.put("a.md", frag("added", "Good one."))
        self.put("bad.md", "no header here\n")
        self.put("worse.md", frag("bogus", "x"))
        self.put("security.md", frag("security", "x"))
        self.put("nobump.md", "---\ntype: added\n---\nNo bump.\n")
        self.put("badbump.md", frag("added", "Bad bump.", bump="huge"))
        self.put("empty.md", "---\ntype: added\nbump: patch\n---\n")
        self.put("dup.md", "---\ntype: added\ntype: fixed\nbump: patch\n---\nDup.\n")
        self.put("latin1.md", b"---\ntype: added\nbump: patch\n---\ncaf\xe9\n")
        self.put("unclosed.md", "---\ntype: added\nbump: patch\nbody\n")
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertIn("- Good one.", out)
        for n in ("bad", "worse", "security", "nobump", "badbump", "empty", "dup", "latin1", "unclosed"):
            self.assertIn("skipped: %s.md" % n, out)
        for text in ("No bump.", "Bad bump.", "Dup."):
            self.assertNotIn(text, out)

    def test_header_forms_sm_version_accepts(self):
        self.put("bom.md", b"\xef\xbb\xbf" + frag("changed", "BOM text.").encode())
        self.put("crlf.md", b"---\r\ntype: fixed\r\nbump: patch\r\n---\r\nCRLF text.\r\n")
        self.put("quoted.md", '---\ntype: "added"\nbump: \'patch\'\n---\nQuoted text.\n')
        self.put("comment.md", "---\ntype: removed # old\nbump: major\n---\nComment text.\n")
        self.put("dashes.md", frag("added", "First\n---\nsecond part"))
        self.put("multi.md", frag("fixed", "line one\nline two\n\npara two"))
        code, out, _ = self.run_rn("demo")
        self.assertNotIn("skipped", out)
        for t in ("- BOM text.", "- CRLF text.", "- Quoted text.", "- Comment text.",
                  "- First --- second part", "- line one line two para two"):
            self.assertIn(t, out)
        self.assertGreater(out.index("Comment text."), out.index("Removed"))

    def test_agrees_with_sm_version(self):
        sm = os.path.join(os.path.dirname(os.path.dirname(HERE)), "utility", "lib")
        if not os.path.isfile(os.path.join(sm, "sm_version.py")):
            self.skipTest("utility plugin not beside this one")
        cases = {
            "ok": frag("added", "Plain."), "dup": "---\ntype: added\ntype: fixed\nbump: patch\n---\nx\n",
            "nobump": "---\ntype: added\n---\nx\n", "badtype": frag("security", "x"), "empty": frag("added", ""),
            "quoted": '---\ntype: "fixed"\nbump: patch\n---\nx\n', "nohdr": "text\n",
            "weird": "---\ntype: added\nbump: patch\nfoo bar\n---\nx\n", "unclosed": "---\ntype: added\n",
            "upper": "---\nType: added\nbump: patch\n---\nx\n", "emptyfm": "---\n---\nx\n",
            "comment": "---\ntype: added # c\nbump: patch\n---\nx\n",
        }
        code = ("import sys; sys.path.insert(0, %r)\nimport sm_version as v\n"
                "try:\n    v.fragments(sys.argv[1], 'one')\n    print('ok')\nexcept v.VersionError:\n    print('bad')\n" % sm)
        one = os.path.join(self.root, ".changes", "one")
        os.makedirs(one)
        for name, text in cases.items():
            for f in os.listdir(one):
                os.remove(os.path.join(one, f))
            with open(os.path.join(one, "f.md"), "w", encoding="utf-8") as fh:
                fh.write(text)
            want = subprocess.run([sys.executable, "-I", "-c", code, self.root], capture_output=True, text=True).stdout.strip()
            _, out, _ = self.run_rn("one")
            self.assertEqual("bad" if "skipped: f.md" in out else "ok", want, name)

    def test_oversized_fragment_skipped(self):
        self.put("big.md", frag("added", "word " * 300000))
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertIn("skipped: big.md", out)

    def test_hostile_name(self):
        for name in ("../x", "a/b", "..", "", ".x", "a\\b", "a" * 300, "a\nb", "\uff41", "a b", "a..b", "-x"):
            code, out, _ = self.run_rn(name)
            self.assertEqual(code, 2, repr(name))
            self.assertEqual(out, "", repr(name))

    def test_symlinks_cannot_leave_changes(self):
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        secret = os.path.join(outside.name, "s.md")
        with open(secret, "w", encoding="utf-8") as fh:
            fh.write(frag("added", "Secret outside text."))
        os.symlink(secret, os.path.join(self.dir, "link.md"))
        os.symlink(outside.name, os.path.join(self.root, ".changes", "linked"))
        code, out, _ = self.run_rn("demo")
        self.assertEqual(code, 0)
        self.assertNotIn("Secret", out)
        self.assertIn("skipped: link.md", out)
        code, out, _ = self.run_rn("linked")
        self.assertEqual((code, out), (0, "no changes for linked\n"))
        self.put("inside.md", frag("fixed", "Inside text."))
        os.symlink(os.path.join(self.dir, "inside.md"), os.path.join(self.dir, "alias.md"))
        _, out, _ = self.run_rn("demo")
        self.assertEqual(out.count("Inside text."), 2)

    def test_fifo_does_not_hang(self):
        os.mkfifo(os.path.join(self.dir, "pipe.md"))
        p = subprocess.run(["sh", BIN, "--root", self.root, "demo"], capture_output=True, text=True, timeout=20)
        self.assertIn("skipped: pipe.md", p.stdout)

    def test_control_characters_removed(self):
        out = self.notes("Bold \x1b[31mred\x1b[0m text.")
        self.assertNotIn("\x1b", out)

    def test_never_writes(self):
        self.put("a.md", frag("added", "x thing (V10)"))
        self.put("README.md", "# readme\n")
        before = snapshot(self.root)
        self.run_rn("demo")
        self.run_rn("nope")
        self.assertEqual(before, snapshot(self.root))
        self.assertNotIn("README", self.run_rn("demo")[1])

    def test_source_has_no_write_or_exec_calls(self):
        with open(os.path.join(os.path.dirname(HERE), "lib", "release_notes.py"), encoding="utf-8") as fh:
            src = fh.read()
        for bad in ("subprocess", "os.system", "eval(", "exec(", "urllib", "socket", "os.remove", "os.unlink",
                    "shutil", "rmtree", "os.rename", ".write(", '"w"', "'w'", '"a"', "os.open"):
            self.assertNotIn(bad, src, bad)


class SliceIds(Base):
    def test_strips_surely_ids(self):
        cases = {
            "V10: adds a flag (see DW3).": "adds a flag.",
            "Adds a flag (V12).": "Adds a flag.",
            "Adds a flag (see V10, V11).": "Adds a flag.",
            "Added in slice DW3 for users.": "Added in for users.",
            "Both H5/H7 changed.": "Both changed.",
            "V10, V11 and V12 now share code.": "now share code.",
            "DW1 adds a check.": "adds a check.",
            "SL10 fixes a crash.": "fixes a crash.",
        }
        for src, want in cases.items():
            self.assertIn("- %s\n" % want, self.notes(src), src)

    def test_keeps_look_alikes(self):
        for text in ("Reads x86 and H264 video.", "Hashes with MD5 and SHA256.", "Writes UTF8 and UTF-8.",
                     "Prints A4 pages, Q4 plan, S3 bucket, H2O, EC2.", "Pins v0.1.2 and V1.2 and v1.", "Fixes #12 and K8s.",
                     "Supports ISO8601."):
            self.assertIn("- %s\n" % text, self.notes(text), text)

    def test_lone_ids_stay_for_the_skill(self):
        # Under-stripping on purpose: a lone V8 or H5 may be the V8 engine or HTML5; the skill step drops ids.
        self.assertIn("- The V8 engine and R1 model.\n", self.notes("The V8 engine and R1 model."))

    def test_text_that_is_only_ids_is_skipped(self):
        self.put("a.md", frag("added", "(V10)"))
        _, out, _ = self.run_rn("demo")
        self.assertIn("skipped: a.md (empty text)", out)


if __name__ == "__main__":
    unittest.main()
