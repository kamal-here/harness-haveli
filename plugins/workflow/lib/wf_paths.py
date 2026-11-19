"""wf-paths: did an unattended agent change only the paths it was given? (stdlib only, Python 3.9).

Purpose: `/workflow:afk` lets an agent build a slice with nobody watching. The slice names the paths it may touch;
the repo has places no unattended agent may touch at all (secrets, hooks, guards, CI, money paths). This tool
compares the agent's worktree with its base and reports every changed path that is outside the allow list or inside
the deny list. It is a ONE-WAY DOOR check: when anything is unclear it fails, it never guesses. It changes no file.

Contract:
  wf-paths check --worktree WT --base BASE [--allow GLOB ...] [--deny FILE] [--json]
    WT       the top folder of a git worktree (not a subfolder)
    BASE     a branch or commit; the changes are what the worktree holds that BASE does not
    --allow  globs the agent may change (the slice `paths`); repeatable. None given means nothing is allowed.
    --deny   an extra deny file: a `.json` file with a "deny" list, or one glob per line (`#` comments). It adds to the
             defaults; nothing can remove an entry of data/afk-paths.json.
  A path is checked when it is in any of
    - `git diff --name-only BASE...HEAD` (committed work)         - `git diff --name-only HEAD` (staged and unstaged)
    - untracked files (not ignored)
  Renames are listed as a deletion plus an addition (`--no-renames`), so the old path of a rename is checked too.
  A path that git ignores is checked against the deny list only (a stray `.env` is still a finding, `__pycache__` is not).
  A path is a violation when it matches the deny list (defaults, `.claude/one-way-doors` of the worktree and of BASE,
  `--deny`), or matches no allow glob, or is a symlink that leaves the worktree. Deny wins over allow.
  Glob rules: `*` and `?` stay inside one folder name, `**` is any number of folders (also none), a leading dot is matched
  by `*`. Deny matching ignores case and a glob that matches a folder covers everything below it. Allow matching is
  exact and case sensitive; `dir/` means `dir/**`; a bare name is that one path.
  Output: one `violation: <path>: <reason>` line each (control characters escaped, file contents never printed) and a
  summary line; --json prints {ok, checked, violations[path, reason]}.
Exit codes: 0 no violation, 1 at least one violation, 2 the check could not run (bad folder or base, unreadable deny
  file, usage). A caller treats anything but 0 as a failed check.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import fnmatch
import json
import os
import re
import subprocess
import sys
from collections import namedtuple

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

__all__ = ["PathsError", "Result", "same_repo", "default_deny", "parse_deny_lines", "load_deny_file", "doors_globs", "deny_globs",
           "glob_match", "denied_by", "allowed", "slice_path_problem", "check", "render", "main"]

DATA = os.path.join(os.path.dirname(LIB), "data", "afk-paths.json")
DOORS = ".claude/one-way-doors"
MAX_FILE = 256 * 1024

Result = namedtuple("Result", "checked violations")   # violations: list of (path, reason), sorted by path


class PathsError(Exception):
    """The check cannot run (exit 2): the caller must treat it as a failed check."""


# ---------------------------------------------------------------- the deny list

def default_deny(path=None):
    path = path or DATA
    try:
        with open(path, encoding="utf-8") as fh:
            data = json.load(fh)
        out = list(data["deny"]) + list(data.get("extra_deny", []))
        if not out or not all(isinstance(g, str) and g for g in out):
            raise ValueError("deny must be a non-empty list of globs")
    except (OSError, ValueError, KeyError, TypeError) as exc:
        raise PathsError("cannot use %s: %s" % (path, exc))
    return out


def parse_deny_lines(text):
    out = []
    for line in text.splitlines():
        line = line.strip()
        if line and not line.startswith("#"):
            out.append(line)
    return out


def load_deny_file(path):
    """A user-given deny file: `.json` with a "deny" list, else one glob per line."""
    try:
        with open(path, "rb") as fh:
            raw = fh.read(MAX_FILE + 1)
    except OSError as exc:
        raise PathsError("cannot read the deny file %s: %s" % (path, exc))
    if len(raw) > MAX_FILE:
        raise PathsError("the deny file %s is over %d bytes" % (path, MAX_FILE))
    text = raw.decode("utf-8", "replace")
    if path.lower().endswith(".json"):
        try:
            data = json.loads(text)
            globs = data["deny"] if isinstance(data, dict) else data
            if not isinstance(globs, list) or not all(isinstance(g, str) for g in globs):
                raise ValueError("expected a list of globs under \"deny\"")
        except (ValueError, KeyError) as exc:
            raise PathsError("cannot use the deny file %s: %s" % (path, exc))
        return [g.strip() for g in globs if g.strip()]
    return parse_deny_lines(text)


def doors_globs(root):
    """The globs of <root>/.claude/one-way-doors; [] when the file is absent. A link or unreadable file is an error."""
    path = os.path.join(root, DOORS)
    try:
        return parse_deny_lines(safefs.read_text(root, path, limit=MAX_FILE))
    except FileNotFoundError:
        return []
    except (OSError, safefs.SafeFsError) as exc:
        raise PathsError("cannot read %s: %s" % (path, exc))


def deny_globs(root=None, files=()):
    """Defaults, then the doors file of `root`, then each deny file; order kept, duplicates dropped."""
    out = default_deny()
    if root:
        out += doors_globs(root)
    for f in files or ():
        out += load_deny_file(f)
    seen, res = set(), []
    for g in out:
        if g not in seen:
            seen.add(g)
            res.append(g)
    return res


# ---------------------------------------------------------------- globs

def _segments(text):
    text = text.strip()
    while text.startswith("./"):
        text = text[2:]
    parts = [p for p in text.split("/") if p not in ("", ".")]
    return parts


def glob_match(pattern, path, fold=False):
    """Does `pattern` match `path`? `**` is any number of folders, also none."""
    if fold:
        pattern, path = pattern.casefold(), path.casefold()
    pat, segs = _segments(pattern), _segments(path)
    memo = {}

    def m(i, j):
        key = (i, j)
        if key in memo:
            return memo[key]
        if i == len(pat):
            r = j == len(segs)
        elif pat[i] == "**":
            r = any(m(i + 1, k) for k in range(j, len(segs) + 1))
        else:
            r = j < len(segs) and fnmatch.fnmatchcase(segs[j], pat[i]) and m(i + 1, j + 1)
        memo[key] = r
        return r

    return m(0, 0)


def denied_by(path, globs):
    """The first deny glob that matches `path` or one of its parent folders (ignoring case), else None."""
    segs = _segments(path)
    for g in globs:
        for k in range(1, len(segs) + 1):
            if glob_match(g, "/".join(segs[:k]), fold=True):
                return g
    return None


def allowed(path, allow):
    for g in allow:
        g = g.strip()
        if g.endswith("/"):
            g += "**"
        if g and glob_match(g, path):
            return True
    return False


def _probes(deny):
    """Two concrete paths a deny glob stands for: wildcards as one letter, and with its `**` folders dropped."""
    segs = _segments(deny)
    plain = [("x" if s == "**" else re.sub(r"[*?]|\[[^\]]*\]", "x", s)) for s in segs]
    dropped = [re.sub(r"[*?]|\[[^\]]*\]", "x", s) for s in segs if s != "**"]
    return [p for p in ("/".join(plain), "/".join(dropped)) if p]


def slice_path_problem(glob, deny):
    """Why a slice may not use `glob` as an afk allow glob, or None: it leaves the repo, or it names a denied place.

    A glob names a denied place when it, read as a path, sits in a deny glob, or when it matches a path a deny glob stands
    for (`plugins/**` covers `plugins/version-control/**`). `src/**` does not hit `**/*secret*`: the end of the iteration
    still checks every changed path."""
    if (not glob.strip() or glob.startswith(("/", "~")) or "\\" in glob or "\0" in glob or re.match(r"^[A-Za-z]:", glob)
            or ".." in glob.replace("\\", "/").split("/")):
        return "path %r is not a relative path inside the repo" % glob
    for d in deny:
        if denied_by(glob, [d]) or any(glob_match(glob, probe, fold=True) for probe in _probes(d)):
            return "paths hit the deny list: `%s` reaches `%s`" % (glob, d)
    return None


# ---------------------------------------------------------------- git

def _git(wt, *args, ok=(0,)):
    git = safefs.safe_which("git", project_root=wt)
    if not git:
        raise PathsError("git was not found in a trusted place")
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C", GIT_OPTIONAL_LOCKS="0")
    try:
        p = subprocess.run([git, "-C", wt, "-c", "core.fsmonitor=false"] + list(args), capture_output=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PathsError("git failed: %s" % exc)
    if p.returncode not in ok:
        raise PathsError("git %s failed: %s" % (" ".join(args[:2]), p.stderr.decode("utf-8", "replace").strip()[:300]))
    return p


def _names(p):
    return [n.decode("utf-8", "replace") for n in p.stdout.split(b"\0") if n]


def _worktree(wt):
    wt = os.path.realpath(wt)
    if not os.path.isdir(wt):
        raise PathsError("%s is not a folder" % wt)
    top = _git(wt, "rev-parse", "--show-toplevel").stdout.decode("utf-8", "replace").strip()
    if not top or os.path.realpath(top) != wt:
        raise PathsError("%s is not the top folder of a git worktree" % wt)
    return wt


def _base(wt, base):
    if not base or base.startswith("-") or "\0" in base:
        raise PathsError("%r is not a branch or commit" % base)
    p = _git(wt, "rev-parse", "--verify", "--quiet", base + "^{commit}", ok=(0, 1))
    if p.returncode != 0:
        raise PathsError("the base %s was not found in %s" % (base, wt))


def changed(wt, base):
    """(checked, ignored): the paths to hold against the allow and deny lists, and the ignored files (deny list only)."""
    committed = _names(_git(wt, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv",
                            base + "...HEAD", "--"))
    working = _names(_git(wt, "diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "HEAD", "--"))
    untracked = _names(_git(wt, "ls-files", "-z", "--others", "--exclude-standard"))
    ignored = _names(_git(wt, "ls-files", "-z", "--others", "--ignored", "--exclude-standard"))
    checked = sorted(set(committed) | set(working) | set(untracked))
    return checked, sorted(set(ignored) - set(checked))


def _common_dir(path):
    out = _git(path, "rev-parse", "--git-common-dir").stdout.decode("utf-8", "replace").strip()
    return os.path.realpath(os.path.join(path, out))


def same_repo(worktree, repo):
    """True when `worktree` is a checkout of the repository at `repo` (the same git common dir): a builder cannot point the
    check at a clean decoy repository."""
    return _common_dir(os.path.realpath(worktree)) == _common_dir(os.path.realpath(repo))


def _doors_at_base(wt, base):
    p = _git(wt, "cat-file", "-p", "%s:%s" % (base, DOORS), ok=(0, 128))
    return parse_deny_lines(p.stdout.decode("utf-8", "replace")) if p.returncode == 0 else []


def _leaves(wt, path):
    full = os.path.join(wt, path)
    if not os.path.islink(full):
        return False
    target = os.path.realpath(full)
    return not (target == wt or target.startswith(wt + os.sep))


def check(worktree, base, allow, deny):
    """Hold every changed path against `allow` and `deny` (plus the doors file of the worktree and of the base)."""
    wt = _worktree(worktree)
    _base(wt, base)
    deny = list(deny) + [g for g in doors_globs(wt) + _doors_at_base(wt, base) if g not in deny]
    paths, ignored = changed(wt, base)
    found = []
    for path in paths:
        why = []
        g = denied_by(path, deny)
        if g:
            why.append("inside the deny list (%s)" % g)
        if not allowed(path, allow):
            why.append("outside the allow list")
        if _leaves(wt, path):
            why.append("a symlink that leaves the worktree")
        if why:
            found.append((path, "; ".join(why)))
    for path in ignored:
        g = denied_by(path, deny)
        if g:
            found.append((path, "inside the deny list (%s); git ignores it, so it is an uncommitted file" % g))
    return Result(len(paths) + len(ignored), sorted(found))


# ---------------------------------------------------------------- output

def show(text):
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: m.group().encode("unicode_escape").decode("ascii"), text)


def render(res):
    lines = ["violation: %s: %s" % (show(p), why) for p, why in res.violations]
    lines.append("wf-paths: %d path(s) checked, %d violation(s)" % (res.checked, len(res.violations)))
    return "\n".join(lines) + "\n"


def to_json(res):
    return json.dumps({"ok": not res.violations, "checked": res.checked,
                       "violations": [{"path": show(p), "reason": why} for p, why in res.violations]},
                      indent=2, sort_keys=True, ensure_ascii=False) + "\n"


def main(argv=None):
    ap = argparse.ArgumentParser(prog="wf-paths", description="Check the changed paths of a worktree")
    sub = ap.add_subparsers(dest="cmd")
    sub.required = True
    p = sub.add_parser("check", help="list changed paths outside the allow list or inside the deny list")
    p.add_argument("--worktree", required=True)
    p.add_argument("--base", required=True)
    p.add_argument("--allow", nargs="+", action="extend", default=[], metavar="GLOB")
    p.add_argument("--deny", action="append", default=[], metavar="FILE")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        res = check(a.worktree, a.base, a.allow, deny_globs(None, a.deny))
    except PathsError as exc:
        print("wf-paths: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, safefs.SafeFsError) as exc:
        print("wf-paths: %s" % exc, file=sys.stderr)
        return 2
    sys.stdout.write(to_json(res) if a.json else render(res))
    return 1 if res.violations else 0


if __name__ == "__main__":
    sys.exit(main())
