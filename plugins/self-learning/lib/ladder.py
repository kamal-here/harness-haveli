"""sl-ladder: the trust level of an agent, computed from the user's decisions in its ledger (stdlib only, Python 3.9).

Purpose: show how often the verifier and the user have agreed. The level is information only, `automatic` included:
this module writes nothing, and nothing is promoted or injected because of it. A promotion still needs a verifier pass
and the user's approval (see promote.py).

Decisions are the promote and reject rows. The user agrees with the verifier when they promote bytes it passed or reject
bytes it failed; rejecting bytes it passed, or promoting bytes it did not pass before, is a disagreement. A reject with
no verdict has nothing to compare and is not counted. Each draft's bytes count once: a disagreement (a later verifier
fail of promoted bytes included) replaces an earlier agreement and is never taken back.

Levels, replayed over the rows in order:
  manual     the start. A money-path agent and a ledger that cannot be read stay here.
  assisted   at least 6 decisions since the last rollback, with 90 percent agreement on the last 10 of them.
  automatic  10 more promotions while assisted, with no disagreement and no rollback among them.
Any disagreement drops automatic to assisted. Agreement under 90 percent gives manual again. It is measured on the last
10 decisions since the last rollback once there are 6 of those, else on the last 10 of all. Each rollback drops one
level and restarts both counts.

Interface:
  level(rows, money_path) -> {"level", "decisions", "agreed", "window", "promotions", "rollbacks"}
      pure; rows from promote.history(); any money_path other than False is a money path. agreed of window is the
      agreement now measured; promotions counts towards automatic.
  main(argv=None) -> exit code: 0 level printed (manual for an unreadable ledger), 2 usage or data folder error.
"""
from __future__ import annotations

import argparse
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import ledger  # noqa: E402
import promote  # noqa: E402

__all__ = ["LEVELS", "level", "main"]

LEVELS = ("manual", "assisted", "automatic")
MIN_DECISIONS = 6
WINDOW = 10
PERCENT = 90
CLEAN = 10

NOTE = ("information only: nothing is promoted or injected by itself; every lesson still needs a verifier pass and "
        "your approval")


def _decision(row, passed, failed, counted):
    """-> did the user and the verifier agree, or None when the row decides nothing."""
    action, sha = row["action"], row["draft"]
    if action == "promote":
        return sha in passed and sha not in failed
    if action == "reject":
        return {"pass": False, "fail": True}.get(row.get("verdict"))
    if action == "verify" and row.get("verdict") == "pass":
        passed.add(sha)
    elif action == "verify" and row.get("verdict") == "fail":
        failed.add(sha)
        if sha in counted and counted[sha][1] == "promote":
            return False
    return None


def level(rows, money_path):
    rank = clean = rollbacks = 0
    passed, failed, counted = set(), set(), {}  # counted: sha -> (agreed, action of the row that counted)
    every, since = [], []               # the shas decided: all, and since the last rollback

    def recent():
        return [counted[s][0] for s in (since if len(since) >= MIN_DECISIONS else every)[-WINDOW:]]

    for row in rows:
        if row["action"] == "rollback":
            rank, clean, since = max(0, rank - 1), 0, []
            rollbacks += 1
            continue
        said, sha = _decision(row, passed, failed, counted), row["draft"]
        if said is None or (sha in counted and (said or not counted[sha][0])):
            continue                    # nothing decided, a repeat, or a disagreement that stays
        counted[sha] = (said, row["action"])
        for shas in (every, since):
            if sha in shas:
                shas.remove(sha)
            shas.append(sha)
        window = recent()
        if not said:
            rank, clean = min(rank, 1), 0
        if sum(window) * 100 < PERCENT * len(window):
            rank = clean = 0
        elif rank == 0 and len(since) >= MIN_DECISIONS:
            rank, clean = 1, 0
        elif rank == 1 and said and row["action"] == "promote":
            clean += 1
            if clean >= CLEAN:
                rank = 2
    window = recent()
    return {"level": LEVELS[rank if money_path is False else 0], "decisions": len(every), "agreed": sum(window),
            "window": len(window), "promotions": clean, "rollbacks": rollbacks}


def main(argv=None):
    ap = argparse.ArgumentParser(
        prog="sl-ladder", allow_abbrev=False,
        description="Show an agent's trust level (manual, assisted or automatic) from your promote and reject history. "
                    "The level is %s." % NOTE,
        epilog="assisted: at least 6 decisions and 90 percent agreement with the verifier on the last 10, with no "
               "rollback among them. automatic: 10 more clean promotions. Each rollback, and a disagreement while "
               "automatic, drops one level. A money-path agent is always manual. Exit codes: 0 level printed, 2 usage "
               "or data folder error.")
    ap.add_argument("agent", metavar="AGENT")
    ap.add_argument("--data", metavar="DIR", help="data folder, an absolute path (default: $CLAUDE_PLUGIN_DATA)")
    ap.add_argument("--project", metavar="DIR",
                    help="project root, an absolute path, whose agent file may mark a money path (default: "
                         "$CLAUDE_PROJECT_DIR)")
    args = ap.parse_args(argv)
    try:
        data = ledger.data_dir(args.data)
        ident = ledger.agent_id(args.agent)
    except (ValueError, OSError) as e:
        print("sl-ladder: refused: %s" % e, file=sys.stderr)
        return 2
    broken = None
    try:
        rows = promote.history(data, args.agent)
        promote._stacks(rows)           # refuses what sl-promote would: a rollback out of order
    except Exception as e:  # noqa: BLE001 - a ledger that cannot be read earns no trust
        rows, broken = [], str(e) if isinstance(e, promote.PromoteError) else type(e).__name__
    project = args.project if args.project is not None else os.environ.get("CLAUDE_PROJECT_DIR")
    money = promote._money_agent(data, ident, project)      # anything not known to be safe is a money path
    got = level(rows, money)
    print("agent: %s" % args.agent)
    print("level: %s" % got["level"])
    print("note: the level is %s" % NOTE)
    if money:
        print("reason: money-path agent (a stored record or the project's agent file says so, or no GOAL.md says "
              "money_path: false), always manual")
    if broken:
        print("reason: the ledger cannot be read (%s)" % broken)
        return 0
    print("decisions: %d; agreement with the verifier: %d of the last %d" % (got["decisions"], got["agreed"],
                                                                             got["window"]))
    print("rollbacks: %d" % got["rollbacks"])
    if not money and got["level"] == "assisted":
        print("clean promotions towards automatic: %d of %d" % (got["promotions"], CLEAN))
    return 0


if __name__ == "__main__":
    sys.exit(main())
