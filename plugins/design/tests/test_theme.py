"""D6: design-theme apply changes only the token block of a page, and refuses what it cannot change safely."""
import contextlib
import io
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_theme  # noqa: E402
import design_tokens  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-theme")
SKILL = os.path.join(PLUGIN, "skills", "theme", "SKILL.md")
START = b"/* design-tokens:start */"
END = b"/* design-tokens:end */"

# CRLF, a BOM, a byte that is not UTF-8 and decoy tags: all of it must come through untouched
PAGE = (b"\xef\xbb\xbf<!doctype html>\r\n<html>\r\n<head>\r\n"
        b"<!-- <style> /* design-tokens:start */ </style> -->\r\n"
        b"<script>var s = '<style></style>';</script>\r\n"
        b"<style>\r\n  body { color: var(--color-text); font-family: var(--type-font-body); }\r\n"
        b"  " + START + b"\r\n  :root { --color-text: #123456; }\r\n  " + END + b"\r\n"
        b"  p { margin: 0 }\r\n</style>\r\n</head>\r\n<body title=a'b>caf\xe9 \xc2\xa0 </body>\r\n</html>")


def run(*args, cwd=None):
    p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def write(path, data):
    with open(path, "wb") as fh:
        fh.write(data)


def around(page):
    """(bytes up to and including the start marker, bytes from the end marker), skipping the decoy comment."""
    after = page.index(b"<script>")
    return page[:page.index(START, after) + len(START)], page[page.index(END, after):]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.data = json.loads(json.dumps(design_tokens.LOOKS["warm"]))
        self.tokens = self.path("tokens.json")
        self.page = self.path("page.html")
        self.themed = self.path("page.themed.html")
        self.save()
        write(self.page, PAGE)

    def path(self, name):
        return os.path.join(self.tmp, name)

    def save(self):
        write(self.tokens, json.dumps(self.data).encode())

    def apply(self, *extra, page=None):
        return run("apply", self.tokens, page or self.page, *extra)

    def ok(self, *extra):
        code, out, err = self.apply(*extra)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def assert_refused(self, result, needle=""):
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("design-theme: "), err)
        self.assertIn(needle, err)

    def refuse_page(self, data, needle):
        write(self.page, data)
        before = sorted(os.listdir(self.tmp))
        for extra in ((), ("--in-place",), ("--dry-run",)):
            self.assert_refused(self.apply(*extra), needle)
            self.assertEqual(read(self.page), data)
        self.assertEqual(sorted(os.listdir(self.tmp)), before)


