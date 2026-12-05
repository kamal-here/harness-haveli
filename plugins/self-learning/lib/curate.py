"""sl-curate: report old promoted lessons and, with --apply, move them to .archive/ (stdlib only, Python 3.9).

Purpose: lessons must not pile up for ever. Deterministic, no model call; run it by hand or on a weekly schedule.

A lesson's age counts from the newest promotion or rollback of it in the agent's ledger. Nothing records when a lesson
is used, so age is the only measure. Under STALE_DAYS it is "active" and left alone; from STALE_DAYS it is "stale"
(reported only); from ARCHIVE_DAYS it is "due" for archive. A plain run only reports and moves nothing; with apply
(--apply) a due lesson moves to .archive/<name>.<sha256>.json next to learned/ and is "archived". Money-path agents
follow the same rule. A pinned lesson is never stale or due. Pins are in DATA/agents/<id>/pins.json; one that cannot
be read stops that agent.

Nothing is deleted and no link is followed: the copy in .archive/ is written and read back before the file leaves
learned/, an existing file there with other bytes is not overwritten, and a file in learned/ that is not the bytes the
ledger promoted is left in place. User-level lessons and those of the given project are curated; other projects' are
only counted.

Archiving writes no ledger row. promote.approved() skips a lesson that left learned/. `sl-promote rollback` does not
bring it back (it is refused when the lesson had replaced an earlier version); promoting the archived file again with
--replace does.

Interface (`data` is a value returned by ledger.data_dir()):
  curate(data, project=None, apply=False, now=None) -> {"lessons", "problems", "elsewhere"}
      lessons: [{"agent", "level", "name", "state", "days", "sha256", "path"}]
      path is the archive file of a due or archived lesson, else None
  pin(data, agent, name, project=None), unpin(data, agent, name, project=None) -> levels changed

CLI: see --help. Exit codes: 0 done, 2 refused, usage or file error, or a lesson that could not be curated.

adapted-from: NousResearch/hermes-agent (MIT) for the idea of a curator that marks stale and archives but never deletes
(agent/curator.py); own design and code, nothing copied
"""
from __future__ import annotations

import argparse
import calendar
import json
import os
import sys
import time

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import ledger  # noqa: E402
import promote  # noqa: E402
from _vendor import safefs  # noqa: E402

__all__ = ["STALE_DAYS", "ARCHIVE_DAYS", "curate", "pin", "unpin", "main"]

STALE_DAYS = 14
ARCHIVE_DAYS = 30
DAY = 86400
ARCHIVE = ".archive"
PINS = "pins.json"
PINS_CAP = 256 * 1024


# ---------------------------------------------------------------- pins

def _pins(data, ident):
    """-> {(level, project, name)}. A file that cannot be understood raises: it may protect a lesson."""
    try:
        text = safefs.read_text(data, os.path.join("agents", ident, PINS), limit=PINS_CAP, errors="strict")
    except FileNotFoundError:
        return set()
    try:
        obj = json.loads(text)
        if obj["v"] != 1 or not isinstance(obj["pinned"], list):
            raise ValueError
        keys = {(p["level"], p["project"], p["name"]) for p in obj["pinned"]}
        if not all(isinstance(part, str) for key in keys for part in key):
            raise ValueError
    except (ValueError, KeyError, TypeError, RecursionError):
        raise promote.PromoteError("agents/%s/%s is not valid; repair it or move it away" % (ident, PINS))
    return keys


def _in_scope(level, where, project):
    return where == "" if level == "user" else where == project


