"""Read-only git state for the guard (stdlib only, Python 3.9).

Purpose: the decision table needs a few facts about the target repo (HEAD, config, whether a
branch is merged, whether paths have changes). This module reads them with short, local,
hook-safe git calls (PR-S), a 2 s timeout, no network. Every call goes through lib/vc_exec.py
(an absolute git outside the project, `-c core.fsmonitor=false -c core.hooksPath=/dev/null
-c diff.external= --no-optional-locks -C <dir> ...`). A call that reads worktree files (`status`,
`diff` against the worktree) makes git run clean filters, so it is locked down too (audit P2-1):
`safe.bareRepository=explicit`, no system config, an empty attribute source, and every filter
driver the repo config names emptied (an attribute source does not cover $GIT_DIR/info/attributes
of a nested repo). Submodule worktrees are not inspected (`--ignore-submodules=dirty`): git would
start a child status inside the submodule. FakeState gives tests the same interface without a repo.

Contract:
  Repo(dir, git_dir, work_tree)          dir None means "unknown location"
  Config(entries)  .get(key) .all(key) .regexp(pattern) .truthy(key)
  RealState().config/head/has_commits/... see StateBase for the full interface
Every method returns None (or a documented sentinel) when the answer cannot be read; callers
must treat None as "unknown" and never as "no".

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import os
import re
from collections import namedtuple

import vc_exec

__all__ = ["Repo", "Config", "norm_key", "StateBase", "RealState", "FakeState", "GIT_TIMEOUT"]

GIT_TIMEOUT = 2.0
TOTAL_BUDGET = 6.0     # seconds of git time per guard call; the hook itself times out at 10
Repo = namedtuple("Repo", "dir git_dir work_tree")
Repo.__new__.__defaults__ = (None, None)


def norm_key(key):
    """Config key normal form: section and variable lower-case, subsection as written."""
    first = key.find(".")
    last = key.rfind(".")
    if first < 0:
        return key.lower()
    if first == last:
        return key[:first].lower() + "." + key[first + 1:].lower()
    return key[:first].lower() + "." + key[first + 1:last] + "." + key[last + 1:].lower()


class Config(object):
    def __init__(self, entries=None):
        self.entries = [(norm_key(k), v) for k, v in (entries or [])]

    def all(self, key):
        k = norm_key(key)
        return [v for kk, v in self.entries if kk == k]

    def get(self, key, default=None):
        vals = self.all(key)
        return vals[-1] if vals else default

    def regexp(self, pattern):
        rx = re.compile(pattern, re.I)
        return [(k, v) for k, v in self.entries if rx.search(k)]

    def truthy(self, key):
        v = self.get(key)
        if v is None:
            return None
        return v.strip().lower() in ("true", "yes", "on", "1", "") if v is not None else None

    def with_overlay(self, extra):
        return Config(self.entries + list(extra))


class StateBase(object):
    """Interface. Every method may return None for 'unknown'."""

    def config(self, repo):
        raise NotImplementedError

    def head(self, repo):
        """('branch', name) | ('detached', None) | ('norepo', None) | ('unknown', None)"""
        raise NotImplementedError

    def budget_left(self):
        """Seconds of the per-call time budget that are left (callers that run other programs keep to it)."""
        return TOTAL_BUDGET

    def spend(self, seconds):
        """Charge `seconds` spent outside this class (gitleaks) to the budget."""

    def neutral_config(self, repo, diff_drivers=False):
        """(config pairs that lock a tool's git calls down, object format) or None when the repo config cannot be read."""
        return ([], None)


class RealState(StateBase):
    def __init__(self):
        self._cache = {}
        self._spent = 0.0

    # -- plumbing
    def _git(self, repo, args, env_extra=None, binary=False, lockdown=False):
        """(returncode | None, output). `lockdown`: the call reads worktree files (see the module docstring)."""
        if self._spent >= TOTAL_BUDGET:
            return None, ""
        filters, fmt = (), None
        if lockdown:
            lock = self.neutral_config(repo)
            if lock is None:
                return None, ""
            filters, fmt = lock
        import time
        t0 = time.time()
        res = vc_exec.run_git(list(args), repo_dir=(repo.dir if repo is not None else None) or None,
                              git_dir=repo.git_dir if repo is not None else None,
                              work_tree=repo.work_tree if repo is not None else None, lockdown=lockdown,
                              filters=filters, object_format=fmt, env_extra=env_extra,
                              timeout=min(GIT_TIMEOUT, max(0.05, TOTAL_BUDGET - self._spent)),
                              extra_roots=(repo.dir,) if repo is not None and repo.dir else ())
        self._spent += time.time() - t0
        if res.rc is None:
            return None, ""
        return res.rc, (res.out if binary else res.out.decode("utf-8", "replace"))

    def _cached(self, key, fn):
        if key not in self._cache:
            self._cache[key] = fn()
        return self._cache[key]

    # -- budget
    def budget_left(self):
        return max(0.0, TOTAL_BUDGET - self._spent)

    def spend(self, seconds):
        self._spent += max(0.0, float(seconds))

    # -- interface
    def _entries(self, repo):
        """[(key, value)] of the effective config, or None when git could not read it."""
        def load():
            rc, out = self._git(repo, ["config", "--list", "--null"])
            if rc != 0:
                return None
            entries = []
            for rec in out.split("\0"):
                if not rec:
                    continue
                k, _, v = rec.partition("\n")
                entries.append((k, v))
            return entries
        return self._cached(("cfg-entries", repo), load)

    def config(self, repo):
        return self._cached(("cfg", repo), lambda: Config(self._entries(repo) or []))

    def neutral_config(self, repo, diff_drivers=False):
        entries = self._entries(repo)
        if entries is None:
            return None
        norm = [(norm_key(k), v) for k, v in entries]
        fmt = None
        for k, v in norm:
            if k == "extensions.objectformat":
                fmt = v.strip().lower()
        return vc_exec.neutralizing_config(norm, diff_drivers), fmt

    def head(self, repo):
        if repo is None or not repo.dir:
            return ("unknown", None)

        def load():
            rc, out = self._git(repo, ["symbolic-ref", "-q", "HEAD"])
            if rc == 0:
                ref = out.strip()
                return ("branch", ref[len("refs/heads/"):] if ref.startswith("refs/heads/") else ref)
            if rc == 1:
                return ("detached", None)
            if rc is None:
                return ("unknown", None)
            return ("norepo", None)
        return self._cached(("head", repo), load)

    def has_commits(self, repo):
        rc, _ = self._git(repo, ["rev-parse", "--verify", "-q", "HEAD"])
        return None if rc is None else rc == 0

    def repo_empty(self, repo):
        rc, out = self._git(repo, ["rev-list", "-n", "1", "--all"])
        if rc is None:
            return None
        return rc == 0 and not out.strip()

    def ref_exists(self, repo, ref):
        rc, _ = self._git(repo, ["rev-parse", "--verify", "-q", ref])
        return None if rc is None else rc == 0

    def branch_exists(self, repo, name):
        return self.ref_exists(repo, "refs/heads/" + name)

    def tag_exists(self, repo, name):
        return self.ref_exists(repo, "refs/tags/" + name)

    def rev_exists(self, repo, name):
        rc, _ = self._git(repo, ["rev-parse", "--verify", "-q", name + "^{object}"])
        return None if rc is None else rc == 0

    def remote_heads(self, repo):
        rc, out = self._git(repo, ["for-each-ref", "--format=%(symref)", "refs/remotes/*/HEAD"])
        if rc != 0:
            return []
        names = []
        for line in out.splitlines():
            m = re.match(r"^refs/remotes/[^/]+/(.+)$", line.strip())
            if m:
                names.append(m.group(1))
        return names

    def local_branches(self, repo):
        rc, out = self._git(repo, ["for-each-ref", "--format=%(refname:short)", "refs/heads"])
        return out.split() if rc == 0 else []

    def is_ancestor(self, repo, a, b):
        rc, _ = self._git(repo, ["merge-base", "--is-ancestor", a, b])
        if rc is None:
            return None
        return rc == 0

    def changes(self, repo, pathspecs=None, untracked=False):
        """Paths (relative to the repo top) with changes, or None when unknown."""
        args = ["status", "--porcelain", "-z", "--ignore-submodules=dirty", "--untracked-files=" + ("all" if untracked else "no")]
        if pathspecs:
            args += ["--"] + list(pathspecs)
        rc, out = self._git(repo, args, lockdown=True)
        if rc != 0:
            return None
        recs = out.split("\0")
        paths = []
        i = 0
        while i < len(recs):
            r = recs[i]
            i += 1
            if len(r) < 4:
                continue
            paths.append(r[3:])
            if r[0] in "RC":
                i += 1
        return paths

    def staged_names(self, repo):
        rc, out = self._git(repo, ["diff", "--cached", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv"])
        return None if rc != 0 else [p for p in out.split("\0") if p]

    def tracked_changed_names(self, repo):
        # compares the worktree with HEAD: git runs clean filters on stat-dirty files, so the call is locked down
        base = ["diff", "--name-only", "-z", "--no-renames", "--no-ext-diff", "--no-textconv", "--ignore-submodules=dirty"]
        rc, out = self._git(repo, base + ["HEAD"], lockdown=True)
        if rc != 0:
            rc, out = self._git(repo, base, lockdown=True)
        return None if rc != 0 else [p for p in out.split("\0") if p]

    def staged_diff(self, repo):
        # --no-textconv: a textconv driver from the repo config would run here, outside the sandbox
        rc, out = self._git(repo, ["diff", "--cached", "-U0", "--no-color", "--no-ext-diff", "--no-textconv", "--no-renames"])
        return out if rc == 0 else None

    def toplevel(self, repo):
        def load():
            rc, out = self._git(repo, ["rev-parse", "--show-toplevel"])
            return out.strip() if rc == 0 and out.strip() else None
        return self._cached(("top", repo), load)

    def git_dirs(self, repo):
        """(git_dir, common_dir) absolute, or None."""
        def load():
            rc, out = self._git(repo, ["rev-parse", "--absolute-git-dir", "--git-common-dir"])
            if rc != 0:
                return None
            lines = out.splitlines()
            if len(lines) < 2:
                return None
            gd = lines[0].strip()
            cd = lines[1].strip()
            if not os.path.isabs(cd):
                cd = os.path.normpath(os.path.join(repo.dir or ".", cd))
            return (gd, cd)
        return self._cached(("gd", repo), load)

    def eval_sub(self, repo, argv):
        rc, out = self._git(repo, list(argv))
        if rc != 0:
            return None
        return out.rstrip("\n")

    def rebase_head(self, repo):
        gd = self.git_dirs(repo)
        if not gd:
            return None
        for d in ("rebase-merge", "rebase-apply"):
            p = os.path.join(gd[0], d, "head-name")
            try:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    ref = fh.read().strip()
            except OSError:
                continue
            if ref.startswith("refs/heads/"):
                return ref[len("refs/heads/"):]
            return ref or None
        return None

    def prev_branch(self, repo, n):
        rc, out = self._git(repo, ["rev-parse", "--abbrev-ref", "@{-%d}" % n])
        return out.strip() if rc == 0 and out.strip() else None

    def inside_work_tree(self, path):
        rc, out = self._git(Repo(path), ["rev-parse", "--is-inside-work-tree"])
        return rc == 0 and out.strip() == "true"


class FakeState(StateBase):
    """In-memory state for tests. All answers are plain attributes; per-repo overrides go in
    `repos` (a dict keyed by Repo.dir) and may hold any of the same attribute names."""

    def __init__(self, head="feat/x", cfg=None, branches=("main", "feat/x"), tags=(), merged=(),
                 changes=(), untracked=(), staged=(), staged_diff="", tracked_changed=(), remotes=("origin",),
                 remote_heads=(), commits=True, empty=False, subs=None, toplevel="/r", rebase_head=None,
                 unknown_repo_ok=True, remote_tracking=(), in_place_root_in_git=True, prev=None):
        self.attrs = dict(head=head, branches=set(branches), tags=set(tags), merged=set(merged),
                          changes=list(changes), untracked=list(untracked), staged=list(staged),
                          staged_diff=staged_diff, tracked_changed=list(tracked_changed),
                          remote_heads=list(remote_heads), commits=commits, empty=empty,
                          toplevel=toplevel, rebase_head=rebase_head, remote_tracking=set(remote_tracking))
        entries = []
        for k, v in (cfg or {}).items():
            if isinstance(v, (list, tuple)):
                entries.extend((k, x) for x in v)
            else:
                entries.append((k, v))
        for r in remotes:
            entries.append(("remote.%s.url" % r, "https://example.invalid/%s.git" % r))
        self._config = Config(entries)
        self.subs = subs or {}
        self.repos = {}
        self.in_place_root_in_git = in_place_root_in_git
        self.prev = prev or {}
        self.calls = []

    def _a(self, repo, name):
        if repo is not None:
            for key in (repo.git_dir, repo.dir):
                if key in self.repos and name in self.repos[key]:
                    return self.repos[key][name]
        return self.attrs[name]

    def config(self, repo):
        if repo is not None and repo.dir in self.repos and "cfg" in self.repos[repo.dir]:
            return Config(self.repos[repo.dir]["cfg"])
        return self._config

    def head(self, repo):
        if repo is None or not repo.dir:
            return ("unknown", None)
        h = self._a(repo, "head")
        if h is None:
            return ("detached", None)
        if h == "<norepo>":
            return ("norepo", None)
        return ("branch", h)

    def has_commits(self, repo):
        return self._a(repo, "commits")

    def repo_empty(self, repo):
        return self._a(repo, "empty")

    def ref_exists(self, repo, ref):
        if ref.startswith("refs/heads/"):
            return ref[len("refs/heads/"):] in self._a(repo, "branches")
        if ref.startswith("refs/tags/"):
            return ref[len("refs/tags/"):] in self._a(repo, "tags")
        if ref.startswith("refs/remotes/"):
            return ref[len("refs/remotes/"):] in self._a(repo, "remote_tracking")
        return ref in self._a(repo, "branches") or ref in self._a(repo, "tags")

    def branch_exists(self, repo, name):
        return name in self._a(repo, "branches")

    def tag_exists(self, repo, name):
        return name in self._a(repo, "tags")

    def rev_exists(self, repo, name):
        return name in self._a(repo, "branches") or name in self._a(repo, "tags") or name in ("HEAD", "@")

    def remote_heads(self, repo):
        return list(self._a(repo, "remote_heads"))

    def local_branches(self, repo):
        return sorted(self._a(repo, "branches"))

    def is_ancestor(self, repo, a, b):
        if a in self._a(repo, "merged"):
            return b in self._a(repo, "branches")
        return False

    def changes(self, repo, pathspecs=None, untracked=False):
        out = list(self._a(repo, "changes"))
        if untracked:
            out += list(self._a(repo, "untracked"))
        if pathspecs:
            keep = []
            for c in out:
                for ps in pathspecs:
                    if ps in (".", "..", ":/", "*") or ps.startswith(":(top)") or c == ps or c.startswith(ps.rstrip("/") + "/") \
                            or fnmatch.fnmatch(c, ps):
                        keep.append(c)
                        break
            return keep
        return out

    def staged_names(self, repo):
        return list(self._a(repo, "staged"))

    def tracked_changed_names(self, repo):
        return list(self._a(repo, "tracked_changed"))

    def staged_diff(self, repo):
        return self._a(repo, "staged_diff")

    def toplevel(self, repo):
        if repo is None or not repo.dir:
            return None
        return self._a(repo, "toplevel")

    def git_dirs(self, repo):
        top = self.toplevel(repo)
        if not top:
            return None
        return (os.path.join(top, ".git"), os.path.join(top, ".git"))

    def eval_sub(self, repo, argv):
        key = " ".join(argv)
        if key in self.subs:
            return self.subs[key]
        h = self.head(repo)
        if h[0] == "branch" and key in ("branch --show-current", "rev-parse --abbrev-ref HEAD", "symbolic-ref --short HEAD"):
            return h[1]
        if key == "rev-parse --show-toplevel":
            return self.toplevel(repo)
        return None

    def rebase_head(self, repo):
        return self._a(repo, "rebase_head")

    def prev_branch(self, repo, n):
        return self.prev.get(n)

    def inside_work_tree(self, path):
        return self.in_place_root_in_git
