#!/usr/bin/env python3
"""version-control guard (PreToolUse: Bash, Monitor, PowerShell).

created_by: skill-manager
created: 2026-11-16
Contract: reads one hook event as JSON on stdin; prints at most one JSON object (deny or ask,
never allow); always exits 0 unless Python is too old (exit 2 blocks). Fails closed: unreadable
input or any error becomes ask (run_guard), a timeout or a missing Python blocks (hooks.json
onFailure "block" and pyrun --strict). A call with nothing to do with git, gh, .git, the guard
switch or shell obfuscation returns after a string-only fast path, before `re` and `json` are
imported (UD4: no `if` filter, median under 35 ms). A call whose tool input sets
`dangerouslyDisableSandbox` is never skipped: row 39c denies a git, gh or runner command that asks to
leave the sandbox and asks for anything else. Decision table: research/vc-policy-review.md section 7.
"""
import sys

if sys.version_info < (3, 9):
    sys.stderr.write("version-control guard needs Python 3.9 or newer\n")
    sys.exit(2)

try:
    import posix as _os   # cheap; `os` costs ~8 ms when site is skipped
except ImportError:       # Windows
    import os as _os

_FILE = __file__ if __file__.startswith("/") or (len(__file__) > 1 and __file__[1] == ":") else _os.getcwd() + "/" + __file__
HERE = _FILE.replace("\\", "/").rsplit("/", 1)[0]
sys.path.insert(0, HERE + "/../lib")

import vc_fast  # noqa: E402

MAX_INPUT = 8 * 1024 * 1024
SHELL_TOOLS = ("Bash", "Monitor", "PowerShell")


def _data_dir():
    argv = sys.argv[1:]
    if "--data" in argv[:-1]:
        return argv[argv.index("--data") + 1]
    return _os.environ.get("CLAUDE_PLUGIN_DATA")


def _sandbox_off(ti):
    """True when the tool input asks to run outside the sandbox (`dangerouslyDisableSandbox`)."""
    if not isinstance(ti, dict):
        return False
    v = ti.get("dangerouslyDisableSandbox")
    if isinstance(v, str):
        return v.strip().lower() in ("true", "1", "yes", "on")
    return v is True or (isinstance(v, (int, float)) and not isinstance(v, bool) and v == 1)


def _exists(path):
    try:
        _os.stat(path)
        return True
    except OSError:
        return False


def _nothing_to_do(ev):
    """True when the event is a shell-tool call the table cannot flag (string-only checks)."""
    tool = ev.get("tool_name")
    if not isinstance(tool, str) or not tool:
        return False
    if tool not in SHELL_TOOLS:
        return True
    ti = ev.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        return False
    cwd = ev.get("cwd")
    if cwd is not None and (not isinstance(cwd, str) or "/.git" in cwd.replace("\\", "/") + "/"):
        return False
    data = _data_dir()
    if data and _exists(data + "/DISABLED"):
        return False
    if _sandbox_off(ti):
        return False
    return not vc_fast.looks_risky(cmd, tool == "PowerShell")


def _notify_disabled(hookio, data, session):
    """Kill switch present: say so once per session."""
    import os
    marker = None
    if data and session:
        safe = "".join(c for c in str(session) if c.isalnum() or c in "-_")[:80]
        marker = os.path.join(data, ".disabled-notice-" + safe)
    if marker:
        if os.path.exists(marker):
            return
        try:
            with open(marker, "w") as fh:
                fh.write("1")
        except OSError:
            pass
    hookio.system_message("version-control guard is off")


def guard(hookio):
    ev = hookio.read_event_strict(MAX_INPUT)
    if ev is None:
        hookio.pre_tool_decision("ask", "The version-control guard could not read this tool call, so confirm it yourself.")
        return
    tool = ev.get("tool_name")
    if not isinstance(tool, str) or not tool:
        hookio.pre_tool_decision("ask", "The version-control guard could not read the tool name, so confirm it yourself.")
        return
    if tool not in SHELL_TOOLS:
        return
    import os
    data = _data_dir()
    if data and os.path.exists(os.path.join(data, "DISABLED")):
        _notify_disabled(hookio, data, ev.get("session_id"))
        return
    ti = ev.get("tool_input")
    cmd = ti.get("command") if isinstance(ti, dict) else None
    if not isinstance(cmd, str):
        hookio.pre_tool_decision("ask", "The version-control guard could not read the command, so confirm it yourself.")
        return
    cwd = ev.get("cwd") if isinstance(ev.get("cwd"), str) else os.getcwd()
    in_git = "/.git" in cwd.replace("\\", "/") + "/"
    sandbox_off = _sandbox_off(ti)
    if not in_git and not sandbox_off and not vc_fast.looks_risky(cmd, tool == "PowerShell"):
        return
    import vc_engine
    d = vc_engine.decide_command(cmd, cwd, tool=tool, settings={"data_dir": data, "sandbox_off": sandbox_off})
    if d.verdict in ("deny", "ask"):
        hookio.pre_tool_decision(d.verdict, d.reason)


def main():
    raw = sys.stdin.buffer.read(MAX_INPUT + 1)
    if len(raw) <= MAX_INPUT:
        ev = vc_fast.fast_loads(raw)
        if ev is not None and _nothing_to_do(ev):
            return
    import io
    sys.stdin = io.TextIOWrapper(io.BytesIO(raw), encoding="utf-8")
    from _vendor import hookio
    hookio.run_guard(lambda: guard(hookio))


if __name__ == "__main__":
    main()
