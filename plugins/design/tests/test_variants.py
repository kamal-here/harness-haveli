"""D5: design-variants writes one index and three stubs into an empty folder, and clean removes only those."""
import json
import os
import re
import shutil
import subprocess
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
BIN = os.path.join(PLUGIN, "scripts", "design-variants")
SKILL = os.path.join(PLUGIN, "skills", "ui-variants", "SKILL.md")
VARIANTS = ["variant-a.html", "variant-b.html", "variant-c.html"]
PAGES = ["index.html"] + VARIANTS
MANIFEST = ".design-variants.json"


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def links(html):
    return re.findall(r'(?:href|src)="([^"]*)"', html)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "out")

    def path(self, *names):
        return os.path.join(self.tmp, *names)

    def run_bin(self, *args):
        p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, cwd=self.tmp)
        return p.returncode, p.stdout, p.stderr

    def init(self, *extra, name="Login", out=None):
        code, stdout, err = self.run_bin("init", "--name", name, "--out", out or self.out, *extra)
        self.assertEqual((code, err), (0, ""), stdout)
        return stdout

    def clean(self):
        return self.run_bin("clean", "--out", self.out)

    def page(self, name):
        return read(os.path.join(self.out, name))

    def assert_refused(self, result):
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("design-variants: "), err)


class InitTest(Base):
    def test_help_exits_zero(self):
        for args in (("--help",), ("init", "--help"), ("clean", "--help")):
            code, out, err = self.run_bin(*args)
            self.assertEqual((code, err), (0, ""), args)
            self.assertIn("design-variants", out)

    def test_writes_the_four_pages_and_a_manifest(self):
        out = self.init()
        self.assertEqual(sorted(os.listdir(self.out)), sorted(PAGES + [MANIFEST]))
        self.assertIn(os.path.join(self.out, "index.html"), out)
        self.assertEqual(sorted(json.loads(self.page(MANIFEST))["files"]), sorted(PAGES))

    def test_takes_an_existing_empty_folder(self):
        os.mkdir(self.out)
        self.init()
        self.assertEqual(len(os.listdir(self.out)), 5)

    def test_index_links_and_frames_the_three_variants(self):
        self.init()
        index = self.page("index.html")
        for name in VARIANTS:
            self.assertIn('href="%s"' % name, index)
            self.assertIn('src="%s"' % name, index)
        self.assertEqual(sorted(set(links(index))), VARIANTS)
        self.assertEqual(re.findall(r'<iframe [^>]*sandbox="([^"]*)"', index), ["allow-same-origin"] * 3)

    def test_no_page_loads_anything_from_outside_or_runs_a_script(self):
        self.init()
        for name in PAGES:
            html = self.page(name)
            for bad in ("http:", "https:", "<script", "@import", "url("):
                self.assertNotIn(bad, html, name)
            self.assertTrue(html.startswith("<!doctype html>"), name)

    def test_screen_name_is_escaped(self):
        self.init(name='<script>alert("x")</script>')
        for name in PAGES:
            self.assertNotIn("<script", self.page(name), name)
            self.assertIn("&lt;script&gt;", self.page(name), name)

    def test_bad_name_is_refused(self):
        for name in ("", "   ", "a\nb", "x" * 81):
            self.assert_refused(self.run_bin("init", "--name", name, "--out", self.out))
            self.assertFalse(os.path.exists(self.out), ascii(name))

    def test_longest_name_is_taken(self):
        self.init(name="x" * 80)
        self.assertIn("x" * 80, self.page("index.html"))

    def test_folder_with_other_files_is_refused_and_untouched(self):
        for other in ("index.html", ".hidden"):
            shutil.rmtree(self.out, ignore_errors=True)
            os.mkdir(self.out)
            write(os.path.join(self.out, other), "mine")
            self.assert_refused(self.run_bin("init", "--name", "Login", "--out", self.out))
            self.assertEqual(os.listdir(self.out), [other])
            self.assertEqual(self.page(other), "mine")

    def test_second_init_is_refused(self):
        self.init()
        write(os.path.join(self.out, "variant-a.html"), "filled")
        self.assert_refused(self.run_bin("init", "--name", "Login", "--out", self.out))
        self.assertEqual(self.page("variant-a.html"), "filled")

    def test_file_or_link_as_out_is_refused(self):
        write(self.path("file"), "mine")
        os.mkdir(self.path("empty"))
        os.symlink(self.path("empty"), self.path("link"))
        for out in (self.path("file"), self.path("link"), self.path("link") + os.sep, ""):
            self.assert_refused(self.run_bin("init", "--name", "Login", "--out", out))
        self.assertEqual(read(self.path("file")), "mine")
        self.assertEqual(os.listdir(self.path("empty")), [])


