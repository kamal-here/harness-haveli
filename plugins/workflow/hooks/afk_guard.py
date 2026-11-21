#!/usr/bin/env python3
"""afk edit guard (PreToolUse: Edit, Write, MultiEdit, NotebookEdit).

created_by: skill-manager
created: 2026-11-20
Contract: reads one hook event as JSON on stdin; prints at most one JSON object (deny or ask, never allow); always exits 0
unless Python is too old or missing (exit 2 blocks the call). It judges an edit only while this session's afk state says
`mode: loop` (lib/wf_guard.py has the rules): the main checkout, the plan folder, the run records and WORKDIR/.sessions are
off limits, and a worktree edit must sit inside the running slice's paths and outside the deny list. Subagents are covered
(their events carry the parent's session id). Anything it cannot read, or a state it cannot trust, is `ask`: it fails
closed, and hooks.json sets "onFailure": "block". It starts no process.
"""
import sys

if sys.version_info < (3, 9):
    sys.stderr.write("workflow afk guard needs Python 3.9 or newer\n")
    sys.exit(2)

import os  # noqa: E402

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from _vendor import hookio  # noqa: E402

MAX_INPUT = 8 * 1024 * 1024


def guard():
    ev = hookio.read_event_strict(MAX_INPUT)
    if ev is None:
        hookio.pre_tool_decision("ask", "The afk guard could not read this tool call, so confirm it yourself.")
        return
    import wf_guard
    verdict = wf_guard.decide(ev)
    if verdict is not None:
        hookio.pre_tool_decision(*verdict)


if __name__ == "__main__":
    hookio.run_guard(guard)
