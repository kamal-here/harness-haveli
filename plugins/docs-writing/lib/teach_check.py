"""Static checks of one teaching lesson and of workspace CSS (stdlib only, Python 3.9).

Purpose: `docs-teach check`. A lesson is written from web sources and opened from a local file, so nothing in it may
run, or load from another host, except the shipped assets/quiz.js.

What enforces that is the Content-Security-Policy that must start every page: the browser applies it however it reads
the rest. The other checks catch ordinary mistakes; this parser and a browser differ, so they are not a boundary.

Contract:
  head_findings(html_text) -> a finding unless the file starts with the doctype, <html>, <head>, the charset and
      the exact POLICY.
  lesson_findings(html_text) -> list of short strings, empty when clean:
      the head_findings; no http(s) citation link; no link to assets/style.css; any script but assets/quiz.js
      or a
      `type="application/json"` block; <base>, meta refresh, iframe/frame/object/embed; `on*` attributes;
      `javascript:` URLs; CSS `@import` or a remote url() in <style> or an attribute; remote content that loads on
      open; a stylesheet outside assets/; quiz markup quiz.js will not render, or data it will not accept; and
      markup that this parser and a browser can read differently (reported, because it could hide the rest).
  css_remote(css_text) -> True when a stylesheet imports or loads something from another host.
It parses text; it opens no file and no link. It is a lint, not a sandbox.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import html
import html.parser
import json
import re

_URL_NOISE = re.compile(r"[\x00-\x20]")
_CTRL = re.compile("[%s-%s%s-%s%s%s]" % tuple(chr(c) for c in (0, 31, 127, 159, 0x2028, 0x2029)))
_TAGLIKE = re.compile(r"<[A-Za-z!/?]")
_CSS_HEX = re.compile(r"\\([0-9a-fA-F]{1,6})[ \t\r\n\f]?")
_CSS_CHAR = re.compile(r"\\(.)", re.S)
_CSS_URL = re.compile(r"url\(\s*(?:/\*.*?\*/\s*)*[\"']?([^\"')]*)", re.S | re.I)
_CSS_IMPORT = re.compile(r"@import\s*(?:/\*.*?\*/\s*)*(?:url\(\s*)?[\"']?\s*(?:https?:|//)", re.S | re.I)
_TEXT_ATTRS = ("alt", "title", "placeholder")
_LOADS = ("src", "srcset", "data", "poster", "background", "imagesrcset")
_EMBEDS = ("iframe", "frame", "object", "embed")
_NOT_LOADED_RELS = {"canonical", "alternate", "license", "author"}
# Elements whose content a browser reads as plain text and this parser reads as markup.
_RAW_TEXT = ("noscript", "noembed", "noframes", "xmp", "plaintext", "textarea")
_STYLESHEET = re.compile(r"assets/[A-Za-z0-9_-]+\.css")

POLICY = ("default-src 'none'; script-src file:; style-src file: 'unsafe-inline'; img-src file: data:; "
          "base-uri 'none'; form-action 'none'")
# ASCII whitespace only: any other character before the policy moves it into <body>, where a browser ignores it.
_WS = "[ \\t\\r\\n]*"
_HEAD = re.compile("\ufeff?" + _WS.join((
    "(?i:<!doctype html>)", '<html(?: lang="[A-Za-z0-9-]+")?>', "<head>", '<meta charset="utf-8">',
    re.escape('<meta http-equiv="Content-Security-Policy" content="%s">' % POLICY))))


def shown(text, limit=120):
    return _CTRL.sub("?", str(text))[:limit]


def _external(url):
    url = _URL_NOISE.sub("", url).replace("\\", "/").lower()
    return url.startswith(("http:", "https:", "//"))


def head_findings(text):
    if _HEAD.match(text):
        return []
    return ["does not start with the Content-Security-Policy head from the lesson template"]


def _unescape_css(css):
    def hexed(match):
        code = int(match.group(1), 16)
        return chr(code) if code <= 0x10FFFF else "?"
    return _CSS_CHAR.sub(r"\1", _CSS_HEX.sub(hexed, css))


def css_remote(css):
    css = _unescape_css(css)
    if _CSS_IMPORT.search(css) or any(_external(m.group(1)) for m in _CSS_URL.finditer(css)):
        return True
    low = css.lower()
    return "image-set(" in low and bool(re.search(r"[\"']\s*(?:https?:|//)", low))


def _reject(name):
    raise ValueError("not JSON: " + name)


def usable_quiz(text):
    """The same rules as `usable` in teach_assets/quiz.js."""
    try:
        items = json.loads(text, parse_constant=_reject)
    except (ValueError, RecursionError):
        return False
    if not isinstance(items, list) or not items:
        return False
    for item in items:
        if not isinstance(item, dict):
            return False
        answers, correct = item.get("answers"), item.get("correct")
        if not isinstance(item.get("question"), str) or not isinstance(answers, list) or len(answers) < 2:
            return False
        if isinstance(correct, bool) or not isinstance(correct, (int, float)):
            return False
        if isinstance(correct, float) and not correct.is_integer():
            return False
        if not 0 <= correct < len(answers):
            return False
    return True


class _Lesson(html.parser.HTMLParser):
    def __init__(self):
        # Keep character references apart from text, so a "<" left in text really is a "<" in the file.
        super().__init__(convert_charrefs=False)
        self.cited = self.styled = self.quiz = self.quiz_js = False
        self.found = []
        self.boxes = []  # open class="quiz" elements, as quiz.js will see them
        self.raw = None  # (tag, is_json, text parts) inside <script> or <style>

    def add(self, finding):
        if finding not in self.found:
            self.found.append(finding)

    def handle_starttag(self, tag, attrs):
        if tag in _RAW_TEXT:
            self.add("<%s> is not allowed" % tag)
        if _TAGLIKE.search(self.get_starttag_text()[1:]):
            self.add("unreadable markup (inside a tag, write < as &lt;)")
        a = {}
        for key, value in attrs:
            a.setdefault(key, value or "")  # a browser keeps the first of a repeated attribute
        for name, value in a.items():
            self._attribute(tag, name, value)
        self._quiz_markup(tag, a)
        if tag == "base":
            self.add("<base> is not allowed")
        elif tag == "meta" and a.get("http-equiv", "").strip().lower() == "refresh":
            self.add("meta refresh is not allowed")
        elif tag in _EMBEDS:
            self.add("<%s> is not allowed" % tag)
        elif tag == "a" and _URL_NOISE.sub("", a.get("href", "")).lower().startswith(("http://", "https://")):
            self.cited = True
        elif tag == "script":
            self._script(a)
        elif tag == "link":
            self._link(a)
        if tag in ("script", "style"):
            is_json = tag == "script" and a.get("type", "").strip().lower() == "application/json"
            self.raw = (tag, is_json, [])

    def _attribute(self, tag, name, value):
        if name.startswith("on"):
            self.add("event handler attribute: %s on <%s>" % (shown(name, 30), shown(tag, 30)))
        if name in _TEXT_ATTRS or name.startswith("aria-"):
            return
        if _URL_NOISE.sub("", value).lower().startswith("javascript:"):
            self.add("javascript: URL on <%s>" % shown(tag, 30))
        if name == "style" or "url(" in _unescape_css(value).lower():
            if "@import" in _unescape_css(value).lower() or css_remote(value):
                self.add("CSS @import or remote url() on <%s>" % shown(tag, 30))
        loads = name in _LOADS or (name in ("href", "xlink:href") and tag not in ("a", "area", "link", "base"))
        if loads and tag != "script":
            urls = re.split(r"[\s,]+", value) if name.endswith("srcset") else [value]
            if any(_external(u) for u in urls):
                self.add("remote content: <%s %s> %s" % (shown(tag, 30), name, shown(value, 80)))
            elif any(u.strip().startswith(("../", "/")) for u in urls):
                self.add("loads from outside lessons/, which Safari refuses: " + shown(value, 80))
        if name == "srcdoc":
            self.add("srcdoc is not allowed")

    def _quiz_markup(self, tag, a):
        classes = a.get("class", "").split()
        rendered = "quiz" in classes
        marks = [m.lower() for m in classes + [a.get("id", "")]]
        marked = any(m == "quiz" or m.startswith("quiz-") for m in marks)
        if (marked and not rendered) or (tag == "input" and a.get("type", "").strip().lower() == "radio"):
            self.add('quiz markup that quiz.js will not render (use class="quiz" for a quiz, or rename the id '
                     "or class): <%s>" % shown(tag, 30))
        for box in self.boxes:
            if box["tag"] == tag:
                box["depth"] += 1
        if rendered:
            self.quiz = True
            self.boxes.append({"tag": tag, "depth": 1, "data": None})

    def _script(self, a):
        kind = a.get("type", "").strip().lower()
        if kind == "application/json":
            return
        src = a.get("src", "")
        if src and _external(src):
            self.add("external script: " + shown(src))
        elif (kind in ("", "text/javascript") and src == "assets/quiz.js"
              and "href" not in a and "xlink:href" not in a):
            self.quiz_js = True
        else:
            self.add("script not allowed (only assets/quiz.js and application/json data)")

    def _link(self, a):
        rels = set(a.get("rel", "").lower().split())
        href = a.get("href", "")
        if "stylesheet" in rels:
            if _external(href):
                self.add("external stylesheet: " + shown(href))
            elif href == "assets/style.css":
                self.styled = True
            elif not _STYLESHEET.fullmatch(href):
                self.add("stylesheet outside assets/: " + shown(href))
        elif _external(href) and not (rels and rels <= _NOT_LOADED_RELS):
            self.add("remote content: <link href> " + shown(href, 80))

    def handle_startendtag(self, tag, attrs):
        if tag in ("script", "style"):  # a browser ignores the slash in HTML and opens the element
            self.add("self-closed <%s/> is not allowed" % tag)
        self.handle_starttag(tag, attrs)
        self.handle_endtag(tag)

    def handle_data(self, data):
        if self.raw:
            self.raw[2].append(data)
        elif _TAGLIKE.search(data):
            self.add("unreadable markup (in text, write < as &lt;)")

    def handle_endtag(self, tag):
        if self.raw and self.raw[0] == tag:
            self._end_raw()
        for box in list(self.boxes):
            if box["tag"] == tag:
                box["depth"] -= 1
                if not box["depth"]:
                    self.close_box(box)

    def _end_raw(self):
        tag, is_json, parts = self.raw
        self.raw = None
        text = "".join(parts)
        if tag == "style":
            if _TAGLIKE.search(text):
                self.add("markup inside <style>")
            text = html.unescape(text)  # inside <svg>, a browser decodes character references here
            if "@import" in _unescape_css(text).lower() or css_remote(text):
                self.add("CSS @import or remote url() in <style>")
            return
        if "<" in text:
            self.add("script text a browser may end elsewhere (in quiz data, write every < as \\u003c)")
        if is_json:
            for box in self.boxes:
                if box["data"] is None:
                    box["data"] = text

    def close_box(self, box):
        self.boxes.remove(box)
        if box["data"] is None or not usable_quiz(box["data"]):
            self.add("quiz data is missing or not usable by quiz.js")

    def handle_comment(self, data):
        if "<" in data or data.startswith((">", "->")) or "--!>" in data:
            self.add("comment holds markup; delete it")

    def unknown_decl(self, data):
        self.add("unreadable markup declaration")


def lesson_findings(text, reference=False):
    """A reference page needs no citation or stylesheet; every other rule applies to it too."""
    page = _Lesson()
    try:
        page.feed(text)
        page.close()
    except Exception:  # noqa: BLE001 - html.parser can raise on broken markup; that is itself the finding
        return ["cannot parse the HTML"]
    if page.raw or page.cdata_elem or _TAGLIKE.search(page.rawdata):
        page.add("unclosed <script>, <style>, comment or tag")
    for box in list(page.boxes):
        page.close_box(box)
    out = head_findings(text)
    if not page.cited and not reference:
        out.append("no http(s) citation link")
    if not page.styled and not reference:
        out.append("does not link assets/style.css")
    out += page.found
    if page.quiz and not page.quiz_js:
        out.append("quiz does not use assets/quiz.js")
    return out
