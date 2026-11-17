"""Claude settings analysis for rows 39a and 39b (stdlib only, Python 3.9).

Purpose: the sandbox (`sandbox.enabled`, `allowUnsandboxedCommands: false`, `failIfUnavailable`,
`filesystem.denyWrite` on the refs of `main`) is the barrier that keeps runners from moving main
(UD1 = B). Edit and Write run outside the sandbox, so the guard compares a settings file before
and after the edit and says whether the result weakens it.

Contract:
  parse(text) -> object | None                  JSON as Python reads it (NaN and Infinity pass); None when it is not
                                                an object
  parse_strict(text) -> object | None           JSON as Claude Code reads it: also None for NaN, Infinity, -Infinity
  parse_lenient(text) -> object | None          also accepts // and /* */ comments and trailing commas
  read_text(path) -> str | None                 file text, None when missing, unreadable or over MAX_BYTES
  has_sandbox_key(path) -> bool                 the file holds a `sandbox` key; True when it cannot be read
  apply_edit(tool, tool_input, old_text) -> new text | None    what an Edit, MultiEdit or Write leaves behind
      (an old_string with curly quotes matches straight quotes, as Claude Code's Edit tool does)
  Ctx(home, bases, roots, git_dirs, guard_paths, is_runner, casefold)
      bases[0] is where Claude Code reads a relative sandbox path: the project root for project files,
      ~/.claude for the user file
  assess(old, new, ctx) -> [(level, what, kind)]
      level 'deny' | 'ask'; kind 'weaken' | 'excluded' | 'perm' | 'generic' | 'exec' (row 39e) |
      'guard' (row 39: hooks or the version-control plugin switched off)
  covers_runner(word, ctx) -> bool              a command word that stands for git, gh, a shell or a runner
  weak_sandbox_entries(obj, ctx, protected=(), scalars=True) -> [(level, key, detail)]
      What one settings object, read as a whole and not as a change, leaves weak (the same predicates as `assess`):
      level 'deny' (weak) or 'ask' (a command outside the sandbox that is not git, gh, a shell or a runner); key is a
      dotted settings key; detail is a command word or an allowWrite path (never anything else from the file), or None.
      `protected`: absolute paths the sandbox denies for writes, which an allowWrite entry may not cover.
      `scalars`: also report enabled / allowUnsandboxedCommands / failIfUnavailable that are set to the weak value
      (a higher-precedence scope can override the file being written; a lower one cannot).
Reasons never carry a value from the file.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import json
import os
import posixpath
import re

__all__ = ["parse", "parse_strict", "parse_lenient", "read_text", "has_sandbox_key", "apply_edit", "Ctx", "assess", "covers_runner",
           "weak_sandbox_entries", "MAX_BYTES"]

MAX_BYTES = 8 * 1024 * 1024        # the hook input cap: a file the guard cannot read is never compared
_MISSING = object()
_GLOB = re.compile(r"[*?\[]")
# an entry that protects the refs of a branch, the git dir itself, or packed-refs
_PROTECTIVE = re.compile(r"(?:^|/)(?:(?:logs/)?refs(?:/heads(?:/.+)?)?|packed-refs|[^/]*\.git)/?$")
# an entry that equals or contains the refs of main / master or packed-refs (the allowWrite check)
_COVERS_MAIN = re.compile(r"(?:^|/)(?:[^/]*\.git(?:/refs(?:/heads(?:/(?:main|master))?)?|/packed-refs)?|"
                          r"refs(?:/heads(?:/(?:main|master))?)?|packed-refs)/?$")
_RISKY_MODES = ("bypassPermissions", "acceptEdits")
_SHELL_TOOLS = ("bash", "powershell", "monitor")
_FILE_TOOLS = ("edit", "write", "multiedit", "notebookedit")
# sandbox switches that let a sandboxed command reach outside the sandbox (docs: "Each one weakens the sandbox")
_ESCAPES = (("filesystem", "disabled", "a settings change that turns off the sandbox's filesystem isolation"),
            (None, "allowAppleEvents", "a settings change that lets sandboxed commands drive other apps"),
            (None, "allowNestedUserNamespaces", "a settings change that lets sandboxed code leave the sandbox"))
# row 39e: settings keys whose value Claude Code runs or exports outside the sandbox
EXEC_KEYS = ("hooks", "statusLine", "apiKeyHelper", "awsAuthRefresh", "awsCredentialExport", "otelHeadersHelper",
             "mcpServers", "enabledMcpjsonServers", "enableAllProjectMcpServers", "extraKnownMarketplaces", "env")
_QUOTES = {"\u2018": "'", "\u2019": "'", "\u201a": "'", "\u201b": "'", "\u2032": "'",
           "\u201c": '"', "\u201d": '"', "\u201e": '"', "\u201f": '"', "\u2033": '"'}
_QUOTE_TABLE = {ord(k): v for k, v in _QUOTES.items()}


# ---------------------------------------------------------------- parsing
def parse(text):
    try:
        obj = json.loads(text)
    except (ValueError, TypeError, RecursionError):
        return None
    return obj if isinstance(obj, dict) else None


def _no_constant(name):
    raise ValueError(name)


def parse_strict(text):
    """SQ-1: Claude Code reads settings files with JSON.parse, which rejects the NaN, Infinity and -Infinity that
    json.loads accepts, and skips a file it cannot parse."""
    try:
        obj = json.loads(text, parse_constant=_no_constant)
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
                found = _quote_match(text, old)
                if found is None:
                    return None
                old = found
        text = text.replace(old, new) if e.get("replace_all") else text.replace(old, new, 1)
    return text


def _quote_match(text, old):
    """Claude Code's Edit tool finds an old_string written with curly quotes in a file that has straight
    ones: return the text it would replace, or None."""
    n_old = old.translate(_QUOTE_TABLE)
    if n_old == old and not any(ord(c) in _QUOTE_TABLE for c in text):
        return None
    at = text.translate(_QUOTE_TABLE).find(n_old)
    return None if at < 0 else text[at:at + len(old)]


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


def _exact(entry, ctx):
    """The one path Claude Code reads a sandbox.filesystem entry as (settings reference, "Sandbox path
    prefixes"): `/` and `//` are absolute, `~/` is the home, anything else is relative to bases[0]."""
    e = entry.strip()
    if e.startswith("//"):
        return posixpath.normpath(e[1:])
    if e == "~" or e.startswith("~/"):
        return posixpath.normpath(ctx.home + e[1:])
    if e.startswith("/"):
        return posixpath.normpath(e)
    if ctx.bases:
        return posixpath.normpath(posixpath.join(ctx.bases[0], e))
    return posixpath.normpath(e)


def _covers(n, e, ctx, fold=True):
    """Does the path (or glob) `n` stand for `e` or a directory above it?"""
    if fold:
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
        # kept only when a new entry covers the old one as Claude Code reads both, with case kept: reading an
        # entry under every possible base, or folding case, would count a narrowed entry as kept
        kept = e.strip() in [n.strip() for n in new_deny] or any(
            _covers(_exact(n, ctx), _exact(e, ctx), ctx, fold=False) for n in new_deny)
        if not kept:
            out.append("a settings change that removes or narrows a denyWrite entry for the refs of main")
            break
    old_allow = set(_entries(o_sb, "filesystem", "allowWrite"))
    for e in _entries(n_sb, "filesystem", "allowWrite"):
        if e not in old_allow and _covers_main(e, ctx):
            out.append("a settings change that allows writes to the refs of main")
            break
    for parent, key, what in _ESCAPES:
        o_node = o_sb.get(parent) if parent else o_sb
        n_node = n_sb.get(parent) if parent else n_sb
        o_v = o_node.get(key, _MISSING) if isinstance(o_node, dict) else _MISSING
        n_v = n_node.get(key, _MISSING) if isinstance(n_node, dict) else _MISSING
        if n_v not in (_MISSING, False, None) and n_v != o_v:
            out.append(what)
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
    edit = [_edit_rule(r, ctx) for r in added]
    if "main" in edit:
        # an Edit allow rule grants sandbox write access the way filesystem.allowWrite does
        out.append(("deny", "a permission rule that lets the sandbox write the refs of main", "weaken"))
    elif "all" in edit:
        out.append(("ask", "a permission rule that lets the file tools write anywhere without asking", "perm"))
    mode = n_p.get("defaultMode")
    if mode in _RISKY_MODES and mode != o_p.get("defaultMode"):
        out.append(("ask", "a permission mode that skips asking", "perm"))
    out.extend(_guard_off(old, new))
    out.extend(_exec_keys(old, new))
    out.sort(key=lambda t: 0 if t[0] == "deny" else 1)
    return out


SANDBOX_SCALARS = (("enabled", True), ("allowUnsandboxedCommands", False), ("failIfUnavailable", True))


def _safe_detail(text):
    return re.sub(r"[^A-Za-z0-9._/@:+=~,*-]", "?", str(text))[:80]


def weak_sandbox_entries(obj, ctx, protected=(), scalars=True):
    """See the module docstring. `obj` is a parsed settings object."""
    out = []
    obj = obj if isinstance(obj, dict) else {}
    sb = obj.get("sandbox") if isinstance(obj.get("sandbox"), dict) else {}
    if scalars:
        for key, strong in SANDBOX_SCALARS:
            if key in sb and sb[key] is not strong:
                out.append(("deny", "sandbox." + key, None))
    for e in _entries(sb, "excludedCommands"):
        word = _first_word(e)
        out.append(("deny" if covers_runner(word, ctx) else "ask", "sandbox.excludedCommands", _safe_detail(word)))
    for e in _entries(sb, "filesystem", "allowWrite"):
        if _covers_main(e, ctx) or any(_covers(v, p, ctx) for v in _variants(e, ctx) for p in protected):
            out.append(("deny", "sandbox.filesystem.allowWrite", _safe_detail(e)))
    for parent, key, _what in _ESCAPES:
        node = sb.get(parent) if parent else sb
        v = node.get(key, _MISSING) if isinstance(node, dict) else _MISSING
        if v not in (_MISSING, False, None):
            out.append(("deny", "sandbox." + ((parent + ".") if parent else "") + key, None))
    for r in _entries(_perm_obj(obj), "allow"):
        if _edit_rule(r, ctx) == "main":
            out.append(("deny", "permissions.allow", "an Edit or Write rule over the refs of main"))
    return out


def _edit_rule(rule, ctx):
    """'main' for an Edit/Write allow rule whose path covers the refs of main, 'all' for one without a
    path (or a bare wildcard), else None. Permission paths: `//` absolute, `/` project-relative, `~/` home."""
    m = re.match(r"^\s*([A-Za-z_][A-Za-z0-9_]*)\s*(?:\((.*)\))?\s*$", rule, re.S)
    if not m or m.group(1).lower() not in _FILE_TOOLS:
        return None
    spec = (m.group(2) or "").strip()
    if spec in ("", "*", "**", "/**", "./**"):
        return "all"
    return "main" if _covers_main(spec, ctx) else None


def _truthy(v):
    return v is True or v == 1 or (isinstance(v, str) and v.strip().lower() in ("true", "1", "yes", "on"))


def _guard_off(old, new):
    """Row 39 on the parsed result: `disableAllHooks` set, or the version-control plugin turned off. Read
    from the object, so JSON escapes in key names and an edit of the value alone are seen."""
    out = []
    if _truthy(new.get("disableAllHooks")) and not _truthy(old.get("disableAllHooks")):
        out.append(("deny", "a settings change that switches the guard off", "guard"))
    o_pl = old.get("enabledPlugins") if isinstance(old.get("enabledPlugins"), dict) else {}
    n_pl = new.get("enabledPlugins")
    if isinstance(n_pl, dict):
        for k, v in n_pl.items():
            if isinstance(k, str) and k.lower().startswith("version-control@") and v is not True \
                    and _canon(v) != _canon(o_pl.get(k, _MISSING)):
                out.append(("deny", "a settings change that switches the guard off", "guard"))
                break
    return out


def _exec_keys(old, new):
    """Row 39e: a key whose value Claude Code runs or exports outside the sandbox is added or changed, or
    a plugin is enabled."""
    out = []
    for k in EXEC_KEYS:
        if k in new and _canon(new.get(k)) != _canon(old.get(k, _MISSING)):
            out.append(("ask", "a settings change to %s, which runs or sets things outside the sandbox" % k, "exec"))
            return out
    o_pl, n_pl = old.get("enabledPlugins", _MISSING), new.get("enabledPlugins", _MISSING)
    if n_pl is not _MISSING and _canon(n_pl) != _canon(o_pl):
        o_d = o_pl if isinstance(o_pl, dict) else {}
        if not isinstance(n_pl, dict) or any(v is not False and o_d.get(k) is not True and _canon(v) != _canon(o_d.get(k))
                                             for k, v in n_pl.items()):
            out.append(("ask", "a settings change that enables a plugin, which runs outside the sandbox", "exec"))
    return out
