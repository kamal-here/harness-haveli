"""code-redfirst: record that a test failed before it passed (stdlib only, Python 3.9).

Contract:
  code-redfirst red <id> [--cwd DIR] [--timeout SEC] -- <test command...>
  code-redfirst green <id> [--cwd DIR] [--timeout SEC] -- <test command...>
  code-redfirst status [<id>] [--cwd DIR]
    red runs the command and records exit code, time, command and git HEAD. It exits 0 only when the command
    failed (red is the expected result). green runs the command, needs exit 0 and a red record for the same id
    with a non-zero exit. status lists the records.
    The command runs as an argv list with no shell, so metacharacters stay literal; a run past the timeout
    (default 600 s) is killed and counts as an error (exit 2), with nothing recorded.
    green also needs the same command as the red run, so a different command cannot stand in for it.
Records: WORKDIR/<work>/reports/redfirst/<id>.json when a work folder is active, else $TMPDIR/code-redfirst-<uid>/<id>.json
  (a private 0o700 folder; a link, a folder of another user or an open one is refused, exit 2). All reads and writes
  go through safefs, so no link is followed out of the work folder; the write is a temp file, fsync, os.replace.
Ids: letters, digits, '.', '_', '-' (not starting with '.').
Exit codes: 0 expected result, 1 not the expected result (or green precondition missing), 2 usage or error.
"""
from __future__ import annotations

import argparse
import datetime
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from _vendor import safefs, workdir  # noqa: E402

ID_RX = re.compile(r"^[A-Za-z0-9_-][A-Za-z0-9._-]{0,99}$")
DEFAULT_TIMEOUT = 600


def _private_tmp_dir():
    """Return $TMPDIR/code-redfirst-<uid>, created 0o700. ValueError when it is a link, not ours, or open to others."""
    uid = os.getuid() if hasattr(os, "getuid") else 0
    d = os.path.join(tempfile.gettempdir(), "code-redfirst-%d" % uid)
    try:
        os.mkdir(d, 0o700)
    except FileExistsError:
        pass
    st = os.lstat(d)
    if not stat.S_ISDIR(st.st_mode):
        raise ValueError("%s is not a plain folder (a link or a file); refusing to use it" % d)
    if hasattr(os, "getuid") and st.st_uid != uid:
        raise ValueError("%s is owned by another user; refusing to use it" % d)
    if st.st_mode & 0o022:
        raise ValueError("%s can be written by other users; refusing to use it" % d)
    return d


def records_dir(cwd):
    """Return (root, folder): the folder that holds the records, and the root safefs keeps every access under.

    The root is the work folder when one is active, else a private per-user folder under the temp dir."""
    try:
        root = workdir.find_root(cwd)
        work = workdir.current_work(root)
        if work:
            work_dir = os.path.join(root, "WORKDIR", work)
            return work_dir, os.path.join(workdir.path(root, work, "reports"), "redfirst")
    except (OSError, ValueError):
        pass
    d = _private_tmp_dir()
    return d, d


def record_path(cwd, rid):
    return os.path.join(records_dir(cwd)[1], rid + ".json")


def write_record(root, path, data):
    """Write through safefs: no link is followed, the temp file is O_EXCL, then fsync and os.replace."""
    safefs.write_text_atomic(root, path, json.dumps(data, indent=2) + "\n")


def read_record(root, path):
    try:
        data = json.loads(safefs.read_text(root, path))
    except FileNotFoundError:
        return None
    except (OSError, ValueError) as e:  # SafeFsError and JSON errors are ValueErrors
        raise ValueError("cannot read %s: %s" % (path, e))
    if not isinstance(data, dict):
        raise ValueError("%s must hold a JSON object" % path)
    return data