class TokensTest(Base):
    def stylesheet_links(self):
        found = []
        for name in VARIANTS:
            hrefs = re.findall(r'<link rel="stylesheet" href="([^"]*)">', self.page(name))
            found.append(hrefs)
        return found

    def test_each_stub_links_tokens_css_of_the_current_folder(self):
        write(self.path("tokens.css"), ":root {}\n")
        out = self.init()
        self.assertEqual(self.stylesheet_links(), [["../tokens.css"]] * 3)
        self.assertIn(self.path("tokens.css"), out)
        self.assertEqual(read(self.path("tokens.css")), ":root {}\n")

    def test_without_tokens_css_there_is_no_link(self):
        out = self.init()
        self.assertEqual(self.stylesheet_links(), [[]] * 3)
        self.assertIn("no tokens.css", out)

    def test_tokens_option_gives_a_relative_encoded_link(self):
        os.mkdir(self.path('my "design"'))
        write(self.path('my "design"', "tokens.css"), ":root {}\n")
        self.init("--tokens", self.path('my "design"', "tokens.css"), out=self.path("deep", "out"))
        self.out = self.path("deep", "out")
        self.assertEqual(self.stylesheet_links(), [["../../my%20%22design%22/tokens.css"]] * 3)

    def test_missing_or_linked_tokens_option_is_refused(self):
        write(self.path("real.css"), ":root {}\n")
        os.symlink(self.path("real.css"), self.path("link.css"))
        for tokens in (self.path("none.css"), self.path("link.css"), self.tmp):
            self.assert_refused(self.run_bin("init", "--name", "Login", "--out", self.out, "--tokens", tokens))
            self.assertFalse(os.path.exists(self.out), tokens)

    def test_linked_default_tokens_css_is_not_linked(self):
        write(self.path("real.css"), ":root {}\n")
        os.symlink(self.path("real.css"), self.path("tokens.css"))
        out = self.init()
        self.assertEqual(self.stylesheet_links(), [[]] * 3)
        self.assertIn("no tokens.css", out)


