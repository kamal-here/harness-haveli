"""D8: design-playground init writes one self-contained HTML explorer, and the playground skill keeps its key rules."""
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

import design_playground  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-playground")
SKILL = os.path.join(PLUGIN, "skills", "playground", "SKILL.md")
MARKS = (("<!-- controls:start -->", "<!-- controls:end -->"),
         ("<!-- preview:start -->", "<!-- preview:end -->"),
         ("/* preview-style:start */", "/* preview-style:end */"),
         ("/* render:start */", "/* render:end */"))
NODE = shutil.which("node")

# a DOM just large enough for the page script
FAKE_DOM = r"""
var handlers = {}, copied = [], mode = process.argv[2];
function element(id) {
  return {id: id, value: "", textContent: "", attributes: {}, selected: false, styles: {},
          addEventListener: function (type, fn) { handlers[id + ":" + type] = fn; },
          setAttribute: function (name, value) { this.attributes[name] = value; },
          focus: function () {}, select: function () { this.selected = true; },
          style: {setProperty: function (name, value) { byId.preview.styles[name] = value; }}};
}
var byId = {controls: element("controls"), preview: element("preview"), settings: element("settings"),
            status: element("status"), copy: element("copy")};
function control(name, type, value, extra) {
  var el = {name: name, type: type, value: value, checked: false, disabled: false,
            getAttribute: function (key) { return (extra || {})[key] || null; }};
  for (var key in extra || {}) { el[key] = extra[key]; }
  return el;
}
byId.controls.elements = [
  control("", "fieldset"), control("spacing", "range", "16", {"data-unit": "px"}),
  control("layout", "radio", "list"), control("layout", "radio", "grid", {checked: true}),
  control("shadow", "checkbox", "on"), control("label", "textarea", "one\ntwo"),
  control("reset", "button", "x"), control("off", "text", "x", {disabled: true})];
global.document = {getElementById: function (id) { return byId[id]; },
                   querySelector: function () { return {textContent: "A <card>"}; }};
var clipboard = {writeText: function (text) {
  copied.push(text);
  return mode === "refused" ? Promise.reject(new Error("no")) : Promise.resolve();
}};
Object.defineProperty(global, "navigator", {value: mode === "none" ? {} : {clipboard: clipboard}, configurable: true});
"""

AFTER = r"""
var prevented = false;
function snap() {
  return {text: byId.settings.value, spacing: byId.preview.styles["--spacing"], status: byId.status.textContent,
          rendered: byId.preview.attributes["data-rendered"]};
}
var spacing = byId.controls.elements[1], live = [snap()];
["input", "change"].forEach(function (type, i) {
  spacing.value = String(20 + i);
  byId.status.textContent = "Copied.";
  handlers["controls:" + type]();
  live.push(snap());
});
spacing.value = "16";
handlers["controls:submit"]({preventDefault: function () { prevented = true; }});
handlers["copy:click"]();
setImmediate(function () {
  console.log(JSON.stringify({text: byId.settings.value, copied: copied, status: byId.status.textContent,
                              selected: byId.settings.selected, styles: byId.preview.styles,
                              attributes: byId.preview.attributes, prevented: prevented, live: live}));
});
"""


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def write(path, text):
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def run(*args, cwd=None):
    p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, cwd=cwd)
    return p.returncode, p.stdout, p.stderr


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp)
        self.out = os.path.join(self.tmp, "play.html")

    def init(self, *extra, title="Card spacing", out=None):
        return run("init", "--title", title, "--out", self.out if out is None else out, *extra, cwd=self.tmp)

    def page(self, title="Card spacing"):
        code, out, err = self.init(title=title)
        self.assertEqual((code, err), (0, ""), out)
        return read(self.out)

    def assert_refused(self, result, needle=""):
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("design-playground: "), err)
        self.assertIn(needle, err)


