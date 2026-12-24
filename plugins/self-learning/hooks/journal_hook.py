"""SubagentStart and SubagentStop hook: journal subagent runs, and tell a compiled agent its goal and record.

created_by: skill-manager
created: 2026-12-05
Usage (from hooks.json, through scripts/pyrun): journal_hook.py start|stop --data ${CLAUDE_PLUGIN_DATA}, hook input as JSON
on stdin. Python 3.9 stdlib only.
  start  journals the start through lib/ledger.py. For an agent with an approved goal it then adds a note of at most
         NOTE_CAP characters to the subagent's context.
  stop   journals outcome, turns and tool calls of the run so far, for a run whose start is in the journal (Claude Code
         also sends SubagentStop for internal agents that never started). A repeated stop adds only the increase.

What may reach a subagent (a one-way door: this runs for everyone who installs the plugin), and nothing else:
  - the OBJECTIVE of <data>/agents/<name>/GOAL.md, which the user approved in the agent skill, as one printable line,
    and how many DONE-WHEN boxes it ticks. A GOAL.md that breaks the brief contract, is over its cap, or whose
    objective looks like a secret gives no note;
  - from the ledger: run and outcome counts, and the last outcomes, each one of ledger.OUTCOMES.
Only a compiled agent gets a note: a plain lower-case name, with <project>/.claude/agents/<name>.md carrying the
sl-compile marker and, in its body, the same OBJECTIVE as GOAL.md. Anyone can copy the marker (a cloned repo can ship
it), but only a file that already holds the goal gets it, so the note tells a project nothing about the goal it did
not have. A goal whose OBJECTIVE changed since sl-compile gives no note until the agent is compiled again.
Nothing from a prompt, a transcript or a tool is ever printed. The transcript of a stop is read only to count; its text
and the final message only choose one of the fixed outcome words.

Safety, each point has a test in tests/test_hooks.py:
  1. Every path ends in exit 0. Bad, empty or oversized input does nothing and prints nothing. A stop never prints.
  2. SL_REVIEW=1 (or a DISABLED file in the data folder) exits before anything is journaled.
  3. The data folder must pass ledger.data_dir, agree with CLAUDE_PLUGIN_DATA when that is set, and not lie in the
     transcript folder.
  4. A transcript is read only as a regular agent-*.jsonl in a subagents folder under ~/.claude/projects (or
     $CLAUDE_CONFIG_DIR/projects), through safefs, at most TRANSCRIPT_CAP bytes. A refused one counts as nothing.
  5. No subprocess, no network, no eval.
  6. Time budget: counting stops BUDGET seconds after the start, and the ledger lock is waited for a short time only.
     A start runs while the subagent waits, so it waits less; a stop is async.
"""
import io
import json
import os
import re
import sys
import time

START = time.monotonic()
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from _vendor import hookio, safefs  # noqa: E402
import agentfiles  # noqa: E402
import ledger  # noqa: E402

EVENTS = {"start": "SubagentStart", "stop": "SubagentStop"}
BUDGET = 5.0
START_LOCK_WAIT = 1.0
TRANSCRIPT_CAP = 32 * 1024 * 1024
NOTE_CAP = 400
LAST = 3
STATUS_TAIL = 4000          # characters of a report searched for its status line

# The whole line is the status word, or the word and then punctuation or a spaced dash: "DONE-WHEN" is not a status.
_STATUS = re.compile(r"(?:(?i:status(?: line)?)\s*[:=-]\s*)?(DONE_WITH_CONCERNS|NEEDS_CONTEXT|BLOCKED|DONE)"
                     r"(?:$|[.:;,]|\s+[-(–—])")
_BOX = re.compile(r"[-*]\s+\[([ xX])\]")


# ---------------------------------------------------------------- where things are

def _projects_root():
    """The folder Claude Code keeps transcripts in, or None."""
    base = os.environ.get("CLAUDE_CONFIG_DIR") or os.path.join(os.path.expanduser("~"), ".claude")
    return os.path.join(base, "projects") if os.path.isabs(base) else None


def _data_folder(argv):
    """The data folder, or None when it is not given or not safe."""
    if "--data" not in argv[:-1]:
        return None
    arg = argv[argv.index("--data") + 1]
    env = os.environ.get("CLAUDE_PLUGIN_DATA")
    if not arg or (env and os.path.normpath(env) != os.path.normpath(arg)):
        return None
    data = ledger.data_dir(arg)
    root = _projects_root()
    return None if root is None or safefs.inside(root, data) else data


def _project_root(event):
    for base in (os.environ.get("CLAUDE_PROJECT_DIR"), event.get("cwd")):
        if isinstance(base, str) and os.path.isabs(base) and "\0" not in base and os.path.isdir(base):
            return base
    return None


# ---------------------------------------------------------------- the note

def _compiled_body(project, name):
    """The body of this project's agent file for `name` when it carries the sl-compile marker, else None."""
    text = safefs.read_text(project, os.path.join(".claude", "agents", name + ".md"), limit=4 * agentfiles.DRAFT_CAP)
    front, body = agentfiles._split(text)
    return body if agentfiles.CREATOR in front else None


def _sections(body):
    """-> {heading: lines} of the brief contract in a body (no frontmatter), read the way agentfiles.goal_problems
    reads it. A heading that appears twice gets the lines of both."""
    found, current, fenced = {}, None, False
    for line in body.split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and re.match(r"#{1,2}\s", line):
            title = line.lstrip("#").strip()
            current = title if line.startswith("## ") and title in agentfiles.SECTIONS else None
        elif current:
            found.setdefault(current, []).append(line.strip())
    return found


def _one_line(lines):
    return " ".join("".join(c if c.isprintable() else " " for c in " ".join(lines)).split())


