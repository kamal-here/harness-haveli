"""DW4: docs-claude-md reports a token estimate, path status and non-pointer lines."""
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts", "docs-claude-md")


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = os.path.realpath(self._tmp.name)

    def write(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def run_bin(self, *args):
        p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def audit(self, text, *extra):
        self.write("CLAUDE.md", text)
        return self.run_bin("--root", self.root, *extra)


class ClaudeMd(Base):
    def test_help(self):
        code, out, _ = self.run_bin("--help")
        self.assertEqual(code, 0)
        self.assertIn("--root", out)

    def test_clean_pointer_file(self):
        self.write("docs/a.md", "x\n")
        code, out, _ = self.audit("# Proj\n\n- Layout: `docs/a.md`.\n")
        self.assertEqual(code, 0)
        self.assertIn("estimate", out)
        self.assertIn("x 1.4", out)
        self.assertIn("path exists: docs/a.md", out)
        self.assertNotIn("not a pointer", out)
        self.assertNotIn("missing", out)

    def test_long_prose(self):
        prose = " ".join(["word"] * 40) + "."
        code, out, _ = self.audit("# P\n\n%s\n" % prose)
        self.assertEqual(code, 0)
        self.assertIn("not a pointer: LINE 3", out)
        self.assertIn("R1", out)

    def test_written_out_rule(self):
        code, out, _ = self.audit("# P\n\nAlways run the tests before you commit.\n")
        self.assertEqual(code, 0)
        self.assertIn("not a pointer: LINE 3", out)
        self.assertIn("R2", out)

    def test_missing_path(self):
        code, out, _ = self.audit("- See `docs/gone.md` and `src/`.\n")
        self.assertEqual(code, 0)
        self.assertIn("missing: docs/gone.md", out)
        self.assertIn("R3", out)

    def test_outside_root(self):
        code, out, _ = self.audit("- See `../secret.md` and `/etc/passwd`.\n")
        self.assertEqual(code, 0)
        self.assertIn("outside root: ../secret.md", out)
        self.assertIn("outside root: /etc/passwd", out)

    def test_symlink_out(self):
        with tempfile.TemporaryDirectory() as other:
            open(os.path.join(other, "f.md"), "w").close()
            os.symlink(other, os.path.join(self.root, "link"))
            code, out, _ = self.audit("- See `link/f.md`.\n")
        self.assertEqual(code, 0)
        self.assertIn("outside root: link/f.md", out)

    def test_empty_file(self):
        code, out, _ = self.audit("")
        self.assertEqual(code, 0)
        self.assertIn("tokens: ~0 ", out)

    def test_size_finding(self):
        code, out, _ = self.audit("# P\n\n" + "- See `a.md`. " * 600 + "\n")
        self.assertIn("R4", out)

    def test_missing_file(self):
        code, out, err = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)
        self.assertEqual(len((out + err).strip().splitlines()), 1)

    def test_hostile_root(self):
        for bad in ("/no/such; rm -rf x", "$(id)", "-x", "a\nb"):
            code, out, err = self.run_bin("--root", bad)
            self.assertEqual(code, 2, bad)

    def test_root_is_file(self):
        p = self.write("f", "x")
        code, _, _ = self.run_bin("--root", p)
        self.assertEqual(code, 2)

    def test_unreadable_file(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "wb") as fh:
            fh.write(b"\xff\xfe\x00\x80")
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)
        self.assertEqual(len(out.strip().splitlines()), 1)

    def test_read_only(self):
        self.write("docs/a.md", "x\n")
        self.audit("- `docs/a.md` `new/b.md`\n")
        self.assertEqual(sorted(os.listdir(self.root)), ["CLAUDE.md", "docs"])


POINTERS_ONLY = """# value-harness

Plugin marketplace repo. This file holds pointers only; rules live in the plugins.

- Active work: `WORKDIR/CURRENT` names the folder. Read `WORKDIR/<work>/STATE.md` before acting. State project facts only from STATE or a source you just read, and record new ones with their source.
- Plan and slices: `WORKDIR/<work>/WORK-PLAN/`.
- Layout, install, dev commands: `README.md`.
- Shared Python lives in `shared/`. Edit it there, then run `python3 -I scripts/sync.py`. Never edit `plugins/*/lib/_vendor/`.
- Full check: `python3 -I scripts/check_all.py`.
- `dump/` holds read-only reference clones. Read them; never run or install anything from there.
- Work on feature branches named `<type>/<user>/<plugin>/<slug>`. The user merges.
"""

PROSE_HEAVY = """# Project

This project is a large collection of services that talk to each other over a queue and we have grown it slowly over many years of work by many people.

Always write a test before you change any code, and never push a change that has no test, because the build will fail late and cost us time.

You should format every file with the formatter and you must keep each function short so that reviews stay quick for everyone on the team.

Do not use global state. Never log secrets. Always pin versions.
"""


