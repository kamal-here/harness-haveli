#!/usr/bin/env python3
"""version-control file guard (PreToolUse: Edit, Write, NotebookEdit).

created_by: skill-manager
created: 2026-11-16
Contract: reads one hook event as JSON on stdin; prints at most one JSON object (deny or ask,
never allow); always exits 0 unless Python is too old (exit 2 blocks). Rows 37-39 of
research/vc-policy-review.md section 7: no writes inside a git dir (except info/exclude), ask for
git and gh config files and shell start-up files, deny the guard's own switch and settings that turn
hooks off, ask for edits to the installed plugin while it runs in place. V3 adds 39a (a settings edit
that changes the sandbox: deny when it weakens it, otherwise ask; also permissions and
excludedCommands; a result that is not strict JSON is deny when the file holds the sandbox), 39d (a secret file:
ask) and 39f (code or config that Claude Code runs outside the sandbox: ask). Every Edit, Write and NotebookEdit
reaches the engine; there is no fast path here. Fails closed like vc_guard.py.
"""
import sys

if sys.version_info < (3, 9):
    sys.stderr.write("version-control guard needs Python 3.9 or newer\n")
    sys.exit(2)

import os  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from _vendor import hookio  # noqa: E402

MAX_INPUT = 8 * 1024 * 1024
FILE_TOOLS = ("Edit", "Write", "NotebookEdit", "MultiEdit")


def _data_dir():
    argv = sys.argv[1:]
    if "--data" in argv[:-1]:
        return argv[argv.index("--data") + 1]
    return os.environ.get("CLAUDE_PLUGIN_DATA")


def guard():
    ev = hookio.read_event_strict(MAX_INPUT)
    if ev is None:
        hookio.pre_tool_decision("ask", "The version-control guard could not read this tool call, so confirm it yourself.")
        return
    tool = ev.get("tool_name")
    if not isinstance(tool, str) or not tool:
        hookio.pre_tool_decision("ask", "The version-control guard could not read the tool name, so confirm it yourself.")
        return
    if tool not in FILE_TOOLS:
        return
    data = _data_dir()
    if data and os.path.exists(os.path.join(data, "DISABLED")):
        return
    ti = ev.get("tool_input")
    if not isinstance(ti, dict):
        hookio.pre_tool_decision("ask", "The version-control guard could not read the file path, so confirm it yourself.")
        return
    cwd = ev.get("cwd") if isinstance(ev.get("cwd"), str) else os.getcwd()
    import vc_engine
    d = vc_engine.decide_file(tool, ti, cwd, settings={"data_dir": data})
    if d.verdict in ("deny", "ask"):
        hookio.pre_tool_decision(d.verdict, d.reason)


if __name__ == "__main__":
    hookio.run_guard(guard)
