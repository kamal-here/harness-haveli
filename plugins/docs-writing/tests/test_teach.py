"""docs-teach: init a teaching workspace, list due reviews, check lessons; quiz.js and style.css are safe."""
import os
import re
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin", "docs-teach")
ASSETS = os.path.join(PLUGIN, "lib", "teach_assets")
NODE = shutil.which("node")

FILES = ("MISSION.md", "RESOURCES.md", "GLOSSARY.md", "NOTES.md", "assets/style.css", "assets/quiz.js")
DIRS = ("lessons", "reference", "learning-records", "assets")

LESSON = """<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>t</title>
<link rel="stylesheet" href="../assets/style.css"></head>
<body><h1>t</h1><p>Claim <a href="https://example.org/doc">source</a>.</p>
<div class="quiz"><script type="application/json">[{"question":"q","answers":["a","b"],"correct":0}]</script></div>
<script src="../assets/quiz.js"></script>
</body></html>
"""


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(*args):
    p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


class Base(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.tmp = os.path.realpath(t.name)
        self.ws = os.path.join(self.tmp, "ws")

    def init(self, topic="Knots"):
        code, out, err = run("init", "--dir", self.ws, "--topic", topic)
        self.assertEqual(code, 0, out + err)
        return out

    def path(self, rel):
        return os.path.join(self.ws, *rel.split("/"))


class Init(Base):
    def test_creates_skeleton(self):
        self.init()
        for rel in FILES:
            self.assertTrue(os.path.isfile(self.path(rel)), rel)
        for rel in DIRS:
            self.assertTrue(os.path.isdir(self.path(rel)), rel)
        mission = read(self.path("MISSION.md"))
        self.assertIn("# Mission: Knots", mission)
        for h in ("## Why", "## Success looks like", "## Limits", "## Out of scope"):
            self.assertIn(h, mission)
        self.assertEqual(read(self.path("assets/quiz.js")), read(os.path.join(ASSETS, "quiz.js")))
        self.assertEqual(read(self.path("assets/style.css")), read(os.path.join(ASSETS, "style.css")))

    def test_never_overwrites(self):
        self.init()
        for rel in FILES:
            write(self.path(rel), "mine " + rel)
        out = self.init("Other topic")
        for rel in FILES:
            self.assertEqual(read(self.path(rel)), "mine " + rel)
        self.assertIn("kept: MISSION.md", out)

    def test_fills_only_what_is_missing(self):
        write(self.path("NOTES.md"), "keep me")
        out = self.init()
        self.assertEqual(read(self.path("NOTES.md")), "keep me")
        self.assertIn("created: MISSION.md", out)
        self.assertIn("kept: NOTES.md", out)

    def test_topic_is_one_line(self):
        self.init("Knots\n## Why\ninjected")
        self.assertEqual(read(self.path("MISSION.md")).count("\n## Why"), 1)

    def test_empty_topic_is_usage_error(self):
        self.assertEqual(run("init", "--dir", self.ws, "--topic", "  ")[0], 2)
        self.assertFalse(os.path.exists(self.ws))

    def test_dir_is_a_file(self):
        write(self.ws, "x")
        self.assertEqual(run("init", "--dir", self.ws, "--topic", "t")[0], 2)

    def test_no_arguments_is_usage_error(self):
        self.assertEqual(run()[0], 2)
        self.assertEqual(run("init", "--dir", self.ws)[0], 2)


@unittest.skipUnless(hasattr(os, "symlink"), "needs symlinks")
class Symlinks(Base):
    def setUp(self):
        super().setUp()
        self.other = os.path.join(self.tmp, "other")
        os.makedirs(self.other)

    def refused(self, *args):
        code, out, err = run(*args)
        self.assertEqual(code, 2, out + err)
        self.assertIn("refused", err)

    def test_symlinked_dir(self):
        os.symlink(self.other, self.ws)
        for d in (self.ws, self.ws + os.sep):
            self.refused("init", "--dir", d, "--topic", "t")
        self.assertEqual(os.listdir(self.other), [])
        for cmd in ("due", "check"):
            self.refused(cmd, "--dir", self.ws)

    def test_symlinked_file_stops_before_any_write(self):
        os.makedirs(self.ws)
        target = os.path.join(self.other, "victim")
        write(target, "safe")
        os.symlink(target, self.path("NOTES.md"))
        self.refused("init", "--dir", self.ws, "--topic", "t")
        self.assertEqual(read(target), "safe")
        self.assertEqual(os.listdir(self.ws), ["NOTES.md"])

    def test_dangling_symlinked_file(self):
        os.makedirs(self.ws)
        target = os.path.join(self.other, "new")
        os.symlink(target, self.path("MISSION.md"))
        self.refused("init", "--dir", self.ws, "--topic", "t")
        self.assertFalse(os.path.exists(target))

    def test_symlinked_subfolder(self):
        os.makedirs(self.ws)
        os.symlink(self.other, self.path("assets"))
        self.refused("init", "--dir", self.ws, "--topic", "t")
        self.assertEqual(os.listdir(self.other), [])

    def test_symlinked_record_and_lesson_are_not_read(self):
        self.init()
        secret = os.path.join(self.other, "secret")
        write(secret, "---\nreview_after: TOPSECRET\n---\n")
        os.symlink(secret, self.path("learning-records/0001-x.md"))
        os.symlink(secret, self.path("lessons/0001-x.html"))
        for cmd in ("due", "check"):
            code, out, err = run(cmd, "--dir", self.ws)
            self.assertEqual(code, 1, out + err)
            self.assertIn("refused", out)
            self.assertNotIn("TOPSECRET", out + err)


class Due(Base):
    def setUp(self):
        super().setUp()
        self.init()

    def record(self, name, head):
        write(self.path("learning-records/" + name), "---\n%s\n---\n# r\n" % head)

    def due(self, today="2026-12-09"):
        return run("due", "--dir", self.ws, "--today", today)

    def test_nothing_due(self):
        code, out, err = self.due()
        self.assertEqual((code, out.strip()), (0, "nothing due"), err)

    def test_today_and_earlier_are_due(self):
        self.record("0001-past.md", "review_after: 2026-12-01\nstatus: active")
        self.record("0002-today.md", "review_after: 2026-12-09")
        self.record("0003-later.md", "review_after: 2026-12-10")
        self.record("0004-none.md", "status: active")
        code, out, err = self.due()
        self.assertEqual(code, 0, err)
        self.assertIn("due: learning-records/0001-past.md (review_after 2026-12-01)", out)
        self.assertIn("0002-today.md", out)
        self.assertNotIn("0003-later", out)
        self.assertNotIn("0004-none", out)

    def test_superseded_skipped(self):
        self.record("0001-a.md", "review_after: 2026-12-01\nstatus: superseded")
        self.record("0002-b.md", "review_after: soon\nstatus: superseded by 0003")
        self.assertEqual(self.due()[:2], (0, "nothing due\n"))

    def test_bad_dates_are_reported(self):
        for i, bad in enumerate(("soon", "2026-13-01", "2026-2-3", "20261201", "")):
            self.record("000%d-bad.md" % i, "review_after: %s" % bad)
        code, out, err = self.due()
        self.assertEqual(code, 1, out + err)
        self.assertEqual(out.count("bad date: "), 5, out)
        self.assertNotIn("nothing due", out)

    def test_bad_front_matter_is_reported(self):
        write(self.path("learning-records/0001-x.md"), "---\nreview_after: 2026-12-01\n")
        code, out, _ = self.due()
        self.assertEqual(code, 1, out)
        self.assertIn("bad front matter: learning-records/0001-x.md", out)

    def test_default_today(self):
        self.record("0001-a.md", "review_after: 2000-01-01")
        code, out, _ = run("due", "--dir", self.ws)
        self.assertEqual(code, 0)
        self.assertIn("0001-a.md", out)

    def test_bad_today_is_usage_error(self):
        self.assertEqual(self.due("tomorrow")[0], 2)

    def test_not_a_workspace(self):
        for cmd in ("due", "check"):
            self.assertEqual(run(cmd, "--dir", self.tmp)[0], 2)
            self.assertEqual(run(cmd, "--dir", os.path.join(self.tmp, "absent"))[0], 2)


class Check(Base):
    def setUp(self):
        super().setUp()
        self.init()

    def check(self, html):
        write(self.path("lessons/0001-a.html"), html)
        return run("check", "--dir", self.ws)

    def one(self, html, finding):
        code, out, err = self.check(html)
        self.assertEqual(code, 1, out + err)
        lines = [ln for ln in out.splitlines() if ln.startswith("lessons/")]
        self.assertEqual(len(lines), 1, out)
        self.assertIn(finding, lines[0])

    def test_clean(self):
        code, out, err = self.check(LESSON)
        self.assertEqual(code, 0, out + err)
        self.assertIn("check: ok (1 lesson", out)

    def test_no_lessons(self):
        self.assertEqual(run("check", "--dir", self.ws)[0], 0)

    def test_no_citation(self):
        self.one(LESSON.replace("https://example.org/doc", "../reference/x.html"), "no http(s) citation link")

    def test_commented_citation_does_not_count(self):
        self.one(LESSON.replace('<a href="https://example.org/doc">source</a>',
                                '<!-- <a href="https://example.org/doc">source</a> -->'), "no http(s) citation link")

    def test_no_stylesheet(self):
        self.one(LESSON.replace('<link rel="stylesheet" href="../assets/style.css">', ""), "assets/style.css")

    def test_stylesheet_path_that_does_not_resolve(self):
        self.one(LESSON.replace("../assets/style.css", "assets/style.css"), "assets/style.css")

    def test_external_script(self):
        for url in ("https://cdn.example.org/x.js", "HTTP://cdn.example.org/x.js", "//cdn.example.org/x.js",
                    " ht\ntps://cdn.example.org/x.js"):
            self.one(LESSON.replace("</body>", '<script src="%s"></script></body>' % url), "external script")

    def test_external_stylesheet(self):
        self.one(LESSON.replace("</head>", '<link rel="Stylesheet" href="https://f.example.org/a.css"></head>'),
                 "external stylesheet")

    def test_quiz_without_quiz_js(self):
        self.one(LESSON.replace('<script src="../assets/quiz.js"></script>', ""), "quiz")

    def test_hand_made_quiz(self):
        html = LESSON.replace('<script src="../assets/quiz.js"></script>', "")
        html = re.sub(r'<div class="quiz">.*</div>', '<form><input type="radio" name="q"></form>', html)
        self.one(html, "quiz")

    def test_lesson_without_quiz_is_clean(self):
        html = re.sub(r'<div class="quiz">.*</div>', "", LESSON).replace('<script src="../assets/quiz.js"></script>', "")
        self.assertEqual(self.check(html)[0], 0)


class Assets(unittest.TestCase):
    def test_quiz_js_is_inert_to_lesson_strings(self):
        js = read(os.path.join(ASSETS, "quiz.js"))
        # These are strings the shipped script must NOT contain; nothing here runs them.
        for bad in ("innerHTML", "outerHTML", "insertAdjacentHTML", "document.write", "eval(", "Function(",
                    "fetch(", "XMLHttpRequest", "WebSocket", "sendBeacon", "import(", "http:", "https:", "new Image"):
            self.assertNotIn(bad, js, bad)
        self.assertIn("textContent", js)
        self.assertIn("Math.random", js)
        self.assertRegex(js, r"shuffle\(")

    @unittest.skipUnless(NODE, "node not available")
    def test_quiz_js_behaviour(self):
        p = subprocess.run([NODE, os.path.join(HERE, "teach_quiz_harness.js"), os.path.join(ASSETS, "quiz.js")],
                           capture_output=True, text=True)
        self.assertEqual(p.returncode, 0, p.stdout + p.stderr)
        self.assertEqual(p.stdout.strip(), "ok")

    def test_style_text_colours_meet_aa(self):
        css = read(os.path.join(ASSETS, "style.css"))
        self.assertNotIn("http", css)
        light, dark = css.split("prefers-color-scheme: dark", 1)
        for block in (light, dark.split("\n}\n", 1)[0]):
            colours = dict(re.findall(r"--([a-z]+):\s*(#[0-9a-fA-F]{6})", block))
            for fg in ("text", "muted", "link", "good", "bad"):
                for bg in ("page", "panel"):
                    self.assertGreaterEqual(contrast(colours[fg], colours[bg]), 4.5, "%s on %s" % (fg, bg))


def contrast(a, b):
    def lum(hexa):
        out = 0.0
        for i, weight in zip((1, 3, 5), (0.2126, 0.7152, 0.0722)):
            c = int(hexa[i:i + 2], 16) / 255.0
            out += weight * (c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4)
        return out
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


if __name__ == "__main__":
    unittest.main()
