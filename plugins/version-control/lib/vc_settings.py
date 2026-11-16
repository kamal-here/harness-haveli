"""Claude settings analysis for rows 39a and 39b (stdlib only, Python 3.9).

Purpose: the sandbox (`sandbox.enabled`, `allowUnsandboxedCommands: false`, `failIfUnavailable`,
`filesystem.denyWrite` on the refs of `main`) is the barrier that keeps runners from moving main
(UD1 = B). Edit and Write run outside the sandbox, so the guard compares a settings file before
and after the edit and says whether the result weakens it.

Contract:
  parse(text) -> object | None                  strict JSON; None when it is not an object
  parse_lenient(text) -> object | None          also accepts // and /* */ comments and trailing commas
  read_text(path) -> str | None                 file text, None when missing, unreadable or over 1 MiB
  has_sandbox_key(path) -> bool                 the file holds a `sandbox` key; True when it cannot be read
  apply_edit(tool, tool_input, old_text) -> new text | None    what an Edit, MultiEdit or Write leaves behind
  Ctx(home, bases, roots, git_dirs, guard_paths, is_runner, casefold)
  assess(old, new, ctx) -> [(level, what, kind)]
      level 'deny' | 'ask'; kind 'weaken' | 'excluded' | 'perm' | 'generic'
  covers_runner(word, ctx) -> bool              a command word that stands for git, gh, a shell or a runner
Reasons never carry a value from the file.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re

__all__ = ["parse", "parse_lenient", "read_text", "has_sandbox_key", "apply_edit", "Ctx", "assess", "covers_runner",
           "MAX_BYTES"]

MAX_BYTES = 1024 * 1024
_MISSING = object()
_GLOB = re.compile(r"[*?\[]")
# an entry that protects the refs of a branch, the git dir itself, or packed-refs
_PROTECTIVE = re.compile(r"(?:^|/)(?:(?:logs/)?refs(?:/heads(?:/.+)?)?|packed-refs|[^/]*\.git)/?$")
# an entry that equals or contains the refs of main / master or packed-refs (the allowWrite check)
_COVERS_MAIN = re.compile(r"(?:^|/)(?:[^/]*\.git(?:/refs(?:/heads(?:/(?:main|master))?)?|/packed-refs)?|"
                          r"refs(?:/heads(?:/(?:main|master))?)?|packed-refs)/?$")
_RISKY_MODES = ("bypassPermissions", "acceptEdits")
_SHELL_TOOLS = ("bash", "powershell", "monitor")


# ---------------------------------------------------------------- parsing
def parse(text):
    try:
        obj = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _strip_jsonc(text):
    out = []
    i, n = 0, len(text)
    in_str = False
    while i < n:
        c = text[i]
        if in_str:
            out.append(c)
            if c == "\\" and i + 1 < n:
                out.append(text[i + 1])
                i += 2
                continue
            if c == '"':
                in_str = False
            i += 1
            continue
        if c == '"':
            in_str = True
            out.append(c)
        elif c == "/" and text[i:i + 2] == "//":
            j = text.find("\n", i)
            i = n if j < 0 else j
            continue
        elif c == "/" and text[i:i + 2] == "/*":
            j = text.find("*/", i + 2)
            i = n if j < 0 else j + 2
            continue
        elif c in "}]":
            while out and out[-1] in " \t\r\n":
                out.pop()
            if out and out[-1] == ",":
                out.pop()
            out.append(c)
        else:
            out.append(c)
        i += 1
    return "".join(out)


def parse_lenient(text):
    obj = parse(text)
    if obj is not None:
        return obj
    try:
        return parse(_strip_jsonc(text))
    except RecursionError:
        return None


def read_text(path):
    try:
        if os.path.getsize(path) > MAX_BYTES:
            return None
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return None


def has_sandbox_key(path):
    """True when the file holds a `sandbox` key. A file that cannot be read, or that is not JSON but
    mentions "sandbox", counts as holding one: never guess the weaker answer."""
    text = read_text(path)
    if text is None:
        return True
    obj = parse_lenient(text)
    if obj is not None:
        return "sandbox" in obj
    return "sandbox" in text.lower()


def apply_edit(tool, ti, old_text):
    """The text of the file after the tool runs, or None when it cannot be known. `old_text` is None
    when the file does not exist."""
    if tool == "Write":
        c = ti.get("content")
        return c if isinstance(c, str) else None
    if tool == "Edit":
        edits = [ti]
    elif tool == "MultiEdit":
        edits = ti.get("edits")
        if not isinstance(edits, list):
            return None
    else:
        return None
    text = old_text
    for e in edits:
        if not isinstance(e, dict):
            return None
        old, new = e.get("old_string"), e.get("new_string")
        if not isinstance(old, str) or not isinstance(new, str):
            return None
        if old == "" and not text:
            text = new
            continue
        if text is None or old == "":
            return None
        if old not in text:
            crlf = "\r\n" in text
            if crlf and old.replace("\n", "\r\n") in text:
                old, new = old.replace("\n", "\r\n"), new.replace("\n", "\r\n")
            else:
                return None
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return text


# ---------------------------------------------------------------- paths
class Ctx(object):
    """home: the user's home. bases: directories a relative entry is read against (the project root,
    the settings dir). roots: project roots and git top levels, git_dirs: git (common) dirs known on
    this machine. guard_paths: the guard's data dir and plugin root. is_runner(name) -> bool."""

    def __init__(self, home, bases=(), roots=(), git_dirs=(), guard_paths=(), is_runner=None, casefold=False):
        self.home = home.rstrip("/") or "/"
        self.bases = [b for b in bases if b]
        self.roots = [r for r in roots if r]
        self.git_dirs = [g for g in git_dirs if g]
        self.guard_paths = [g for g in guard_paths if g]
        self.is_runner = is_runner or (lambda name: False)
        self.casefold = casefold


