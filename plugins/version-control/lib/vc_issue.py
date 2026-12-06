"""vc-issue: draft a public GitHub issue (bug or feature) and its prefilled new-issue URL (stdlib only, Python 3.9).

Purpose: the issue skill writes the facts to a file, this tool checks that nothing private is in them and builds
the text and the link. It never uses the network, never runs gh and writes only the one --out file.

Contract:
  vc-issue draft --kind bug|feature --title T --body-file F [--plugin NAME] [--repo OWNER/NAME] --out FILE
  Exit 2, nothing written, the lines listed (no secret value is printed) when the title or body holds
    - a secret (vendored secretscan), a home path (/Users/<name>/, /home/<name>/) or an email address.
  Repo: --repo, else `git remote get-url origin` (https or ssh form of github.com), else exit 2.
  FILE: "# [plugin] title", a blank line, the body. Created exclusively: an existing file or a link is refused.
  Prints the URL https://github.com/<repo>/issues/new?labels=<bug|enhancement>&title=..&body=.. as the last line;
  when it exceeds 6000 characters the URL has no body and the output says to paste FILE into the issue.
  Exit 2 for any other refusal (bad kind, unreadable body, bad repo).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import urllib.parse

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import vc_exec  # noqa: E402  (the only place that starts a program; resolves git outside the project)
from _vendor import secretscan  # noqa: E402

MAX_URL = 6000
MAX_BODY = 1 << 20
LABELS = {"bug": "bug", "feature": "enhancement"}
REPO_RX = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
HOME_RX = re.compile(r"/(?:Users|home)/[^/\s]+(?:/|$|(?=\s))")
EMAIL_RX = re.compile(r"[\w.+-]+@[\w-]+(?:\.[\w-]+)+")
REMOTE_RXS = (
    re.compile(r"^(?:https?|ssh|git)://(?:[^@/]+@)?github\.com(?::\d+)?/([^/]+/[^/]+?)(?:\.git)?/?$"),
    re.compile(r"^(?:[^@/]+@)?github\.com:([^/]+/[^/]+?)(?:\.git)?/?$"),
)


class Refusal(Exception):
    pass


def find_problems(text):
    """-> [(line number, what)] for secrets, home paths and emails; never the matched value."""
    found = []
    for f in secretscan.scan_text(text):
        found.append((f.line, "secret (%s)" % f.rule_id))
    for n, line in enumerate(text.split("\n"), 1):
        if HOME_RX.search(line):
            found.append((n, "home path"))
        if EMAIL_RX.search(line):
            found.append((n, "email address"))
    return sorted(found)


def parse_remote(url):
    url = url.strip()
    for rx in REMOTE_RXS:
        m = rx.match(url)
        if m:
            return m.group(1)
    return None


def repo_from_git(cwd):
    res = vc_exec.run_git(["remote", "get-url", "origin"], repo_dir=cwd, text=True, capture_err=True, timeout=15)
    if res.rc != 0:
        return None
    return parse_remote(res.out)


def read_body(path):
    try:
        with open(path, "rb") as fh:
            data = fh.read(MAX_BODY + 1)
    except OSError as exc:
        raise Refusal("cannot read --body-file: %s" % exc.strerror)
    if len(data) > MAX_BODY:
        raise Refusal("--body-file is over 1 MiB")
    return data.decode("utf-8", "replace").replace("\r\n", "\n")


def write_new(path, text):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    try:
        fd = os.open(path, flags, 0o666)
    except FileExistsError:
        raise Refusal("--out exists already (or is a link): %s" % path)
    except OSError as exc:
        raise Refusal("cannot create --out: %s" % exc.strerror)
    with os.fdopen(fd, "w", encoding="utf-8") as fh:
        fh.write(text)


def draft(kind, title, body, plugin, repo, out):
    """Return the text to print, or raise Refusal."""
    if kind not in LABELS:
        raise Refusal("--kind must be bug or feature")
    full_title = ("[%s] %s" % (plugin, title)) if plugin else title
    if not full_title.strip():
        raise Refusal("--title is empty")
    if not repo:
        repo = repo_from_git(os.getcwd())
    if not repo or not REPO_RX.match(repo):
        raise Refusal("no GitHub repo: pass --repo OWNER/NAME or run in a repo whose origin is on github.com")
    problems = [("title", n, w) for n, w in find_problems(full_title)]
    problems += [("line", n, w) for n, w in find_problems(body)]
    if problems:
        lines = ["vc-issue: refused, the text holds private data. Remove it and run again."]
        for where, n, what in problems:
            lines.append("  line %d: %s" % (n, what) if where == "line" else "  title: %s" % what)
        raise Refusal("\n".join(lines))
    text = "# %s\n\n%s" % (full_title, body.strip("\n") + "\n")
    base = "https://github.com/%s/issues/new?labels=%s&title=%s" % (
        repo, LABELS[kind], urllib.parse.quote(full_title, safe=""))
    url = base + "&body=" + urllib.parse.quote(body, safe="")
    write_new(out, text)
    if len(url) <= MAX_URL:
        return "%s\n%s" % (out, url)
    return ("%s\nThe link with the body is over %d characters. Open this link, then paste the text of %s "
            "into the issue body:\n%s" % (out, MAX_URL, out, base))


def main(argv):
    ap = argparse.ArgumentParser(prog="vc-issue", description=(__doc__ or "").split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    d = sub.add_parser("draft")
    d.add_argument("--kind", required=True)
    d.add_argument("--title", required=True)
    d.add_argument("--body-file", required=True)
    d.add_argument("--plugin")
    d.add_argument("--repo")
    d.add_argument("--out", required=True)
    try:
        a = ap.parse_args(argv[1:])
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        print(draft(a.kind, a.title, read_body(a.body_file), a.plugin, a.repo, a.out))
    except Refusal as exc:
        print("vc-issue: %s" % exc if not str(exc).startswith("vc-issue:") else str(exc), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
