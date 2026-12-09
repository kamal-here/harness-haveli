"""docs-teach: files for a teaching workspace: create it, list due reviews, build and check pages (stdlib only, Python 3.9).

Purpose: the deterministic half of the `teach` skill, so what was learned lives in files and not in a chat.

Contract:
  docs_teach.py init --dir D --topic T
      Creates MISSION.md, RESOURCES.md, GLOSSARY.md, NOTES.md and the folders lessons/, learning-records/. Prints
      `created:` or `kept:` per file; an existing file is never overwritten. A symlinked D, folder or file refuses
      the whole run before anything is written.
  docs_teach.py due --dir D [--today YYYY-MM-DD]
      One `due:` line per learning-records/*.md whose front matter `review_after` is today or earlier. A record
      whose `status` starts with `superseded` is skipped; one with no `review_after` is never due. A bad date,
      bad front matter (also a `review_after:` line outside it) or an unreadable record gets its own line and
      exit 1. Prints `nothing due` otherwise.
  docs_teach.py build --dir D
      Rewrites each lessons/*.html as one self-contained page around its body (teach_page.py). Prints `built:` or
      `kept:` per page; a file it cannot rewrite without losing text gets a line and exit 1.
  docs_teach.py check --dir D
      Each lessons/*.html: it is what build would write, and its body passes teach_check.py. A reference page
      (lessons/ref-*.html) needs no citation.
  due, build and check need D to hold MISSION.md. A D that starts with `~` is refused.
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
import teach_page  # noqa: E402
from _vendor import frontmatter, safefs  # noqa: E402
from teach_check import shown  # noqa: E402

FOLDERS = ("lessons", "learning-records")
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


def init(raw_dir, raw_topic):
    topic = " ".join(_CTRL.sub(" ", raw_topic).split())
    if not topic:
        raise Refused("--topic is empty")
    root = _folder(raw_dir)
    files = [(rel, text.format(topic=topic)) for rel, text in PAGES]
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


def _entries(root, folder, suffix, errors="replace"):
    """Yield (name, label, text, problem) for each folder/*suffix; links and special files are reported, not read."""
    base = os.path.join(root, folder)
    if not os.path.isdir(base):
        return
    for name in sorted(os.listdir(base)):
        if not name.lower().endswith(suffix):
            continue
        label = shown("%s/%s" % (folder, name))
        try:
            yield name, label, safefs.read_text(root, os.path.join(base, name), errors=errors), None
        except UnicodeDecodeError:
            yield name, label, None, "not UTF-8; save it as UTF-8"
        except safefs.SafeFsError as exc:
            yield name, label, None, "refused: %s" % exc.reason
        except OSError as exc:
            yield name, label, None, "cannot read: %s" % (exc.strerror or "OSError")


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
    for _, label, text, problem in _entries(root, "learning-records", ".md"):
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


def build(raw_dir):
    root = _workspace(raw_dir)
    problems = 0
    # Strict decoding: build writes the text back, so a replaced character would be lost for good.
    for name, label, text, problem in _entries(root, "lessons", ".html", "strict"):
        body = None
        if not problem:
            body, problem = teach_page.body_of(text)
        if problem:
            print("%s: %s" % (label, problem))
            problems += 1
            continue
        page = teach_page.build(body, name[:-len(".html")])
        if len(page.encode("utf-8")) > safefs.DEFAULT_LIMIT:
            print("%s: the built page would be larger than %d bytes" % (label, safefs.DEFAULT_LIMIT))
            problems += 1
        elif page == text:
            print("kept: " + label)
        else:
            safefs.write_text_atomic(root, os.path.join(root, "lessons", name), page)
            print("built: " + label)
    return 1 if problems else 0


def _page_findings(name, text):
    body, problem = teach_page.body_of(text)
    if problem:
        return [problem]
    if len(teach_page.build(body, name[:-len(".html")]).encode("utf-8")) > safefs.DEFAULT_LIMIT:
        return ["the built page would be larger than %d bytes" % safefs.DEFAULT_LIMIT]
    stale = [] if teach_page.build(body, name[:-len(".html")]) == text else ["not built or changed; run docs-teach build"]
    return stale + teach_check.lesson_findings(body, name.startswith("ref-"))


def check(raw_dir):
    root = _workspace(raw_dir)
    count = 0
    lines = []
    for name, label, text, problem in _entries(root, "lessons", ".html", "strict"):
        count += not name.startswith("ref-")
        findings = [problem] if problem else _page_findings(name, text)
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
                       ("build", "wrap each page"), ("check", "check the pages")):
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
        return build(a.dir) if a.command == "build" else check(a.dir)
    except (Refused, safefs.SafeFsError) as exc:
        print("docs-teach: %s" % shown(exc, 300), file=sys.stderr)
    except OSError as exc:
        print("docs-teach: refused: %s" % shown(exc, 300), file=sys.stderr)
    return 2


if __name__ == "__main__":
    sys.exit(main())