def goal_note(data, project, name):
    """The note for the agent `name`, or None. Raises OSError or ValueError when a file is missing or refused."""
    if not (project and agentfiles._NAME.fullmatch(name)):
        return None
    body = _compiled_body(project, name)
    if body is None:
        return None
    goal = agentfiles._draft(data, ledger.agent_id(name), "GOAL.md")
    if agentfiles.goal_problems(goal):
        return None
    sections = _sections(agentfiles._split(goal)[1])
    objective = _one_line(sections["OBJECTIVE"])
    if not objective or ledger._secret("\n".join(sections["OBJECTIVE"])) or ledger._secret(objective):
        return None
    # The marker is copyable; the goal is not. Only a file that already holds this OBJECTIVE gets it.
    if _one_line(_sections(body).get("OBJECTIVE", ())) != objective:
        return None
    boxes = [m.group(1) for m in map(_BOX.match, sections["DONE-WHEN"]) if m]
    record = ledger.summary(data, name, limit=LAST)
    counts = ", ".join("%s %d" % kv for kv in sorted(record["outcomes"].items()))
    head = "self-learning record of this agent, for background. Goal: "
    tail = " | DONE-WHEN ticked %d/%d. Runs: %d%s. Last outcomes, newest first: %s." % (
        sum(b != " " for b in boxes), len(boxes), record["runs"], " (%s)" % counts if counts else "",
        ", ".join(row["outcome"] for row in record["last"]) or "none")
    room = max(0, NOTE_CAP - len(head) - len(tail))
    if len(objective) > room:
        objective = objective[:max(0, room - 3)] + "..."
    return (head + objective + tail)[:NOTE_CAP]


# ---------------------------------------------------------------- counting a run

def count_run(raw, deadline):
    """-> (turns, {tool: calls}, the last handed-back report or None) of an agent transcript. A turn is one assistant
    message and a call one tool_use block, however many lines repeat them. Stops at `deadline` (time.monotonic)."""
    turns, calls, tools, handback, unnamed = set(), set(), {}, None, 0
    for line in io.BytesIO(raw):
        if time.monotonic() > deadline:
            break
        if b'"assistant"' not in line:
            continue
        try:
            row = json.loads(line)
        except (ValueError, RecursionError):
            continue
        message = row.get("message") if isinstance(row, dict) and row.get("type") == "assistant" else None
        if not isinstance(message, dict):
            continue
        key = message.get("id") or row.get("requestId") or row.get("uuid")
        if isinstance(key, str):
            turns.add(key)
        else:
            unnamed += 1
        content = message.get("content")
        for block in content if isinstance(content, list) else ():
            if not (isinstance(block, dict) and block.get("type") == "tool_use"):
                continue
            name, call = block.get("name"), block.get("id")
            if not (isinstance(name, str) and isinstance(call, str)) or call in calls:
                continue
            calls.add(call)
            tools[name] = tools.get(name, 0) + 1
            if name == "SubagentHandback" and isinstance(block.get("input"), dict):
                handback = block["input"].get("message")
    return len(turns) + unnamed, tools, handback


def outcome_of(report):
    """The ledger outcome named by the last line of a report, or None. Only the fixed word is taken from it."""
    if not isinstance(report, str):
        return None
    lines = [l.replace("*", "").replace("`", "").strip().lstrip("#>- ") for l in report[-STATUS_TAIL:].split("\n")]
    lines = [l for l in lines if l]
    match = _STATUS.match(lines[-1]) if lines else None
    return match.group(1).lower() if match else None


def _transcript(path):
    """The bytes of an agent transcript. Raises OSError or ValueError when it is missing or refused."""
    root = _projects_root()
    if root is None or not isinstance(path, str):
        raise ValueError("no transcript")
    path = os.path.expanduser(path) if path.startswith("~/") else path
    folder, name = os.path.split(path)
    if not (os.path.isabs(path) and os.path.basename(folder) == "subagents" and name.startswith("agent-")
            and name.endswith(".jsonl")):
        raise ValueError("not an agent transcript")
    return safefs.read_bytes(root, path, limit=TRANSCRIPT_CAP)


# ---------------------------------------------------------------- the two events

def _start(data, event, name, session, run):
    ledger.record(data, name, "start", session=session, run=run, wait=START_LOCK_WAIT)
    note = goal_note(data, _project_root(event), name)
    if note:
        sys.stdout.reconfigure(encoding="utf-8")
        hookio.add_context("SubagentStart", note)


def _stop(data, event, name, session, run):
    if not any((r["session"], r["run"]) == (session, run) for r in ledger.read_journal(data, name)):
        return
    try:
        turns, tools, handback = count_run(_transcript(event.get("agent_transcript_path")), START + BUDGET)
    except (OSError, ValueError):
        turns, tools, handback = 0, {}, None
    outcome = outcome_of(event.get("last_assistant_message")) or outcome_of(handback) or "unknown"
    ledger.record(data, name, "stop", session=session, run=run, outcome=outcome, turns=turns, tools=tools)


def run():
    if os.environ.get("SL_REVIEW") == "1":
        return
    argv = sys.argv[1:]
    mode = argv[0] if argv else None
    if mode not in EVENTS:
        return
    data = _data_folder(argv)
    if data is None or hookio.should_skip(data):
        return
    event = hookio.read_event()
    if event.get("hook_event_name", EVENTS[mode]) != EVENTS[mode]:
        return
    name, session, agent = (event.get(k) for k in ("agent_type", "session_id", "agent_id"))
    if not all(isinstance(v, str) and v for v in (name, session, agent)):
        return
    (_start if mode == "start" else _stop)(data, event, name, session, agent)


if __name__ == "__main__":
    hookio.run_quiet(run)
