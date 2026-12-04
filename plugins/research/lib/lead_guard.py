"""What research-lead may launch (stdlib only, Python 3.9).

Purpose: Claude Code ignores a type list on a subagent's Agent tool, so without this only prompt text keeps
`research-lead` to the two researchers.

Contract:
  decide(raw: bytes) -> str|None    the PreToolUse hook input; a one-line deny reason, or None to say nothing
  Only a call whose `agent_type` is the plugin-qualified LEAD is judged; every other caller, and the main session (no
  `agent_type`), always gets None. An agent of your own named `research-lead` has no `research:` prefix and is not judged.
  For the lead, an Agent or Task call passes only when `tool_input.subagent_type` is exactly one of ALLOWED. A missing
  type, a fork, any other type, a missing `tool_input` or a missing `tool_name` is denied.
  The unqualified `scout-researcher` and `web-researcher` are denied too: a user or project agent with such a name could
  have more tools than the plugin's.
  A call whose `tool_input` has any key outside FIELDS is denied, whatever the value. It is an allow list so that
  `model`, `effort`, `name`, `isolation` and a field added later are all refused: such a field can change how the
  researcher runs from what its agent file says (the scout as opus at max effort would spend the user's usage limits).
  The reason is ASCII: refused types and keys are quoted with json.dumps and cut short.
  Input that cannot be parsed or judged is denied only when its raw bytes still show the lead as the caller.
  Field names: https://code.claude.com/docs/en/hooks.md ("Common input fields", "SubagentStart", the Agent tool input).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import json
import re

__all__ = ["decide", "LEAD", "ALLOWED", "TOOLS", "FIELDS"]

LEAD = "research:research-lead"
ALLOWED = ("research:scout-researcher", "research:web-researcher")
TOOLS = ("Agent", "Task")  # Task is the older name of Agent
FIELDS = ("subagent_type", "description", "prompt", "run_in_background")  # the only tool_input keys the lead may send
SHOWN = 60  # characters of a refused type, or of the list of refused keys, quoted in the reason

_RULE = "research-lead may launch only research:scout-researcher or research:web-researcher"
# the caller's own field in raw input; the same text quoted inside a JSON string has escaped quotes and does not match
_LEAD_IN_RAW = re.compile(rb'"agent_type"\s*:\s*"' + re.escape(LEAD.encode("ascii")) + rb'"')


def decide(raw):
    try:
        event = json.loads(raw.decode("utf-8-sig", "replace"))
        if not isinstance(event, dict):
            raise ValueError("the hook input is not an object")
        return _judge(event)
    except Exception:  # RecursionError included
        if _LEAD_IN_RAW.search(raw):
            return "%s; the hook input is unreadable, so this call is denied." % _RULE
        return None


def _judge(event):
    if event.get("agent_type") != LEAD:
        return None
    tool = event.get("tool_name")
    if not isinstance(tool, str) or not tool:
        return "%s; this call has no tool_name, so it is denied." % _RULE
    if tool not in TOOLS:
        return None
    tool_input = event.get("tool_input")
    kind = tool_input.get("subagent_type") if isinstance(tool_input, dict) else None
    if not isinstance(kind, str) or not kind:
        return "%s; this call has no subagent_type." % _RULE
    if kind not in ALLOWED:
        # json.dumps escapes every line break, so a made-up type cannot add lines to the reason
        return "%s; %s is not allowed." % (_RULE, json.dumps(kind[:SHOWN]))
    extra = [key for key in tool_input if key not in FIELDS]
    if extra:
        names = ", ".join(json.dumps(key[:SHOWN]) for key in extra)  # ASCII, with no line breaks
        if len(names) > SHOWN:
            names = names[:SHOWN] + "..."
        return "research-lead may not set %s; launch again with only %s." % (names, ", ".join(FIELDS))
    return None
