"""Argv helpers for /fresh and /refresh (stdlib only, Python 3.9).

Purpose: rewrite the original `claude` argv for a restart, and print a saved
argv as shell-quoted words so the launcher can `eval "set -- $words"`.

Contract:
  split_original(args_line)          -> [str]   `ps -o args=` text -> argv with the program removed
  refresh_argv(argv, session_id)     -> [str]   flags kept; -p/--print, -r/--resume, -c/--continue,
                                                 --session-id, --fork-session and the positional
                                                 prompt dropped; `--resume <session_id>` added
  fresh_argv(name, handoff_path)     -> [str]   ["-n", clean_name(name), "--", seed]; the handoff text is never inlined
  clean_name(name)                   -> str     control characters and leading dashes removed, at most 60 chars,
                                                 "session" when nothing is left; the name comes from a file a
                                                 sandboxed process can write, so it can never look like a flag
  seed_prompt(handoff_path)          -> str
  quote_args(argv)                   -> str     shlex-quoted words, byte-exact under sh
  CLI: relaunch_argv.py FILE         FILE is a JSON list of strings; prints quote_args(list)
"""
from __future__ import annotations

import json
import os
import re
import shlex
import sys

# flags that take exactly one value
VALUE_FLAGS = {
    "--model", "--effort", "--permission-mode", "--settings", "--append-system-prompt", "--system-prompt",
    "--agent", "--agents", "--name", "-n", "--output-format", "--input-format", "--fallback-model",
    "--max-turns", "--max-budget-usd", "--json-schema", "--permission-prompt-tool", "--setting-sources",
    "--session-id", "--append-system-prompt-file", "--system-prompt-file", "--plugin-dir",
    "--worktree", "-w",
}
# flags that take several values (commander variadic): they consume following non-dash words
VARIADIC_FLAGS = {"--add-dir", "--allowedTools", "--allowed-tools", "--disallowedTools", "--disallowed-tools",
                  "--mcp-config", "--betas", "--tools"}
# optional single value: dropped together with a following non-dash word
RESUME_FLAGS = {"-r", "--resume"}
DROP_BOOL = {"-p", "--print", "-c", "--continue", "--fork-session"}
# only meaningful with -p; dropped when -p is dropped
PRINT_ONLY_VALUE = {"--output-format", "--input-format"}
PRINT_ONLY_BOOL = {"--include-partial-messages", "--replay-user-messages"}
BOOL_FLAGS = {
    "--verbose", "--dangerously-skip-permissions", "--allow-dangerously-skip-permissions", "--bare", "--safe-mode",
    "--chrome", "--no-chrome", "--ide", "--strict-mcp-config", "--disable-slash-commands", "--brief",
    "--no-session-persistence", "--debug", "-d", "--mcp-debug",
}


def split_original(args_line):
    """`ps -o args=` text -> argv without the program name."""
    try:
        words = shlex.split(args_line)
    except ValueError:
        words = args_line.split()
    for i, w in enumerate(words):
        if "claude" in os.path.basename(w).lower():
            return words[i + 1:]
    if words and os.path.basename(words[0]) in ("node", "nodejs", "bun", "deno"):
        return words[2:]
    return words[1:]


def _is_flag(w):
    return w.startswith("-") and len(w) > 1


def refresh_argv(argv, session_id):
    argv = list(argv)
    print_mode = any(a in ("-p", "--print") for a in argv)
    out = []
    i = 0
    while i < len(argv):
        a = argv[i]
        if a == "--":
            break  # everything after is the prompt
        if not _is_flag(a):
            i += 1  # positional prompt
            continue
        name = a.split("=", 1)[0]
        has_inline = "=" in a
        if name in DROP_BOOL:
            i += 1
        elif name in RESUME_FLAGS:
            i += 1
            if not has_inline and i < len(argv) and not _is_flag(argv[i]) and argv[i] != "--":
                i += 1
        elif name == "--session-id":
            i += 1 if has_inline else 2
        elif name in PRINT_ONLY_BOOL:
            if not print_mode:
                out.append(a)
            i += 1
        elif name in PRINT_ONLY_VALUE and print_mode:
            i += 1 if has_inline else 2
        elif name in VALUE_FLAGS:
            out.append(a)
            if not has_inline and i + 1 < len(argv):
                out.append(argv[i + 1])
                i += 1
            i += 1
        elif name in VARIADIC_FLAGS:
            out.append(a)
            i += 1
            if not has_inline:
                while i < len(argv) and not _is_flag(argv[i]) and argv[i] != "--":
                    out.append(argv[i])
                    i += 1
        elif name in BOOL_FLAGS or has_inline:
            out.append(a)
            i += 1
        else:
            # unknown flag: keep it and a following word (assumed to be its value)
            out.append(a)
            i += 1
            if i < len(argv) and not _is_flag(argv[i]) and argv[i] != "--":
                out.append(argv[i])
                i += 1
    out += ["--resume", session_id]
    return out


def seed_prompt(handoff_path):
    return "Read the handoff at %s first, then continue." % handoff_path


_CTRL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]+")
NAME_LIMIT = 60


def clean_name(name, default="session"):
    if not isinstance(name, str):
        return default
    s = re.sub(r"\s+", " ", _CTRL.sub(" ", name)).strip()
    s = re.sub(r"^[-\s]+", "", s)  # a leading dash would make the name look like a flag
    return s[:NAME_LIMIT].rstrip() or default


def fresh_argv(name, handoff_path):
    return ["-n", clean_name(name), "--", seed_prompt(handoff_path)]


def quote_args(argv):
    return " ".join(shlex.quote(a) for a in argv)


def main(argv=None):
    argv = sys.argv[1:] if argv is None else argv
    if len(argv) != 1:
        print("usage: relaunch_argv.py FILE", file=sys.stderr)
        return 2
    try:
        with open(argv[0], encoding="utf-8") as fh:
            lst = json.load(fh)
        if not isinstance(lst, list) or not all(isinstance(x, str) for x in lst):
            raise ValueError("not a JSON list of strings")
    except (OSError, ValueError) as exc:
        print("relaunch_argv: %s" % exc, file=sys.stderr)
        return 1
    data = quote_args(lst).encode("utf-8", "surrogateescape")
    sys.stdout.buffer.write(data + b"\n")
    sys.stdout.buffer.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main())
