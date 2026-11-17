"""Fast path for the guard (stdlib only, Python 3.9).

Purpose: most Bash calls have nothing to do with git, gh, `.git`, the guard switch or shell
obfuscation. This module says so with plain string operations, before the heavy engine (and
`re`, `json`, `shlex`) are imported: importing `re` alone costs about 19 ms on this machine
(UD4: no `if` filter, so the hook runs on every call and has to be cheap).

Contract:
  looks_risky(command, ps=False) -> bool   False only when no row of the decision table can apply; ps is True
                                   for the PowerShell tool, whose write cmdlets are not Bash words
  fast_loads(raw_bytes) -> dict | None   JSON object from stdin without importing json (C scanner)
The test errs on the side of True: any word that could name git, gh, hub, claude, the kill
switch, a `.mcp.json` or a file-writing / deleting / shell-running tool (row 39f: a hook script can have any
name, so the writers are listed, not the file names; `curl` and `wget` only with an output option), any
character that can hide a word (backslash, quote inside a word, `$`, backtick, glob, brace, `[`), a
heredoc, a redirect to a file, an interpreter that rewrites a file in place (gawk `inplace`, `ruby -i`), and a
command spanning several lines. tests/test_fast.py checks that every command the
engine flags is also flagged here.

adapted-from: none (original implementation)
"""
from __future__ import annotations

__all__ = ["looks_risky", "fast_loads", "RISK_WORDS"]

RISK_WORDS = frozenset("""
git hub gh claude disabled pause sl_review claudecode disableallhooks settings hooks eval husky enabledplugins
rm rmdir unlink mv cp ln install rsync dd sed perl tee chmod chown chgrp touch truncate patch tar unzip shred
trash srm rimraf find xargs parallel docker podman nerdctl ssh source sudo doas env exec command builtin
sh bash zsh dash ksh fish ash csh tcsh busybox powershell pwsh osascript trap iex invoke cmd ditto gtar bsdtar gsed gcp gmv
sponge profile bashrc bash_profile bash_login bash_logout zshrc zshenv zprofile zlogin zlogout cshrc tcshrc kshrc
claude_env_file mcp ed ex vi vim nvim nano emacs pico micro yq link
""".split())
# PowerShell tool only: the words of its write, copy, move and remove cmdlets and their aliases
_PS_WORDS = frozenset("""content file item object process sc ac clc ni cpi mi rni ren copy move del erase rd ri saps start tee
""".split())
_INTERP_PREFIX = ("python", "pypy", "node", "deno", "bun", "ruby", "php", "awk", "gawk", "mawk", "nawk", "lua", "tclsh")
_HIDING = frozenset("`$\\{}[]?*")
_WORD_CHARS = frozenset("abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_")
_TABLE = {i: " " for i in range(128) if chr(i) not in _WORD_CHARS}


def _quote_inside_word(cmd):
    """A quote with a word-ish character on both sides, or two quotes in a row (g''it, "g"it)."""
    n = len(cmd)
    for i, c in enumerate(cmd):
        if c == "'" or c == '"':
            prev = cmd[i - 1] if i else " "
            nxt = cmd[i + 1] if i + 1 < n else " "
            if nxt == "'" or nxt == '"':
                return True
            if (prev in _WORD_CHARS or prev in "./-") and (nxt in _WORD_CHARS or nxt in "./-"):
                return True
    return False


def _real_redirect(cmd):
    """True when the command redirects to something other than /dev/null or another fd."""
    start = 0
    while True:
        i = cmd.find(">", start)
        if i < 0:
            return False
        j = i + 1
        if j < len(cmd) and cmd[j] == ">":
            j += 1
        rest = cmd[j:].lstrip()
        if rest.startswith("&") and rest[1:2].isdigit():
            pass
        elif rest.startswith("/dev/null"):
            pass
        elif rest.startswith("&") and rest[1:2] == "-":
            pass
        else:
            return True
        start = i + 1


def _writes_a_file(command):
    """`curl` or `wget` with an output option: `-o`, `-O`, a short cluster that holds one (`-sSLo`), `--output...`,
    `--remote-name`."""
    for w in command.split():
        if w.startswith("--"):
            if w.startswith(("--output", "--remote-")):
                return True
        elif w.startswith("-") and ("o" in w[1:] or "O" in w[1:]):
            return True
    return False


def looks_risky(command, ps=False):
    if not isinstance(command, str):
        return True
    if "\n" in command.strip("\n"):
        return True
    for c in command:
        if c in _HIDING:
            return True
    if "<<" in command or _quote_inside_word(command):
        return True
    if ">" in command and _real_redirect(command):
        return True
    tokens = command.translate(_TABLE).lower().split()
    for t in tokens:
        if t in RISK_WORDS or t.startswith("git") or t.endswith("_profile"):
            return True
        if ps and t in _PS_WORDS:
            return True
        if (t == "curl" or t == "wget") and _writes_a_file(command):
            return True
    for t in tokens:
        if t.startswith(_INTERP_PREFIX):
            # a file rewritten in place (row 39f: any file can be a hook script): gawk's inplace extension,
            # `ruby -i`
            low = command.lower()
            if "inplace" in low:
                return True
            # inline code or code on stdin: -c, -e, -E, -r, -p, or a bare `-`
            for w in low.split():
                if w.startswith("-") and not w.startswith("--"):
                    letters = w[1:]
                    if letters == "" or any(ch in "cerp" for ch in letters):
                        return True
                    if "i" in letters and any(x.startswith("ruby") for x in tokens):
                        return True
            break
    return False


def fast_loads(raw):
    """Parse a JSON object from bytes with the C scanner only (no `json`, no `re` import).
    Returns the dict, or None for anything else (the caller falls back to the full path)."""
    try:
        from _json import make_scanner
    except Exception:  # noqa: BLE001
        return None
    try:
        s = raw.decode("utf-8-sig")
    except Exception:  # noqa: BLE001
        return None

    class _Ctx(object):
        strict = True
        object_hook = None
        object_pairs_hook = None
        memo = {}

        @staticmethod
        def parse_float(x):
            return float(x)

        @staticmethod
        def parse_int(x):
            return int(x)

        @staticmethod
        def parse_constant(x):
            raise ValueError(x)

    try:
        scan = make_scanner(_Ctx)
        i = 0
        n = len(s)
        while i < n and s[i] in " \t\r\n":
            i += 1
        if i >= n:
            return None
        obj, end = scan(s, i)
        while end < n and s[end] in " \t\r\n":
            end += 1
        if end != n or not isinstance(obj, dict):
            return None
        return obj
    except Exception:  # noqa: BLE001
        return None
