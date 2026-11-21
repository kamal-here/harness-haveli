"""wf-gate pre-screen: a deny screen, then a command-name allow-list (stdlib only, Python 3.9).

Purpose: wf-gate runs shell commands written in a slice file, outside vc_guard's sight. Before anything runs,
every command goes through this screen. It reads the command like a shell would (quotes, escapes, `;` `&&` `||`
`|` newlines, groups, `$(...)`, backticks, `sh -c` strings, wrappers such as env, timeout and xargs) and refuses it
when any simple command inside matches data/gate-deny.json. The rule is fail closed: a command the screen cannot
read to the end (heredoc, `$((`, `$'`, a comment, control flow, a dynamic command name) is refused, and so is any
internal error.

On top of the deny screen sits an allow-list (data/gate-allow.json). A simple command that passes the deny screen is
refused unless its name is listed, so the screen no longer has to know every dangerous program, only the few safe
ones. The closed rule behind it: a check may not write a file that a later check could run. So output redirects
(other than /dev/null), tee, cp, mv, touch, mkdir, rm, `sed -i`, `sort -o`, git commands that change the worktree
and every command wrapper (env, timeout, xargs, find -exec, ...) are not listed, and neither are runners such as
make, npm, node or a script called by path. A listed name given by a path is accepted only from a system folder
(/usr/bin, /bin), so a planted `./grep` does not count. `sh` runs only scripts under bin/ or scripts/ (or `-c` text,
or `-n`), `python3` runs only `-c` code that passed the deny screen, `-m unittest|pytest|json.tool|doctest` or a
relative `.py` file. Every refusal says how to reword the item or to leave it manual.

Contract:
  load_rules(path, allow_path) -> rules dict       RulesError when a file is missing, not JSON or lacks a key.
                                                   No argument: the deny file and the allow file, both required.
                                                   An explicit deny path alone: the deny screen only (for tests).
  screen(command, rules)  -> Verdict(ok, reason)   never raises; ok False means refuse, reason names the rule

What is refused (details in data/gate-deny.json and references/gate-grammar.md):
  commands: gh, curl, wget, ssh, scp, nc, sudo, claude, docker, kill, eval, source, trap and package installs
  git: push merge rebase pull fetch clone update-ref symbolic-ref ...; reset except --soft/--mixed; branch
       except listing and creating; checkout/switch to main or master, `-`, or with force; clean except -n;
       global options other than -C; any subcommand it does not know (it could be an alias)
  rm and write commands (cp mv tee ...): absolute, `~`, `..` or dynamic paths; redirects the same way
  env: PATH HOME GIT_* LD_* DYLD_* BASH_ENV PYTHON* ... set in a prefix, export or env
  shells and interpreters: sh -c strings are screened too; python -c code is matched against denied patterns and
       then parsed against an allow-list; other inline code is refused; a shell or interpreter that would read its
       program from stdin (no script, `-`, /dev/stdin) is refused
  shell state: read, hash, let, `[[`, arithmetic forms, and setting or unsetting protected names
Known limits (the sandbox and the Opus review cover them): the content of a script file the repo carries (`sh
bin/tool`, `python3 file.py`, a unittest module) is not read; a script cannot be one that an earlier check wrote,
because no check can write a file. A symlinked or renamed binary is not recognised, and a bare listed name finds
whatever the user's PATH finds first.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import json
import os
import re
from collections import namedtuple

__all__ = ["RulesError", "Verdict", "load_rules", "screen", "DEFAULT_RULES", "DEFAULT_ALLOW"]

_DATA = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data")
DEFAULT_RULES = os.path.join(_DATA, "gate-deny.json")
DEFAULT_ALLOW = os.path.join(_DATA, "gate-allow.json")
Verdict = namedtuple("Verdict", "ok reason")

_REQUIRED = ("version", "commands", "git", "env_names", "env_prefixes", "shells", "wrappers", "interpreters")
_ALLOW_REQUIRED = ("version", "commands", "git", "shell", "python", "system_dirs", "reword")
_ASSIGN = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*\+?=")
_BRACE = re.compile(r"\{[^{}]*(,|\.\.)[^{}]*\}")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_OFFSET = re.compile(r"^#?[A-Za-z_][A-Za-z0-9_]*:(?![-=?+])")
_STEP_LIMIT = 600


class RulesError(Exception):
    """The deny file cannot be used; the gate must not run anything."""


class _Refuse(Exception):
    pass


def _load_allow(path):
    try:
        with open(path, encoding="utf-8") as fh:
            allow = json.load(fh)
    except (OSError, ValueError) as exc:
        raise RulesError("cannot read the allow file %s: %s" % (path, exc))
    if not isinstance(allow, dict):
        raise RulesError("the allow file %s must hold a JSON object" % path)
    missing = [k for k in _ALLOW_REQUIRED if k not in allow]
    if missing:
        raise RulesError("the allow file %s lacks: %s" % (path, ", ".join(missing)))
    try:
        allow["_python"] = re.compile(allow["python"]["match"])
        if not isinstance(allow["commands"], dict) or not allow["commands"]:
            raise TypeError("commands must be a non-empty object")
    except (re.error, KeyError, TypeError) as exc:
        raise RulesError("the allow file %s is malformed: %s" % (path, exc))
    return allow


def load_rules(path=None, allow_path=None):
    use_allow = path is None or allow_path is not None
    path = path or DEFAULT_RULES
    try:
        with open(path, encoding="utf-8") as fh:
            rules = json.load(fh)
    except (OSError, ValueError) as exc:
        raise RulesError("cannot read the deny file %s: %s" % (path, exc))
    if not isinstance(rules, dict):
        raise RulesError("the deny file %s must hold a JSON object" % path)
    missing = [k for k in _REQUIRED if k not in rules]
    if missing:
        raise RulesError("the deny file %s lacks: %s" % (path, ", ".join(missing)))
    try:
        rules["_interp"] = [(re.compile(spec["match"]), spec) for spec in rules["interpreters"].values()]
        rules["_code"] = [re.compile(p) for p in rules.get("code_patterns", [])]
        rules["_awk"] = [re.compile(p) for p in rules.get("awk_patterns", [])]
        rules["_sed"] = [re.compile(p, re.S) for p in rules.get("sed_patterns", [])]
    except (re.error, KeyError, TypeError) as exc:
        raise RulesError("the deny file %s has a bad pattern: %s" % (path, exc))
    if use_allow:
        rules["_allow"] = _load_allow(allow_path or DEFAULT_ALLOW)
    return rules


def screen(command, rules=None):
    try:
        if rules is None:
            rules = load_rules()
        _Screener(rules).top(command)
        return Verdict(True, "")
    except _Refuse as exc:
        return Verdict(False, str(exc))
    except RulesError as exc:
        return Verdict(False, str(exc))
    except Exception as exc:  # fail closed on any bug
        return Verdict(False, "the screen failed (%s) so the command is refused" % type(exc).__name__)


# ---------------------------------------------------------------- sed

SED_SHORT = "nErsuz"
SED_LONG = {"--quiet", "--silent", "--regexp-extended", "--separate", "--posix", "--null-data", "--zero-terminated", "--debug",
            "--sandbox", "--unbuffered", "--version", "--help"}
# Commands that read and print only. Left out: e (runs a command), w W (write), r R (read another file), a i c (text that
# GNU and BSD sed end in different places), and anything else.
SED_PLAIN = set("pPdDnNgGhHxz=F")
SED_LABEL = re.compile(r"[A-Za-z0-9_.-]*")


def _sed_script_problem(s):
    """Why the sed script `s` is refused, or None. A strict parser: every command must be in SED_PLAIN, s, y, q, Q, l, b, t,
    T, :, {, } or #; an s or y with a delimiter inside a bracket expression is refused, because GNU and BSD sed split it
    differently."""
    n = len(s)

    def ws(i):
        while i < n and s[i] in " \t":
            i += 1
        return i

    def delimited(i, d):
        while i < n:
            c = s[i]
            if c == "\\":
                if i + 1 >= n:
                    raise ValueError("a backslash at the end")
                i += 2
                continue
            if c == "\n":
                raise ValueError("a newline inside a delimited part")
            if c == d:
                return i + 1
            if c == "[":
                k = i + 1
                if k < n and s[k] == "^":
                    k += 1
                if k < n and s[k] == "]":
                    k += 1
                while True:
                    if k >= n:
                        raise ValueError("an open bracket expression")
                    if s[k:k + 2] in ("[:", "[.", "[="):
                        close = s.find(s[k + 1] + "]", k + 2)
                        if close < 0:
                            raise ValueError("an open character class")
                        if d in s[k:close] or "\n" in s[k:close]:
                            raise ValueError("the delimiter inside a bracket expression")
                        k = close + 2
                        continue
                    if s[k] == "]":
                        break
                    if s[k] == d or s[k] == "\n":
                        raise ValueError("the delimiter inside a bracket expression")
                    k += 1
                i = k + 1
                continue
            i += 1
        raise ValueError("an unclosed delimited part")

    def address(i):
        if i < n and s[i].isdigit():
            while i < n and s[i].isdigit():
                i += 1
            if i < n and s[i] == "~":
                i += 1
                while i < n and s[i].isdigit():
                    i += 1
            return i, True
        if i < n and s[i] == "$":
            return i + 1, True
        if i < n and (s[i] == "/" or s[i] == "\\"):
            if s[i] == "\\":
                if i + 1 >= n or s[i + 1] in "\n\\":
                    raise ValueError("a bad regex delimiter")
                d, i = s[i + 1], i + 2
            else:
                d, i = "/", i + 1
            i = delimited(i, d)
            while i < n and s[i] in "IM":
                i += 1
            return i, True
        return i, False

    def end(i):
        i = ws(i)
        if i >= n or s[i] == "}":
            return i
        if s[i] in ";\n":
            return i + 1
        raise ValueError("%r after a command" % s[i])

    try:
        i = 0
        while i < n:
            while i < n and s[i] in " \t;\n":
                i += 1
            if i >= n:
                break
            if s[i] == "#":
                nl = s.find("\n", i)
                i = n if nl < 0 else nl + 1
                continue
            i, has = address(i)
            if has:
                i = ws(i)
                if i < n and s[i] == ",":
                    i = ws(i + 1)
                    if i < n and s[i] in "+~":
                        i += 1
                        if not (i < n and s[i].isdigit()):
                            raise ValueError("a bad second address")
                        while i < n and s[i].isdigit():
                            i += 1
                    else:
                        i, ok = address(i)
                        if not ok:
                            raise ValueError("a bad second address")
            i = ws(i)
            while i < n and s[i] == "!":
                i = ws(i + 1)
            if i >= n:
                raise ValueError("an address without a command")
            c = s[i]
            if c == "{":
                i += 1
            elif c == "}":
                i = end(i + 1)
            elif c in SED_PLAIN:
                i = end(i + 1)
            elif c in "qQl":
                i = ws(i + 1)
                while i < n and s[i].isdigit():
                    i += 1
                i = end(i)
            elif c in "btT:":
                i = ws(i + 1)
                m = SED_LABEL.match(s, i)
                if c == ":" and not m.group():
                    raise ValueError("a label without a name")
                i = end(m.end())
            elif c in "sy":
                if i + 1 >= n or s[i + 1] in "\n\\":
                    raise ValueError("a bad %s delimiter" % c)
                d = s[i + 1]
                i = delimited(delimited(i + 2, d), d)
                if c == "s":
                    while i < n and s[i] in "gpiImM0123456789":
                        i += 1
                i = end(i)
            else:
                raise ValueError("the command %r is not one sed may run here (allowed: p d n q s y and other read-only ones)" % c)
    except ValueError as exc:
        return str(exc)
    return None


def _option_like(w):
    """A word the shell may turn into an option: a dynamic one, or a glob that starts with a pattern character."""
    return w.dyn or (w.glob and w.text[:1] in "*?[{")


# ---------------------------------------------------------------- lexer

class _Word(object):
    """`glob`: a pattern the shell is likely to expand. `meta`: any unquoted `[`, `*`, `?`, `{` or a leading `~`, a superset
    of `glob` that also holds the bracket forms (`[]a]`, `[[]`) the `glob` test misses; used where a word must not change."""
    __slots__ = ("text", "dyn", "glob", "meta")

    def __init__(self, text, dyn, glob, meta=None):
        self.text, self.dyn, self.glob = text, dyn, glob
        self.meta = glob if meta is None else (meta or glob)


def _unsure(w):
    return w.dyn or w.glob


def _refuse(msg):
    raise _Refuse(msg)


def _skip_squote(s, i):
    j = s.find("'", i + 1)
    if j < 0:
        _refuse("unbalanced quote (')")
    return j + 1


def _skip_dquote(s, i):
    """i at the opening quote; returns the index after the closing quote."""
    j, n = i + 1, len(s)
    while j < n:
        c = s[j]
        if c == '"':
            return j + 1
        if c == "\\":
            j += 2
        elif c == "$" and s.startswith("$(", j):
            j = _match_paren(s, j + 2)
        elif c == "`":
            j = _find_backtick(s, j)[1]
        else:
            j += 1
    _refuse('unbalanced quote (")')


def _match_paren(s, i):
    """i just after `$(`; returns the index after the matching `)`."""
    depth, j, n = 1, i, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            j = _skip_squote(s, j)
            continue
        if c == '"':
            j = _skip_dquote(s, j)
            continue
        if c == "(":
            depth += 1
        elif c == ")":
            depth -= 1
            if depth == 0:
                return j + 1
        j += 1
    _refuse("unbalanced $(")


def _find_backtick(s, i):
    """i at an opening backtick; returns (inner text, index after the closing one)."""
    j, n, out = i + 1, len(s), []
    while j < n:
        c = s[j]
        if c == "\\" and j + 1 < n:
            d = s[j + 1]
            out.append(d if d in "`$\\" else "\\" + d)
            j += 2
            continue
        if c == "`":
            return "".join(out), j + 1
        out.append(c)
        j += 1
    _refuse("unbalanced backtick")


def _match_brace(s, i):
    """i just after `${`; returns (inner, index after the matching `}`)."""
    depth, j, n = 1, i, len(s)
    while j < n:
        c = s[j]
        if c == "\\":
            j += 2
            continue
        if c == "'":
            j = _skip_squote(s, j)
            continue
        if c == '"':
            j = _skip_dquote(s, j)
            continue
        if c == "{":
            depth += 1
        elif c == "}":
            depth -= 1
            if depth == 0:
                return s[i:j], j + 1
        j += 1
    _refuse("unbalanced ${")


class _Lexer(object):
    def __init__(self, scr, text, depth):
        self.scr, self.s, self.depth = scr, text, depth
        self.toks = []
        self.buf, self.uq = [], []
        self.has = self.dyn = False

    def word_start(self):
        return not self.has

    def add(self, text, uq):
        self.buf.append(text)
        self.uq.append(uq)
        self.has = True

    def flush(self):
        if not self.has:
            return
        text = "".join(self.buf)
        uq = "".join(self.uq)
        # A bracket expression may start with `]` (also after `!` or `^`) and may hold `[`: `[]x]`, `[!]x]`, `[[]` all expand.
        glob = bool(re.search(r"[*?]|\[[!^]?\]?[^\]]*\]", uq)) or bool(_BRACE.search(uq)) or uq.startswith("~")
        meta = bool(re.search(r"[\[*?{]", uq)) or uq.startswith("~")
        self.toks.append(("w", _Word(text, self.dyn, glob, meta)))
        self.buf, self.uq, self.has, self.dyn = [], [], False, False

    def sub(self, inner):
        self.scr.text(inner, self.depth + 1)
        self.dyn = True
        self.has = True

    def dollar(self, i, quoted):
        """s[i] is `$`; handles the expansion and returns the next index."""
        s = self.s
        nxt = s[i + 1] if i + 1 < len(s) else ""
        if nxt == "(":
            if s.startswith("$((", i):
                _refuse("arithmetic expansion ($((...))) is not screened")
            j = _match_paren(s, i + 2)
            self.sub(s[i + 2:j - 1])
            return j
        if nxt == "{":
            inner, j = _match_brace(s, i + 2)
            if "$(" in inner or "`" in inner:
                _refuse("command substitution inside ${...} is not screened")
            if "[" in inner or inner.startswith("!") or _OFFSET.match(inner):
                _refuse("${%s} evaluates arithmetic or an indirect name, which can run hidden commands" % inner[:20])
            self.dyn = True
            self.has = True
            return j
        if nxt == "[":
            _refuse("arithmetic expansion ($[...]) is not screened")
        if not quoted and nxt == "'":
            _refuse("ANSI-C quoting ($'...') is not screened")
        if not quoted and nxt == '"':
            _refuse('localized quoting ($"...") is not screened')
        if nxt and (nxt.isalpha() or nxt == "_"):
            j = i + 1
            while j < len(s) and (s[j].isalnum() or s[j] == "_"):
                j += 1
            self.dyn = True
            self.has = True
            return j
        if nxt and nxt in "@*#?$!-0123456789":
            self.dyn = True
            self.has = True
            return i + 2
        self.add("$", "$")
        return i + 1

    def run(self):
        s, n, i = self.s, len(self.s), 0
        while i < n:
            c = s[i]
            if c in " \t":
                self.flush()
                i += 1
            elif c == "\n":
                self.flush()
                self.toks.append(("op", "\n"))
                i += 1
            elif c == "\\":
                if i + 1 >= n:
                    _refuse("trailing backslash")
                if s[i + 1] == "\n":
                    i += 2
                    continue
                self.add(s[i + 1], "Q")
                i += 2
            elif c == "'":
                j = _skip_squote(s, i)
                self.add(s[i + 1:j - 1], "Q")
                i = j
            elif c == '"':
                i = self.dquote(i)
            elif c == "`":
                inner, j = _find_backtick(s, i)
                self.sub(inner)
                i = j
            elif c == "$":
                i = self.dollar(i, False)
            elif c == "#" and not self.has:
                _refuse("a # comment may hide text from the screen")
            elif c in ";|()&<>":
                i = self.operator(i)
            else:
                self.add(c, c)
                i += 1
        self.flush()
        return self.toks

    def dquote(self, i):
        s, n = self.s, len(self.s)
        j = i + 1
        self.has = True
        while j < n:
            c = s[j]
            if c == '"':
                self.buf.append("")
                self.uq.append("Q")
                return j + 1
            if c == "\\":
                if j + 1 >= n:
                    break
                d = s[j + 1]
                if d == "\n":
                    pass
                elif d in '$`"\\':
                    self.buf.append(d)
                    self.uq.append("Q")
                else:
                    self.buf.append("\\" + d)
                    self.uq.append("QQ")
                j += 2
            elif c == "$":
                j = self.dollar(j, True)
            elif c == "`":
                inner, j = _find_backtick(s, j)
                self.sub(inner)
            else:
                self.buf.append(c)
                self.uq.append("Q")
                j += 1
        _refuse('unbalanced quote (")')

    def operator(self, i):
        s, n = self.s, len(self.s)
        c = s[i]
        nxt = s[i + 1] if i + 1 < n else ""
        if c in "<>" or (c == "&" and nxt == ">"):
            # an all-digit word right before is an fd number
            if self.has and "".join(self.uq).isdigit() and not self.dyn:
                self.buf, self.uq, self.has = [], [], False
            else:
                self.flush()
            if c == "&":
                op = "&>>" if s.startswith("&>>", i) else "&>"
            elif c == ">":
                op = next(o for o in (">>", ">|", ">&", ">") if s.startswith(o, i))
            elif s.startswith("<<<", i):
                op = "<<<"
            elif s.startswith("<<", i):
                _refuse("a here-document (<<) is not screened")
            else:
                op = next(o for o in ("<&", "<>", "<") if s.startswith(o, i))
            end = i + len(op)
            if s.startswith("(", end):
                _refuse("process substitution is not screened")
            self.toks.append(("redir", op))
            return end
        self.flush()
        if c == "&":
            if nxt == "&":
                self.toks.append(("op", "&&"))
                return i + 2
            _refuse("a background command (&) outlives the check")
        if c == "(" and nxt == "(":
            _refuse("an arithmetic command ((...)) is not screened")
        if c == "|":
            if nxt in ("|", "&"):
                self.toks.append(("op", "|" + nxt))
                return i + 2
            self.toks.append(("op", "|"))
            return i + 1
        self.toks.append(("op", c))
        return i + 1


class _Cmd(object):
    def __init__(self):
        self.words, self.redirs = [], []


def _parse(toks):
    cmds, cur, k, n = [], _Cmd(), 0, len(toks)

    def end():
        nonlocal cur
        if cur.words or cur.redirs:
            cmds.append(cur)
        cur = _Cmd()

    while k < n:
        kind, val = toks[k]
        if kind == "w":
            cur.words.append(val)
        elif kind == "redir":
            if k + 1 >= n or toks[k + 1][0] != "w":
                _refuse("a redirect without a target")
            cur.redirs.append((val, toks[k + 1][1]))
            k += 1
        else:
            if val == "(" and cur.words:
                _refuse("a function definition is not screened")
            end()
        k += 1
    end()
    return cmds


# ---------------------------------------------------------------- python -c code

_PY_NO_NODES = ("Global", "Nonlocal", "ClassDef", "FunctionDef", "AsyncFunctionDef", "Await", "Yield", "YieldFrom",
                "AsyncFor", "AsyncWith", "Delete")


def _python_inline(code, spec):
    """None when `python -c` code stays inside a small allow-list, else the reason. Patterns alone are not enough
    (`getattr(__builtins__, '__imp' + 'ort__')`), so the code is parsed: only listed modules, listed attributes of
    them, listed builtins and names the code binds itself; no underscore or frame attribute; no def, class or del."""
    import ast
    import builtins
    try:
        tree = ast.parse(code, mode="exec")
    except (SyntaxError, ValueError, MemoryError, RecursionError):
        return "the code does not parse"
    imports = spec["inline_imports"]
    allowed_builtins = set(spec.get("inline_builtins", []))
    bad_prefix = tuple(spec.get("inline_bad_attr_prefixes", ["_"]))
    risky = set(dir(builtins)) - allowed_builtins
    modules, bound, parents = {}, set(), {}

    def bind(nm):
        if nm.startswith("__") or nm in risky:
            return "binding the name %s is not allowed" % nm
        bound.add(nm)
        return None

    for node in ast.walk(tree):
        for ch in ast.iter_child_nodes(node):
            parents[ch] = node
    for node in ast.walk(tree):
        why = None
        if type(node).__name__ in _PY_NO_NODES:
            return "%s is not allowed in inline code" % type(node).__name__
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name not in imports:
                    return "import %s is not allowed (allowed: %s)" % (a.name, ", ".join(imports))
                modules[a.asname or a.name] = a.name
        elif isinstance(node, ast.ImportFrom):
            return "from-imports are not allowed; write import MODULE and MODULE.name"
        elif isinstance(node, ast.Name) and not isinstance(node.ctx, ast.Load):
            why = bind(node.id)
        elif isinstance(node, ast.arg):
            why = bind(node.arg)
        elif isinstance(node, ast.ExceptHandler) and node.name:
            why = bind(node.name)
        if why:
            return why
    if set(modules) & bound:
        return "a module name is rebound"
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if node.attr.startswith(bad_prefix):
                return "the attribute %s is not allowed" % node.attr
            if isinstance(node.value, ast.Name) and node.value.id in modules:
                allowed = imports[modules[node.value.id]]
                if allowed != "*" and node.attr not in allowed:
                    return "%s.%s is not allowed" % (modules[node.value.id], node.attr)
        elif isinstance(node, ast.Name) and isinstance(node.ctx, ast.Load):
            if node.id in modules:
                p = parents.get(node)
                if not (isinstance(p, ast.Attribute) and p.value is node):
                    return "the module %s may only be used as %s.name" % (node.id, node.id)
            elif node.id not in bound and node.id not in allowed_builtins:
                return "the name %s is not allowed" % node.id
    return None


# ---------------------------------------------------------------- screening

def _base(text):
    name = text.rsplit("/", 1)[-1].lower()
    return name[:-4] if name.endswith(".exe") else name


def _outside(t, safe=(), protected=()):
    """A path the gate must not write: absolute, `~`, above the worktree, or inside a protected folder.
    Folder names compare without case: macOS file systems usually ignore it, so `.Claude` is `.claude`."""
    if t in safe:
        return False
    parts = t.lower().split("/")
    return t.startswith("/") or t.startswith("~") or ".." in parts or any(p.lower() in parts for p in protected)


def _abbrev_of(name, flags):
    """True when the long option `name` (no `=value`) is one of `flags` or a unique-prefix spelling of one, as git,
    GNU tar and getopt_long accept (`--out` for `--output`)."""
    if not name.startswith("--") or len(name) < 3:
        return name in flags
    return any(f.startswith("--") and f.startswith(name) for f in flags)


class _Screener(object):
    def __init__(self, rules):
        self.r = rules
        self.steps = 0
        self.script_word = None

    # -- entry points
    def top(self, command):
        if not isinstance(command, str) or not command.strip():
            _refuse("an empty command")
        if len(command) > int(self.r.get("max_command_chars", 4000)):
            _refuse("the command is too long to screen")
        for ch in command:
            o = ord(ch)
            if (o < 32 and ch not in "\n\t") or o == 127:
                _refuse("a control character in the command")
        self.text(command, 0)

    def text(self, s, depth):
        if depth > int(self.r.get("max_depth", 5)):
            _refuse("commands are nested too deeply to screen")
        self.steps += 1
        if self.steps > _STEP_LIMIT:
            _refuse("too many nested commands to screen")
        for c in _parse(_Lexer(self, s, depth).run()):
            self.simple(c, depth)

    def simple(self, c, depth):
        r = self.r
        safe = r.get("write_safe_absolute", [])
        for op, w in c.redirs:
            self.secret(w.text)
            if op in ("<", "<<<", "<&"):
                continue
            if op in (">&",) and re.match(r"^(\d+|-)$", w.text):
                continue
            if _unsure(w):
                _refuse("redirect target is not a plain path (%s)" % w.text)
            if _outside(w.text, safe, r.get("protected_components", ())):
                _refuse("redirect to %s leaves the worktree or enters a protected folder" % w.text)
        self.words(c.words, depth, False)
        if r.get("_allow"):
            for op, w in c.redirs:
                if op in ("<", "<<<", "<&") or (op == ">&" and re.match(r"^(\d+|-)$", w.text)) or w.text in safe:
                    continue
                self.no("redirect to %s writes a file: a check may not write a file that a later check could run, "
                        "so only /dev/null is allowed; print to stdout instead" % w.text)

    def secret(self, text):
        for p in self.r.get("secret_paths", []):
            if p in text:
                _refuse("secret or network path %s is refused" % p)

    def stdin_path(self, text):
        for p in self.r.get("stdin_paths", []):
            if p in text:
                _refuse("%s reads stdin or a terminal, which the screen cannot read (stdin)" % p)

    def env_setter(self, name, args):
        letters_ok = set(self.r.get("env_setter_option_letters", ""))
        for w in args:
            t = w.text
            if t[:1] in "-+" and len(t) > 1 and not _ASSIGN.match(t):
                if not set(t[1:]) <= letters_ok:
                    _refuse("%s %s: the option makes a variable evaluate arithmetic or alias another name" % (name, t))
                continue
            var = t.split("=", 1)[0].rstrip("+") if _ASSIGN.match(t) else t
            if not _NAME.match(var) or (_unsure(w) and not _ASSIGN.match(t)):
                _refuse("%s %r is not a plain variable name" % (name, t))
            self.check_env(var)

    def check_env(self, name):
        r = self.r
        if name in r["env_names"] or any(name.startswith(p) for p in r["env_prefixes"]):
            _refuse("setting %s can change what runs" % name)

    # -- one simple command
    def words(self, words, depth, scan):
        got = self.deny_words(words, depth, scan)
        if got and not scan and self.r.get("_allow"):
            self.allow(*got)

    def deny_words(self, words, depth, scan):
        """The deny screen for one simple command. Returns (name, head, args, info) when a command ran through it."""
        r = self.r
        words = list(words)
        while words:
            t = words[0].text
            if _ASSIGN.match(t):
                self.check_env(t.split("=", 1)[0].rstrip("+"))
                words.pop(0)
            elif t in ("!", "{"):
                words.pop(0)
            else:
                break
        if not words or (len(words) == 1 and words[0].text == "}"):
            return
        for w in words:
            self.secret(w.text)
            self.stdin_path(w.text)
        head = words[0]
        if _unsure(head):
            if scan:
                return
            _refuse("dynamic command name %r is not screened" % head.text)
        name = _base(head.text)
        args = words[1:]
        if name in r.get("control_words", []):
            _refuse("control flow (%s) is not screened; put it in a script file" % name)
        if name in r["commands"]:
            _refuse("%s is refused: %s" % (name, r["commands"][name]))
        if name in r.get("commands_sub", {}):
            self.sub_deny(name, args)
        if name in r.get("env_setters", []):
            self.env_setter(name, args)
            return name, head, args, None
        if name == "printf" and any(w.text.startswith("-v") for w in args):
            _refuse("printf -v sets a variable the screen cannot see")
        if name in ("test", "[") and any(w.text == "-v" for w in args):
            _refuse("test -v evaluates an array subscript, which can run hidden commands")
        info = None
        if name in r["wrappers"]:
            self.wrapper(name, args, depth, scan)
        elif name in r["shells"]:
            info = self.shell(name, args, depth)
        elif name in r.get("cd_commands", []):
            self.cd(name, args)
        elif name == "git":
            info = self.git(args)
        elif name == "rm":
            self.rm(args)
        elif name == "find":
            self.find(args, depth)
        elif name == "sed":
            self.sed(args)
        elif name in r.get("write_commands", []):
            self.writes(name, args)
        else:
            for rx, spec in r["_interp"]:
                if rx.match(name):
                    info = self.interpreter(name, spec, args)
                    break
        return name, head, args, info

    def cd(self, name, args):
        targets = [w for w in args if not w.text.startswith("-") or w.text == "-"]
        if not targets:
            _refuse("%s without a directory goes to the home directory" % name)
        for w in targets:
            if _unsure(w) or w.text == "-" or _outside(w.text):
                _refuse("%s %r leaves the worktree" % (name, w.text))

    def sub_deny(self, name, args):
        bad = self.r["commands_sub"][name]
        for w in args:
            if w.text.startswith("-"):
                continue
            if _unsure(w):
                _refuse("%s: dynamic subcommand is not screened" % name)
            if w.text in bad:
                _refuse("%s %s is refused: it installs or publishes over the network" % (name, w.text))
            return

    def wrapper(self, name, args, depth, scan):
        if scan:
            return  # the caller already scans every suffix, which covers this wrapper's command
        if name == "env" and any(w.text == "-S" or w.text.startswith("-S") or w.text.startswith("--split-string") for w in args):
            _refuse("env -S runs a string the screen cannot split")
        for w in args:
            if _unsure(w) and not _ASSIGN.match(w.text) and not w.text.startswith("-"):
                _refuse("dynamic argument %r to %s is not screened" % (w.text, name))
        if name in self.r.get("wrapper_stdin_args", []):
            sens = set(self.r.get("sensitive_heads", []))
            for w in args:
                if _base(w.text) in sens:
                    _refuse("%s %s: its arguments come from stdin, which the screen cannot read" % (name, w.text))
        for k in range(len(args)):
            self.words(args[k:], depth + 1, True)

    def shell(self, name, args, depth):
        denied = set(self.r.get("shell_denied_options", []))
        code, script, i = None, False, 0
        script_word, syntax = None, False
        while i < len(args):
            a = args[i]
            t = a.text
            if _unsure(a):
                _refuse("dynamic %s argument is not screened" % name)
            if t == "--":
                script = i + 1 < len(args) or script
                if i + 1 < len(args):
                    script_word = args[i + 1]
                break
            if t == "-":
                _refuse("%s reading its program from stdin is not screened" % name)
            if t.startswith("--"):
                if t.split("=", 1)[0] in denied:
                    _refuse("%s option %s is refused" % (name, t))
                i += 1
                continue
            if t[:1] in "-+" and len(t) > 1:
                letters = t[1:]
                if t[0] == "-" and ("s" in letters or "i" in letters):
                    _refuse("%s option %s reads or runs interactively, which is not screened (stdin)" % (name, t))
                if t[0] == "-" and "c" in letters:
                    if i + 1 >= len(args):
                        _refuse("%s -c needs a command string" % name)
                    code = args[i + 1]
                    break
                if t[0] == "-" and "n" in letters and not t.startswith("--"):
                    syntax = True
                i += 2 if letters in ("o", "O") else 1
                continue
            script = True
            script_word = a
            break
        if code is not None:
            if _unsure(code):
                _refuse("dynamic %s -c string is not screened" % name)
            self.text(code.text, depth + 1)
            return {"code": True, "script": None, "syntax": False}
        if not script:
            _refuse("%s without -c or a script file reads its program from stdin, which is not screened" % name)
        return {"code": False, "script": script_word, "syntax": syntax}

    # -- git
    def git(self, args):
        g = self.r["git"]
        i, n = 0, len(args)
        while i < n:
            a = args[i]
            t = a.text
            if _unsure(a):
                _refuse("dynamic git argument %r is not screened" % t)
            if not t.startswith("-"):
                break
            if t == g.get("dir_option", "-C"):
                if i + 1 >= n or _unsure(args[i + 1]):
                    _refuse("git -C needs a plain directory")
                if _outside(args[i + 1].text):
                    _refuse("git -C %s leaves the worktree" % args[i + 1].text)
                i += 2
            elif t in g["global_options"]:
                i += 1
            else:
                _refuse("git option %s is not allowed before the subcommand" % t)
        if i >= n:
            return None
        sub = args[i].text.lower()
        rest = args[i + 1:]
        if sub in g["denied"]:
            _refuse(g["denied"][sub])
        if sub not in g["known"]:
            _refuse("unknown git subcommand %r (it could be an alias or an external command)" % sub)
        short_bad = g.get("short_denied", {}).get(sub, "")
        for w in rest:
            t = w.text
            if t == "--":
                break
            if t.startswith("--") and _abbrev_of(t.split("=", 1)[0], g.get("denied_flags", [])):
                _refuse("git %s: option %s writes files or runs a program" % (sub, t))
            if short_bad and t.startswith("-") and not t.startswith("--") and any(ch in t[1:] for ch in short_bad):
                _refuse("git %s: option %s runs a program" % (sub, t))
        rule = g.get("rules", {}).get(sub)
        if rule:
            self.git_rule(sub, rule, rest, g)
        return sub, rest

    def git_rule(self, sub, rule, rest, g):
        why = rule.get("why", "")

        def bad(msg):
            _refuse("git %s: %s%s" % (sub, msg, "; " + why if why and msg != why else ""))

        if rule.get("refuse_always"):
            bad(why)
        if rule.get("unsure_refuse") and any(_unsure(w) for w in rest):
            bad("a dynamic argument is not screened")
        first = rest[0].text if rest else None
        if rule.get("first_required") and first is None:
            bad("it needs a subcommand")
        if "first_allow" in rule and first is not None and first not in rule["first_allow"]:
            bad("%s is not allowed here" % first)
        if first is not None and first in rule.get("first_deny", []):
            bad("%s is not allowed" % first)
        allow, deny = rule.get("flags_allow"), rule.get("flags_deny", [])
        protected = set(g.get("protected_branches", []))
        seen, dd, has_operand = set(), False, False
        for w in rest:
            t = w.text
            if not dd and t == "--":
                dd = True
                if allow is not None and "--" not in allow:
                    bad("option -- is not allowed")
                if "--" in deny:
                    bad("option -- is not allowed")
                seen.add("--")
                continue
            if not dd and t.startswith("-") and t != "-":
                name = t.split("=", 1)[0]
                cands = [name] if name.startswith("--") else ["-" + ch for ch in name[1:]]
                for c in cands:
                    seen.add(c)
                    if allow is not None and c not in allow:
                        bad("option %s is not allowed" % t)
                    if c in deny or _abbrev_of(c, deny):
                        bad("option %s is not allowed" % t)
                continue
            has_operand = True
            if rule.get("operands_deny") == "protected":
                if t == "-":
                    bad("the previous branch (-) could be main")
                low = t.lower()
                if "@{" in low:
                    bad("the reflog reference %s could be main" % t)
                for pre in ("refs/heads/", "refs/remotes/", "remotes/", "origin/", "upstream/"):
                    while low.startswith(pre):
                        low = low[len(pre):]
                if low in protected or low.split(":")[-1] in protected:
                    bad("%s is a protected branch" % t)
        needs = rule.get("operand_needs_flag")
        if needs and has_operand and not (set(needs) & seen):
            bad("a branch or path operand needs one of %s" % ", ".join(needs))
        req = rule.get("require_flag")
        if req and not (set(req) & seen):
            bad("it needs one of %s" % ", ".join(req))

    # -- rm and other writers
    def rm(self, args):
        rec, targets, dd = False, [], False
        for w in args:
            t = w.text
            if not dd and t == "--":
                dd = True
            elif not dd and t.startswith("-") and len(t) > 1:
                if t == "--no-preserve-root":
                    _refuse("rm --no-preserve-root is refused")
                if t == "--recursive" or (not t.startswith("--") and any(ch in "rR" for ch in t[1:])):
                    rec = True
            else:
                targets.append(w)
        bare = set(self.r.get("rm", {}).get("recursive_refuse_targets", []))
        for w in targets:
            t = w.text
            if _unsure(w):
                _refuse("rm target %r is not a plain relative path" % t)
            if _outside(t, (), self.r.get("protected_components", ())):
                _refuse("rm target %r is absolute, in the home directory, above the worktree or in a protected folder" % t)
            if rec and (t in bare or not t.strip("/.")):
                _refuse("rm -r of %r would wipe the worktree" % t)

    def writes(self, name, args):
        safe = self.r.get("write_safe_absolute", [])
        spec = self.r.get("option_deny", {}).get(name)
        if spec:
            for k, w in enumerate(args):
                t = w.text
                if t.startswith("--") and _abbrev_of(t.split("=", 1)[0], spec.get("long", [])):
                    _refuse("%s %s: %s" % (name, t, spec.get("why", "the option is refused")))
                if any(t.startswith(p) for p in spec.get("prefix", [])):
                    _refuse("%s %s: %s" % (name, t, spec.get("why", "the option is refused")))
                cluster = t[1:] if t.startswith("-") and not t.startswith("--") else (t if k == 0 and name == "tar" else "")
                if any(ch in cluster for ch in spec.get("short", "")):
                    _refuse("%s %s: %s" % (name, t, spec.get("why", "the option is refused")))
        for w in args:
            if w.text.startswith("-") and len(w.text) > 1:
                continue
            if _unsure(w):
                _refuse("%s: path %r is not a plain relative path" % (name, w.text))
            if _outside(w.text, safe, self.r.get("protected_components", ())):
                _refuse("%s: path %r is outside the worktree or in a protected folder" % (name, w.text))

    def sed(self, args):
        """sed with listed options and a script of read-only commands only (held leads 6 and 7): a pattern list could not keep
        `e` and `w` out of every address form (`/x/Ie`, `$w/tmp/o`, `\\%x%w...`), so the script is parsed and every command
        must be one of SED_COMMANDS. A dynamic word, or a glob that may expand to an option such as -i, is refused."""
        for w in args:
            if w.dyn:
                _refuse("sed: the dynamic word %r could be a script or an option the screen cannot see" % w.text[:40])
            if _option_like(w):
                _refuse("sed: the glob %r could expand to an option (-i writes files)" % w.text[:40])
        inplace = any(w.text == "--in-place" or w.text.startswith("--in-place=") or
                      (w.text.startswith("-") and not w.text.startswith("--") and ("i" in w.text[1:] or "I" in w.text[1:]))
                      for w in args)
        if inplace:
            self.writes("sed -i", [w for w in args])
        scripts, operands, k = [], [], 0
        while k < len(args):
            w = args[k]
            t = w.text
            if t == "--":
                operands.extend(args[k + 1:])
                break
            if t.startswith("--"):
                name, eq, val = t.partition("=")
                if name == "--expression":
                    if eq:
                        scripts.append((val, w))
                    elif k + 1 < len(args):
                        scripts.append((args[k + 1].text, args[k + 1]))
                        k += 1
                    else:
                        _refuse("sed --expression needs a script")
                elif name in ("--file", "-f") or _abbrev_of(name, ["--file"]):
                    _refuse("sed --file reads a script the screen cannot read")
                elif name == "--in-place":
                    pass                                  # judged above (writes) and by the allow-list
                elif t not in SED_LONG:
                    _refuse("sed %s is not a listed option (allowed: %s)" % (t, " ".join(sorted(SED_LONG))))
            elif t.startswith("-") and len(t) > 1:
                letters = t[1:]
                for pos, ch in enumerate(letters):
                    if ch == "f":
                        _refuse("sed -f reads a script the screen cannot read")
                    if ch in "iI":
                        break                             # in-place: judged above (writes) and by the allow-list
                    if ch == "e":
                        rest = letters[pos + 1:]
                        if rest:
                            scripts.append((rest, w))
                        elif k + 1 < len(args):
                            scripts.append((args[k + 1].text, args[k + 1]))
                            k += 1
                        else:
                            _refuse("sed -e needs a script")
                        break
                    if ch not in SED_SHORT:
                        _refuse("sed -%s is not a listed option (allowed: -%s)" % (ch, " -".join(SED_SHORT)))
            else:
                operands.append(w)
            k += 1
        if not scripts:
            if not operands:
                _refuse("sed without a script")
            scripts.append((operands[0].text, operands[0]))
        # The words, not their texts: the shell expands a glob in a script word (-e, --expression, --expression=, -e<rest> or
        # the first operand) to a file name, and `s,a,*,p` can become `s,a,x,wout,p`, whose w flag writes a file.
        for text, w in scripts:
            if w.meta or w.glob or w.dyn:
                _refuse("sed: the script word %r holds an unquoted [ * ? { or ~, or a dynamic part, the shell may expand; "
                        "quote the script" % w.text[:40])
        text = "\n".join(s for s, _ in scripts)
        why = _sed_script_problem(text)
        if why:
            _refuse("sed script %r can run or write files, or cannot be read the same way by every sed: %s"
                    % (text[:40], why))

    def find(self, args, depth):
        texts = [w.text for w in args]
        if any(t.startswith("-fprint") or t.startswith("-fls") for t in texts):
            _refuse("find -fprint writes files")
        starts = []
        for w in args:
            if w.text.startswith("-") or w.text in ("(", "!", ")"):
                break
            starts.append(w)
        if "-delete" in texts:
            for w in starts:
                if _unsure(w) or _outside(w.text, (), self.r.get("protected_components", ())):
                    _refuse("find -delete from %r reaches outside the worktree" % w.text)
        for k, t in enumerate(texts):
            if t in ("-exec", "-execdir", "-ok", "-okdir"):
                sub = args[k + 1:]
                for w in sub:
                    if _unsure(w):
                        _refuse("dynamic argument %r to find -exec is not screened" % w.text)
                for kk in range(len(sub)):
                    self.words(sub[kk:], depth + 1, True)

    # -- interpreters
    def interp_args(self, name, spec, args):
        """Read options the way CPython and node do: a code or module flag takes the rest of its cluster or the next
        word and ends option parsing; the first plain word is the script and ends it too."""
        code_flags = set(spec.get("code_flags", []))
        long_code = list(spec.get("code_long_flags", []))
        val_flags = set(spec.get("value_flags", []))
        val_long = list(spec.get("value_long_flags", []))
        mflag = spec.get("module_flag")
        codes, module, script, info = [], None, False, False
        self.script_word = None
        i, n = 0, len(args)
        while i < n:
            w = args[i]
            t = w.text
            if t == "-":
                _refuse("%s reading its program from stdin is not screened (stdin)" % name)
            if t in ("--version", "-V", "-version", "--help", "-h"):
                info = True
                i += 1
                continue
            if t == "--":
                script = i + 1 < n
                if script:
                    self.script_word = args[i + 1]
                break
            if t.startswith("--"):
                base = t.split("=", 1)[0]
                if _abbrev_of(base, long_code):
                    if "=" in t:
                        codes.append(_Word(t.split("=", 1)[1], w.dyn, w.glob, w.meta))
                    elif i + 1 < n:
                        codes.append(args[i + 1])
                    else:
                        _refuse("%s %s needs code" % (name, t))
                    break
                if _abbrev_of(base, val_long) and "=" not in t:
                    i += 1
                i += 1
                continue
            if t.startswith("-") and len(t) > 1:
                letters, stop = t[1:], False
                for pos, ch in enumerate(letters):
                    rest = letters[pos + 1:]
                    if ch in code_flags or ch == mflag:
                        if rest:
                            val = _Word(rest, w.dyn, w.glob, w.meta)
                        elif i + 1 < n:
                            val = args[i + 1]
                            i += 1
                        else:
                            _refuse("%s -%s needs a value" % (name, ch))
                        if ch == mflag:
                            module = val
                        else:
                            codes.append(val)
                        stop = True
                        break
                    if ch in val_flags:
                        if not rest:
                            i += 1
                        break
                i += 1
                if stop:
                    break
                continue
            script = True
            self.script_word = w
            break
        return codes, module, script, info

    def interpreter(self, name, spec, args):
        r = self.r
        if spec.get("program"):
            if any(w.dyn for w in args):
                _refuse("%s: a dynamic program is not screened" % name)
            for k, w in enumerate(args):
                if w.text == "-f" and (k + 1 >= len(args) or args[k + 1].text == "-"):
                    _refuse("%s -f - reads its program from stdin (stdin is not screened)" % name)
            has_prog = any(not w.text.startswith("-") for w in args) or any(w.text == "-f" for w in args)
            if not has_prog and not any(w.text in ("--version", "-version", "--help") for w in args):
                _refuse("%s without a program reads it from stdin (stdin is not screened)" % name)
            for w in args:
                for rx in r["_awk"]:
                    if rx.search(w.text):
                        _refuse("%s program matches a denied pattern (%s)" % (name, rx.pattern))
            return
        codes, module, script, info = self.interp_args(name, spec, args)
        for w in codes:
            if _unsure(w):
                _refuse("%s: dynamic code is not screened" % name)
            for rx in r["_code"]:
                if rx.search(w.text):
                    _refuse("%s code matches a denied pattern (%s)" % (name, rx.pattern))
            if not spec.get("inline_imports"):
                _refuse("%s: inline code is not screened; put it in a script file" % name)
            why = _python_inline(w.text, spec)
            if why:
                _refuse("%s -c code: %s" % (name, why))
        if module is not None:
            if _unsure(module):
                _refuse("%s: a dynamic module name is not screened" % name)
            bad = spec.get("denied_modules", [])
            if module.text.split(".")[0] in bad:
                _refuse("%s -m %s is refused: it installs, serves or runs code from its arguments"
                        % (name.rstrip("0123456789."), module.text))
        if not (codes or script or module is not None or info):
            _refuse("%s without a script reads its program from stdin (stdin is not screened)" % name)
        return {"codes": codes, "module": module, "script": self.script_word if script else None, "info": info}

    # -- the allow-list
    def no(self, msg):
        _refuse("%s (not on the allow-list, data/gate-allow.json). %s" % (msg, self.r["_allow"]["reword"]))

    def script_path(self, w, what):
        """A script the allow-list may run: relative, inside the worktree, not in a protected folder. -> normal path."""
        if _unsure(w):
            _refuse("dynamic %s path %r is not screened" % (what, w.text))
        if _outside(w.text, (), self.r.get("protected_components", ())):
            self.no("the %s path %s leaves the worktree or enters a protected folder" % (what, w.text))
        return os.path.normpath(w.text)

    def allow(self, name, head, args, info):
        a = self.r["_allow"]
        if "/" in head.text:
            folder = head.text.rsplit("/", 1)[0] or "/"
            if folder not in a["system_dirs"]:
                self.no("%s is called by path, and only commands in %s may be" % (head.text, ", ".join(a["system_dirs"][:2])))
        if name == "git":
            return self.allow_git(info)
        if name in a["shell"]["names"]:
            return self.allow_shell(name, info)
        if a["_python"].match(name):
            return self.allow_python(name, info, args)
        spec = a["commands"].get(name)
        if spec is None:
            if name in self.r["wrappers"]:
                self.no("%s is a command wrapper; call the command directly" % name)
            if name == "rm" or name in self.r.get("write_commands", []):
                self.no("%s changes files" % name)
            self.no("%s" % name)
        self.allow_spec(name, spec, head, args)

    def flags_only(self, name, spec, args):
        """Only the listed options (audit H1): a runner such as pytest or awk has options that write files, load code or read a
        program from a file, and a deny list of them can never be complete. `plain` take no value, `value` take the next word,
        `prefix` is a glued form (`--tb=short`, `-F,`), `value_prefix` maps an option to the start its value must have."""
        plain, value = set(spec.get("plain", [])), set(spec.get("value", []))
        prefix, vprefix = spec.get("prefix", []), spec.get("value_prefix", {})
        k = 0
        while k < len(args):
            t = args[k].text
            if t == "--":
                return
            if _option_like(args[k]):          # `$X`, `$(...)` or `*` may become any option, -p or --junitxml included
                self.no("%s %s may expand to an option the screen cannot see; write the words out" % (name, t[:40]))
            if t.startswith("-") and len(t) > 1:
                if t in plain:
                    pass
                elif t in value:
                    if k + 1 >= len(args):
                        self.no("%s %s needs a value" % (name, t))
                    k += 1
                elif t in vprefix:
                    if k + 1 >= len(args) or not args[k + 1].text.startswith(vprefix[t]):
                        self.no("%s %s may only take a value that starts with %s" % (name, t, vprefix[t]))
                    k += 1
                elif any(t.startswith(p) and (len(t) > len(p) or p.endswith("=")) for p in prefix):
                    pass
                elif any(t.startswith(o) and t[len(o):].startswith(v) for o, v in vprefix.items() if len(t) > len(o)):
                    pass
                else:
                    self.no("%s %s is not an allowed option; it can write a file, load code or read a program from a file "
                            "(allowed: %s)" % (name, t, " ".join(sorted(plain | value)[:12])))
            k += 1

    def allow_spec(self, name, spec, head, args):
        if spec.get("bare") and "/" in head.text:
            self.no("%s must be called by its bare name" % name)
        if "flags_only" in spec:
            self.flags_only(name, spec["flags_only"], args)
        deny = spec.get("flags_deny", [])
        longs = [f for f in deny if f.startswith("--")]
        singles = "".join(f[1:] for f in deny if len(f) == 2 and f[0] == "-" and f[1] != "-")
        seen, first = set(), None
        for w in args:
            t = w.text
            if t == "--":
                break
            if t.startswith("-") and len(t) > 1:
                seen.add(t)
                if t in deny or (t.startswith("--") and _abbrev_of(t.split("=", 1)[0], longs)) or \
                        (not t.startswith("--") and singles and any(ch in t[1:] for ch in singles)):
                    self.no("%s %s writes, runs a program or changes state" % (name, t))
            elif first is None:
                first = w
        if "max_operands" in spec:
            operands = [w for w in args if not (w.text.startswith("-") and len(w.text) > 1) and not w.text.isdigit()]
            if len(operands) > spec["max_operands"]:
                self.no("%s with %d file operands: the last one would be written" % (name, len(operands)))
        if "first_allow" in spec:
            if first is None or _unsure(first) or first.text not in spec["first_allow"]:
                self.no("%s %s is not an allowed form (allowed: %s)" % (name, first.text if first else "", ", ".join(spec["first_allow"])))
        if spec.get("require_flag") and not (set(spec["require_flag"]) & seen):
            self.no("%s needs one of %s" % (name, ", ".join(spec["require_flag"])))

    def allow_git(self, info):
        g = self.r["_allow"]["git"]
        if info is None:
            return
        sub, rest = info
        if sub not in g["subcommands"]:
            self.no("git %s changes the worktree, the index or a ref; only read-only subcommands are allowed" % sub)
        first_allow = g.get("first_allow", {}).get(sub)
        if first_allow is not None:
            first = next((w for w in rest if not w.text.startswith("-")), None)
            if first is None or first.text not in first_allow:
                self.no("git %s %s is not read-only (allowed: %s)" % (sub, first.text if first else "", ", ".join(first_allow)))
        listing = g.get("listing_only", {}).get(sub)
        if listing:
            names = set(listing["list_flags"])
            values = set(listing["value_flags"])
            flags = [w.text for w in rest]
            listing_mode = any(f in names for f in flags)
            skip = False
            for w in rest:
                t = w.text
                if skip:
                    skip = False
                    continue
                if t.startswith("-") and t != "-":
                    if t in values:
                        skip = True
                    continue
                if not listing_mode:
                    self.no("git %s %s creates something; only listing is read-only" % (sub, t))

    def allow_shell(self, name, info):
        sh = self.r["_allow"]["shell"]
        if info is None or info.get("code"):
            return
        w = info["script"]
        path = self.script_path(w, "script")
        if info.get("syntax"):
            return  # sh -n reads the file and runs nothing
        if not any(fnmatch.fnmatchcase(path, g) for g in sh["script_globs"]):
            self.no("%s %s runs a file that is not one of the repo's tools (allowed: %s)" % (name, w.text, ", ".join(sh["script_globs"])))

    def allow_python(self, name, info, args=()):
        py = self.r["_allow"]["python"]
        if info is None or info["codes"]:
            return  # -c code already passed the deny screen's own allow-list
        if info["module"] is not None:
            mod = info["module"].text
            if mod not in py["modules"]:
                self.no("%s -m %s is not a listed module (allowed: %s)" % (name, mod, ", ".join(py["modules"])))
            only = self.r["_allow"]["commands"].get(mod, {}).get("flags_only")
            if only:                                  # `python3 -m pytest ...` takes the same options as `pytest ...`
                at = next((i for i, w in enumerate(args) if w is info["module"]), None)
                if at is None:
                    self.no("%s -m %s: the options cannot be located" % (name, mod))
                self.flags_only(mod, only, list(args)[at + 1:])
            return
        w = info["script"]
        if w is None:
            return  # --version, --help
        path = self.script_path(w, "script")
        if not any(path.endswith(sfx) for sfx in py["script_suffixes"]):
            self.no("%s %s is not a %s file" % (name, w.text, "/".join(py["script_suffixes"])))