class Tuning(Base):
    def setUp(self):
        super().setUp()
        for rel in ("WORKDIR/CURRENT", "README.md", "shared/x", "scripts/sync.py", "scripts/check_all.py", "dump/x"):
            self.write(rel, "x\n")

    def findings(self, out):
        return [l for l in out.splitlines() if "not a pointer" in l or "missing" in l or "outside" in l]

    def test_pointers_only_file_has_no_findings(self):
        code, out, _ = self.audit(POINTERS_ONLY)
        self.assertEqual(code, 0)
        self.assertEqual(self.findings(out), [], out)

    def test_pointers_only_file_stale_command_script_is_found(self):
        os.remove(os.path.join(self.root, "scripts", "check_all.py"))
        _, out, _ = self.audit(POINTERS_ONLY)
        self.assertIn("missing: scripts/check_all.py [R3]", out)

    def test_description_with_only_is_not_a_rule(self):
        _, out, _ = self.audit("Plugin repo. This file holds pointers only.\n")
        self.assertNotIn("not a pointer", out)

    def test_prose_heavy_file_has_many_findings(self):
        _, out, _ = self.audit(PROSE_HEAVY)
        got = self.findings(out)
        self.assertEqual(len(got), 4, out)
        self.assertEqual(sum("[R1]" in g for g in got), 2, out)
        self.assertEqual(sum("[R2]" in g for g in got), 2, out)

    def test_placeholder_path_is_not_tested_but_counts_for_r2(self):
        _, out, _ = self.audit("- Never edit `plugins/*/x/<name>.md`.\n- Read `WORK/<w>/S.md` first.\n")
        self.assertNotIn("missing", out)
        self.assertNotIn("not a pointer", out)

    def test_many_short_sentences_without_pointer_are_prose(self):
        _, out, _ = self.audit("- " + "We like it. " * 10 + "\n")
        self.assertIn("not a pointer: LINE 1 [R1]", out)

    def test_code_fence_is_not_audited_but_is_counted(self):
        text = "# P\n\n```sh\nrm -rf `no/such/dir.md` never always\n" + "word " * 100 + "\n```\n~~~\nsee `gone.md`\n~~~\n"
        _, out, _ = self.audit(text)
        self.assertEqual(self.findings(out), [], out)
        self.assertIn("estimate: ", out)
        self.assertIn("x 1.4", out)
        self.assertRegex(out, r"tokens: ~1[5-9]\d ")  # the fence words are counted