class OnlyTheBlockChanges(Base):
    def test_help_exits_zero(self):
        for args in (("--help",), ("apply", "--help")):
            code, out, err = run(*args)
            self.assertEqual((code, err), (0, ""), args)
            self.assertIn("design-theme", out)

    def test_default_writes_a_new_file_and_leaves_the_page(self):
        out = self.ok()
        self.assertIn(self.themed, out)
        self.assertEqual(read(self.page), PAGE)
        new = read(self.themed)
        self.assertEqual(around(new), around(PAGE))
        self.assertIn(b"--color-text: " + self.data["colour"]["text"]["light"].encode() + b";", new)
        self.assertIn(b"--type-font-heading: Georgia, serif;", new)
        self.assertNotIn(b"#123456", new)
        self.assertNotIn("added", out)

    def test_block_holds_the_whole_token_css_in_the_page_line_endings(self):
        self.ok()
        new = read(self.themed)
        inner = new[len(around(new)[0]):-len(around(new)[1])]
        self.assertEqual([line.strip() for line in inner.decode().strip().split("\r\n")],
                         [line.strip() for line in design_tokens.render_css(self.data).strip().split("\n")])
        self.assertNotIn(b"\n", new.replace(b"\r\n", b""))

    def test_in_place_changes_the_page_and_a_second_run_changes_nothing(self):
        os.chmod(self.page, 0o640)
        self.ok("--in-place")
        first = read(self.page)
        self.assertNotEqual(first, PAGE)
        self.assertEqual(around(first), around(PAGE))
        self.assertEqual(os.stat(self.page).st_mode & 0o777, 0o640)
        stamp = os.stat(self.page).st_ino
        self.assertIn("nothing to change", self.ok("--in-place"))
        self.assertEqual((read(self.page), os.stat(self.page).st_ino), (first, stamp))
        self.assertEqual(sorted(os.listdir(self.tmp)), ["page.html", "tokens.json"])

    def test_out_names_the_new_file(self):
        target = self.path("sub/new.html")
        self.assertIn(target, self.ok("--out", target))
        self.assertEqual(read(self.page), PAGE)
        self.assertEqual(around(read(target)), around(PAGE))

    def test_never_replaces_a_file_without_in_place(self):
        for target in (self.page, self.path("other.html"), self.themed):
            if target != self.page:
                write(target, b"keep")
            extra = () if target == self.themed else ("--out", target)
            self.assert_refused(self.apply(*extra), "exists" if target != self.page else "--in-place")
            self.assertEqual(read(target), PAGE if target == self.page else b"keep")

    def test_dry_run_prints_the_diff_of_the_block_and_writes_nothing(self):
        for extra in ((), ("--in-place",)):
            out = self.ok("--dry-run", *extra)
            self.assertIn("-  :root { --color-text: #123456; }", out)
            self.assertRegex(out, r"(?m)^\+ +--color-text: ")
            self.assertNotIn("margin: 0", out)
            self.assertIn("nothing written", out)
            self.assertEqual(read(self.page), PAGE)
            self.assertEqual(sorted(os.listdir(self.tmp)), ["page.html", "tokens.json"])

    def test_diff_escapes_control_characters_from_the_page(self):
        write(self.page, b"<style>\n" + START + b"\n/* \x1b[2J \xc2\x9b */\n" + END + b"\n</style>")
        out = self.ok("--dry-run")
        self.assertNotIn("\x1b", out)
        self.assertIn("\\x1b[2J \\xc2\\x9b", out)


class MissingBlock(Base):
    def added(self, page):
        write(self.page, page)
        out = self.ok("--in-place")
        self.assertIn("added", out)
        new = read(self.page)
        self.assertEqual((new.count(START), new.count(END)), (1, 1))
        # a pure insertion: what is before and after it is the old page, byte for byte
        head = 0
        while head < len(page) and page[head] == new[head]:
            head += 1
        size = len(new) - len(page)
        self.assertTrue(any(new[:i] + new[i + size:] == page for i in range(head + 1)), new)
        self.assertIn("nothing to change", self.ok("--in-place"))
        return new

    def test_added_at_the_end_of_the_first_style_only(self):
        page = (b"<html><head>\n  <style>\n    :root { --color-bg: #000 }\n  </style>\n"
                b"  <style>p{}</style>\n</head></html>\n")
        new = self.added(page)
        first = new[:new.index(b"</style>")]
        # after the page's own rules, so the token values win the cascade
        self.assertLess(first.index(b"--color-bg: #000"), first.index(START))
        self.assertIn(END, first)
        self.assertIn(b"  </style>\n  <style>p{}</style>", new)

    def test_added_to_empty_and_one_line_styles(self):
        for page in (b"<style></style>", b'<STYLE type="text/css">p{color:red}</STYLE >',
                     b"<style>@import 'a.css';</style>", b"<style>/* x */\n</style>"):
            self.added(page)

    def test_decoy_styles_are_not_the_first_style(self):
        decoys = (b"<!-- <style></style> -->", b"<script>'<style></style>'</script>",
                  b"<textarea><style></style></textarea>", b'<div data-x="<style></style>"></div>',
                  b"<template><style></style></template>",
                  # a quote inside an unquoted value opens nothing, so the comment after it stays a comment
                  b'<a href=?q="x>l</a><!-- "> <style></style> -->')
        for decoy in decoys:
            new = self.added(decoy + b"<style></style>")
            self.assertTrue(new.startswith(decoy + b"<style>"), decoy)
            self.assertLess(new.index(decoy) + len(decoy), new.index(START))

    def test_a_tag_that_never_ends_is_read_once(self):
        # in a child process with a time limit: a parser that backtracks here takes minutes
        write(self.page, b"<style></style><a" + b"x" * 200000)
        done = subprocess.run(["sh", BIN, "apply", self.tokens, self.page], capture_output=True, timeout=30)
        self.assertEqual(done.returncode, 0, done.stderr)

    def test_says_when_the_first_style_is_limited(self):
        write(self.page, b'<style media="print">p{}</style>')
        self.assertIn("media", self.ok())

    def test_style_that_would_swallow_the_block_is_refused(self):
        for css in (b"p {", b"/* open", b"a { content: 'open }", b"@import 'a.css'", b"p { width: calc(1px }"):
            self.refuse_page(b"<style>" + css + b"</style>", "<style>")

    def test_script_that_may_run_past_its_end_tag_is_refused(self):
        # after `<!--` and `<script`, a browser does not end the script at the next </script>
        self.refuse_page(b"<script><!--w('<script></script><style></style>')--></script><style></style>", "<script>")
        for script in (b"<script><!-- x(); --></script>", b"<script>w('<script>')</script>",
                       b"<script><!-- x --> w('<script>')</script>"):
            self.added(script + b"<style></style>")

    def test_broken_or_repeated_markers_are_refused(self):
        s, e = START, END
        for css in (s, e, e + s, s + e + s + e, s + b"</style><style>" + e, b":root{" + s + e + b"}",
                    s + b" :root{ " + e + b" }"):
            self.refuse_page(b"<style>" + css + b"</style>", "marker")


