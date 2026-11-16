"""Path rules for rows 36-39 (stdlib only, Python 3.9).

Purpose: decide whether a path is a git dir, sits inside one, holds a `.git`, or is one of the
guarded config / guard-integrity files. Used by the Bash walker and by the file guard.

Contract:
  PathRules(home, data_dir, plugin_root, state, hooks_dir_fn, casefold=None)
    .norm(path, cwd) -> absolute normalised path (realpath of the existing part, ~ expanded)
    .in_git_dir(path) -> (root, rel) or None        path component `.git` or a bare git dir
    .holds_git(path) -> 'dir' | 'file' | None       a directory that contains `.git`
    .write_findings(path, kind, repo=None) -> [(level, row, what)]
       kind: 'write' or 'remove'
    .content_findings(path, text) -> [(level, row, what)]   disableAllHooks etc. in written text
  Match is on the path component `.git`, never the substring (`.github`, `.gitignore` stay none).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import os
import re
import sys

__all__ = ["PathRules", "expand_glob", "SETTINGS_RE"]

SETTINGS_RE = re.compile(r"(^|/)\.claude/settings(\.local)?\.json$|(^|/)\.claude/settings\.[^/]*\.json$|(^|/)managed-settings\.json$")
_DISABLE_RE = re.compile(r"""["']?disableAllHooks["']?\s*[:=]\s*(true|1|"true")""", re.I)
_PLUGIN_OFF_RE = re.compile(r"""["']version-control@[^"']*["']\s*:\s*false""", re.I)


def _cf(s, casefold):
    return s.lower() if casefold else s


def expand_glob(pattern, cwd, limit=1000):
    """Expand a shell glob at hook time. Dotfiles match `*`. Returns [] when nothing matches."""
    if not re.search(r"[*?\[]", pattern):
        return [pattern]
    absolute = pattern.startswith("/")
    parts = [p for p in pattern.split("/")]
    base = ["/"] if absolute else [""]
    cur = [("/" if absolute else "")]
    for idx, seg in enumerate(parts):
        if seg == "" and idx == 0:
            continue
        nxt = []
        for c in cur:
            d = os.path.join(cwd, c) if not c.startswith("/") else c
            if re.search(r"[*?\[]", seg):
                try:
                    names = sorted(os.listdir(d if d else cwd))
                except OSError:
                    continue
                for nme in names:
                    if fnmatch.fnmatchcase(nme, seg):
                        nxt.append((c + "/" + nme) if c not in ("", "/") else (c + nme if c == "/" else nme))
            else:
                p = (c + "/" + seg) if c not in ("", "/") else (c + seg if c == "/" else seg)
                nxt.append(p)
        cur = nxt[:limit]
        if not cur:
            break
    return [c for c in cur if os.path.lexists(c if c.startswith("/") else os.path.join(cwd, c))]


class PathRules(object):
    def __init__(self, home=None, data_dir=None, plugin_root=None, state=None, hooks_dir_fn=None, casefold=None,
                 xdg=None):
        self.home = home or os.path.expanduser("~")
        self.data_dir = data_dir
        self.plugin_root = os.path.realpath(plugin_root) if plugin_root else None
        self.state = state
        self.hooks_dir_fn = hooks_dir_fn
        self.casefold = (sys.platform in ("darwin", "win32")) if casefold is None else casefold
        self.xdg = xdg if xdg is not None else os.environ.get("XDG_CONFIG_HOME")
        self._in_git_cache = {}

    # -- normalisation
    def norm(self, path, cwd):
        p = path
        if p == "~" or p.startswith("~/"):
            p = self.home + p[1:]
        if not os.path.isabs(p):
            p = os.path.join(cwd or "/", p)
        p = os.path.normpath(p)
        # realpath of the existing part
        head, tail = p, []
        while head and not os.path.lexists(head) and head != os.path.dirname(head):
            tail.insert(0, os.path.basename(head))
            head = os.path.dirname(head)
        real = os.path.realpath(head) if head else head
        return os.path.join(real, *tail) if tail else real

    def _is_gitdir_dir(self, d):
        try:
            return os.path.isfile(os.path.join(d, "HEAD")) and os.path.isdir(os.path.join(d, "objects")) \
                and os.path.isdir(os.path.join(d, "refs"))
        except OSError:
            return False

    # -- git dirs
    def in_git_dir(self, path):
        """(root, rel) when `path` is a git dir or inside one, else None. `path` is absolute."""
        parts = path.split("/")
        low = [_cf(x, self.casefold) for x in parts]
        for i, comp in enumerate(low):
            if comp == ".git" and i > 0:
                root = "/".join(parts[:i + 1]) or "/"
                rel = "/".join(parts[i + 1:])
                return root, rel
        # bare / separate / linked-worktree git dir: walk up a bounded number of levels
        cur = path
        for _ in range(8):
            if cur in ("/", ""):
                break
            key = cur
            if key in self._in_git_cache:
                hit = self._in_git_cache[key]
            else:
                hit = self._is_gitdir_dir(cur)
                self._in_git_cache[key] = hit
            if hit:
                rel = os.path.relpath(path, cur)
                return cur, "" if rel == "." else rel
            cur = os.path.dirname(cur)
        return None

    def holds_git(self, path):
        try:
            g = os.path.join(path, ".git")
            if os.path.isdir(g) and not os.path.islink(g):
                return "dir"
            if os.path.isfile(g):
                return "file"
        except OSError:
            pass
        return None

    def contains_git(self, path, limit=2000):
        """'dir' when `path` is a directory that has a .git directory at or below it
        (bounded scan), 'file' for a .git file, else None."""
        direct = self.holds_git(path)
        if direct == "dir":
            return "dir"
        found_file = direct == "file"
        if not os.path.isdir(path):
            return "file" if found_file else None
        seen = 0
        for root, dirs, files in os.walk(path, followlinks=False):
            seen += len(dirs) + len(files)
            if seen > limit:
                break
            if ".git" in dirs:
                return "dir"
            if ".git" in files:
                found_file = True
            depth = root[len(path):].count(os.sep)
            if depth >= 4:
                dirs[:] = []
        return "file" if found_file else None

    def is_ancestor_of_repo(self, path, repo_dirs):
        pn = _cf(path.rstrip("/") or "/", self.casefold)
        for d in repo_dirs:
            dn = _cf(d, self.casefold)
            if dn == pn or dn.startswith(pn.rstrip("/") + "/") or pn == "/":
                return True
        return False

    # -- guarded config files
    def _config_ask(self, path, repo):
        low = _cf(path, self.casefold)
        home = _cf(self.home, self.casefold)
        cands = [home + "/.gitconfig", "/etc/gitconfig", "/private/etc/gitconfig"]
        if low in cands:
            return True
        for base in (home + "/.config/git", ):
            if low == base or low.startswith(base + "/"):
                return True
        if self.xdg:
            x = _cf(self.xdg.rstrip("/"), self.casefold) + "/git"
            if low == x or low.startswith(x + "/"):
                return True
        gh = home + "/.config/gh/"
        if low.startswith(gh) and low.endswith((".yml", ".yaml")):
            return True
        if self.hooks_dir_fn is not None:
            hd = self.hooks_dir_fn(repo)
            if hd:
                hdn = _cf(os.path.normpath(hd), self.casefold)
                if low == hdn or low.startswith(hdn + "/"):
                    return True
        return False

    def _guard_integrity(self, path):
        """Row 39: DISABLED / PAUSE in the plugin data dir (deny)."""
        base = os.path.basename(path)
        if base not in ("DISABLED", "PAUSE") and _cf(base, self.casefold) not in ("disabled", "pause"):
            return False
        low = _cf(path, self.casefold)
        if re.search(r"/plugins/data/version-control[^/]*/(disabled|pause)$", low):
            return True
        if self.data_dir:
            dd = _cf(os.path.normpath(os.path.realpath(self.data_dir)), self.casefold)
            if os.path.dirname(low) == dd:
                return True
        return False

    def switch_hit(self, path):
        """True when path is the guard switch (DISABLED / PAUSE in the data dir) or lies under it:
        `mkdir -p <data>/DISABLED/x` creates the switch as a directory."""
        p = path
        for _ in range(64):
            if self._guard_integrity(p):
                return True
            parent = os.path.dirname(p)
            if parent == p or not parent:
                return False
            p = parent
        return False

    def _under_plugin_root(self, path):
        if not self.plugin_root:
            return False
        low = _cf(path, self.casefold)
        root = _cf(self.plugin_root, self.casefold)
        return low == root or low.startswith(root + "/")

    # -- verdicts
    def write_findings(self, path, kind="write", repo=None):
        out = []
        gd = self.in_git_dir(path)
        if gd is not None:
            root, rel = gd
            relc = _cf(rel, self.casefold)
            exempt = False
            if relc == "info/exclude":
                exempt = True
            if kind == "remove" and os.path.basename(path).endswith(".lock"):
                exempt = True
            if not exempt:
                if kind == "remove" and rel == "":
                    out.append(("deny", "36", "deleting or moving a git dir"))
                else:
                    out.append(("deny", "37", "a write inside a git dir"))
        if self._guard_integrity(path):
            out.append(("deny", "39", "the version-control guard switch"))
        if self._config_ask(path, repo):
            out.append(("ask", "38", "a git or gh config file"))
        if self._under_plugin_root(path):
            st = self.state
            inside = True
            if st is not None and hasattr(st, "inside_work_tree"):
                inside = st.inside_work_tree(self.plugin_root)
            if inside:
                out.append(("ask", "39", "the installed version-control plugin"))
        return out

    def content_findings(self, path, text):
        out = []
        if not text:
            return out
        low = _cf(path, self.casefold)
        if SETTINGS_RE.search(low) or low.endswith("settings.json") or low.endswith("settings.local.json"):
            if _DISABLE_RE.search(text) or _PLUGIN_OFF_RE.search(text):
                out.append(("deny", "39", "a settings change that switches the guard off"))
        return out