def _cf(s, ctx):
    return s.lower() if ctx.casefold else s


def _variants(entry, ctx):
    """The absolute paths an sandbox.filesystem entry can stand for."""
    e = entry.strip()
    out = []
    if e.startswith("//"):
        out.append(posixpath.normpath(e[1:]))
    elif e == "~" or e.startswith("~/"):
        out.append(posixpath.normpath(ctx.home + e[1:]))
    elif e.startswith("/"):
        out.append(posixpath.normpath(e))
        for b in ctx.bases:
            out.append(posixpath.normpath(b + e))
    else:
        for b in ctx.bases:
            out.append(posixpath.normpath(posixpath.join(b, e)))
        if not ctx.bases:
            out.append(posixpath.normpath(e))
    seen = []
    for v in out:
        if v not in seen:
            seen.append(v)
    return seen or [e]


def _covers(n, e, ctx):
    """Does the path (or glob) `n` stand for `e` or a directory above it?"""
    n, e = _cf(n, ctx), _cf(e, ctx)
    if n == e or n == "/":
        return True
    if e.startswith(n.rstrip("/") + "/"):
        return True
    if _GLOB.search(n) and (fnmatch.fnmatchcase(e, n) or fnmatch.fnmatchcase(e + "/x", n)):
        return True
    return False


def _entries(sb, *keys):
    node = sb
    for k in keys:
        node = node.get(k) if isinstance(node, dict) else None
    if not isinstance(node, list):
        return []
    return [x for x in node if isinstance(x, str)]


def _protective(entry, ctx):
    for v in _variants(entry, ctx):
        if _PROTECTIVE.search(v):
            return True
        for g in ctx.guard_paths:
            if _covers(v, g, ctx) or _covers(g, v, ctx):
                return True
    return False


def _covers_main(entry, ctx):
    cands = []
    for r in list(ctx.roots) + [ctx.home]:         # a grant over the whole home covers a project under it
        cands += [r + "/.git", r + "/.git/refs/heads/main", r + "/.git/refs/heads/master", r + "/.git/packed-refs"]
    for g in ctx.git_dirs:
        cands += [g, g + "/refs/heads/main", g + "/refs/heads/master", g + "/packed-refs"]
    for v in _variants(entry, ctx):
        if _COVERS_MAIN.search(v):
            return True
        if any(_covers(v, c, ctx) for c in cands):
            return True
    return False


# ---------------------------------------------------------------- command words
def _first_word(spec):
    """The command word of a permission specifier or an excludedCommands entry; '*' for a wildcard."""
    for t in re.split(r"\s+", spec.strip()):
        if not t or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", t):
            continue
        t = t.strip("'\"")
        if ":" in t:                      # `git:*`, `*:*` (the prefix syntax)
            t = t.split(":", 1)[0] or "*"
        return t or "*"
    return "*"