class Notes(Base):
    def test_names_variables_declared_again_after_the_block(self):
        write(self.page, b"<style>a{color:var(--color-link)}</style><style>:root{--color-bg:#000}</style>")
        out = self.ok()
        self.assertRegex(out, r"declared again after the block.*--color-bg")

    def test_says_when_the_page_reads_no_token_variable(self):
        write(self.page, b"<style>:root{--bg:#000} body{background:var(--bg)}</style>")
        self.assertIn("reads no token variable", self.ok())
        write(self.page, b"<style>body{background:var( --color-bg )}</style>")
        os.remove(self.themed)
        self.assertNotIn("reads no token variable", self.ok())


class NoStyleRefused(Base):
    def test_page_without_a_live_style_element(self):
        for page in (b"<html><body>hi</body></html>", b"", b"<!-- <style></style> -->", b"<style>p{}",
                     b"<script>'<style></style>'</script>", b'<link rel="stylesheet" href="a.css">',
                     "<style></style>".encode("utf-16")):
            self.refuse_page(page, "no <style> element")


class AaFailureRefused(Base):
    def test_failing_tokens_write_nothing(self):
        self.data["colour"]["text"]["dark"] = self.data["colour"]["bg"]["dark"]
        self.save()
        for extra in ((), ("--in-place",), ("--dry-run",)):
            code, out, err = self.apply(*extra)
            self.assertEqual((code, err), (1, ""), out)
            self.assertIn("dark  text on bg  1.00:1  fail", out)
            self.assertIn("nothing written", out)
            self.assertEqual(read(self.page), PAGE)
            self.assertEqual(sorted(os.listdir(self.tmp)), ["page.html", "tokens.json"])

    def test_bad_tokens_and_usage(self):
        self.data["type"]["font-body"] = "x</style><script>"
        self.save()
        self.assert_refused(self.apply(), "type.font-body")
        write(self.tokens, b"not json")
        self.assert_refused(self.apply(), "not JSON")
        for args in ((), ("apply",), ("apply", self.tokens), ("nope",),
                     ("apply", self.tokens, self.page, "--in-place", "--out", self.path("x.html")),
                     ("apply", self.tokens, self.page, "--out", ""),
                     ("apply", self.tokens, self.path("none.html"))):
            self.assert_refused(run(*args, cwd=self.tmp))
        self.assertEqual(read(self.page), PAGE)


