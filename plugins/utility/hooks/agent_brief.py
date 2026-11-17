"""PreToolUse hook (matcher Agent): warn when an Agent prompt is not a complete brief.

Warn-only and fail-open: it adds a short note to the model's context and never
returns a permission decision.
"""
import os
import re
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
from _vendor import brieflint, hookio  # noqa: E402
import sm_common  # noqa: E402
import state_hooks as sh  # noqa: E402

LIMIT = 300
UNTYPED = ("", "general-purpose", "claude")
_MODEL_HEAD = re.compile(r"^#{1,2}\s+MODEL\s*$", re.M)


def _tier_of(prompt):
    m = _MODEL_HEAD.search(prompt)
    if not m:
        return None
    for line in prompt[m.end():].splitlines():
        s = line.strip().strip("`")
        if s:
            return s.split("/", 1)[0].strip() if "/" in s else None
    return None


def check(tool_input, tiers):
    """Return a list of short warning strings (empty for a clean brief)."""
    prompt = tool_input.get("prompt")
    prompt = prompt if isinstance(prompt, str) else ""
    warns = []
    missing, other = [], []
    for i in brieflint.lint(prompt, "agent", tiers=tiers):
        if i.level != "error":
            continue
        m = re.match(r"missing ## (\S+) section|## (\S+) has no non-placeholder", i.msg)
        if m:
            missing.append(m.group(1) or m.group(2))
        elif i.code not in other:
            other.append(i.code)
    if missing:
        warns.append("Brief lacks " + ", ".join(sorted(set(missing))) + ".")
    elif other:
        warns.append("Brief fails brief-lint (%s)." % ", ".join(other))
    stype = str(tool_input.get("subagent_type") or "").strip()
    if stype in UNTYPED and not tool_input.get("model"):
        warns.append("Untyped agent with no model; pick a tier, utility:<tier>.")
    tier = _tier_of(prompt)
    short = stype.split(":", 1)[-1]
    if tier and short in tiers and tier in tiers and tier != short:
        warns.append("MODEL tier %s differs from subagent_type %s." % (tier, stype))
    return warns


def run():
    if hookio.should_skip(sh.parse_data_dir(sys.argv[1:])):
        return
    event = hookio.read_event()
    tool_input = event.get("tool_input")
    if event.get("tool_name") not in (None, "Agent", "Task") or not isinstance(tool_input, dict):
        return
    try:
        routing, err = sm_common.load_routing()
        if err:
            raise ValueError(err)
        warns = check(tool_input, routing["tiers"])
    except Exception:
        warns = ["Brief check could not run; confirm OBJECTIVE, CONTEXT and DONE-WHEN by hand."]
    if warns:
        text = "Agent brief: " + " ".join(warns) + " See /utility:delegate."
        hookio.add_context("PreToolUse", text[:LIMIT])


if __name__ == "__main__":
    hookio.run_quiet(run)