def covers_runner(word, ctx):
    """A command word (or glob) that stands for git, gh, a shell, an interpreter or a task runner."""
    w = word.strip().strip("'\"")
    if w in ("", "*", ":*", "*:*"):
        return True
    w = re.split(r"[/\\]", w)[-1].lower()
    if w.endswith(".exe"):
        w = w[:-4]
    w = w.rstrip(":")
    if _GLOB.search(w):
        if w.strip("*") == "":
            return True
        probe = ("git", "gh", "hub", "sh", "bash", "zsh", "dash", "ksh", "fish", "make", "npm", "pnpm", "yarn", "npx",
                 "python", "python3", "node", "perl", "ruby", "env", "sudo", "xargs", "find", "eval", "source")
        return any(fnmatch.fnmatchcase(p, w) for p in probe)
    return bool(ctx.is_runner(w))


def _rule_covers(rule, ctx):
    """A permissions.allow rule that lets git, gh, a shell or a runner run without asking."""
    m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?\s*$", rule, re.S)
    if not m:
        return False
    tool, spec = m.group(1).lower(), m.group(2)
    if tool not in _SHELL_TOOLS:
        return False
    if spec is None or spec.strip() in ("", "*", ":*", "*:*"):
        return True
    return covers_runner(_first_word(spec), ctx)


# ---------------------------------------------------------------- assessment
def _canon(x):
    try:
        return json.dumps(x, sort_keys=True)
    except (TypeError, ValueError):
        return repr(x)


def _flag_weakened(o, n, protective):
    """sandbox.<flag>: `protective` is the value that keeps the sandbox strong."""
    if o is protective and n is not protective:
        return True                       # flipped or removed (removal restores the weak default)
    return n is not _MISSING and n is not protective and n != o


def _weakening(o_sb, n_sb, ctx):
    out = []
    for key, strong, what in (("enabled", True, "a settings change that turns the sandbox off"),
                              ("allowUnsandboxedCommands", False, "a settings change that lets commands run outside the sandbox"),
                              ("failIfUnavailable", True, "a settings change that lets the sandbox fail open")):
        if _flag_weakened(o_sb.get(key, _MISSING), n_sb.get(key, _MISSING), strong):
            out.append(what)
    new_deny = _entries(n_sb, "filesystem", "denyWrite")
    for e in _entries(o_sb, "filesystem", "denyWrite"):
        if not _protective(e, ctx):
            continue
        kept = any(_covers(vn, ve, ctx) for n in new_deny for vn in _variants(n, ctx) for ve in _variants(e, ctx))
        if not kept:
            out.append("a settings change that removes or narrows a denyWrite entry for the refs of main")
            break
    old_allow = set(_entries(o_sb, "filesystem", "allowWrite"))
    for e in _entries(n_sb, "filesystem", "allowWrite"):
        if e not in old_allow and _covers_main(e, ctx):
            out.append("a settings change that allows writes to the refs of main")
            break
    return out


def _excluded(o_sb, n_sb, ctx):
    out = []
    old = set(_entries(o_sb, "excludedCommands"))
    for e in _entries(n_sb, "excludedCommands"):
        if e in old:
            continue
        if covers_runner(_first_word(e), ctx):
            out.append(("deny", "a settings change that runs git, gh, a shell or a runner outside the sandbox", "excluded"))
        else:
            out.append(("ask", "a settings change that runs a command outside the sandbox", "excluded"))
    return out


def _perm_obj(settings):
    p = settings.get("permissions")
    return p if isinstance(p, dict) else {}


def assess(old, new, ctx):
    """Compare two parsed settings objects. Returns [(level, what, kind)], denies first."""
    old = old if isinstance(old, dict) else {}
    new = new if isinstance(new, dict) else {}
    out = []
    o_sb = old.get("sandbox") if isinstance(old.get("sandbox"), dict) else {}
    n_sb = new.get("sandbox") if isinstance(new.get("sandbox"), dict) else {}
    if _canon(old.get("sandbox")) != _canon(new.get("sandbox")):
        weak = _weakening(o_sb, n_sb, ctx)
        for w in weak:
            out.append(("deny", w, "weaken"))
        ex = _excluded(o_sb, n_sb, ctx)
        out.extend(ex)
        if not weak and not any(lv == "deny" for lv, _w, _k in ex):
            out.append(("ask", "a settings change to the sandbox", "generic"))
    o_p, n_p = _perm_obj(old), _perm_obj(new)
    added = [r for r in _entries(n_p, "allow") if r not in set(_entries(o_p, "allow"))]
    if any(_rule_covers(r, ctx) for r in added):
        out.append(("ask", "a permission rule that lets git, gh, a shell or a runner run without asking", "perm"))
    mode = n_p.get("defaultMode")
    if mode in _RISKY_MODES and mode != o_p.get("defaultMode"):
        out.append(("ask", "a permission mode that skips asking", "perm"))
    out.sort(key=lambda t: 0 if t[0] == "deny" else 1)
    return out
