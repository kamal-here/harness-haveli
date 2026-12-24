"""R2: research-note new and check."""
import datetime
import os
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
NOTE = os.path.join(PLUGIN, "scripts", "research-note")
SOURCES = os.path.join(PLUGIN, "scripts", "research-sources")

PAGE = "The cache is warm.\nRebuilds   take 3 seconds.\n-O2 is the default.\n"


def today():
    return datetime.datetime.now(datetime.timezone.utc).date().isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = self._td.name
        self.dir = os.path.join(self.tmp, "research")
        self.page = os.path.join(self.tmp, "page.txt")
        with open(self.page, "w", encoding="utf-8") as f:
            f.write(PAGE)
        self.add_source()

    def sh(self, wrapper, *args, cwd=None):
        return subprocess.run(["sh", wrapper] + list(args), capture_output=True, text=True, cwd=cwd or self.tmp)

    def add_source(self):
        r = self.sh(SOURCES, "add", "--url", "https://example.com/a", "--title", "Build notes", "--grade", "primary",
                    "--file", self.page, "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)

    def new(self, title="Fast build tool", verdict="adapt", license="MIT", commit="abc1234", sources=("s1",)):
        args = ["new", "--title", title, "--verdict", verdict, "--license", license, "--commit", commit,
                "--dir", self.dir]
        for s in sources:
            args += ["--source", s]
        return self.sh(NOTE, *args)

    def notes(self):
        if not os.path.isdir(self.dir):
            return []
        return sorted(n for n in os.listdir(self.dir) if n.endswith(".md"))

    def read(self, name):
        with open(os.path.join(self.dir, name), encoding="utf-8") as f:
            return f.read()

    def header(self, name):
        block = self.read(name).split("---\n")[1]
        return dict(line.split(": ", 1) for line in block.splitlines())

    def assertRefused(self, r):
        self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)