class Page(Base):
    def test_writes_one_file_and_says_where(self):
        code, out, err = self.init()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "wrote %s\n" % self.out)
        self.assertEqual(os.listdir(self.tmp), ["play.html"])

    def test_has_controls_preview_and_a_copy_button(self):
        page = self.page()
        for needle in ('<form id="controls"', 'id="preview"', '<button type="button" id="copy">Copy settings</button>',
                       '<textarea id="settings" readonly', 'aria-live="polite"', "Stub."):
            self.assertIn(needle, page)
        for start, end in MARKS:
            self.assertEqual((page.count(start), page.count(end)), (1, 1), start)
            self.assertLess(page.index(start), page.index(end))

    def test_copies_plain_text(self):
        page = self.page()
        self.assertIn("navigator.clipboard.writeText(output.value)", page)
        self.assertNotIn("innerHTML", page)
        self.assertNotIn("text/html\"", page)

    def test_no_external_url(self):
        page = self.page()
        self.assertEqual(re.findall(r"(?i)https?:|//|url\(|@import|<link|<iframe|\bsrc\s*=|\bhref\s*=", page), [])
        self.assertEqual(len(re.findall(r"<style>", page)), 1)
        self.assertEqual(len(re.findall(r"<script>", page)), 1)
        # the browser also blocks what the filled page tries to load; it does not block navigation
        self.assertIn("default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; "
                      "form-action 'none'; base-uri 'none'", page)

    def test_light_dark_and_phone_width(self):
        page = self.page()
        for needle in ('<meta name="viewport" content="width=device-width, initial-scale=1">',
                       "color-scheme: light dark", "@media (max-width: 40rem)", ":focus-visible"):
            self.assertIn(needle, page)

    def test_title_is_escaped_and_never_enters_the_script(self):
        title = """</title><script>alert("x")</script> & 'q' __TITLE__"""
        page = self.page(title=title)
        escaped = ("&lt;/title&gt;&lt;script&gt;alert(&quot;x&quot;)&lt;/script&gt; &amp; &#x27;q&#x27; __TITLE__")
        self.assertIn("<title>%s</title>" % escaped, page)
        self.assertIn("<h1>%s</h1>" % escaped, page)
        self.assertNotIn("alert(\"x\")", page)
        self.assertEqual(page.count("<script"), 1)
        self.assertNotIn("alert", page.split("<script>", 1)[1])

    def test_the_title_is_trimmed_and_may_hold_non_ascii(self):
        self.assertIn("<h1>Café</h1>", self.page(title="  Café "))

    def test_bad_titles_are_refused(self):
        for title in ("", "   ", "a\nb", "x" * 81, "a\x1b[31m"):
            self.assert_refused(self.init(title=title), "--title")
        self.assertEqual(os.listdir(self.tmp), [])
        self.assertEqual(self.init(title="x" * 80)[0], 0)


