"""wf-paths: did an unattended agent change only the paths it was given? (stdlib only, Python 3.9).

Purpose: `/workflow:afk` lets an agent build a slice with nobody watching. The slice names the paths it may touch;
the repo has places no unattended agent may touch at all (secrets, hooks, guards, CI, money paths). This tool
compares the agent's worktree with its base and reports every changed path that is outside the allow list or inside
the deny list. It is a ONE-WAY DOOR check: when anything is unclear it fails, it never guesses. It changes no file.

Contract:
  wf-paths check --worktree WT --base BASE [--branch B] [--allow GLOB ...] [--deny FILE] [--json]
    WT       the top folder of a git worktree (not a subfolder)
    BASE     a branch or commit; the changes are what the worktree holds that BASE does not
    --branch the branch the work must be on: the worktree's HEAD must be that branch (not another branch, not detached),
             so the commits checked are the ones a merge of B brings in
    --allow  globs the agent may change (the slice `paths`); repeatable. None given means nothing is allowed.
    --deny   an extra deny file: a `.json` file with a "deny" list, or one glob per line (`#` comments). It adds to the
             defaults; nothing can remove an entry of data/afk-paths.json.
  A path is checked when it is in any of
    - `git diff --name-only BASE...HEAD` (committed work)         - `git diff --name-only HEAD` (staged and unstaged)
    - untracked files (not ignored)
  Diffs use `--ignore-submodules=none`, so no config hides a gitlink. "Ignored" means only the `.gitignore` files of the
  tree: `.git/info/exclude` and `core.excludesFile` are not read, so neither can hide a file. An ignored `.gitignore`
  is checked like any untracked file (a `.gitignore` that ignores itself cannot hide its folder); the name is compared
  without case, since a case-insensitive file system makes git read `.GitIgnore` too.
  Renames are listed as a deletion plus an addition (`--no-renames`), so the old path of a rename is checked too.
  A path that git ignores is checked against the deny list only (a stray `.env` is still a finding, `__pycache__` is not).
  A path is a violation when it matches the deny list (defaults, `.claude/one-way-doors` of the worktree and of BASE,
  `--deny`), or matches no allow glob, or is a symlink that leaves the worktree or points at a path that is outside the
  allow list or inside the deny list (`src/g -> ../.git`). Deny wins over allow.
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
import hashlib
import json
import os
import re
import stat
import subprocess
import sys
import unicodedata
from collections import namedtuple

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

__all__ = ["PathsError", "Result", "same_repo", "gitdir_fingerprint", "branch_sha", "default_deny", "parse_deny_lines", "load_deny_file", "doors_globs", "deny_globs",
           "glob_match", "denied_by", "allowed", "slice_path_problem", "check", "main_snapshot", "main_changes", "MAIN_LIMIT",
           "render", "main"]

DATA = os.path.join(os.path.dirname(LIB), "data", "afk-paths.json")
DOORS = ".claude/one-way-doors"
MAX_FILE = 256 * 1024

# violations: list of (path, reason), sorted by path; head: the branch commit checked (with --branch), else None
Result = namedtuple("Result", "checked violations head", defaults=(None,))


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
    if re.search(r"[?\[\]{}]", glob):
        return "path %r uses `?`, `[`, `]`, `{` or `}`; afk paths take only `*` and `**`, so the deny check can read them" % glob
    if (not glob.strip() or glob.startswith(("/", "~")) or "\\" in glob or "\0" in glob or re.match(r"^[A-Za-z]:", glob)
            or ".." in glob.replace("\\", "/").split("/")):
        return "path %r is not a relative path inside the repo" % glob
    for d in deny:
        if denied_by(glob, [d]) or any(glob_match(glob, probe, fold=True) for probe in _probes(d)):
            return "paths hit the deny list: `%s` reaches `%s`" % (glob, d)
    return None


# ---------------------------------------------------------------- git

# Config that git reads from the agent-writable repo must not run a program or change what git reports: these win over
# every config file (the same approach as wf_gate.child_env). Filter drivers are refused in _no_exec_config.
GIT_OVERRIDES = (("core.fsmonitor", "false"), ("core.hooksPath", os.devnull), ("core.attributesFile", os.devnull),
                 ("core.sshCommand", "/usr/bin/false"), ("credential.helper", ""), ("core.pager", "cat"),
                 ("diff.external", ""), ("core.untrackedCache", "false"))


def _git_env():
    env = {k: os.environ[k] for k in ("PATH", "HOME", "USER", "LANG", "TMPDIR") if k in os.environ}
    env.update(GIT_TERMINAL_PROMPT="0", GIT_PAGER="cat", LC_ALL="C", GIT_OPTIONAL_LOCKS="0",
               # replace refs and grafts make git show other commits than the ones a merge brings in
               GIT_NO_REPLACE_OBJECTS="1", GIT_GRAFT_FILE=os.devnull,
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull, GIT_ATTR_NOSYSTEM="1",
               GIT_CONFIG_COUNT=str(len(GIT_OVERRIDES)))
    for n, (k, v) in enumerate(GIT_OVERRIDES):
        env["GIT_CONFIG_KEY_%d" % n] = k
        env["GIT_CONFIG_VALUE_%d" % n] = v
    return env


def _git(wt, *args, ok=(0,)):
    git = safefs.safe_which("git", project_root=wt)
    if not git:
        raise PathsError("git was not found in a trusted place")
    env = _git_env()
    try:
        p = subprocess.run([git, "-C", wt, "-c", "core.fsmonitor=false"] + list(args), capture_output=True, env=env,
                           stdin=subprocess.DEVNULL, timeout=120)
    except (OSError, subprocess.SubprocessError) as exc:
        raise PathsError("git %s could not run in %s: %s" % (" ".join(args), wt, exc))
    if p.returncode not in ok:
        raise PathsError("git %s failed (exit %d) in %s: %s" % (" ".join(args), p.returncode, wt,
                                                                p.stderr.decode("utf-8", "replace").strip()[:300] or "no stderr"))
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


DIFF = ("diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=none")
# Only the .gitignore files of the tree: .git/info/exclude and core.excludesFile are agent-writable and must not hide a file.
EXCLUDE = "--exclude-per-directory=.gitignore"


def _is_ignore_file(path):
    return os.path.basename(path).casefold() == ".gitignore"


def changed(wt, base, head="HEAD"):
    """(checked, ignored): the paths to hold against the allow and deny lists, and the ignored files (deny list only)."""
    committed = _names(_git(wt, *DIFF, base + "..." + head, "--"))
    working = _names(_git(wt, *DIFF, "HEAD", "--"))
    untracked = _names(_git(wt, "ls-files", "-z", "--others", EXCLUDE))
    ignored = _names(_git(wt, "ls-files", "-z", "--others", "--ignored", EXCLUDE))
    # A .gitignore that git ignores ignores itself: it would hide its whole folder, so it is checked in full. The name is
    # compared without case: on a case-insensitive file system (macOS) git reads `.GitIgnore` as the folder's ignore file.
    loud = [n for n in ignored if _is_ignore_file(n)]
    checked = sorted(set(committed) | set(working) | set(untracked) | set(loud))
    return checked, sorted(set(ignored) - set(checked))


def branch_sha(path, branch):
    """The commit `refs/heads/<branch>` points at in the repository of `path`."""
    if not branch or not isinstance(branch, str) or branch.startswith("-") or "\0" in branch:
        raise PathsError("%r is not a branch name" % (branch,))
    p = _git(path, "rev-parse", "--verify", "--quiet", "refs/heads/%s^{commit}" % branch, ok=(0, 1))
    if p.returncode != 0:
        raise PathsError("branch %s was not found in %s" % (branch, path))
    return p.stdout.decode("ascii", "replace").strip()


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


def _link_problem(wt, path, allow, deny):
    """Why the symlink at `path` is a finding, or None (also None when it is no symlink). A link inside the list that
    points at `.git`, at an ignored folder or at a denied file would let later writes through it escape every check."""
    full = os.path.join(wt, path)
    if not os.path.islink(full):
        return None
    target = os.path.realpath(full)
    if not (target == wt or target.startswith(wt + os.sep)):
        return "a symlink that leaves the worktree"
    rel = os.path.relpath(target, wt).replace(os.sep, "/")
    if rel == "." or denied_by(rel, deny) or not allowed(rel, allow):
        return "a symlink to %s, which is outside the allow list or inside the deny list" % show(rel)
    return None


MAX_LINK_HOPS = 40


def _tree_modes(wt, head):
    """{path: (mode, blob sha)} of the whole checked commit, from one `git ls-tree -r -z` with no pathspec: no path of the
    change set can be dropped or reinterpreted (a name that starts with `-` or looks like a glob), and the links of the
    tree are all known, so a link can be followed the way the OS follows it."""
    out = {}
    for rec in _git(wt, "ls-tree", "-r", "-z", head).stdout.split(b"\0"):
        if not rec:
            continue
        meta, _, name = rec.partition(b"\t")
        parts = meta.split()
        if len(parts) != 3:
            raise PathsError("git ls-tree printed an entry I cannot read")
        out[name.decode("utf-8", "replace")] = (parts[0].decode("ascii", "replace"), parts[2].decode("ascii", "replace"))
    return out


def _fold(path):
    """The name a case- and normalisation-insensitive file system (macOS, Windows) looks up for `path`."""
    return unicodedata.normalize("NFD", unicodedata.normalize("NFD", path).casefold())


def _odd_name(part):
    """A link-target name that some file system reads as another name: Windows drops a trailing dot or space and maps 8.3
    short names (`VENDOR~1`); HFS+ ignores zero-width and bidi marks (format characters)."""
    return part.endswith((".", " ")) or re.search(r"~[0-9]", part) is not None or \
        any(unicodedata.category(ch) == "Cf" for ch in part)


def _resolve_link(path, target, targets, near=lambda p: False, is_dir=lambda p: True):
    """Where the symlink at `path` (target text `target`) ends, as a path inside the repository, following committed links on
    the way and `..` after them the way the OS does; None when it leaves the repository, is absolute, or loops. `targets` is a
    function path -> link target text for a committed symlink, else None. A target with a NUL is refused: git writes the link
    with symlink(2), which ends the text at the NUL, so the OS follows another path than the whole text names. `near(p)` is
    True when an entry of the tree other than `p` has the same name on a file system that ignores case or Unicode form:
    there the OS may take that entry, elsewhere it does not, so the end is unknown and the link is refused; so is a name
    `_odd_name` flags. `..` must follow a folder of the
    checked tree (`is_dir`): after a name that is missing or a file the OS result depends on the tree that is merged, not on
    this one (main may add a link there), so that is refused too."""
    if not target or "\0" in target or target.startswith("/") or re.match(r"^[A-Za-z]:", target) or "\\" in target:
        return None
    cur = path.split("/")[:-1]
    if any(near("/".join(cur[:k])) for k in range(1, len(cur) + 1)):
        return None
    todo = target.split("/")
    hops = 0
    while todo:
        part = todo.pop(0)
        if part in ("", "."):
            continue
        if part == "..":
            if not cur or not is_dir("/".join(cur)):
                return None
            cur.pop()
            continue
        if _odd_name(part):
            return None
        cur.append(part)
        if near("/".join(cur)):
            return None
        text = targets("/".join(cur))
        if text is not None:
            hops += 1
            if hops > MAX_LINK_HOPS or not text or "\0" in text or text.startswith("/") or re.match(r"^[A-Za-z]:", text) \
                    or "\\" in text:
                return None
            cur.pop()
            todo = text.split("/") + todo
    return "/".join(cur)


def _committed_link_problems(wt, head, paths, allow, deny):
    """[(path, why)] for symlinks and submodule entries of the checked commit. A merge brings this tree, not the working tree:
    a link that was committed and then replaced by a plain file on disk is still in the commit. Targets come from the blobs and
    are followed through the other committed links; a target that leaves the repository, loops, or ends outside the allow list
    or inside the deny list is a finding."""
    tree = _tree_modes(wt, head)
    cache = {}
    dirs = {p.rsplit("/", k)[0] for p in tree for k in range(1, p.count("/") + 1)}
    twins = {}
    for p in list(tree) + list(dirs):
        twins.setdefault(_fold(p), set()).add(p)

    def near(p):
        same = twins.get(_fold(p))
        return bool(same) and same != {p}

    def targets(p):
        entry = tree.get(p)
        if entry is None or entry[0] != "120000":
            return None
        if p not in cache:
            cache[p] = _git(wt, "cat-file", "blob", entry[1]).stdout.decode("utf-8", "replace")
        return cache[p]

    found = []
    for path in sorted(set(paths)):
        entry = tree.get(path)
        if entry is None:
            continue
        mode = entry[0]
        if mode == "160000":
            found.append((path, "a submodule entry (mode 160000) in the checked commit"))
        elif mode == "120000":
            target = targets(path)
            end = _resolve_link(path, target, targets, near, dirs.__contains__)
            if end is None:
                found.append((path, "a committed symlink to %s, which leaves the repository, is absolute or loops" % show(target[:80])))
            elif not end or denied_by(end, deny) or not allowed(end, allow):
                found.append((path, "a committed symlink to %s, which ends at %s: outside the allow list or inside the deny list"
                              % (show(target[:80]), show(end or ".")[:80])))
    return found


def _on_branch(wt, branch):
    if not branch or branch.startswith("-") or "\0" in branch:
        raise PathsError("%r is not a branch name" % branch)
    p = _git(wt, "symbolic-ref", "-q", "HEAD", ok=(0, 1))
    head = p.stdout.decode("utf-8", "replace").strip() if p.returncode == 0 else "a detached HEAD"
    if head != "refs/heads/" + branch:
        raise PathsError("%s is on %s, not on branch %s: the commits a merge of %s brings in would go unchecked"
                         % (wt, head, branch, branch))
    return "refs/heads/" + branch


def _fingerprint_into(out, label, base, rel):
    full = os.path.join(base, rel)
    if os.path.islink(full):
        out[label + rel] = "link:" + os.readlink(full)
    elif os.path.isfile(full):
        h = hashlib.sha256()
        with open(full, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        out[label + rel] = h.hexdigest()
    elif os.path.isdir(full):
        for name in sorted(os.listdir(full)):
            _fingerprint_into(out, label, base, rel + "/" + name)


GITDIR_PARTS = ("config", "config.worktree", "info", "hooks", "objects/info/alternates", "shallow")


def gitdir_fingerprint(path):
    """{name: sha256} of the git files that run code or change what git reports: config, hooks, info (exclude, grafts,
    attributes), alternates, shallow, in the common git folder of `path`. An afk agent must change none of them."""
    common = _common_dir(os.path.realpath(path))
    out = {}
    for rel in GITDIR_PARTS:
        _fingerprint_into(out, "", common, rel)
    return out


def _no_exec_config(wt):
    """Refuse a repo whose config defines a filter driver (`git diff` would run its program on worktree files) or that has
    replace refs (they make the checked commits differ from the merged ones). Both checks run no repo program."""
    p = _git(wt, "config", "-z", "--get-regexp", r"^filter\.", ok=(0, 1))
    keys = sorted({kv.split("\n", 1)[0] for kv in p.stdout.decode("utf-8", "replace").split("\0") if kv})
    if keys:
        raise PathsError("the git config of %s defines filter drivers (%s); wf-paths does not run them" % (wt, ", ".join(keys[:5])))
    refs = _git(wt, "for-each-ref", "--format=%(refname)", "refs/replace/").stdout.decode("utf-8", "replace").split()
    if refs:
        raise PathsError("%s has replace refs (%s): git would show other commits than a merge brings in" % (wt, ", ".join(refs[:3])))


def _own_git_config(wt):
    """A linked worktree's own config.worktree (git reads it with extensions.worktreeConfig): an agent could set hooks there."""
    own = _git(wt, "rev-parse", "--git-dir").stdout.decode("utf-8", "replace").strip()
    own = os.path.realpath(os.path.join(wt, own))
    if own != _common_dir(wt) and os.path.lexists(os.path.join(own, "config.worktree")):
        raise PathsError("%s has its own git config (%s); an afk agent may not add one" % (wt, os.path.join(own, "config.worktree")))