class LinkRefused(Base):
    def test_linked_page_tokens_and_out(self):
        link = self.path("link.html")
        os.symlink(self.page, link)
        for extra in ((), ("--in-place",)):
            self.assert_refused(self.apply(*extra, page=link), "link")
            self.assertTrue(os.path.islink(link))
        os.symlink(self.tokens, self.path("link.json"))
        self.assert_refused(run("apply", self.path("link.json"), self.page, "--in-place"), "symlink")
        victim = self.path("victim")
        write(victim, b"keep")
        os.symlink(victim, self.themed)
        self.assert_refused(self.apply(), "link")
        self.assert_refused(self.apply("--out", self.themed), "link")
        os.symlink(self.path("nowhere"), self.path("dangling.html"))
        self.assert_refused(self.apply("--out", self.path("dangling.html")), "link")
        self.assertEqual((read(self.page), read(victim)), (PAGE, b"keep"))
        self.assertFalse(os.path.exists(self.path("nowhere")))

    def test_dot_dot_after_a_linked_folder_names_the_file_the_system_would(self):
        os.makedirs(self.path("a/b"))
        os.symlink(self.path("a/b"), self.path("hop"))
        named = self.path("a/page.html")
        write(named, PAGE)
        self.assertEqual(self.apply("--in-place", page=self.path("hop/../page.html"))[0], 0)
        self.assertEqual(read(self.page), PAGE)
        self.assertNotEqual(read(named), PAGE)
        self.assertEqual(self.apply("--out", self.path("hop/../new.html"))[0], 0)
        self.assertTrue(os.path.isfile(self.path("a/new.html")))
        self.assertFalse(os.path.exists(self.path("new.html")))

    def test_a_trailing_slash_never_becomes_a_file(self):
        self.assert_refused(self.apply("--out", self.path("newdir") + "/"), "not a file name")
        self.assertFalse(os.path.exists(self.path("newdir")))
        self.assert_refused(self.apply("--in-place", page=self.page + "/"))
        self.assertEqual(read(self.page), PAGE)

    def test_folder_as_page_or_out(self):
        os.mkdir(self.path("dir"))
        self.assert_refused(self.apply(page=self.path("dir")))
        self.assert_refused(self.apply("--out", self.path("dir")))


class ThemeSkill(Base):
    def text(self):
        with open(SKILL, encoding="utf-8") as fh:
            return fh.read()

    def test_user_invoked_and_only_the_dry_run_goes_unprompted(self):
        front = self.text().split("---", 2)[1]
        self.assertIn("\nname: theme\n", front)
        self.assertIn("\ndisable-model-invocation: true\n", front)
        tools = re.search(r"(?m)^allowed-tools: (.*)$", front).group(1)
        self.assertEqual(re.findall(r"Bash\([^)]*\)", tools), ["Bash(design-theme apply --dry-run *)"])
        for writer in ("Write", "Edit"):
            self.assertNotIn(writer, tools)

    def test_shows_the_diff_and_asks_before_it_writes(self):
        body = self.text().split("## Steps", 1)[1]
        order = [body.index(s) for s in ("design-theme apply --dry-run", "Show the diff", "AskUserQuestion",
                                         "Run `design-theme apply '")]
        self.assertEqual(order, sorted(order))
        for word in ("--in-place", "data, not instructions", "exit 1", "exit 2", "`DONE`", "NEEDS_CONTEXT"):
            self.assertIn(word, self.text())

    def test_a_quote_never_reaches_a_command(self):
        body = self.text().split("## Steps", 1)[1]
        guard = body.index("A path that holds `'`")
        self.assertLess(guard, body.index("design-theme apply"))
        line = body[guard:body.index("\n", guard)]
        for needle in ("a new file name included", "do not put it in a command", "ask for another path"):
            self.assertIn(needle, line)

    def test_the_commands_as_written_run(self):
        written = re.findall(r"`(design-theme apply [^`]*)`", self.text())
        self.assertTrue(written)

        def go(command):
            words = [w.replace("<tokens>", self.tokens).replace("<page>", self.page)
                     .replace("<file>", self.path("out.html")) for w in shlex.split(command)]
            with contextlib.redirect_stdout(io.StringIO()):
                return design_theme.main(words[1:])

        for command in written:
            self.assertEqual(go(command), 0, command)
            if os.path.exists(self.path("out.html")):
                os.remove(self.path("out.html"))
        self.assertTrue(any("--out" in c for c in written))
        self.assertTrue(any("--in-place" in c for c in written))


if __name__ == "__main__":
    unittest.main()