def _set_pin(data, agent, name, project, on):
    ident = ledger.agent_id(agent)
    real = promote._project(data, project) if project else None

    def matching(rows):
        found = {key for key, stack in promote._stacks(rows).items()
                 if key[2] == name and _in_scope(key[0], key[1], real) and (stack or not on)}
        if not found:
            raise promote.PromoteError("%s has no promoted lesson named %s here (a project-level one needs --project)"
                                       % (ascii(agent), ascii(name)))
        return found

    matching(promote.history(data, agent))              # refuse before anything is created
    with ledger.locked(data, agent) as folder:
        found = matching(promote.history(data, agent))
        pins = _pins(data, ident)
        pins = pins | found if on else pins - found
        listed = [{"level": level, "project": where, "name": n} for level, where, n in sorted(pins)]
        safefs.write_text_atomic(data, os.path.join(folder, PINS),
                                 json.dumps({"v": 1, "pinned": listed}, sort_keys=True) + "\n")
    return sorted(key[0] for key in found)


def pin(data, agent, name, project=None):
    return _set_pin(data, agent, name, project, True)


def unpin(data, agent, name, project=None):
    return _set_pin(data, agent, name, project, False)


# ---------------------------------------------------------------- curating

def _age_days(rows, key, now):
    ts = max(row["ts"] for row in rows
             if row["action"] in ("promote", "rollback") and (row["level"], row["project"], row["name"]) == key)
    return (now - calendar.timegm(time.strptime(ts, "%Y-%m-%dT%H:%M:%SZ"))) / DAY


def _read(root, path):
    try:
        return safefs.read_bytes(root, path, limit=promote.gate.MAX_BYTES)
    except FileNotFoundError:
        return None


def _lesson(data, ident, key, rows, sha, pins, now, apply):
    """Curate one promoted lesson. -> its report item, or None when it is already in the archive."""
    level, where, name = key
    root, base = promote._base(data, ident, level, where)
    promote._no_links(root, tuple(base.split(os.sep)) + (ARCHIVE,))
    source = promote._learned_path(base, name)
    target = os.path.join(base, ARCHIVE, "%s.%s.json" % (name, sha))
    raw = _read(root, source)
    if raw is None:
        kept = _read(root, target)
        if kept is not None and promote.digest(kept) == sha:
            return None
        raise promote.PromoteError("the ledger has it but learned/ and %s/ do not" % ARCHIVE)
    if promote.digest(raw) != sha:
        raise promote.PromoteError("learned/ was changed outside sl-promote; left in place")
    days = _age_days(rows, key, now)
    state = ("pinned" if key in pins else "due" if days >= ARCHIVE_DAYS else
             "stale" if days >= STALE_DAYS else "active")
    path = None
    if state == "due":
        path = os.path.join(root, target)
        kept = _read(root, target)
        if kept is not None and kept != raw:
            raise promote.PromoteError("%s/ holds other bytes under this name; left in place" % ARCHIVE)
        if apply:
            if kept is None:
                safefs.write_text_atomic(root, target, raw.decode("utf-8"))
            if _read(root, target) != raw:
                raise promote.PromoteError("the archive copy does not match; left in place")
            safefs.remove_file(root, source)            # the same bytes are in the archive now
            state = "archived"
    return {"level": level, "name": name, "state": state, "days": int(days), "sha256": sha, "path": path}


def curate(data, project=None, apply=False, now=None):
    real = promote._project(data, project) if project else None
    now = time.time() if now is None else now
    report = {"lessons": [], "problems": [], "elsewhere": 0}
    for ident in ledger.agents(data):
        agent = ident.replace("+", ":")
        try:
            if not promote.history(data, agent):
                continue
            with ledger.locked(data, agent):            # sl-promote must not change learned/ under us
                rows = promote.history(data, agent)
                pins = _pins(data, ident)
                for key, stack in sorted(promote._stacks(rows).items()):
                    if not stack:
                        continue
                    if not _in_scope(key[0], key[1], real):
                        report["elsewhere"] += 1
                        continue
                    try:
                        item = _lesson(data, ident, key, rows, stack[-1]["draft"], pins, now, apply)
                    except (ValueError, OSError) as e:  # one bad lesson does not hide the others
                        report["problems"].append("%s %s (%s level): %s" % (agent, key[2], key[0], e))
                        continue
                    if item:
                        report["lessons"].append(dict(item, agent=agent))
        except (ValueError, OSError) as e:
            report["problems"].append("%s: %s" % (agent, e))
    return report