def git_head(cwd):
    try:
        r = subprocess.run(["git", "rev-parse", "HEAD"], cwd=cwd, capture_output=True, text=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        return None
    return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else None


def run_command(cmd, cwd, timeout):
    """Run cmd (argv list, no shell). Return the exit code; raise OSError or subprocess.TimeoutExpired."""
    return subprocess.run(cmd, cwd=cwd, timeout=timeout).returncode


def now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def split_argv(argv):
    if "--" in argv:
        i = argv.index("--")
        return argv[:i], argv[i + 1:]
    return argv, []


def _write(root, path, data):
    try:
        write_record(root, path, data)
    except (OSError, ValueError) as e:  # SafeFsError is a ValueError
        print("code-redfirst: cannot write %s: %s" % (path, e), file=sys.stderr)
        return False
    return True


def cmd_run(kind, args, cmd):
    cwd = os.path.abspath(args.cwd)
    if not ID_RX.match(args.id):
        print("code-redfirst: bad id %r (letters, digits, '.', '_', '-')" % args.id, file=sys.stderr)
        return 2
    if not cmd:
        print("code-redfirst: no test command; give it after --", file=sys.stderr)
        return 2
    try:
        root, folder = records_dir(cwd)
    except (OSError, ValueError) as e:
        print("code-redfirst: " + str(e), file=sys.stderr)
        return 2
    path = os.path.join(folder, args.id + ".json")
    red = None
    if kind == "green":
        try:
            red = read_record(root, path)
        except ValueError as e:
            print("code-redfirst: " + str(e), file=sys.stderr)
            return 2
        if red is None:
            print("code-redfirst: no red record for %r (%s); run `code-redfirst red` first" % (args.id, path))
            return 1
        r = red.get("red")
        if not isinstance(r, dict) or not isinstance(r.get("exit"), int) or r["exit"] == 0:
            print("code-redfirst: the red record for %r has no failing run; run `code-redfirst red` first" % args.id)
            return 1
        if r.get("command") != cmd:
            print("code-redfirst: green must run the same command as red for %r; red ran %s" % (args.id, r.get("command")))
            return 1
    try:
        rc = run_command(cmd, cwd, args.timeout)
    except subprocess.TimeoutExpired:
        print("code-redfirst: test command timed out after %ss; nothing recorded" % args.timeout, file=sys.stderr)
        return 2
    except OSError as e:
        print("code-redfirst: cannot start %s: %s" % (cmd[0], e), file=sys.stderr)
        return 2
    run = {"exit": rc, "time": now(), "command": cmd, "head": git_head(cwd)}
    if kind == "red":
        if rc == 0:
            print("code-redfirst: test passed before the fix: it cannot catch the bug")
            return 1
        if not _write(root, path, {"id": args.id, "red": run}):
            return 2
        print("code-redfirst: red recorded for %r (exit %d)" % (args.id, rc))
        return 0
    if rc != 0:
        print("code-redfirst: green run failed (exit %d); fix the code and run green again" % rc)
        return 1
    red["green"] = run
    if not _write(root, path, red):
        return 2
    print("code-redfirst: green for %r: failed before (exit %d), passes now" % (args.id, red["red"]["exit"]))
    return 0


def cmd_status(args):
    cwd = os.path.abspath(args.cwd)
    try:
        root, d = records_dir(cwd)
    except (OSError, ValueError) as e:
        print("code-redfirst: " + str(e), file=sys.stderr)
        return 2
    if os.path.lexists(d) and not safefs.inside(root, d):
        print("code-redfirst: %s leaves its root %s; refusing to read it" % (d, root), file=sys.stderr)
        return 2
    if args.id is not None:
        if not ID_RX.match(args.id):
            print("code-redfirst: bad id %r (letters, digits, '.', '_', '-')" % args.id, file=sys.stderr)
            return 2
        names = [args.id + ".json"]
    else:
        names = sorted(n for n in os.listdir(d) if n.endswith(".json")) if os.path.isdir(d) else []
    if not names:
        print("code-redfirst: no records in %s" % d)
        return 0
    rc = 0
    for n in names:
        try:
            rec = read_record(root, os.path.join(d, n))
        except ValueError as e:
            print("code-redfirst: " + str(e), file=sys.stderr)
            rc = 2
            continue
        rid = n[:-5]
        if rec is None:
            print("%s: no record" % rid)
            continue
        red = rec.get("red") if isinstance(rec.get("red"), dict) else None
        green = rec.get("green") if isinstance(rec.get("green"), dict) else None
        state = "green" if green else ("red" if red else "empty")
        print("%s: %s (red exit %s at %s, head %s; green %s)" % (
            rid, state, red.get("exit") if red else "-", red.get("time") if red else "-",
            (red.get("head") or "none")[:12] if red else "-", green.get("time") if green else "-"))
    return rc


def main(argv=None):
    argv = list(sys.argv[1:] if argv is None else argv)
    head, cmd = split_argv(argv)
    p = argparse.ArgumentParser(prog="code-redfirst", description="Record that a test failed before it passed.")
    sub = p.add_subparsers(dest="kind")
    for kind, text in (("red", "run the test; it must fail"), ("green", "run the test; it must pass after a red")):
        s = sub.add_parser(kind, help=text, description=text + ". Usage: code-redfirst %s <id> -- <test command>" % kind)
        s.add_argument("id")
        s.add_argument("--cwd", default=".", help="project folder (default: current folder)")
        s.add_argument("--timeout", type=float, default=DEFAULT_TIMEOUT, help="seconds before the command is killed")
    s = sub.add_parser("status", help="list records")
    s.add_argument("id", nargs="?")
    s.add_argument("--cwd", default=".", help="project folder (default: current folder)")
    try:
        args = p.parse_args(head)
    except SystemExit as e:
        return e.code if isinstance(e.code, int) else 2
    if args.kind is None:
        p.print_usage(sys.stderr)
        return 2
    if args.kind == "status":
        return cmd_status(args)
    return cmd_run(args.kind, args, cmd)


if __name__ == "__main__":
    sys.exit(main())