class CleanTest(Base):
    def test_deletes_only_what_init_wrote(self):
        self.init()
        write(os.path.join(self.out, "variant-a.html"), "filled by the skill")
        write(os.path.join(self.out, "notes.txt"), "mine")
        os.mkdir(os.path.join(self.out, "sub"))
        code, out, err = self.clean()
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(sorted(os.listdir(self.out)), ["notes.txt", "sub"])

    def test_a_deleted_page_is_not_an_error(self):
        self.init()
        os.remove(os.path.join(self.out, "variant-b.html"))
        self.assertEqual(self.clean()[0], 0)
        self.assertEqual(os.listdir(self.out), [])
        self.init()

    def test_without_a_manifest_nothing_is_deleted(self):
        os.mkdir(self.out)
        write(os.path.join(self.out, "index.html"), "mine")
        self.assert_refused(self.clean())
        self.assertEqual(self.page("index.html"), "mine")

    def test_missing_folder_is_refused_and_not_created(self):
        self.assert_refused(self.clean())
        self.assertFalse(os.path.exists(self.out))

    def test_a_manifest_naming_other_files_deletes_nothing(self):
        write(self.path("outside.txt"), "mine")
        for files in (["index.html", "notes.txt"], ["../outside.txt"], [self.path("outside.txt")], "index.html",
                      [["index.html"]], None):
            shutil.rmtree(self.out, ignore_errors=True)
            self.init()
            write(os.path.join(self.out, "notes.txt"), "mine")
            write(os.path.join(self.out, MANIFEST), json.dumps({"version": 1, "files": files}))
            before = sorted(os.listdir(self.out))
            self.assert_refused(self.clean())
            self.assertEqual(sorted(os.listdir(self.out)), before, files)
            self.assertEqual(read(self.path("outside.txt")), "mine")

    def test_a_broken_manifest_deletes_nothing(self):
        oversized = json.dumps({"version": 1, "files": PAGES}) + " " * 100000  # valid JSON: only the size is wrong
        for text in ("not json", "[]", "[" * 4000, oversized):
            shutil.rmtree(self.out, ignore_errors=True)
            self.init()
            write(os.path.join(self.out, MANIFEST), text)
            self.assert_refused(self.clean())
            self.assertEqual(len(os.listdir(self.out)), 5, text[:10])

    def test_a_linked_page_stops_clean_before_it_deletes(self):
        self.init()
        write(self.path("outside.txt"), "mine")
        os.remove(os.path.join(self.out, "variant-c.html"))
        os.symlink(self.path("outside.txt"), os.path.join(self.out, "variant-c.html"))
        self.assert_refused(self.clean())
        self.assertEqual(len(os.listdir(self.out)), 5)
        self.assertEqual(read(self.path("outside.txt")), "mine")

    def test_linked_manifest_or_folder_is_refused(self):
        self.init()
        os.rename(self.out, self.path("real"))
        os.symlink(self.path("real"), self.out)
        self.assert_refused(self.clean())
        self.assertEqual(len(os.listdir(self.path("real"))), 5)
        os.remove(self.out)
        os.rename(self.path("real"), self.out)
        os.rename(os.path.join(self.out, MANIFEST), self.path("kept.json"))
        os.symlink(self.path("kept.json"), os.path.join(self.out, MANIFEST))
        self.assert_refused(self.clean())
        self.assertEqual(len(os.listdir(self.out)), 5)


class KeepTest(Base):
    def keep(self, letter):
        return self.run_bin("clean", "--out", self.out, "--keep", letter)

    def filled(self):
        self.init()
        for letter in "abc":
            write(os.path.join(self.out, "variant-%s.html" % letter), "filled " + letter)

    def test_keep_copies_the_pick_to_chosen_and_deletes_the_rest(self):
        for letter in "abc":
            shutil.rmtree(self.out, ignore_errors=True)
            self.filled()
            code, out, err = self.keep(letter)
            self.assertEqual((code, err), (0, ""), out)
            self.assertEqual(os.listdir(self.out), ["chosen.html"])
            self.assertEqual(self.page("chosen.html"), "filled " + letter)

    def test_bad_letter_is_refused_and_deletes_nothing(self):
        self.filled()
        for letter in ("d", "A", "", "ab", "../x"):
            result = self.keep(letter)
            self.assert_refused(result)
            self.assertIn("--keep takes a, b or c", result[2])
            self.assertEqual(len(os.listdir(self.out)), 5, letter)

    def test_an_existing_chosen_file_is_refused(self):
        self.filled()
        write(os.path.join(self.out, "chosen.html"), "mine")
        result = self.keep("a")
        self.assert_refused(result)
        self.assertIn("chosen.html", result[2])
        self.assertIn("nothing deleted", result[2])
        self.assertEqual(self.page("chosen.html"), "mine")
        self.assertEqual(len(os.listdir(self.out)), 6)

    def test_a_missing_or_linked_pick_is_refused_and_deletes_nothing(self):
        self.filled()
        os.remove(os.path.join(self.out, "variant-b.html"))
        result = self.keep("b")
        self.assert_refused(result)
        self.assertIn("variant-b.html", result[2])
        self.assertEqual(len(os.listdir(self.out)), 4)
        write(self.path("outside.txt"), "mine")
        os.symlink(self.path("outside.txt"), os.path.join(self.out, "variant-b.html"))
        self.assert_refused(self.keep("b"))
        self.assertEqual(len(os.listdir(self.out)), 5)
        self.assertEqual(read(self.path("outside.txt")), "mine")

    def test_a_pick_that_cannot_be_read_deletes_nothing_and_says_so(self):
        self.filled()
        with open(os.path.join(self.out, "variant-c.html"), "wb") as fh:
            fh.write(b"\xff\xfe not utf-8")
        result = self.keep("c")
        self.assert_refused(result)
        self.assertIn("cannot keep", result[2])
        self.assertIn("nothing deleted", result[2])
        self.assertEqual(len(os.listdir(self.out)), 5)
        with open(os.path.join(self.out, "variant-c.html"), "wb") as fh:
            fh.write(b"x" * ((1 << 20) + 1))
        result = self.keep("c")
        self.assertIn("cannot keep", result[2])
        self.assertEqual(len(os.listdir(self.out)), 5)

    def test_without_keep_everything_still_goes(self):
        self.filled()
        self.assertEqual(self.clean()[0], 0)
        self.assertEqual(os.listdir(self.out), [])