class Cli(Base):
    def test_help_exits_zero(self):
        for args in (["--help"], ["new", "--help"], ["check", "--help"]):
            r = self.sh(NOTE, *args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("research-note", r.stdout)

    def test_no_command_is_usage_error(self):
        self.assertEqual(self.sh(NOTE).returncode, 2)


class New(Base):
    def test_writes_a_dated_note_with_the_fixed_header(self):
        r = self.new()
        self.assertEqual(r.returncode, 0, r.stderr)
        name = "%s-fast-build-tool.md" % today()
        self.assertEqual(self.notes(), [name])
        self.assertIn(name, r.stdout)
        text = self.read(name)
        block = text.split("---\n")[1]
        self.assertEqual([line.split(":")[0] for line in block.splitlines()],
                         ["title", "date", "verdict", "license", "commit", "sources"])
        self.assertEqual(self.header(name), {
            "title": "Fast build tool", "date": today(), "verdict": "adapt", "license": "MIT",
            "commit": "abc1234", "sources": "s1"})
        self.assertIn("https://example.com/a", text)
        for heading in ("## Summary", "## Evidence", "## Reason for the verdict"):
            self.assertIn(heading, text)

    def test_all_three_verdicts_are_kept_for_a_known_license(self):
        for n, v in enumerate(("adapt", "study-only", "reject")):
            r = self.new(title="t%d" % n, verdict=v, license="Apache-2.0")
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(self.header("%s-t%d.md" % (today(), n))["verdict"], v)
            self.assertNotIn("forced", r.stdout)

    def test_unlicensed_or_unknown_license_forces_study_only(self):
        values = ("unknown", "none", "unlicensed", "UNLICENSED", "NOASSERTION", "proprietary", "see website",
                  "MIT-ish")
        for n, lic in enumerate(values):
            for v in ("adapt", "reject"):
                title = "%s%d" % (v, n)
                r = self.new(title=title, verdict=v, license=lic)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(self.header("%s-%s.md" % (today(), title))["verdict"], "study-only", lic)
                self.assertIn("forced", r.stdout)

    def test_known_license_ignores_case_and_unlicense_is_a_license(self):
        for n, lic in enumerate(("mit", "Unlicense", "bsd-3-clause", "GPL-3.0-or-later")):
            self.assertEqual(self.new(title="k%d" % n, license=lic).returncode, 0)
            self.assertEqual(self.header("%s-k%d.md" % (today(), n))["verdict"], "adapt", lic)

    def test_a_second_note_with_the_same_title_does_not_overwrite(self):
        self.assertEqual(self.new().returncode, 0)
        first = self.read(self.notes()[0])
        self.assertEqual(self.new(verdict="reject").returncode, 0)
        self.assertEqual(len(self.notes()), 2)
        self.assertEqual(self.read("%s-fast-build-tool.md" % today()), first)
        self.assertIn("%s-fast-build-tool-2.md" % today(), self.notes())

    def test_title_cannot_leave_the_folder(self):
        self.assertEqual(self.new(title="../../etc/pass wd").returncode, 0)
        self.assertEqual(self.notes(), ["%s-etc-pass-wd.md" % today()])

    def test_commit_none_is_accepted(self):
        self.assertEqual(self.new(commit="none").returncode, 0)

    def test_bad_input_exits_2_and_writes_nothing(self):
        for kw in ({"verdict": "maybe"}, {"title": " "}, {"title": "two\nlines"}, {"title": "a verdict: adapt"},
                   {"license": ""}, {"license": "MIT\nverdict: adapt"}, {"commit": "HEAD"}, {"commit": "abc"},
                   {"sources": ("s9",)}, {"sources": ("../s1",)}):
            self.assertRefused(self.new(**kw))
            self.assertEqual(self.notes(), [], kw)

    def test_every_header_field_is_required(self):
        full = {"--title": "t", "--verdict": "reject", "--license": "MIT", "--commit": "none", "--source": "s1"}
        for left_out in full:
            args = ["new", "--dir", self.dir]
            for k, v in full.items():
                if k != left_out:
                    args += [k, v]
            self.assertEqual(self.sh(NOTE, *args).returncode, 2, left_out)
        self.assertEqual(self.notes(), [])

    def test_default_folder_is_the_work_research_folder(self):
        proj = os.path.join(self.tmp, "proj")
        research = os.path.join(proj, "WORKDIR", "w1", "research")
        os.makedirs(research)
        with open(os.path.join(proj, "WORKDIR", "CURRENT"), "w") as f:
            f.write("w1\n")
        r = self.sh(SOURCES, "add", "--url", "https://example.com", "--title", "t", "--grade", "vendor",
                    "--file", self.page, cwd=proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        r = self.sh(NOTE, "new", "--title", "t", "--verdict", "adapt", "--license", "MIT", "--commit", "none",
                    "--source", "s1", cwd=proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        path = os.path.join(research, "%s-t.md" % today())
        self.assertTrue(os.path.isfile(path))
        with open(path, "a", encoding="utf-8") as f:
            f.write("\n> The cache is warm. [s1]\n")
        r = self.sh(NOTE, "check", path, cwd=proj)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_linked_note_name_is_not_written_through(self):
        outside = os.path.join(self.tmp, "outside.md")
        open(outside, "w").close()
        os.symlink(outside, os.path.join(self.dir, "%s-t.md" % today()))
        r = self.new(title="t")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(os.path.getsize(outside), 0)
        self.assertIn("%s-t-2.md" % today(), self.notes())


class Check(Base):
    def setUp(self):
        Base.setUp(self)
        self.assertEqual(self.new(title="n").returncode, 0)
        self.name = "%s-n.md" % today()
        self.path = os.path.join(self.dir, self.name)

    def fill(self, evidence):
        text = self.read(self.name).replace("## Evidence\n", "## Evidence\n\n%s\n" % evidence)
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)

    def check(self):
        return self.sh(NOTE, "check", self.path, "--dir", self.dir)

    def test_verified_quotes_pass(self):
        self.fill("> The cache is warm. [s1]\n>\n> Rebuilds take 3 seconds. [s1]\n\n> -O2 is the default. [s1]")
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("3 quotes verified", r.stdout)

    def test_a_quote_not_in_the_source_is_refused(self):
        self.fill("> The cache is warm. [s1]\n\n> Rebuilds take 5 seconds. [s1]")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT FOUND", r.stdout)

    def test_a_quote_without_a_source_id_is_refused(self):
        self.fill("> The cache is warm.")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNVERIFIED", r.stdout)

    def test_a_source_not_listed_in_the_header_is_refused(self):
        self.add_source()
        self.fill("> The cache is warm. [s2]")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNVERIFIED", r.stdout)

    def test_a_continuation_line_cannot_slip_past(self):
        self.fill("> The cache is warm. [s1]\nand it is never wrong.")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNVERIFIED", r.stdout)

    def test_a_quote_form_that_check_does_not_read_is_refused(self):
        good = self.read(self.name)
        for form in ('The docs say "it is never wrong" [s1].',
                     'The docs say "it is\nnever wrong".',
                     'The docs say \u201cit is never wrong\u201d.',
                     'The docs say \u00abit is never wrong\u00bb.',
                     'Run `echo "never wrong"`.',
                     "- > it is never wrong",
                     "1. > it is never wrong",
                     "* - > it is never wrong [s1]",
                     "<blockquote>it is never wrong</blockquote>",
                     "<Q>it is never wrong</Q>"):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(good)
            self.fill("> The cache is warm. [s1]\n\n%s" % form)
            r = self.check()
            self.assertEqual(r.returncode, 1, form + "\n" + r.stdout + r.stderr)
            self.assertIn("UNVERIFIED", r.stdout, form)

    def test_a_quote_hidden_in_a_comment_does_not_count(self):
        self.fill("<!--\n> The cache is warm. [s1]\n\n-->")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("UNVERIFIED", r.stdout)

    def test_one_quoted_word_and_quoted_titles_in_the_fixed_lines_pass(self):
        r = self.sh(SOURCES, "add", "--url", "https://example.com/b", "--title", 'Why "very fast" matters',
                    "--grade", "forum", "--file", self.page, "--dir", self.dir)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(self.new(title='The "very fast" tool', sources=("s2",)).returncode, 0)
        self.name = "%s-the-very-fast-tool.md" % today()
        self.path = os.path.join(self.dir, self.name)
        self.fill('The "warm" cache, then the "cold" one.\n\n> The cache is warm. [s2]')
        r = self.check()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)

    def test_a_note_without_quotes_is_refused(self):
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("no quotes", r.stdout)

    def test_changed_saved_text_is_refused(self):
        self.fill("> The cache is warm. [s1]")
        with open(os.path.join(self.dir, "sources", "s1.txt"), "a", encoding="utf-8") as f:
            f.write("more\n")
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("CHANGED", r.stdout)

    def test_a_header_edited_to_adapt_without_a_license_is_refused(self):
        self.fill("> The cache is warm. [s1]")
        text = self.read(self.name).replace("license: MIT", "license: unknown")
        with open(self.path, "w", encoding="utf-8") as f:
            f.write(text)
        r = self.check()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("study-only", r.stdout)

    def test_a_broken_header_exits_2(self):
        for text in ("no header\n", "---\ntitle: x\n---\n> The cache is warm. [s1]\n"):
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(text)
            self.assertRefused(self.check())

    def test_a_forged_header_value_exits_2(self):
        self.fill("> The cache is warm. [s1]")
        good = self.read(self.name)
        for old, new in (("sources: s1", "sources: s1, s99"), ("sources: s1", "sources: s1, x"),
                         ("date: %s" % today(), "date: never"), ("date: %s" % today(), "date: 2026-13-45"),
                         ("title: n", "title: "), ("license: MIT", "license: ")):
            self.assertIn(old, good)
            with open(self.path, "w", encoding="utf-8") as f:
                f.write(good.replace(old, new, 1))
            self.assertRefused(self.check())

    def test_missing_note_and_note_outside_the_folder_exit_2(self):
        self.assertRefused(self.sh(NOTE, "check", os.path.join(self.dir, "nope.md"), "--dir", self.dir))
        outside = os.path.join(self.tmp, "o.md")
        with open(outside, "w", encoding="utf-8") as f:
            f.write(self.read(self.name))
        self.assertRefused(self.sh(NOTE, "check", outside, "--dir", self.dir))

    def test_default_folder_refuses_a_note_outside_research(self):
        work = os.path.join(self.tmp, "proj", "WORKDIR", "w1")
        research = os.path.join(work, "research")
        os.makedirs(research)
        with open(os.path.join(self.tmp, "proj", "WORKDIR", "CURRENT"), "w") as f:
            f.write("w1\n")
        proj = os.path.join(self.tmp, "proj")
        r = self.sh(SOURCES, "add", "--url", "https://example.com", "--title", "t", "--grade", "vendor",
                    "--file", self.page, cwd=proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.fill("> The cache is warm. [s1]")
        for path in (os.path.join(work, "o.md"), os.path.join(research, "sources", "o.md")):
            with open(path, "w", encoding="utf-8") as f:
                f.write(self.read(self.name))
            self.assertRefused(self.sh(NOTE, "check", path, cwd=proj))

    def test_the_ledger_is_untouched(self):
        ledger = os.path.join(self.dir, "sources.jsonl")
        with open(ledger, "rb") as f:
            before = f.read()
        self.fill("> The cache is warm. [s1]")
        self.assertEqual(self.check().returncode, 0)
        with open(ledger, "rb") as f:
            self.assertEqual(f.read(), before)


if __name__ == "__main__":
    unittest.main()
