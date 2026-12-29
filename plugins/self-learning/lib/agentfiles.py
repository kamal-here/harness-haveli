"""sl-compile: turn approved SOUL.md and GOAL.md drafts into a project agent file (stdlib only, Python 3.9).

Purpose: the only way a draft becomes an agent. It refuses what the user did not ask for: a model and effort outside
the routing tiers, tools wider than read-only, and an overwrite.

Input: <data>/agents/<id>/SOUL.md and GOAL.md, where <data> and <id> are those of lib/ledger.py (data_dir, agent_id).
Output: <project>/.claude/agents/<name>.md, in the shape of the utility agent template.

GOAL.md holds the brief contract (`## OBJECTIVE`, `## CONTEXT`, `## DONE-WHEN` with a checkbox) and a frontmatter field
`money_path`. Only the plain value `false` means no money path; a missing or any other value means money path, and the
agent is then marked manual-only.

A money path is never lowered. Projects share <data>/agents/<id>/ by agent name, so compiling a money-path agent also
records it there (ledger.mark_money_path), and a `money_path: false` draft is refused when that record exists or the
project's agent file of that name may say money path.

Rules: model and effort must be a pair in TIERS (a copy of the utility routing table; a test compares them). Tools
default to READ_ONLY; others need allow_wide. A linked target, `.claude` or `.claude/agents` is refused. An existing
file needs overwrite. The project must be an existing folder that is not the home folder, the file-system root or
inside a plugin. No limit on compiled agents per project; the CLI warns past WARN_AFTER. No frontmatter line may hold `---`.

Interface:
  money_path(goal_text) -> bool
  project_money_path(project, ident) -> bool, whether the project's agent file says or may say money path
  goal_problems(goal_text) -> [str], empty when the brief contract holds
  compile_agent(data, name, project, model, effort, description, tools=None, allow_wide=False, overwrite=False)
      -> (path, money_path)
`data` is a value returned by ledger.data_dir(). Refusals raise AgentError, ledger.LedgerError or safefs.SafeFsError
(all ValueError); file system failures raise OSError.

CLI: see --help. Exit codes: 0 written, 2 refused, usage or file error.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import ledger  # noqa: E402
from _vendor import safefs  # noqa: E402

__all__ = ["AgentError", "TIERS", "READ_ONLY", "money_path", "project_money_path", "goal_problems", "compile_agent",
           "main"]

TIERS = (("haiku", "low"), ("sonnet", "low"), ("sonnet", "medium"), ("sonnet", "high"), ("sonnet", "xhigh"),
         ("sonnet", "max"), ("opus", "high"), ("opus", "max"))
READ_ONLY = ("Read", "Grep", "Glob")
WARN_AFTER = 5              # the CLI notes the session cost past this many compiled agents; nothing is refused
DESCRIPTION_MAX = 55        # every agent description is loaded in every session
DRAFT_CAP = 16 * 1024
CREATOR = "  created_by: self-learning"
SECTIONS = ("OBJECTIVE", "CONTEXT", "DONE-WHEN")

# The two closing paragraphs of plugins/utility/templates/agent.md; a test compares them.
CONTRACT = ("You work from a brief with OBJECTIVE, CONTEXT and DONE-WHEN. Read the files the CONTEXT points to. Check "
            "each DONE-WHEN item with the command it names.\n\n"
            "End your reply with the evidence for each item and one status line: `DONE`, `DONE_WITH_CONCERNS`, "
            "`BLOCKED` or `NEEDS_CONTEXT`.")
MANUAL = "Money path: learning for this agent is manual only. The user decides on every lesson."

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_TOOL = re.compile(r"[A-Za-z][A-Za-z0-9_-]{0,127}")
_NOT_MONEY = re.compile(r"money_path:[ \t]+false(?:[ \t]+#.*)?[ \t]*")
_BOX = re.compile(r"[-*]\s+\[[ xX]\]\s*(.*)")
_PLACEHOLDER = re.compile(r"<[^<>]*>")


class AgentError(ValueError):
    pass


# ---------------------------------------------------------------- drafts

def _split(text):
    """-> (frontmatter lines, body). Without a closed frontmatter block: ([], the whole text)."""
    lines = text.lstrip("﻿").replace("\r\n", "\n").split("\n")
    if lines[0].rstrip() == "---":
        for i in range(1, len(lines)):
            if lines[i].rstrip() == "---":
                return lines[1:i], "\n".join(lines[i + 1:])
    return [], "\n".join(lines)


def money_path(goal_text):
    """False only for exactly one top-level `money_path: false` in the frontmatter, with no continuation line.
    Any other line that names money_path (a quoted key, a second value) makes it a money path."""
    lines = [l for l in _split(goal_text)[0] if l.strip() and not l.lstrip().startswith("#")]
    hits = [i for i, l in enumerate(lines) if "money_path" in l]
    if len(hits) != 1 or not _NOT_MONEY.fullmatch(lines[hits[0]]):
        return True
    following = lines[hits[0] + 1:hits[0] + 2]
    return bool(following) and following[0][0].isspace()     # an indented line would extend the value


def project_money_path(project, ident):
    """Whether .claude/agents/<ident>.md of `project` says, or may say, money path. False when there is no such file,
    when a file sl-compile did not write never names money_path, and when it says exactly `money_path: false`. A project
    or a file that cannot be checked counts as money path."""
    if not (os.path.isabs(project) and os.path.isdir(project)):
        return True
    path = os.path.join(project, ".claude", "agents", ident + ".md")
    try:
        os.lstat(path)
        text = safefs.read_text(project, path, limit=4 * DRAFT_CAP, errors="strict")
    except FileNotFoundError:
        return False
    except (ValueError, OSError):
        return True
    front = _split(text)[0]
    if not front:
        return "money_path" in text
    said = [l.strip() for l in front if "money_path" in l and not l.lstrip().startswith(("#", "description:"))]
    if not said:
        return CREATOR in front         # sl-compile always writes the line, so it was taken out
    return said != ["money_path: false"]


def goal_problems(goal_text):
    found, current, fenced = {}, None, False
    for line in _split(goal_text)[1].split("\n"):
        if line.lstrip().startswith(("```", "~~~")):
            fenced = not fenced
        if not fenced and re.match(r"#{1,2}\s", line):
            title = line.lstrip("#").strip()
            current = title if line.startswith("## ") and title in SECTIONS else None
            if current:
                found.setdefault(current, []).append([])
        elif current:
            found[current][-1].append(line.strip())
    problems = []
    for name in SECTIONS:
        blocks = found.get(name, [])
        if len(blocks) != 1:
            problems.append("needs exactly one ## %s section" % name)
            continue
        boxes = [m.group(1) for m in map(_BOX.match, blocks[0]) if m]
        content = boxes if name == "DONE-WHEN" else [l for l in blocks[0] if l]
        if not any(c and not _PLACEHOLDER.fullmatch(c) for c in content):
            problems.append("## %s has no %s" % (name, "checkbox item" if name == "DONE-WHEN" else "content"))
    return problems


def _draft(data, ident, filename):
    for folder in (os.path.join(data, "agents"), os.path.join(data, "agents", ident)):
        if os.path.islink(folder):
            raise AgentError("refused, a link: %s" % ascii(folder))
    try:
        return safefs.read_text(data, os.path.join("agents", ident, filename), limit=DRAFT_CAP, errors="strict")
    except FileNotFoundError:
        raise AgentError("no approved %s in %s" % (filename, ascii(os.path.join(data, "agents", ident))))


# ---------------------------------------------------------------- target

def _project_dir(project):
    if not (project and os.path.isabs(project) and os.path.isdir(project)):
        raise AgentError("the project must be an existing folder, as an absolute path: %s" % ascii(project))
    real = os.path.realpath(project)
    home = os.path.expanduser("~")
    # samefile, not a string compare: realpath keeps the spelling, and a file system may ignore case.
    if os.path.dirname(real) == real or (os.path.isdir(home) and os.path.samefile(real, home)):
        raise AgentError("the project must not be the home folder or the file system root")
    folder = real
    while os.path.dirname(folder) != folder:
        if os.path.exists(os.path.join(folder, ".claude-plugin", "plugin.json")):
            raise AgentError("refused: the project is inside a plugin (%s)" % ascii(folder))
        folder = os.path.dirname(folder)
    return real


def _target(project, name, overwrite):
    folder = os.path.join(project, ".claude", "agents")
    path = os.path.join(folder, name + ".md")
    for part in (os.path.dirname(folder), folder, path):
        if os.path.islink(part):
            raise AgentError("refused, a link: %s" % ascii(part))
    if os.path.lexists(path) and not overwrite:
        raise AgentError("%s exists; pass --overwrite to replace it" % ascii(path))
    return path


def _compiled(project, name):
    """How many other agent files of the project this tool wrote."""
    folder = os.path.join(project, ".claude", "agents")
    try:
        files = os.listdir(folder)
    except FileNotFoundError:
        return 0
    count = 0
    for filename in files:
        if filename.endswith(".md") and filename != name + ".md":
            try:
                text = safefs.read_text(project, os.path.join(folder, filename), limit=4 * DRAFT_CAP)
            except (safefs.SafeFsError, OSError):
                continue
            count += CREATOR in _split(text)[0]
    return count


# ---------------------------------------------------------------- compile

def _render(name, description, model, effort, tools, money, soul, goal):
    front = ["name: %s" % name,
             "description: '%s'" % description.replace("'", "''"),
             "model: %s" % model,
             "effort: %s" % effort,
             "tools: %s" % ", ".join(tools),
             "metadata:",
             CREATOR,
             "  created: %s" % time.strftime("%Y-%m-%d"),
             "  money_path: %s" % ("true" if money else "false")]
    if money:
        front.append("  learning: manual-only")
    if any("---" in line for line in front):
        raise AgentError("the name, description and tools must not hold '---': Claude Code ends the frontmatter there, "
                         "which drops the keys after it")
    body = [soul, "# Goal", goal] + ([MANUAL] if money else []) + [CONTRACT]
    return "---\n%s\n---\n%s\n" % ("\n".join(front), "\n\n".join(body))


def compile_agent(data, name, project, model, effort, description, tools=None, allow_wide=False, overwrite=False):
    if not (isinstance(name, str) and _NAME.fullmatch(name)):
        raise AgentError("the agent name holds lower-case letters, digits and '-' only, at most 64")
    ident = ledger.agent_id(name)
    description = description.strip()
    if not (description and len(description) <= DESCRIPTION_MAX and description.isprintable()):
        raise AgentError("the description is one line of 1 to %d characters" % DESCRIPTION_MAX)
    if (model, effort) not in TIERS:
        raise AgentError("%s/%s matches no routing tier; use one of: %s"
                         % (ascii(model), ascii(effort), ", ".join("%s/%s" % t for t in TIERS)))
    tools = list(READ_ONLY if tools is None else tools)
    if not tools or not all(_TOOL.fullmatch(t) for t in tools):
        raise AgentError("the tool list holds plain tool names, at least one")
    wide = [t for t in tools if t not in READ_ONLY]
    if wide and not allow_wide:
        raise AgentError("%s is wider than read-only (%s); pass --allow-wide-tools only when the user says so"
                         % (", ".join(wide), ", ".join(READ_ONLY)))
    project = _project_dir(project)
    path = _target(project, name, overwrite)
    soul = _split(_draft(data, ident, "SOUL.md"))[1].strip()
    if not soul:
        raise AgentError("SOUL.md is empty")
    goal_text = _draft(data, ident, "GOAL.md")
    problems = goal_problems(goal_text)
    if problems:
        raise AgentError("GOAL.md %s" % "; ".join(problems))
    money = money_path(goal_text)
    if not money and (ledger.money_marked(data, ident) or project_money_path(project, ident)):
        raise AgentError("%s is already a money path, here or in another project of the same agent name, and that is "
                         "never lowered: keep money_path: true, or use another name" % name)
    text = _render(name, description, model, effort, tools, money, soul, _split(goal_text)[1].strip())
    if money:
        ledger.mark_money_path(data, name)      # before the file: a failed write leaves the stricter state
    safefs.write_text_atomic(project, path, text)
    return path, money


# ---------------------------------------------------------------- CLI

def _parser():
    ap = argparse.ArgumentParser(
        prog="sl-compile",
        description="Write <project>/.claude/agents/NAME.md from the approved SOUL.md and GOAL.md in "
                    "<data>/agents/NAME/. A GOAL.md without `money_path: false` marks the agent manual-only. A name "
                    "once compiled as a money path is never compiled as anything else.")
    ap.add_argument("name", help="agent name: lower-case letters, digits and '-'")
    ap.add_argument("--model", required=True)
    ap.add_argument("--effort", required=True,
                    help="model and effort must be a routing tier: %s" % ", ".join("%s/%s" % t for t in TIERS))
    ap.add_argument("--description", required=True, help="one line, at most %d characters" % DESCRIPTION_MAX)
    ap.add_argument("--tools", help="comma separated (default %s)" % ",".join(READ_ONLY))
    ap.add_argument("--allow-wide-tools", action="store_true", help="the user approved tools wider than read-only")
    ap.add_argument("--overwrite", action="store_true", help="the user approved replacing an existing agent file")
    ap.add_argument("--data", metavar="DIR", help="data folder, an absolute path (default: $CLAUDE_PLUGIN_DATA)")
    ap.add_argument("--project", metavar="DIR",
                    help="project root, an absolute path (default: $CLAUDE_PROJECT_DIR, else the current folder)")
    return ap


def main(argv=None):
    args = _parser().parse_args(argv)
    try:
        tools = None if args.tools is None else [t.strip() for t in args.tools.split(",") if t.strip()]
        project = args.project or os.environ.get("CLAUDE_PROJECT_DIR") or os.getcwd()
        path, money = compile_agent(ledger.data_dir(args.data), args.name, project, args.model, args.effort,
                                    args.description, tools=tools, allow_wide=args.allow_wide_tools,
                                    overwrite=args.overwrite)
    except (ValueError, OSError) as e:
        print("sl-compile: %s" % e, file=sys.stderr)
        return 2
    print("wrote %s" % path)
    if money:
        print("money path: learning for this agent is manual only")
    total = _compiled(project, args.name) + 1
    if total > WARN_AFTER:
        print("note: this project now has %d compiled agents; each description is loaded in every session, "
              "about 15 to 30 tokens per agent" % total)
    return 0


if __name__ == "__main__":
    sys.exit(main())