class SkillTest(unittest.TestCase):
    def parts(self):
        m = re.match(r"---\n(.*?)\n---\n(.*)", read(SKILL), re.S)
        self.assertTrue(m, "no frontmatter")
        return m.group(1).split("\n"), m.group(2)

    def steps(self):
        return re.split(r"(?m)^(?=\d+\. )", self.parts()[1].split("## Steps", 1)[1])[1:]

    def step(self, needle):
        found = [i for i, text in enumerate(self.steps()) if needle in text]
        self.assertEqual(len(found), 1, needle)
        return found[0]

    def test_only_the_user_starts_it(self):
        self.assertIn("disable-model-invocation: true", self.parts()[0])
        self.assertIn("name: ui-variants", self.parts()[0])

    def test_does_not_pre_approve_writes_or_deletes(self):
        allowed = [line for line in self.parts()[0] if line.startswith("allowed-tools:")]
        self.assertEqual(allowed, ["allowed-tools: Read Glob AskUserQuestion"])  # exact: a bare Bash allows all

    def test_every_step_has_its_own_done_when(self):
        for text in self.steps():
            self.assertEqual(text.count("Done when"), 1, text)

    def test_scaffolds_fills_asks_records_then_cleans(self):
        order = [self.step(needle) for needle in (
            "design-variants init", "structurally different", "AskUserQuestion",
            "util-state add --kind decision", "design-variants clean")]
        self.assertEqual(order, sorted(set(order)))

    def test_a_quote_never_reaches_a_command(self):
        steps = self.steps()
        paths = self.step("path that holds `'`")
        self.assertLess(paths, self.step("design-variants init"))
        self.assertIn("do not put it in a command", steps[paths])
        for needle in ("design-variants init", "util-state add --kind decision"):
            self.assertIn("Leave `'` out", steps[self.step(needle)])

    def test_layouts_are_not_colour_swaps_and_stay_static(self):
        body = self.parts()[1]
        self.assertIn("not a colour swap", body)
        self.assertIn("Static HTML only", body)

    def test_the_pick_is_kept_through_the_keep_flag(self):
        self.assertIn("--keep", self.steps()[self.step("design-variants clean")])
        self.assertIn("chosen.html", self.steps()[self.step("AskUserQuestion")])
        self.assertIn("none", self.steps()[self.step("design-variants clean")])

    def test_ends_with_the_status_words(self):
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, self.steps()[-1])


if __name__ == "__main__":
    unittest.main()
