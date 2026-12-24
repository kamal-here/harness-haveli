"""design-tokens: init writes a light and dark token file and CSS, check gates AA, links and unsafe values are refused."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_contrast  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-tokens")
SKILL = os.path.join(PLUGIN, "skills", "design-tokens", "SKILL.md")
LOOKS = ("neutral", "warm", "cool")


def run(*args, cwd=None):
    p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def block(css, opening):
    """The declarations of the first rule that starts with `opening`."""
    start = css.index(opening) + len(opening)
    return css[start:css.index("}", start)]


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "out")

    def path(self, name):
        return os.path.join(self.tmp, name)

    def init(self, *extra):
        code, out, err = run("init", "--out", self.out, *extra)
        self.assertEqual((code, err), (0, ""), out)
        return out

    def tokens(self, folder=None):
        return json.loads(read(os.path.join(folder or self.out, "tokens.json")))

    def css(self):
        return read(os.path.join(self.out, "tokens.css"))

    def from_css(self, text):
        write(self.path("in.css"), text)
        return run("init", "--out", self.out, "--from-css", self.path("in.css"))

    def assert_one_line_error(self, result):
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("design-tokens: "), err)


class InitTest(Base):
    def test_help_exits_zero(self):
        for args in (("--help",), ("init", "--help"), ("check", "--help")):
            code, out, err = run(*args)
            self.assertEqual((code, err), (0, ""), args)
            self.assertIn("design-tokens", out)

    def test_writes_both_files_and_nothing_else(self):
        out = self.init()
        self.assertEqual(sorted(os.listdir(self.out)), ["tokens.css", "tokens.json"])
        self.assertIn("tokens.json", out)
        self.assertIn("tokens.css", out)

    def test_every_colour_has_light_and_dark(self):
        self.init()
        data = self.tokens()
        self.assertEqual(data["version"], 1)
        for group in ("colour", "type", "space", "radius"):
            self.assertTrue(data[group], group)
        for name, pair in data["colour"].items():
            self.assertEqual(sorted(pair), ["dark", "light"], name)
        self.assertNotEqual(data["colour"]["bg"]["light"], data["colour"]["bg"]["dark"])

    def test_every_look_passes_aa_in_both_modes(self):
        seen = []
        for look in LOOKS:
            self.init("--look", look)
            colour = self.tokens()["colour"]
            seen.append(json.dumps(colour, sort_keys=True))
            pairs = [(t, b) for t in ("text", "text-muted", "link") for b in ("bg", "surface")]
            pairs.append(("on-accent", "accent"))
            for mode in ("light", "dark"):
                for fg, bg in pairs:
                    ratio = design_contrast.contrast_ratio(design_contrast.parse_colour(colour[fg][mode]),
                                                           design_contrast.parse_colour(colour[bg][mode]))
                    self.assertGreaterEqual(ratio, 4.5, (look, mode, fg, bg))
            code, out, _ = run("check", os.path.join(self.out, "tokens.json"))
            self.assertEqual(code, 0, out)
        self.assertEqual(len(set(seen)), len(LOOKS))

    def test_default_look_is_neutral(self):
        self.init()
        default = self.tokens()
        self.init("--look", "neutral")
        self.assertEqual(self.tokens(), default)

    def test_css_has_root_media_and_theme_overrides(self):
        self.init()
        data, css = self.tokens(), self.css()
        light = block(css, ":root {")
        media = css[css.index("@media (prefers-color-scheme: dark) {"):]
        dark = block(media, ":root {")
        theme_light = block(css, ':root[data-theme="light"] {')
        theme_dark = block(css, ':root[data-theme="dark"] {')
        for name, pair in data["colour"].items():
            for text, mode in ((light, "light"), (theme_light, "light"), (dark, "dark"), (theme_dark, "dark")):
                self.assertIn("--color-%s: %s;" % (name, pair[mode]), text)
        for group in ("type", "space", "radius"):
            for name, value in data[group].items():
                self.assertIn("--%s-%s: %s;" % (group, name, value), light)
        self.assertGreater(css.index(':root[data-theme="light"]'), css.index("@media"))
        for banned in ("url(", "@import", "http"):
            self.assertNotIn(banned, css)

    def test_replaces_old_files_and_says_so(self):
        self.assertNotIn("replaced", self.init("--look", "warm"))
        warm = self.tokens()
        self.assertIn("replaced", self.init("--look", "cool"))
        self.assertNotEqual(self.tokens(), warm)
        self.assertEqual(sorted(os.listdir(self.out)), ["tokens.css", "tokens.json"])

    def test_bad_usage(self):
        for args in ((), ("init",), ("check",), ("nope",), ("init", "--out", self.out, "--look", "loud"),
                     ("init", "--out", "")):
            self.assert_one_line_error(run(*args, cwd=self.tmp))
        self.assertEqual(os.listdir(self.tmp), [])


class OutputSafetyTest(Base):
    def test_linked_target_is_refused_and_nothing_is_written(self):
        for name, other in (("tokens.json", "tokens.css"), ("tokens.css", "tokens.json")):
            shutil.rmtree(self.out, ignore_errors=True)
            os.mkdir(self.out)
            victim = self.path("victim")
            write(victim, "keep")
            os.symlink(victim, os.path.join(self.out, name))
            self.assert_one_line_error(run("init", "--out", self.out))
            self.assertEqual(read(victim), "keep")
            self.assertFalse(os.path.exists(os.path.join(self.out, other)), name)
            self.assertEqual(os.listdir(self.out), [name])

    def test_target_that_is_a_folder_is_refused(self):
        os.makedirs(os.path.join(self.out, "tokens.css"))
        self.assert_one_line_error(run("init", "--out", self.out))
        self.assertEqual(os.listdir(self.out), ["tokens.css"])

    def test_out_that_is_a_file(self):
        write(self.out, "keep")
        self.assert_one_line_error(run("init", "--out", self.out))
        self.assertEqual(read(self.out), "keep")


class FromCssTest(Base):
    PROJECT = """
    /* a { comment: with braces } */
    :root {
      --color-bg: #fefefe;
      --foreground: #101010;
      --brand: #abc;
      --space-md: 12px;
      --radius: 6px;
      --font-body: "Segoe UI", sans-serif;
    }
    @media (prefers-color-scheme: dark) {
      :root { --color-bg: #050505; --foreground: #eeeeee; }
    }
    .card { --color-bg: #ff0000; }
    @media print { :root { --color-bg: #00ff00; } }
    """

    def test_reads_variables_as_the_starting_point(self):
        code, out, err = self.from_css(self.PROJECT)
        self.assertEqual((code, err), (0, ""), out)
        data = self.tokens()
        self.assertEqual(data["colour"]["bg"], {"light": "#fefefe", "dark": "#050505"})
        self.assertEqual(data["colour"]["text"], {"light": "#101010", "dark": "#eeeeee"})
        self.assertEqual(data["colour"]["brand"], {"light": "#abc", "dark": "#abc"})
        self.assertEqual(data["space"]["md"], "12px")
        self.assertEqual(data["radius"]["md"], "6px")
        self.assertEqual(data["type"]["font-body"], '"Segoe UI", sans-serif')

    def test_source_is_not_changed(self):
        write(self.path("in.css"), self.PROJECT)
        before = (read(self.path("in.css")), os.stat(self.path("in.css")).st_mtime_ns)
        self.init("--from-css", self.path("in.css"))
        self.assertEqual((read(self.path("in.css")), os.stat(self.path("in.css")).st_mtime_ns), before)
        self.assertEqual(sorted(os.listdir(self.tmp)), ["in.css", "out"])

    def test_root_wins_over_theme_selectors(self):
        code, _, err = self.from_css(
            ':root { --color-bg: #fefefe; }\n'
            ':root[data-theme="light"] { --color-bg: #000000; }\n'
            '.dark { --color-bg: #020202; --color-text: #fafafa; }\n')
        self.assertEqual((code, err), (0, ""))
        colour = self.tokens()["colour"]
        self.assertEqual(colour["bg"], {"light": "#fefefe", "dark": "#020202"})
        self.assertEqual(colour["text"]["dark"], "#fafafa")

    def test_escapes_in_selectors_do_not_hide_later_rules(self):
        for escaped in (r".a\:b-\[\'\']", r'.a\"', r".a\{b", r".a\}b"):
            code, out, err = self.from_css(
                ':root{--color-bg:#fefefe}%s{x:y}:root{--color-text:#010101}.dark{--color-bg:#020202}' % escaped)
            self.assertEqual((code, err), (0, ""), (escaped, out))
            colour = self.tokens()["colour"]
            self.assertEqual(colour["text"]["light"], "#010101", escaped)
            self.assertEqual(colour["bg"], {"light": "#fefefe", "dark": "#020202"}, escaped)

    def test_own_output_reads_back_the_same(self):
        self.init("--look", "warm")
        again = self.path("again")
        code, out, err = run("init", "--out", again, "--from-css", os.path.join(self.out, "tokens.css"))
        self.assertEqual((code, err), (0, ""), out)
        self.assertEqual(self.tokens(again), self.tokens())
        self.assertNotIn("skipped", out)

    def test_unsafe_and_unreadable_values_are_skipped_and_named(self):
        code, out, err = self.from_css(
            ':root {\n'
            '  --font-a: url(https://example.com/x);\n'
            '  --font-b: URL (x);\n'
            '  --space-d: 1px <b> display;\n'
            '  --font-c: "open;\n'  # an unterminated string runs into the "}", so it comes last
            '}\n'
            ':root { --font-e: </style>; --color-f: var(--other); --color-g: rgb(0 0 0); --radius-h: a\\62; }\n')
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("skipped (not a hex colour or plain value): --font-a, --font-b, --space-d, --font-c, "
                      "--font-e, --color-f, --color-g, --radius-h\n", out)
        data, css = self.tokens(), self.css()
        self.init()
        self.assertEqual((data, css), (self.tokens(), self.css()))  # nothing from the file got in

    def test_pair_under_aa_is_refused_and_nothing_is_written(self):
        code, out, err = self.from_css(":root { --color-text: #777777; --color-bg: #ffffff; }")
        self.assertEqual(code, 1, err)
        self.assertIn("light  text on bg  4.47:1  fail", out)
        self.assertIn("nothing written", out)
        self.assertFalse(os.path.exists(self.out))

    def test_source_that_init_would_replace_is_refused(self):
        os.mkdir(self.out)
        source = ":root { --color-bg: #fefefe; }\n.card { padding: 1px; }\n"
        for name in ("tokens.css", "tokens.json"):
            path = os.path.join(self.out, name)
            write(path, source)
            for out in (self.out, os.path.join(self.out, "new", "..")):
                self.assert_one_line_error(run("init", "--out", out, "--from-css", path))
                self.assertEqual(read(path), source)
                self.assertEqual(os.listdir(self.out), [name])
            os.remove(path)

    def test_missing_or_linked_source(self):
        self.assert_one_line_error(run("init", "--out", self.out, "--from-css", self.path("none.css")))
        write(self.path("real.css"), ":root {}")
        os.symlink(self.path("real.css"), self.path("link.css"))
        self.assert_one_line_error(run("init", "--out", self.out, "--from-css", self.path("link.css")))
        self.assertFalse(os.path.exists(self.out))

    def test_broken_css_does_not_crash(self):
        for text in ("}}}{{{", ":root {", "/* open", ':root { --a: "', "{" * 5000):
            code, out, err = self.from_css(text)
            self.assertEqual((code, err), (0, ""), (text[:20], out))


class CheckTest(Base):
    def setUp(self):
        Base.setUp(self)
        self.init()
        self.file = os.path.join(self.out, "tokens.json")
        self.data = self.tokens()

    def check(self):
        write(self.file, json.dumps(self.data))
        return run("check", self.file)

    def test_pass_lists_pairs_and_unchecked_colours(self):
        code, out, err = self.check()
        self.assertEqual((code, err), (0, ""))
        self.assertIn("light  text on bg", out)
        self.assertIn("dark  on-accent on accent", out)
        self.assertIn("14 pairs, 0 under AA", out)
        self.assertIn("not checked: border", out)

    def test_any_pair_under_aa_exits_one(self):
        cases = (("light", "text", "bg"), ("dark", "text-muted", "surface"), ("dark", "link", "bg"),
                 ("light", "on-accent", "accent"))
        for mode, fg, bg in cases:
            original = self.data["colour"][fg][mode]
            self.data["colour"][fg][mode] = self.data["colour"][bg][mode]
            code, out, _ = self.check()
            self.assertEqual(code, 1, (mode, fg, bg))
            self.assertIn("%s  %s on %s  1.00:1  fail" % (mode, fg, bg), out)
            self.data["colour"][fg][mode] = original

    def test_threshold_is_4_5(self):
        for grey, expected in (("#767676", 0), ("#777777", 1)):
            self.data["colour"] = {"text": {"light": grey, "dark": "#000"}, "bg": {"light": "#fff", "dark": "#fff"}}
            self.assertEqual(self.check()[0], expected, grey)

    def test_added_background_and_text_names_are_checked(self):
        self.data["colour"]["surface-raised"] = {"light": "#000000", "dark": "#ffffff"}
        code, out, _ = self.check()
        self.assertEqual(code, 1)
        self.assertIn("text on surface-raised", out)

    def test_bad_files_exit_two(self):
        good = json.dumps(self.data)

        def broken(change):
            data = json.loads(good)
            change(data)
            return json.dumps(data)

        cases = [
            "not json", "[]", "{}", "[" * 100000,
            broken(lambda d: d.update(version=2)),
            broken(lambda d: d.pop("space")),
            broken(lambda d: d["colour"].pop("text")),
            broken(lambda d: d["colour"].pop("bg")),
            broken(lambda d: d["colour"].pop("accent")),
            broken(lambda d: d["colour"]["text"].pop("dark")),
            broken(lambda d: d["colour"]["text"].update(light="red")),
            broken(lambda d: d["colour"]["text"].update(light="000000")),
            broken(lambda d: d["colour"].update({"Bad Name": {"light": "#000", "dark": "#000"}})),
            broken(lambda d: d["type"].update(body="a; } body {")),
            broken(lambda d: d["radius"].update(md=4)),
        ]
        for text in cases:
            write(self.file, text)
            self.assert_one_line_error(run("check", self.file))

    def test_missing_and_linked_file(self):
        self.assert_one_line_error(run("check", self.path("none.json")))
        os.symlink(self.file, self.path("link.json"))
        self.assert_one_line_error(run("check", self.path("link.json")))

    def test_relative_path(self):
        self.assertEqual(run("check", "tokens.json", cwd=self.out)[0], 0)


class ShippedTextTest(unittest.TestCase):
    def test_skill_is_user_invoked_and_runs_the_script_then_check(self):
        text = read(SKILL)
        front, body = text.split("---", 2)[1:]
        self.assertIn("\ndisable-model-invocation: true\n", front)
        self.assertIn("AskUserQuestion", text)
        self.assertLess(body.index("Run `design-tokens init"), body.index("Run `design-tokens check"))
        for look in LOOKS:
            self.assertIn(look, text)

    def test_format_reference_names_the_keys(self):
        text = read(os.path.join(PLUGIN, "references", "tokens-format.md"))
        for word in ("tokens.json", "tokens.css", "colour", "light", "dark", "radius", "data-theme", "4.5"):
            self.assertIn(word, text)

    def test_safefs_is_vendored(self):
        self.assertIn("safefs", json.loads(read(os.path.join(PLUGIN, "lib", "vendor.json")))["modules"])


if __name__ == "__main__":
    unittest.main()