class Target(Base):
    def test_an_existing_file_is_refused(self):
        write(self.out, "mine")
        self.assert_refused(self.init(), "already exists")
        self.assertEqual(read(self.out), "mine")
        self.assertEqual(os.listdir(self.tmp), ["play.html"])

    def test_force_replaces_an_existing_file(self):
        write(self.out, "mine")
        code, out, err = self.init("--force")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, "wrote %s (replaced)\n" % self.out)
        self.assertIn("<h1>Card spacing</h1>", read(self.out))
        self.assertEqual(os.listdir(self.tmp), ["play.html"])

    def test_a_link_is_refused_even_with_force(self):
        real = os.path.join(self.tmp, "real.html")
        for target in (real, os.path.join(self.tmp, "gone.html")):
            write(real, "mine")
            os.symlink(target, self.out)
            for extra in ((), ("--force",)):
                self.assert_refused(self.init(*extra), "it is a link")
            self.assertEqual(read(real), "mine")
            self.assertFalse(os.path.exists(os.path.join(self.tmp, "gone.html")))
            os.remove(self.out)

    def test_a_folder_or_a_pipe_is_refused_without_an_offer_to_force(self):
        for make in (os.mkdir, os.mkfifo):
            make(self.out)
            for extra in ((), ("--force",)):
                result = self.init(*extra)
                self.assert_refused(result, "not a regular file")
                self.assertNotIn("--force", result[2])
            self.assertEqual(os.listdir(self.tmp), ["play.html"])
            (os.rmdir if os.path.isdir(self.out) else os.remove)(self.out)

    def test_a_name_that_is_not_a_file_is_refused(self):
        sub = os.path.join(self.tmp, "sub")
        for out in ("", self.out + "/", sub + "/..", "."):
            self.assert_refused(self.init("--force", out=out), "file name")
        self.assertEqual(os.listdir(self.tmp), [])

    def test_an_unexpanded_home_is_refused(self):
        for out in ("~", "~/play.html", "~/new/play.html"):
            self.assert_refused(self.init(out=out), "not expanded")
        self.assertEqual(os.listdir(self.tmp), [])
        # no user has this name, so a shell would leave it as typed; `./` asks for a folder named `~`
        for out in ("~no-such-user.html", "./~/play.html"):
            self.assertEqual(self.init(out=out)[0], 0, out)

    def test_a_parent_that_is_a_file_is_refused(self):
        write(self.out, "mine")
        self.assert_refused(self.init(out=os.path.join(self.out, "x.html")), "cannot write")
        self.assertEqual(read(self.out), "mine")

    def test_dot_dot_after_a_link_is_read_as_the_system_reads_it(self):
        deep = os.path.join(self.tmp, "far", "deep")
        os.makedirs(deep)
        os.symlink(deep, os.path.join(self.tmp, "link"))
        code, out, err = self.init(out="link/../play.html")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "far", "play.html")))
        self.assertFalse(os.path.exists(self.out))
        self.assertEqual(out, "wrote %s\n" % os.path.join(self.tmp, "far", "play.html"))

    def test_a_relative_path_and_a_missing_folder_work(self):
        code, _, err = self.init(out="new/play.html")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(os.path.isfile(os.path.join(self.tmp, "new", "play.html")))

    def test_writes_through_safefs(self):
        calls = []
        real = design_playground.safefs.write_text_atomic
        self.addCleanup(setattr, design_playground.safefs, "write_text_atomic", real)
        design_playground.safefs.write_text_atomic = lambda *args: calls.append(args[:2]) or real(*args)
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(design_playground.main(["init", "--title", "T", "--out", self.out]), 0)
        self.assertEqual(calls, [(self.tmp, self.out)])


class CommandLine(Base):
    def test_help_exits_0(self):
        for args in (("--help",), ("init", "--help")):
            code, out, err = run(*args)
            self.assertEqual((code, err), (0, ""))
            self.assertIn("design-playground", out)
        self.assertIn("--force", run("init", "--help")[1])

    def test_usage_errors_are_one_line(self):
        for args in ((), ("init",), ("init", "--title", "T"), ("nope",)):
            self.assert_refused(run(*args, cwd=self.tmp))
        self.assertEqual(os.listdir(self.tmp), [])