def check(worktree, base, allow, deny, branch=None):
    """Hold every changed path against `allow` and `deny` (plus the doors file of the worktree and of the base). With
    `branch`, the worktree must be on that branch and the committed changes are those of the branch."""
    wt = _worktree(worktree)
    _no_exec_config(wt)
    _base(wt, base)
    ref = _on_branch(wt, branch) if branch is not None else None
    # Resolve the branch commit once: the diff, and what a caller records as checked, is this commit and no later one.
    head = _sha(wt, ref) if ref else "HEAD"
    _own_git_config(wt)
    deny = list(deny) + [g for g in doors_globs(wt) + _doors_at_base(wt, base) if g not in deny]
    paths, ignored = changed(wt, base, head)
    found = []
    for path in paths:
        why = []
        g = denied_by(path, deny)
        if g:
            why.append("inside the deny list (%s)" % g)
        if not allowed(path, allow):
            why.append("outside the allow list")
        link = _link_problem(wt, path, allow, deny)
        if link:
            why.append(link)
        if why:
            found.append((path, "; ".join(why)))
    flagged = {p for p, _ in found}
    for path, why in _committed_link_problems(wt, head, paths, allow, deny):
        if path in flagged:
            found = [(p, w + "; " + why if p == path else w) for p, w in found]
        else:
            found.append((path, why))
    for path in ignored:
        g = denied_by(path, deny)
        if g:
            found.append((path, "inside the deny list (%s); git ignores it, so it is an uncommitted file" % g))
    if ref and (_sha(wt, ref) != head or _on_branch(wt, branch) != ref):
        raise PathsError("branch %s moved while it was checked (was %s); check again" % (branch, head[:12]))
    return Result(len(paths) + len(ignored), sorted(found), head if ref else None)


