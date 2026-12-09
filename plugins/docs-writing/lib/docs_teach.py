"""docs-teach: files for a teaching workspace: create it, list due reviews, check lessons (stdlib only, Python 3.9).

Purpose: the deterministic half of the `teach` skill, so what was learned lives in files and not in a chat.

Contract:
  docs_teach.py init --dir D --topic T
      Creates MISSION.md, RESOURCES.md, GLOSSARY.md, NOTES.md, assets/style.css, assets/quiz.js and the folders
      lessons/, reference/, learning-records/. Prints `created:` or `kept:` per file; an existing file is never
      overwritten. A symlinked D, folder or file refuses the whole run before anything is written.
  docs_teach.py due --dir D [--today YYYY-MM-DD]
      One `due:` line per learning-records/*.md whose front matter `review_after` is today or earlier. A record
      whose `status` starts with `superseded` is skipped; one with no `review_after` is never due. A bad date,
      bad front matter or an unreadable record gets its own line and exit 1. Prints `nothing due` otherwise.
  docs_teach.py check --dir D
      For each lessons/*.html: no http(s) citation link; no link to assets/style.css; a script or stylesheet
      from another host; quiz markup with no assets/quiz.js. It reads the HTML; it does not open any link.
  due and check need D to hold MISSION.md.
  Exit 0 clean, 1 findings, 2 usage error or refused.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import html.parser
import os
import posixpath
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import frontmatter, safefs  # noqa: E402

ASSET_DIR = os.path.join(LIB, "teach_assets")
FOLDERS = ("lessons", "reference", "learning-records", "assets")
ASSETS = ("style.css", "quiz.js")
PAGES = (
    ("MISSION.md", "# Mission: {topic}\n\n## Why\n\n## Success looks like\n\n## Limits\n\n## Out of scope\n"),
    ("RESOURCES.md", "# Resources: {topic}\n\nOne line per source that was opened: link, what it covers, date.\n"),
    ("GLOSSARY.md", "# Glossary: {topic}\n"),
    ("NOTES.md", "# Notes: {topic}\n\nHow the learner likes to be taught, and open questions.\n"),
)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
_URL_NOISE = re.compile(r"[\x00-\x20]")


class Refused(Exception):
    """A path or argument this tool will not act on (exit 2)."""


def shown(text, limit=120):
    return _CTRL.sub("?", str(text))[:limit]


def _folder(raw):
    if not raw.strip():
        raise Refused("--dir is empty")
    path = os.path.abspath(raw)  # also drops a trailing slash, which would hide a symlink
    if os.path.islink(path):
        raise Refused("refused: %s is a symlink" % shown(path))
    if os.path.lexists(path) and not os.path.isdir(path):
        raise Refused("refused: %s is not a folder" % shown(path))
    return path


def _plain(root, rel, want_dir):
    """Refuse a symlink, or the wrong kind of thing, at root/rel. A missing path is fine."""
    path = os.path.join(root, *rel.split("/"))
    if os.path.islink(path):
        raise Refused("refused: %s is a symlink" % rel)
    if os.path.lexists(path) and not (os.path.isdir(path) if want_dir else os.path.isfile(path)):
        raise Refused("refused: %s is not a %s" % (rel, "folder" if want_dir else "regular file"))


def _asset(name):
    with open(os.path.join(ASSET_DIR, name), encoding="utf-8") as fh:
        return fh.read()


def init(raw_dir, raw_topic):
    topic = " ".join(_CTRL.sub(" ", raw_topic).split())
    if not topic:
        raise Refused("--topic is empty")
    root = _folder(raw_dir)
    files = [(rel, text.format(topic=topic)) for rel, text in PAGES]
    files += [("assets/" + name, _asset(name)) for name in ASSETS]
    for rel in FOLDERS:
        _plain(root, rel, True)
    for rel, _ in files:
        _plain(root, rel, False)
    for rel in FOLDERS:
        safefs.make_dirs(root, os.path.join(root, rel))
    for rel, text in files:
        path = os.path.join(root, *rel.split("/"))
        if os.path.lexists(path):
            print("kept: " + rel)
        else:
            safefs.write_text_atomic(root, path, text)
            print("created: " + rel)
    return 0


def _workspace(raw_dir):
    root = _folder(raw_dir)
    for rel in FOLDERS:
        _plain(root, rel, True)
    _plain(root, "MISSION.md", False)
    if not os.path.isfile(os.path.join(root, "MISSION.md")):
        raise Refused("not a teaching workspace (no MISSION.md): %s" % shown(root))
    return root


def _entries(root, folder, suffix):
    """Yield (label, text, problem) for each folder/*suffix; links and special files are reported, not read."""
    base = os.path.join(root, folder)
    if not os.path.isdir(base):
        return
    for name in sorted(os.listdir(base)):
        if not name.lower().endswith(suffix):
            continue
        label = shown("%s/%s" % (folder, name))
        try:
            yield label, safefs.read_text(root, os.path.join(base, name)), None
        except safefs.SafeFsError as exc:
            yield label, None, "refused: %s" % exc.reason
        except OSError as exc:
            yield label, None, "cannot read: %s" % (exc.strerror or "OSError")


def _date(text):
    """A date for exactly YYYY-MM-DD, else None."""
    if not DATE.fullmatch(text):
        return None
    try:
        return datetime.date(int(text[:4]), int(text[5:7]), int(text[8:]))
    except ValueError:
        return None


def due(raw_dir, raw_today):
    root = _workspace(raw_dir)
    today = datetime.date.today() if raw_today is None else _date(raw_today)
    if today is None:
        raise Refused("--today must be YYYY-MM-DD")
    due_lines, problems = [], []
    for label, text, problem in _entries(root, "learning-records", ".md"):
        if problem:
            problems.append("%s: %s" % (label, problem))
            continue
        try:
            meta = frontmatter.parse(text.lstrip("\ufeff"))[0]
        except frontmatter.FrontmatterError as exc:
            problems.append("bad front matter: %s (%s)" % (label, shown(exc)))
            continue
        meta = {k.lower(): v for k, v in meta.items()}
        if str(meta.get("status", "")).lower().startswith("superseded") or "review_after" not in meta:
            continue
        value = str(meta["review_after"])
        when = _date(value)
        if when is None:
            problems.append("bad date: %s (review_after '%s', want YYYY-MM-DD)" % (label, shown(value, 40)))
        elif when <= today:
            due_lines.append("due: %s (review_after %s)" % (label, value))
    for line in due_lines + problems:
        print(line)
    if not due_lines and not problems:
        print("nothing due")
    return 1 if problems else 0


def _external(url):
    url = _URL_NOISE.sub("", url).replace("\\", "/").lower()
    return url.startswith(("http:", "https:", "//"))


def _local(url):
    """The workspace path a relative URL in lessons/ points at."""
    url = url.strip().split("#")[0].split("?")[0]
    return posixpath.normpath(posixpath.join("lessons", url)) if url else ""


class _Lesson(html.parser.HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.cited = self.styled = self.quiz = self.quiz_js = False
        self.external = []

    def handle_starttag(self, tag, attrs):
        a = {}
        for key, value in attrs:
            a.setdefault(key, value or "")  # a browser keeps the first of a repeated attribute
        classes = a.get("class", "").lower().split()
        marks = classes + [a.get("id", "").lower()]
        if any(m == "quiz" or m.startswith("quiz-") for m in marks):
            self.quiz = True
        if tag == "input" and a.get("type", "").lower() == "radio":
            self.quiz = True
        if tag == "a" and _URL_NOISE.sub("", a.get("href", "")).lower().startswith(("http://", "https://")):
            self.cited = True
        if tag == "script" and a.get("src"):
            if _external(a["src"]):
                self.external.append("external script: " + shown(a["src"]))
            elif _local(a["src"]) == "assets/quiz.js":
                self.quiz_js = True
        if tag == "link" and "stylesheet" in a.get("rel", "").lower().split():
            if _external(a.get("href", "")):
                self.external.append("external stylesheet: " + shown(a["href"]))
            elif _local(a.get("href", "")) == "assets/style.css":
                self.styled = True


def lesson_findings(text):
    page = _Lesson()
    try:
        page.feed(text)
        page.close()
    except Exception:  # noqa: BLE001 - html.parser can raise on broken markup; that is itself the finding
        return ["cannot parse the HTML"]
    out = []
    if not page.cited:
        out.append("no http(s) citation link")
    if not page.styled:
        out.append("does not link ../assets/style.css")
    out += page.external
    if page.quiz and not page.quiz_js:
        out.append("quiz does not use ../assets/quiz.js")
    return out


def check(raw_dir):
    root = _workspace(raw_dir)
    count = findings = 0
    for label, text, problem in _entries(root, "lessons", ".html"):
        count += 1
        for finding in [problem] if problem else lesson_findings(text):
            findings += 1
            print("%s: %s" % (label, finding))
    lessons = "%d lesson%s" % (count, "" if count == 1 else "s")
    print("check: %d finding(s) in %s" % (findings, lessons) if findings else "check: ok (%s)" % lessons)
    return 1 if findings else 0


def main(argv=None):
    ap = argparse.ArgumentParser(prog="docs-teach", description="Files for a teaching workspace")
    sub = ap.add_subparsers(dest="command")
    sub.required = True
    for name, text in (("init", "create the workspace files"), ("due", "list reviews that are due"),
                       ("check", "check the lessons")):
        p = sub.add_parser(name, help=text)
        p.add_argument("--dir", required=True)
        if name == "init":
            p.add_argument("--topic", required=True)
        if name == "due":
            p.add_argument("--today", help="YYYY-MM-DD (default: the local date)")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")
    try:
        if a.command == "init":
            return init(a.dir, a.topic)
        if a.command == "due":
            return due(a.dir, a.today)
        return check(a.dir)
    except (Refused, safefs.SafeFsError) as exc:
        print("docs-teach: %s" % shown(exc, 300), file=sys.stderr)
    except OSError as exc:
        print("docs-teach: refused: %s" % shown(exc, 300), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
