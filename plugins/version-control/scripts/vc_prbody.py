"""vc-prbody: render a merge message (or PR body) from git log, --stat and the user's notes.

Purpose: the pr skill writes this file, then prints `git merge --no-ff -F <file> <branch>` for the user.

Contract:
  vc-prbody --branch B [--base main] --door one-way|two-way --blast TEXT
            [--what TEXT]... [--evidence TEXT]... [--title TEXT] [--out FILE] [--repo DIR]
  Sections: title line, What changed, Commits (git log), Files (git diff --stat), Evidence, Merge Danger.
  Headings are underlined, never `#`, so `git merge -F` keeps them under any cleanup mode.
  A one-way door adds the line that recommends the Opus reviewer and the security-auditor.
  Exit 2 on a missing option or an unknown branch. Reads git only (log, diff --stat).
"""
import argparse
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

import vc_exec  # noqa: E402  (the only place that starts a program; resolves git outside the project)

ONE_WAY = ("One-way door: hard to undo once merged. Run the Opus reviewer and the security-auditor "
           "before you merge.")
TWO_WAY = "Two-way door: `git revert -m 1 <merge-commit>` undoes it."
MAX_FILE_LINES = 30  # a wide branch must not turn the merge message into hundreds of stat lines


def _git(repo, *args):
    res = vc_exec.run_git(list(args), repo_dir=repo, text=True, capture_err=True, timeout=30)
    if res.rc is None:
        raise RuntimeError("git could not be run (none found outside the project, or it timed out)")
    if res.rc != 0:
        raise RuntimeError(res.err.strip() or "git %s failed" % args[0])
    return res.out


def _section(title, lines):
    return [title, "-" * len(title)] + list(lines) + [""]


def _cap_stat(stat, base, branch):
    """git's --stat is one line per file plus a summary line; keep the first MAX_FILE_LINES files and the summary."""
    if len(stat) <= MAX_FILE_LINES + 1:
        return stat
    files, summary = stat[:-1], stat[-1]
    hidden = len(files) - MAX_FILE_LINES
    return files[:MAX_FILE_LINES] + [
        "... %d more files: git diff --stat %s...%s" % (hidden, base, branch), summary]


def render(branch, base, door, blast, what, evidence, title, repo="."):
    """Return the merge message text."""
    rng = "%s..%s" % (base, branch)
    log = _git(repo, "log", "--reverse", "--format=%h %s", rng).splitlines()
    stat = _git(repo, "diff", "--stat", "--no-ext-diff", "--no-textconv", "%s...%s" % (base, branch)).rstrip().splitlines()
    stat = _cap_stat(stat, base, branch)
    out = [title or "Merge branch '%s'" % branch, ""]
    out += _section("What changed", what or ["(write the change as pseudocode or a small diagram)"])
    out += _section("Commits", ["- " + l for l in log] or ["(none)"])
    out += _section("Files", stat or ["(no file changes)"])
    out += _section("Evidence", ["- " + e for e in evidence] or ["- (no tests run)"])
    out += _section("Merge Danger", [ONE_WAY if door == "one-way" else TWO_WAY, "Blast radius: " + blast])
    return "\n".join(out).rstrip() + "\n"


def main(argv):
    ap = argparse.ArgumentParser(prog="vc-prbody", description=__doc__.split("\n")[0])
    ap.add_argument("--branch", required=True)
    ap.add_argument("--base", default="main")
    ap.add_argument("--door", required=True, choices=["one-way", "two-way"])
    ap.add_argument("--blast", required=True)
    ap.add_argument("--what", action="append", default=[])
    ap.add_argument("--evidence", action="append", default=[])
    ap.add_argument("--title")
    ap.add_argument("--out")
    ap.add_argument("--repo", default=".")
    try:
        a = ap.parse_args(argv[1:])
    except SystemExit as exc:
        return 0 if exc.code == 0 else 2
    try:
        text = render(a.branch, a.base, a.door, a.blast, a.what, a.evidence, a.title, a.repo)
    except RuntimeError as exc:
        print("vc-prbody: %s" % exc, file=sys.stderr)
        return 2
    if a.out:
        with open(a.out, "w", encoding="utf-8") as fh:
            fh.write(text)
        print(a.out)
    else:
        sys.stdout.write(text)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