# ---------------------------------------------------------------- CLI

def _parser():
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--data", metavar="DIR", default=argparse.SUPPRESS,
                        help="data folder, an absolute path (default: $CLAUDE_PLUGIN_DATA)")
    common.add_argument("--project", metavar="DIR", default=argparse.SUPPRESS,
                        help="project root, an absolute path (default: $CLAUDE_PROJECT_DIR)")
    ap = argparse.ArgumentParser(
        prog="sl-curate", parents=[common], allow_abbrev=False,
        description="Report which promoted lessons are stale (%d days) or due for archive (%d days), counted from "
                    "their newest promotion or rollback. Without --apply nothing is moved. Nothing is ever deleted. "
                    "Pinned lessons are left alone. With no command, sl-curate looks at the user-level lessons and "
                    "those of the project." % (STALE_DAYS, ARCHIVE_DAYS),
        epilog="An archived lesson no longer reaches its agent, and sl-promote rollback does not bring it back; "
               "promote the archived file again with --replace. Exit codes: 0 done, 2 refused, usage or file error, "
               "or a lesson that could not be curated.")
    ap.add_argument("--apply", action="store_true",
                    help="move the lessons that are due to %s/ (default: report only)" % ARCHIVE)
    sub = ap.add_subparsers(dest="command", metavar="{pin,unpin}")
    for command, text in (("pin", "keep a lesson from going stale or being archived"), ("unpin", "undo pin")):
        one = sub.add_parser(command, parents=[common], allow_abbrev=False, help=text)
        one.add_argument("name", metavar="NAME", help="the lesson's name")
        one.add_argument("--agent", required=True)
    return ap


def _print(report):
    count = {"due": 0, "archived": 0}
    for item in report["lessons"]:
        state = item["state"]
        if state in count:
            count[state] += 1
        print("%s  %s  %s (%s level)  %d days" % ("due for archive" if state == "due" else state, item["agent"],
                                                  item["name"], item["level"], item["days"]))
        if item["path"]:
            print("  %s %s" % ("would go to" if state == "due" else "now in", ascii(item["path"])))
            print("  sha256 %s" % item["sha256"])
    if not report["lessons"]:
        print("no lessons to curate")
    if report["elsewhere"]:
        print("not looked at: %d lesson(s) of other projects (see --project)" % report["elsewhere"])
    if count["due"]:
        print("nothing was moved. To move what is due, run again with --apply, or keep a lesson with: sl-curate pin "
              "NAME --agent AGENT")
    if count["archived"]:
        print("files were moved, nothing was deleted")
    if count["due"] or count["archived"]:
        print("An archived lesson no longer reaches its agent, and sl-promote rollback does not bring it back (it is "
              "refused for a lesson that had replaced an earlier version). To restore one: sl-promote promote "
              "ARCHIVE_FILE --approve SHA256 --replace (give --data and --project as sl-promote needs them; a "
              "user-level lesson needs --project too)")
    for problem in report["problems"]:
        print("sl-curate: %s" % problem, file=sys.stderr)


def main(argv=None):
    ap = _parser()
    args = ap.parse_args(argv)
    if args.command and args.apply:
        ap.error("--apply does not go with %s" % args.command)
    try:
        data = ledger.data_dir(getattr(args, "data", None))
        project = getattr(args, "project", None)
        if project is None:
            project = os.environ.get("CLAUDE_PROJECT_DIR")
        if args.command:
            run = pin if args.command == "pin" else unpin
            levels = run(data, args.agent, args.name, project=project)
            print("%sned %s (%s level)" % (args.command, args.name, ", ".join(levels)))
            return 0
        report = curate(data, project=project, apply=args.apply)
        _print(report)
        return 2 if report["problems"] else 0
    except (ValueError, OSError) as e:
        print("sl-curate: refused: %s" % e, file=sys.stderr)
        return 2
    except Exception as e:  # noqa: BLE001 - anything unforeseen refuses, and its message may hold lesson text
        print("sl-curate: refused: unexpected %s" % type(e).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