class Safety(Base):
    def test_urls_are_not_paths(self):
        _, out, _ = self.audit("- See `https://example.com/a/b.md` and [x](https://example.com/c.md) and `file:///etc/passwd`.\n")
        self.assertNotIn("missing", out)
        self.assertNotIn("outside", out)
        self.assertNotIn("exists", out)

    def test_link_target_is_checked(self):
        self.write("docs/a.md", "x")
        _, out, _ = self.audit("- See [a](docs/a.md#top) and [b](docs/b.md).\n")
        self.assertIn("path exists: docs/a.md", out)
        self.assertIn("missing: docs/b.md [R3]", out)

    def test_outside_forms(self):
        _, out, _ = self.audit("- `~/x.md` `a/../../x.md` `C:\\x\\y.md` `\\\\srv\\sh\\z.md` `..\\q.md`\n")
        for tok in ("~/x.md", "a/../../x.md", "C:\\x\\y.md", "\\\\srv\\sh\\z.md", "..\\q.md"):
            self.assertIn("outside root: " + tok, out)

    def test_windows_separator_reads_as_slash(self):
        self.write("docs/a.md", "x")
        _, out, _ = self.audit("- `docs\\a.md`\n")
        self.assertIn("path exists: docs\\a.md", out)

    def test_absolute_path_inside_root_is_still_outside_form(self):
        self.write("docs/a.md", "x")
        _, out, _ = self.audit("- `%s`\n" % os.path.join(self.root, "docs", "a.md"))
        self.assertIn("outside root", out)

    def test_symlink_loop_and_dangling(self):
        os.symlink("loop", os.path.join(self.root, "loop"))
        os.symlink("nowhere", os.path.join(self.root, "dang"))
        code, out, _ = self.audit("- `loop/a.md` `dang`  `dang/x.md`\n")
        self.assertEqual(code, 0, out)

    def test_symlink_inside_root_is_followed_inside(self):
        self.write("docs/a.md", "x")
        os.symlink("docs", os.path.join(self.root, "d2"))
        _, out, _ = self.audit("- `d2/a.md`\n")
        self.assertIn("path exists: d2/a.md", out)

    def test_control_char_and_long_tokens_are_ignored(self):
        _, out, _ = self.audit("- `a\x00b.md` `a\x1b[31mb.md` `%s/x.md`\n" % ("d" * 300))
        self.assertEqual(out.strip().splitlines(), [out.splitlines()[0]], out)
        self.assertNotIn("\x00", out)
        self.assertNotIn("\x1b", out)

    def test_unicode_and_space_paths(self):
        self.write("docs/r\u00e9sum\u00e9.md", "x")
        self.write("my docs/a.md", "x")
        _, out, _ = self.audit("- `docs/r\u00e9sum\u00e9.md` `docs/\u4e2d\u6587.md` `my docs/a.md`\n")
        self.assertIn("path exists: docs/r\u00e9sum\u00e9.md", out)
        self.assertIn("missing: docs/\u4e2d\u6587.md", out)

    def test_crlf_and_bom(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "wb") as fh:
            fh.write(b"\xef\xbb\xbf```\r\nnever `x/y.md`\r\n```\r\n- `gone.md`\r\n")
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 0)
        self.assertIn("missing: gone.md", out)
        self.assertNotIn("x/y.md", out)
        self.assertNotIn("\ufeff", out)
        self.assertNotIn("\r", out)

    def test_file_symlink_out_is_refused(self):
        with tempfile.TemporaryDirectory() as other:
            target = os.path.join(other, "secret.md")
            with open(target, "w") as fh:
                fh.write("hello\n")
            os.symlink(target, os.path.join(self.root, "CLAUDE.md"))
            code, out, _ = self.run_bin("--root", self.root)
            self.assertEqual(code, 2)
            self.assertIn("outside the root", out)
            self.assertNotIn("tokens", out)
            code, out, _ = self.run_bin("--root", self.root, target)
            self.assertEqual(code, 2)
            code, out, _ = self.run_bin("--root", self.root, "../" + os.path.basename(other) + "/secret.md")
            self.assertEqual(code, 2)

    def test_file_symlink_inside_root_is_read(self):
        self.write("AGENTS.md", "- `AGENTS.md`\n")
        os.symlink("AGENTS.md", os.path.join(self.root, "CLAUDE.md"))
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 0)
        self.assertIn("path exists: AGENTS.md", out)

    def test_folder_and_pipe_are_refused(self):
        os.mkdir(os.path.join(self.root, "d"))
        code, out, _ = self.run_bin("--root", self.root, "d")
        self.assertEqual(code, 2)
        os.mkfifo(os.path.join(self.root, "p"))
        p = subprocess.run(["sh", BIN, "--root", self.root, "p"], capture_output=True, text=True, timeout=20)
        self.assertEqual(p.returncode, 2)

    def test_huge_file_is_capped_and_said(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "wb") as fh:
            fh.write(b"word " * 300000)
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)
        self.assertIn("not audited", out)
        self.assertIn("1048576", out)

    def test_no_write_exec_or_network_in_source(self):
        src = os.path.join(PLUGIN, "lib", "claude_md.py")
        with open(src, encoding="utf-8") as fh:
            code = "\n".join(l for l in fh.read().split("\n") if not l.lstrip().startswith(("#",)))
        for bad in ("subprocess", "socket", "urllib", "http", "eval(", "exec(", "os.system", "os.remove",
                    "os.unlink", "os.rename", "shutil", "'w'", '"w"', '"a"', "os.popen", "os.exec", "os.spawn"):
            self.assertNotIn(bad, code.split("def classify")[1], bad)


class Dedupe(Base):
    def test_same_path_is_reported_once(self):
        _, out, _ = self.audit("- `gone.md`\n- `gone.md` and [g](gone.md)\n")
        self.assertEqual(out.count("missing: gone.md"), 1)

    def test_headings_are_not_prose_or_rules(self):
        _, out, _ = self.audit("# Never always must " + "word " * 40 + "\n")
        self.assertNotIn("not a pointer", out)

    def test_cap_boundary(self):
        with open(os.path.join(self.root, "CLAUDE.md"), "wb") as fh:
            fh.write(b"w " * 524288)
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 0, out)
        with open(os.path.join(self.root, "CLAUDE.md"), "ab") as fh:
            fh.write(b"w")
        code, out, _ = self.run_bin("--root", self.root)
        self.assertEqual(code, 2)


class Estimate(Base):
    def test_label_and_factor_always_printed(self):
        for text in ("", "x", "# P\n\n```\n" + "a " * 50 + "\n```\n", "| a | b |\n|---|---|\n" * 20):
            _, out, _ = self.audit(text)
            first = out.splitlines()[0]
            self.assertRegex(first, r"^tokens: ~\d+ \(estimate: \d+ words x 1\.4\)$")

    def test_value_is_words_times_factor(self):
        _, out, _ = self.audit("one two three four five six seven eight nine ten\n")
        self.assertIn("tokens: ~14 (estimate: 10 words x 1.4)", out)

    def test_size_limit_edge(self):
        _, out, _ = self.audit("w " * 571 + "\n")  # 799 tokens
        self.assertNotIn("R4", out)
        _, out, _ = self.audit("w " * 572 + "\n")  # 801 tokens
        self.assertIn("R4", out)


if __name__ == "__main__":
    unittest.main()