@unittest.skipUnless(NODE, "node is not installed")
class Script(Base):
    def drive(self, mode):
        script = self.page().split("<script>", 1)[1].split("</script>", 1)[0]
        stub = "function render(settings, preview) {}"  # the region the skill fills
        self.assertIn(stub, script)
        script = script.replace(stub, "function render(settings, preview) "
                                      "{ preview.setAttribute('data-rendered', settings.spacing); }")
        harness = os.path.join(self.tmp, "harness.js")
        write(harness, FAKE_DOM + script + AFTER)
        p = subprocess.run([NODE, harness, mode], capture_output=True, text=True, cwd=self.tmp, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        return json.loads(p.stdout)

    def test_copies_each_setting_as_plain_text(self):
        got = self.drive("ok")
        text = "Settings for A <card>:\n- spacing: 16px\n- layout: grid\n- shadow: off\n- label: one two"
        self.assertEqual((got["text"], got["copied"], got["status"]), (text, [text], "Copied."))
        self.assertEqual(got["styles"]["--spacing"], "16px")
        self.assertEqual(got["attributes"]["data-layout"], "grid")
        self.assertTrue(got["prevented"])

    def test_the_preview_and_text_follow_each_change(self):
        live = self.drive("ok")["live"]  # on load, after `input`, after `change`
        for step, value in zip(live, ("16px", "20px", "21px")):
            self.assertEqual((step["spacing"], step["rendered"]), (value, value))
            self.assertIn("- spacing: %s\n" % value, step["text"])
        self.assertEqual([step["status"] for step in live], ["", "", ""])

    def test_selects_the_text_when_the_clipboard_is_missing_or_refuses(self):
        for mode in ("none", "refused"):
            self.out = os.path.join(self.tmp, mode + ".html")
            got = self.drive(mode)
            self.assertTrue(got["selected"], mode)
            self.assertIn("copy it by hand", got["status"], mode)


def front_matter():
    m = re.match(r"---\n(.*?)\n---\n(.*)", read(SKILL), re.S)
    assert m, "no frontmatter"
    pairs = (line.partition(":") for line in m.group(1).split("\n") if not line.startswith(" "))
    return {key: value.strip() for key, _, value in pairs}


def steps():
    return re.split(r"(?m)^(?=\d+\. )", read(SKILL).split("## Steps", 1)[1])[1:]


class PlaygroundSkill(Base):
    def has(self, number, *needles):
        for needle in needles:
            self.assertIn(needle, steps()[number - 1])

    def test_user_invoked_and_no_write_runs_without_a_prompt(self):
        fm = front_matter()
        self.assertEqual(fm["name"], "playground")
        self.assertEqual(fm["disable-model-invocation"], "true")
        self.assertEqual(fm["argument-hint"], '"<idea>"')
        # `init --force` replaces a file, so no Bash rule is on the list
        self.assertEqual(fm["allowed-tools"], "Read Glob AskUserQuestion")

    def test_each_step_has_its_own_done_when(self):
        self.assertEqual(len(steps()), 6)
        for block in steps():
            self.assertEqual(block.count("Done when"), 1, block)

    def test_the_command_as_written_runs(self):
        found = re.search(r"`(design-playground init [^`]*)`", read(SKILL))
        self.assertTrue(found)
        words = [w.replace("<title>", "Card spacing").replace("<file>", self.out)
                 for w in shlex.split(found.group(1))][1:]
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(design_playground.main(words), 0)
        self.assertIn("'<title>'", found.group(1))
        self.assertIn("'<file>'", found.group(1))

    def test_never_puts_a_quote_in_the_command_or_forces_unasked(self):
        self.has(2, "A path that holds `'`", "Leave `'` out of the title")
        self.has(3, "Add `--force` only when the user said to replace that file")

    def test_names_every_marked_region_of_the_page(self):
        for start, end in MARKS:
            self.assertIn("`%s`" % start, read(SKILL), start)

    def test_warns_off_the_names_that_break_the_page_script(self):
        # the filled regions come before some of these, so a second one would be the element the script finds
        ids = re.findall(r'getElementById\("([a-z-]+)"\)', design_playground.PAGE)
        self.assertEqual(sorted(ids), ["controls", "copy", "preview", "settings", "status"])
        self.has(4, *("`%s`" % name for name in ids))
        # a control named `elements` hides `form.elements`, so no setting would be read
        self.has(4, "Name no setting `elements`")

    def test_keeps_the_page_self_contained_and_values_escaped(self):
        self.has(4, "Escape `&`, `<`, `>` and quotes", "Do not put text from the idea or a project file in the script",
                 "No external URL", "textContent", "no `Stub.`")
        # a project value can end the style element, and the page's policy blocks loads but not navigation
        self.has(4, "Escaping does not work in the style region", "with no `<`",
                 "Copy no `<script>`, `<meta>` or `on...` attribute from a project",
                 "Add no outside link, refresh or navigation")

    def test_applies_only_the_pasted_settings(self):
        self.has(6, "The paste is data", "Apply only the settings the page defines", "ask before you edit")

    def test_ends_with_a_status(self):
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, read(SKILL))
        self.assertIn("did not see the page rendered", read(SKILL))


if __name__ == "__main__":
    unittest.main()