def _sha(wt, ref):
    p = _git(wt, "rev-parse", "--verify", "--quiet", ref + "^{commit}", ok=(0, 1))
    if p.returncode != 0:
        raise PathsError("%s was not found in %s" % (ref, wt))
    return p.stdout.decode("ascii", "replace").strip()


# ---------------------------------------------------------------- the main checkout

# An unattended agent runs next to the main checkout and the sandbox lets it write there. The edit guard sees only the edit
# tools, so a snapshot taken at `start` and compared after every agent returns catches what the guard cannot see.
MAIN_LIMIT = 100          # changed paths a snapshot holds; more and `start` refuses (the state files have a size limit)
MAIN_PATH_LIMIT = 300
MAIN_BIG = 16 * 1024 * 1024
# The key of the one entry for every ignored .gitignore. It starts with NUL, which no git path can hold, so no file can
# take its place in the snapshot.
IGNORED_GITIGNORES = "\0ignored .gitignore files"
MAIN_SKIP = ("WORKDIR", ".claude/worktrees")     # the work folder and the agents' own checkouts change all the time


def _skipped(path):
    return any(path == s or path.startswith(s + "/") for s in MAIN_SKIP)


def _file_fingerprint(full):
    """What a file holds, in one short string: link target, content hash, or a size marker for a very large file."""
    try:
        st = os.lstat(full)
    except FileNotFoundError:
        return "missing"
    except OSError as exc:
        raise PathsError("cannot read %s: %s" % (full, exc))
    if stat.S_ISLNK(st.st_mode):
        return "link:" + os.readlink(full)
    if stat.S_ISDIR(st.st_mode):
        return "dir"
    if not stat.S_ISREG(st.st_mode):
        return "special"
    if st.st_size > MAIN_BIG:
        return "big:%d:%d" % (st.st_size, st.st_mtime_ns)
    h = hashlib.sha256()
    try:
        with open(full, "rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
    except OSError as exc:
        raise PathsError("cannot read %s: %s" % (full, exc))
    return h.hexdigest()


def main_snapshot(root, deny):
    """{path: "<status> <fingerprint>"} of what is changed in the main checkout at `root`: tracked changes and untracked
    files (git status), plus ignored files that the deny list names (a `.env` that .gitignore hides). WORKDIR and
    `.claude/worktrees` are left out. Read only: git runs without locks, hooks, filters or fsmonitor. More than MAIN_LIMIT
    paths, or a path longer than MAIN_PATH_LIMIT, is an error: the caller refuses to start."""
    root = os.path.realpath(root)
    _no_exec_config(root)
    p = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=all", "--no-renames", "--", ".",
             ":(exclude)WORKDIR", ":(exclude).claude/worktrees")
    snap = {}
    for entry in (e for e in p.stdout.split(b"\0") if e):
        text = entry.decode("utf-8", "replace")
        if len(text) < 4 or text[2] != " ":
            raise PathsError("git status printed an entry I cannot read: %r" % text[:80])
        snap[text[3:]] = text[:2]
    loud = []
    for path in _names(_git(root, "ls-files", "-z", "--others", "--ignored", EXCLUDE)):
        if _skipped(path):
            continue
        if denied_by(path, deny) and path not in snap:
            snap[path] = "!!"
        elif _is_ignore_file(path) and path not in snap:
            loud.append(path)
    if len(snap) > MAIN_LIMIT:
        raise PathsError("the main checkout has %d changed paths (limit %d); commit, stash or remove them before an afk run"
                         % (len(snap), MAIN_LIMIT))
    out = {}
    for path, code in snap.items():
        if len(path) > MAIN_PATH_LIMIT:
            raise PathsError("a changed path of the main checkout is longer than %d characters" % MAIN_PATH_LIMIT)
        out[path] = "%s %s" % (code, _file_fingerprint(os.path.join(root, path)))
    # A .gitignore that git ignores (`*` in a new folder) hides its whole folder from `git status`: every such file is part of
    # the snapshot, as one entry so a node_modules full of them does not count against the limit.
    digest = hashlib.sha256()
    for path in sorted(loud):
        digest.update(("%s\0%s\n" % (path, _file_fingerprint(os.path.join(root, path)))).encode("utf-8", "replace"))
    out[IGNORED_GITIGNORES] = "%d %s" % (len(loud), digest.hexdigest())
    return out


def main_changes(before, now):
    """The paths whose entry differs between two snapshots, sorted."""
    if not isinstance(before, dict) or not isinstance(now, dict):
        raise PathsError("the snapshot of the main checkout is missing; start the slice with `wf-afk start`")
    return sorted(k for k in set(before) | set(now) if before.get(k) != now.get(k))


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
    p.add_argument("--branch", help="the branch the worktree must be on; its commits are the ones checked")
    p.add_argument("--allow", nargs="+", action="extend", default=[], metavar="GLOB")
    p.add_argument("--deny", action="append", default=[], metavar="FILE")
    p.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    try:
        res = check(a.worktree, a.base, a.allow, deny_globs(None, a.deny), a.branch)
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
