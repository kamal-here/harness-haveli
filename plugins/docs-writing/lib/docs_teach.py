"""docs-teach: files for a teaching workspace: create it, list due reviews, check lessons (stdlib only, Python 3.9).

Purpose: the deterministic half of the `teach` skill, so what was learned lives in files and not in a chat.

Contract:
  docs_teach.py init --dir D --topic T
      Creates MISSION.md, RESOURCES.md, GLOSSARY.md, NOTES.md, lessons/assets/style.css, lessons/assets/quiz.js and
      the folders lessons/, learning-records/. The assets sit under lessons/ because Safari lets a local page read
      only its own folder and below. Prints `created:` or `kept:` per file; an existing file is never
      overwritten. A symlinked D, folder or file refuses the whole run before anything is written.
  docs_teach.py due --dir D [--today YYYY-MM-DD]
      One `due:` line per learning-records/*.md whose front matter `review_after` is today or earlier. A record
      whose `status` starts with `superseded` is skipped; one with no `review_after` is never due. A bad date,
      bad front matter (also a `review_after:` line outside it) or an unreadable record gets its own line and
      exit 1. Prints `nothing due` otherwise.
  docs_teach.py check --dir D
      The shared files in lessons/assets/: style.css and quiz.js exist, quiz.js is the shipped one, and no *.css
      there loads from another host, and no other script sits there. Each lessons/*.html: the rules in
      teach_check.py. A reference page (lessons/ref-*.html) needs no citation or stylesheet.
  due and check need D to hold MISSION.md. A D that starts with `~` is refused.
  Exit 0 clean, 1 findings, 2 usage error or refused.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import teach_check  # noqa: E402
from _vendor import frontmatter, safefs  # noqa: E402
from teach_check import shown  # noqa: E402

ASSET_DIR = os.path.join(LIB, "teach_assets")
ASSET_PATH = "lessons/assets"
FOLDERS = ("lessons", "learning-records", ASSET_PATH)
ASSETS = ("style.css", "quiz.js")
PAGES = (
    ("MISSION.md", "# Mission: {topic}\n\n## Why\n\n## Success looks like\n\n## Limits\n\n## Out of scope\n"),
    ("RESOURCES.md", "# Resources: {topic}\n\nOne line per source that was opened: link, what it covers, date.\n"),
    ("GLOSSARY.md", "# Glossary: {topic}\n"),
    ("NOTES.md", "# Notes: {topic}\n\nHow the learner likes to be taught, and open questions.\n"),
)
DATE = re.compile(r"\d{4}-\d{2}-\d{2}")
_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")
REVIEW_LINE = re.compile(r"^[ \t]*review_after[ \t]*:", re.I | re.M)


class Refused(Exception):
    """A path or argument this tool will not act on (exit 2)."""


def _folder(raw):
    if not raw.strip():
        raise Refused("--dir is empty")
    if raw.startswith("~"):
        raise Refused("refused: write --dir as an absolute path; ~ is not expanded here")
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
    files += [(ASSET_PATH + "/" + name, _asset(name)) for name in ASSETS]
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
        if str(meta.get("status", "")).lower().startswith("superseded"):
            continue
        if "review_after" not in meta:
            if REVIEW_LINE.search(text):
                problems.append("bad front matter: %s (review_after is outside it; --- must be line 1)" % label)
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


def _asset_findings(root):
    """The shared files every lesson relies on."""
    out = []
    for name in ASSETS:
        rel = ASSET_PATH + "/" + name
        try:
            text = safefs.read_text(root, os.path.join(root, *rel.split("/")))
        except FileNotFoundError:
            out.append("%s: missing; run init again" % rel)
        except safefs.SafeFsError as exc:
            out.append("%s: refused: %s" % (rel, exc.reason))
        else:
            if name == "quiz.js" and text.replace("\r\n", "\n") != _asset(name):
                out.append("%s: differs from the shipped file; delete it and run init again" % rel)
    for suffix in (".js", ".mjs"):
        for label, _, _ in _entries(root, ASSET_PATH, suffix):
            if label != ASSET_PATH + "/quiz.js":
                out.append("%s: not allowed; the only script is quiz.js" % label)
    for label, text, problem in _entries(root, ASSET_PATH, ".css"):
        if problem:
            out.append("%s: %s" % (label, problem))
        elif teach_check.css_remote(text):
            out.append("%s: remote @import or url()" % label)
    return list(dict.fromkeys(out))


def check(raw_dir):
    root = _workspace(raw_dir)
    count = 0
    lines = _asset_findings(root)
    for label, text, problem in _entries(root, "lessons", ".html"):
        reference = label.startswith("lessons/ref-")
        count += not reference
        findings = [problem] if problem else teach_check.lesson_findings(text, reference)
        lines += ["%s: %s" % (label, f) for f in findings]
    for line in lines:
        print(line)
    lessons = "%d lesson%s" % (count, "" if count == 1 else "s")
    print("check: %d finding(s) in %s" % (len(lines), lessons) if lines else "check: ok (%s)" % lessons)
    return 1 if lines else 0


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
