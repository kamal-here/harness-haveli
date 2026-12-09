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

FILES = ("MISSION.md", "RESOURCES.md", "GLOSSARY.md", "NOTES.md", "lessons/assets/style.css", "lessons/assets/quiz.js")
DIRS = ("lessons", "learning-records", "lessons/assets")

# Written out here on purpose: a test must notice if the checker's policy is weakened.
POLICY = ("default-src 'none'; script-src file:; style-src file: 'unsafe-inline'; img-src file: data:; "
          "base-uri 'none'; form-action 'none'")
HEAD = ('<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n'
        '<meta http-equiv="Content-Security-Policy" content="%s">\n' % POLICY)
LESSON = HEAD + """<title>t</title>
<link rel="stylesheet" href="assets/style.css"></head>
<body><h1>t</h1><p>Claim <a href="https://example.org/doc">source</a>.</p>
<div class="quiz"><script type="application/json">[{"question":"q","answers":["a","b"],"correct":0}]</script></div>
<script src="assets/quiz.js"></script>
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
        self.assertEqual(read(self.path("lessons/assets/quiz.js")), read(os.path.join(ASSETS, "quiz.js")))
        self.assertEqual(read(self.path("lessons/assets/style.css")), read(os.path.join(ASSETS, "style.css")))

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
        os.makedirs(self.path("lessons"))
        os.symlink(self.other, self.path("lessons/assets"))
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

    def test_unreadable_front_matter_with_review_after_is_reported(self):
        for i, text in enumerate(("\n---\nreview_after: 2026-12-01\n---\n", "# title\nreview_after: 2026-12-01\n",
                                  " ---\nReview_After : 2026-12-01\n---\n",
                                  "---\nstatus: active\n---\nreview_after: 2026-12-01\n")):
            write(self.path("learning-records/000%d-x.md" % i), text)
        code, out, _ = self.due()
        self.assertEqual(code, 1, out)
        self.assertEqual(out.count("bad front matter: "), 4, out)
        self.assertNotIn("nothing due", out)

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


class CheckBase(Base):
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


class Check(CheckBase):
    def test_clean(self):
        code, out, err = self.check(LESSON)
        self.assertEqual(code, 0, out + err)
        self.assertIn("check: ok (1 lesson", out)

    def test_no_lessons(self):
        self.assertEqual(run("check", "--dir", self.ws)[0], 0)

    def test_no_citation(self):
        self.one(LESSON.replace("https://example.org/doc", "../reference/x.html"), "no http(s) citation link")

    def test_commented_citation_does_not_count(self):
        code, out, _ = self.check(LESSON.replace('<a href="https://example.org/doc">source</a>',
                                                 '<!-- <a href="https://example.org/doc">source</a> -->'))
        self.assertEqual(code, 1, out)
        self.assertIn("no http(s) citation link", out)

    def test_no_stylesheet(self):
        self.one(LESSON.replace('<link rel="stylesheet" href="assets/style.css">', ""), "assets/style.css")

    def test_stylesheet_path_that_does_not_resolve(self):
        code, out, _ = self.check(LESSON.replace("assets/style.css", "../assets/style.css"))
        self.assertEqual(code, 1, out)
        self.assertIn("does not link assets/style.css", out)
        self.assertIn("stylesheet outside assets/", out)

    def test_external_script(self):
        for url in ("https://cdn.example.org/x.js", "HTTP://cdn.example.org/x.js", "//cdn.example.org/x.js",
                    " ht\ntps://cdn.example.org/x.js"):
            self.one(LESSON.replace("</body>", '<script src="%s"></script></body>' % url), "external script")

    def test_external_stylesheet(self):
        self.one(LESSON.replace("</head>", '<link rel="Stylesheet" href="https://f.example.org/a.css"></head>'),
                 "external stylesheet")

    def test_quiz_without_quiz_js(self):
        self.one(LESSON.replace('<script src="assets/quiz.js"></script>', ""), "quiz")

    def test_hand_made_quiz(self):
        html = LESSON.replace('<script src="assets/quiz.js"></script>', "")
        html = re.sub(r'<div class="quiz">.*</div>', '<form><input type="radio" name="q"></form>', html)
        self.one(html, "quiz")

    def test_lesson_without_quiz_is_clean(self):
        html = re.sub(r'<div class="quiz">.*</div>', "", LESSON).replace('<script src="assets/quiz.js"></script>', "")
        self.assertEqual(self.check(html)[0], 0)


def with_body(extra):
    return LESSON.replace("</body>", extra + "</body>")


class CheckActiveContent(CheckBase):
    """A lesson opens from a local file, so nothing in it may run or load from elsewhere except quiz.js."""

    def flagged(self, extra, needle):
        code, out, err = self.check(with_body(extra))
        self.assertEqual(code, 1, "%r passed: %s%s" % (extra, out, err))
        self.assertIn(needle, out, extra)

    def test_scripts(self):
        for extra in ("<script>alert(1)</script>",
                      '<script type="module" src="assets/quiz.js"></script>',
                      '<script type="module">import "x"</script>',
                      '<script src="assets/other.js"></script>',
                      '<script src="data:text/javascript,alert(1)"></script>',
                      '<svg><script href="assets/quiz.js"></script></svg>',
                      '<svg><script xlink:href="x.js"/></svg>',
                      "<script></script>",
                      '<script type="text/javascript">1</script>'):
            self.flagged(extra, "script")

    def test_base(self):
        self.flagged('<base href="../x/">', "<base>")

    def test_event_handlers(self):
        for extra in ('<p onclick="x()">a</p>', '<svg/onload=alert(1)>', "<body ONLOAD=x>"):
            self.flagged(extra, "event handler")

    def test_javascript_urls(self):
        for extra in ('<a href="javascript:alert(1)">a</a>', '<a href=" JaVa\tScript:alert(1)">a</a>',
                      '<a href="&#106;avascript:alert(1)">a</a>', '<form action="javascript:x()"></form>'):
            self.flagged(extra, "javascript: URL")

    def test_css(self):
        for extra in ('<style>@import "x.css";</style>', '<style>@\\69mport "x.css";</style>',
                      "<style>p{background:url(https://x.example/a.png)}</style>",
                      "<style>p{background:URL( '//x.example/a.png' )}</style>",
                      "<style>p{background:u\\72l(https://x.example/a.png)}</style>",
                      '<style>p{background:image-set("https://x.example/a.png" 1x)}</style>',
                      '<p style="background:url(&quot;http://x.example/a&quot;)">a</p>',
                      '<svg><rect fill="url(https://x.example/a.svg#g)"/></svg>'):
            self.flagged(extra, "CSS")

    def test_remote_content(self):
        u = "https://x.example/a"
        for extra in ('<img src="%s">', '<iframe src="%s"></iframe>', '<video src="%s"></video>',
                      '<video poster="%s"></video>', '<audio src="%s"></audio>', '<source src="%s">',
                      '<object data="%s"></object>', '<embed src="%s">', '<img srcset="a.png 1x, %s 2x">',
                      '<source srcset="%s">', '<input type="image" src="%s">', '<svg><image href="%s"/></svg>',
                      '<svg><use xlink:href="%s"/></svg>', '<link rel="preload" href="%s">', '<track src="%s">',
                      '<img/src="%s">'):
            self.flagged(extra % u, "remote")

    def test_embedded_pages_and_refresh(self):
        self.flagged('<iframe srcdoc="<p>x</p>"></iframe>', "not allowed")
        self.flagged('<iframe src="../reference/x.html"></iframe>', "not allowed")
        self.flagged('<meta http-equiv="refresh" content="0;url=https://x.example/">', "refresh")

    def test_other_stylesheet_outside_assets(self):
        self.flagged('<link rel="stylesheet" href="../reference/x.css">', "stylesheet")

    def test_markup_the_checker_and_a_browser_read_differently(self):
        for extra in ("<!--><script>alert(1)</script>-->",
                      "<title><!--</title><img src=x onerror=alert(1)>-->",
                      '<script type="application/json">[]</script x><img src=x onerror=alert(1)></script>',
                      '<script type="application/json"><!--<script></script>',
                      '<![CDATA[><img src=x onerror=alert(1)>]]>',
                      '<img src=x ="a" onerror=alert(1)>',
                      "<svg><style><img src=x></style></svg>",
                      '<script type="application/json">[]'):
            code, out, err = self.check(with_body(extra))
            self.assertEqual(code, 1, "%r passed: %s%s" % (extra, out, err))

    def test_allowed(self):
        extra = ('<p><a href="https://example.org/x">a</a> &lt;script&gt;alert(1)&lt;/script&gt; 1 &lt; 2 and 3 < 4</p>'
                 '<p title="JavaScript: the basics">x</p><!-- a note -->'
                 '<img src="assets/a.png" alt="a" srcset="assets/a.png 1x">'
                 '<style>p { background: url(assets/a.png) } q::before { content: "\\201C" }</style>'
                 '<link rel="stylesheet" href="assets/extra.css">'
                 '<link rel="canonical" href="https://example.org/">')
        code, out, err = self.check(with_body(extra))
        self.assertEqual(code, 0, out + err)


class CheckPolicy(CheckBase):
    """The browser enforces the policy however it parses the rest, so every page must start with it."""

    def test_policy_head_is_required(self):
        meta = '<meta http-equiv="Content-Security-Policy" content="%s">\n' % POLICY
        weak = POLICY.replace("script-src file:", "script-src file: 'unsafe-inline'")
        for name, html in (("missing", LESSON.replace(meta, "")),
                           ("weakened", LESSON.replace(POLICY, weak)),
                           ("late", LESSON.replace(meta, "").replace("</head>", meta + "</head>")),
                           ("after markup", "<p>x</p>\n" + LESSON),
                           ("non-breaking space", LESSON.replace("<head>\n", "<head>\xa0"))):
            code, out, err = self.check(html)
            self.assertEqual(code, 1, "%s passed: %s%s" % (name, out, err))
            self.assertIn("Content-Security-Policy", out, name)

    def test_byte_order_mark_is_fine(self):
        code, out, err = self.check("\ufeff" + LESSON)
        self.assertEqual(code, 0, out + err)

    def test_template_in_the_formats_file_is_clean(self):
        doc = read(os.path.join(PLUGIN, "references", "teach-formats.md"))
        page = re.search(r"```html\n(.*?)```", doc, re.S).group(1)
        code, out, err = self.check(page)
        self.assertEqual(code, 0, out + err)

    def test_a_page_loads_only_from_its_own_folder(self):
        # Safari lets a local page read its own folder and below; a "../" asset gives no style and no quiz.
        doc = read(os.path.join(PLUGIN, "references", "teach-formats.md"))
        page = re.search(r"```html\n(.*?)```", doc, re.S).group(1)
        local = [u for u in re.findall(r'(?:src|href)="([^"]*)"', page) if "://" not in u]
        self.assertEqual(sorted(local), ["assets/quiz.js", "assets/style.css"])
        for url in local:
            self.assertTrue(os.path.isfile(self.path("lessons/" + url)), url)
        code, out, _ = self.check(LESSON.replace('src="assets/quiz.js"', 'src="../assets/quiz.js"'))
        self.assertEqual(code, 1, out)

    def test_reference_pages_need_the_policy(self):
        write(self.path("lessons/ref-knots.html"), "<!doctype html><p>x</p>")
        code, out, err = run("check", "--dir", self.ws)
        self.assertEqual(code, 1, out + err)
        self.assertIn("lessons/ref-knots.html: ", out)
        write(self.path("lessons/ref-knots.html"), HEAD + "<title>t</title></head><body></body></html>")
        code, out, err = run("check", "--dir", self.ws)
        self.assertEqual(code, 0, out + err)

    def test_reference_pages_get_the_content_rules(self):
        page = HEAD + "<title>t</title></head><body>%s</body></html>"
        for extra in ('<meta http-equiv="refresh" content="0;url=https://evil.example/">',
                      '<link rel="preconnect" href="https://evil.example/">',
                      '<script src="//evil.example/x.js"></script>',
                      '<script src="assets/evil.js"></script>',
                      '<p onclick="x()">x</p>'):
            write(self.path("lessons/ref-a.html"), page % extra)
            code, out, err = run("check", "--dir", self.ws)
            self.assertEqual(code, 1, "%r passed: %s%s" % (extra, out, err))
            self.assertNotIn("citation", out)
            self.assertNotIn("does not link", out)

    def test_extra_script_in_assets(self):
        for name in ("evil.js", "evil.MJS"):
            write(self.path("lessons/assets/" + name), "1\n")
            code, out, err = run("check", "--dir", self.ws)
            self.assertEqual(code, 1, out + err)
            self.assertIn(name, out)
            os.remove(self.path("lessons/assets/" + name))

    def test_a_load_from_outside_the_page_folder(self):
        for url in ("../diagram.png", "/tmp/diagram.png"):
            code, out, err = self.check(with_body('<img src="%s" alt="d">' % url))
            self.assertEqual(code, 1, out + err)
            self.assertIn("outside lessons/", out)

    def test_known_bypasses_are_flagged(self):
        for extra in ('<script src="data:text/javascript,alert(1)//../../assets/quiz.js"></script>',
                      '<script src="x/../assets/quiz.js"></script>',
                      '<noscript><p title="</noscript><script>alert(1)</script>">x</p>',
                      '<textarea><p title="</textarea><img src=x onerror=alert(1)>"></p>',
                      '<xmp><p></xmp>',
                      '<p title="</p>">x</p>',
                      '<svg><script type="application/json"><img src=x onerror=alert(1)></script></svg>',
                      '<svg><style>@&#105;mport "https://x.example/a.css";</style></svg>'):
            code, out, err = self.check(with_body(extra))
            self.assertEqual(code, 1, "%r passed: %s%s" % (extra, out, err))


class CheckQuiz(CheckBase):
    def quiz(self, data):
        return re.sub(r'(<script type="application/json">).*?(</script>)', lambda m: m.group(1) + data + m.group(2), LESSON)

    def test_markup_quiz_js_will_not_render(self):
        for extra in ('<input type="radio" name="q">', '<div id="quiz"></div>', '<div class="quiz-box"></div>',
                      '<div id="quiz-1"></div>', '<div class="Quiz"></div>'):
            code, out, _ = self.check(with_body(extra))
            self.assertEqual(code, 1, extra + out)
            self.assertIn("will not render", out, extra)

    def test_id_quiz_with_class_quiz_is_fine(self):
        self.assertEqual(self.check(LESSON.replace('<div class="quiz">', '<div class="quiz" id="quiz-1">'))[0], 0)

    def test_unusable_data(self):
        q = '{"question":"q","answers":["a","b"],"correct":%s}'
        for data in ("not json", "{}", "[]", "[null]", "[%s]" % (q % 2), "[%s]" % (q % -1), "[%s]" % (q % '"0"'),
                     "[%s]" % (q % "true"), "[%s]" % (q % "0.5"), "[%s]" % (q % "NaN"),
                     '[{"question":"q","answers":["a"],"correct":0}]', '[{"question":1,"answers":["a","b"],"correct":0}]',
                     '[{"question":"q","answers":"ab","correct":0}]', "[%s,]" % (q % 0), "[" * 100000):
            self.one(self.quiz(data), "quiz data")

    def test_usable_data(self):
        self.assertEqual(self.check(self.quiz('[{"question":"q \\u003c","answers":["a",2],"correct":1.0}]'))[0], 0)

    def test_box_without_data(self):
        self.one(re.sub(r'<script type="application/json">.*?</script>', "", LESSON), "quiz data")

    def test_data_outside_the_box_does_not_count(self):
        html = LESSON.replace('<div class="quiz">', '<div class="quiz"></div><div>')
        self.one(html, "quiz data")


class CheckAssets(CheckBase):
    def run_check(self):
        return run("check", "--dir", self.ws)

    def test_missing(self):
        for name in ("lessons/assets/quiz.js", "lessons/assets/style.css"):
            os.remove(self.path(name))
            code, out, err = self.run_check()
            self.assertEqual(code, 1, out + err)
            self.assertIn("%s: missing" % name, out)
            self.init()

    def test_changed_quiz_js(self):
        write(self.path("lessons/assets/quiz.js"), "alert(1)\n")
        code, out, _ = self.run_check()
        self.assertEqual(code, 1, out)
        self.assertIn("assets/quiz.js", out)
        self.assertIn("delete it and run init again", out)

    def test_own_style_is_fine(self):
        write(self.path("lessons/assets/style.css"), "body { background: url(paper.png) }\n")
        self.assertEqual(self.run_check()[0], 0)

    def test_remote_css_in_assets(self):
        for name, text in (("lessons/assets/style.css", '@import "https://f.example/a.css";\n'),
                           ("lessons/assets/style.css", "body{background:url(//x.example/a.png)}\n"),
                           ("lessons/assets/extra.css", "@import url(https://f.example/a.css);\n")):
            write(self.path(name), text)
            code, out, _ = self.run_check()
            self.assertEqual(code, 1, out)
            self.assertIn("%s: remote" % name, out)
            os.remove(self.path(name))
            self.init()


class Tilde(Base):
    def test_tilde_is_refused_and_creates_nothing(self):
        for args in (("init", "--topic", "t"), ("due",), ("check",)):
            p = subprocess.run(["sh", BIN, args[0], "--dir", "~/ws"] + list(args[1:]), capture_output=True,
                               text=True, cwd=self.tmp)
            self.assertEqual(p.returncode, 2, p.stdout + p.stderr)
            self.assertIn("absolute path", p.stderr)
        self.assertEqual(os.listdir(self.tmp), [])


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
