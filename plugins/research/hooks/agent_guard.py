#!/usr/bin/env python3
"""research-lead launch guard (PreToolUse: Agent, Task).

created_by: skill-manager
created: 2026-12-04
Contract: reads one hook event as JSON on stdin; prints at most one JSON object (deny, never allow or ask); always exits
0. It judges only calls made by the research:research-lead subagent (lib/lead_guard.py has the rules) and is silent for
every other agent and for the main session.
It sits on every agent's launches, so a hook that cannot run must block nobody: hooks.json uses no `pyrun --strict` and
sets "onFailure": "continue" (without it, Code Mode refuses a call whose PreToolUse hook timed out), and an error here is
silent. The cost: with no Python, a broken install or a timeout, the lead is held only by its prompt. It starts no
process.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from _vendor import hookio  # noqa: E402


def guard():
    import lead_guard
    # the whole input, with no size cap: a long prompt must not switch the check off
    reason = lead_guard.decide(sys.stdin.buffer.read())
    if reason is not None:
        hookio.pre_tool_decision("deny", reason)


if __name__ == "__main__":
    hookio.run_quiet(guard)
