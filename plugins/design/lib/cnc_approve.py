"""design-cnc-approve: the human gate before a G-code file may go to a machine (stdlib only, Python 3.9).

Purpose: write one approval record for one exact G-code file, only after a person at a terminal has read the checker
report and typed the file's full SHA-256. Later `check` says whether a file still matches a record. It never talks
to a machine and never runs G-code.

Contract:
  design-cnc-approve report FILE            checker report, file hash and machine bounds; changes nothing
  design-cnc-approve check FILE [--dir D]   is this exact file approved?
  design-cnc-approve approve FILE [--dir D] show the report, ask for the hash, write the record
  The record folder is WORKDIR/<active work>/cnc/ (WORKDIR/CURRENT, found from the current folder up), or --dir.
  One record per file hash: <sha256>.json, plain JSON, no secrets. It names the hash, the machine bounds, the
  checker verdict and the time.
  Exit codes: 0 done (report: the file passes; check: approved; approve: record written), 1 the checker found
  something or the file is not approved, 2 refused, bad usage or not at a terminal.

What `approve` refuses (each before the prompt, except the typed answer):
  - stdin or stdout that is not a terminal;
  - a file the checker fails, or a missing, linked or invalid machine bounds file;
  - a link, a hard link, a file that is not a regular file or one over the checker's caps;
  - a record that already exists for that hash (a record is never replaced), or a record folder that leaves the project;
  - a typed answer that is not the full SHA-256, and a file or bounds file that changed while the person typed.
The hash is never an argument, flag or environment value: it is typed at the prompt. The bounds come only from the
user's file ~/.config/value-harness/cnc-machine.json, read with the rules of hooks/gcode_hook.py; nothing in the
project is read for them.

What this does not give: a terminal test cannot tell a person from a program. A pseudo terminal (the `script`
command, expect, Python's pty module) makes both checks true and can type the hash, which anyone who can read the
file can compute. And the record is plain JSON in the project folder, so any process that can write there can write
one too. The gate stops an accident or a piped run; the user must run `approve` in their own terminal, and the agent
must never run it. A record shows the checker passed; it does not show the job is safe.

adapted-from: none (original implementation; the typed-answer idea follows the money-path confirmation of the
self-learning plugin)
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import importlib.util
import json
import os
import re
import stat
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402
import gcode_check  # noqa: E402

RECORD_BYTES = 16384
MAX_LISTED = 40
VERSION = 1
KIND = "cnc-approval"
TOOL = "design-gcode-check"
SIGNED = "the user typed the full SHA-256 of this file at a terminal"
RECORD_KEYS = {"version", "kind", "sha256", "file", "bytes", "lines", "bounds_mm", "checker", "approved_at", "signed"}
WORK_RX = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
SHA_RX = re.compile(r"^[0-9a-f]{64}$")
TIME_RX = re.compile(r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")


class Refused(Exception):
    """Nothing was written: one line on stderr, exit 2."""


# ---------------------------------------------------------------- the machine bounds (the hook's rules)

_HOOK = []


def hook():
    """hooks/gcode_hook.py, loaded by path: its config rules are the only rules for the machine bounds."""
    if not _HOOK:
        path = os.path.join(os.path.dirname(LIB), "hooks", "gcode_hook.py")
        spec = importlib.util.spec_from_file_location("design_gcode_hook", path)
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _HOOK.append(module)
    return _HOOK[0]


def load_bounds(roots):
    """{"X": (lo, hi), ...} from ~/.config/value-harness/cnc-machine.json; Refused when it cannot be trusted."""
    module = hook()
    try:
        return module.load_bounds(roots, gcode_check.MAX_VALUE)
    except module.BadConfig as exc:
        raise Refused("machine bounds: %s (%s). Only you may create or edit that file; with no usable bounds nothing "
                      "is approved." % (exc, module.CONFIG_NAME))


def project_roots(extra=()):
    """Absolute project folders the bounds file may not lie in."""
    found = [os.environ.get("CLAUDE_PROJECT_DIR"), os.getcwd()] + list(extra)
    return [r for r in found if isinstance(r, str) and os.path.isabs(r) and "\0" not in r]


# ---------------------------------------------------------------- the program

def read_program(path):
    """(bytes, lines) of the file, read once, with the checker's own refusals; Refused otherwise."""
    full = os.path.join(os.getcwd(), path)  # not normalised, as in gcode_check.read_file
    shown = gcode_check.shown(path, 200)
    try:
        if os.lstat(full).st_nlink > 1 and os.path.isfile(full):
            raise Refused("refused %s: it is a hard link" % shown)
        data = safefs.read_bytes(os.path.dirname(full), full, gcode_check.MAX_BYTES)
    except safefs.SafeFsError as exc:
        raise Refused("refused %s: %s" % (shown, gcode_check.shown(exc.reason, 200)))
    except (OSError, ValueError) as exc:
        raise Refused("cannot read %s: %s" % (shown, gcode_check.shown(getattr(exc, "strerror", None) or str(exc), 200)))
    lines = gcode_check._NEWLINE.split(data, maxsplit=gcode_check.MAX_LINES + 1)
    if lines and not lines[-1]:
        lines.pop()
    if len(lines) > gcode_check.MAX_LINES:
        raise Refused("refused %s: more than %d lines" % (shown, gcode_check.MAX_LINES))
    return data, lines


class Analysis(object):
    """One program, checked against the user's bounds. findings is None when no bounds could be read."""

    def __init__(self, path, data, lines, roots):
        self.path = path
        self.data = data
        self.lines = lines
        self.sha = hashlib.sha256(data).hexdigest()
        self.bounds = self.bounds_error = self.findings = None
        try:
            self.bounds = load_bounds(roots)
        except Refused as exc:
            self.bounds_error = str(exc)
        else:
            self.findings = gcode_check.check(lines, self.bounds)

    @property
    def passes(self):
        return self.bounds is not None and not self.findings


def analyse(path, roots):
    data, lines = read_program(path)
    return Analysis(path, data, lines, roots)


def bounds_text(bounds):
    return "  ".join("%s %.10g to %.10g" % ((axis,) + bounds[axis]) for axis in gcode_check.AXES)


def report_lines(a):
    out = ["file: %s" % gcode_check.shown(a.path, 200),
           "size: %d bytes, %d lines" % (len(a.data), len(a.lines)),
           "sha256: %s" % a.sha]
    if a.bounds is None:
        out.append("bounds: none. %s" % a.bounds_error)
        out.append("checker: not run, because there are no machine bounds. Nothing can be approved.")
        return out
    out.append("bounds (mm, work coordinates) from %s: %s" % (hook().CONFIG_NAME, bounds_text(a.bounds)))
    ordered = sorted(a.findings, key=lambda f: f[0] != 0)  # whole-file findings first, so the cut never drops them
    for number, reason in ordered[:MAX_LISTED]:
        if number:
            source = a.lines[number - 1][:gcode_check.MAX_RAW_LINE].decode("latin-1").strip()
            out.append("line %d: %s  [%s]" % (number, gcode_check.shown(reason, 160), gcode_check.shown(source)))
        else:
            out.append("file: %s" % gcode_check.shown(reason, 160))
    if len(a.findings) > MAX_LISTED:
        out.append("(%d more findings not listed)" % (len(a.findings) - MAX_LISTED))
    if a.findings:
        flagged = len({n for n, _ in a.findings if n})
        out.append("checker: FAIL, %d findings, %d of %d lines flagged. Nothing can be approved."
                   % (len(a.findings), flagged, len(a.lines)))
    else:
        out.append("checker: PASS, no findings in %d lines. A text check only: it does not know the work zero, tool, "
                   "stock, clamps or controller settings." % len(a.lines))
    return out


# ---------------------------------------------------------------- the record folder

def record_folder(dir_arg):
    """-> (root, folder). root is what every access stays inside."""
    if dir_arg:
        folder = os.path.abspath(dir_arg)
        return folder, folder
    seen = []
    for start in (os.getcwd(), os.environ.get("CLAUDE_PROJECT_DIR")):
        if not isinstance(start, str) or not os.path.isabs(start) or start in seen:
            continue
        seen.append(start)
        cur = start
        while True:
            marker = os.path.join(cur, "WORKDIR", "CURRENT")
            if os.path.lexists(marker):
                work = _work_name(cur, marker)
                return cur, os.path.join(cur, "WORKDIR", work, "cnc")
            parent = os.path.dirname(cur)
            if parent == cur:
                break
            cur = parent
    raise Refused("no active work folder (WORKDIR/CURRENT) was found; pass --dir DIR for the record folder")


def _work_name(root, marker):
    try:
        work = safefs.read_text(root, marker, limit=4096).strip()
    except (OSError, ValueError):
        raise Refused("WORKDIR/CURRENT cannot be read; pass --dir DIR for the record folder")
    if not WORK_RX.match(work) or ".." in work:
        raise Refused("WORKDIR/CURRENT does not name a work folder; pass --dir DIR for the record folder")
    where = os.path.join(root, "WORKDIR", work)
    if not os.path.isdir(where) or not safefs.inside(root, where):
        raise Refused("WORKDIR/%s is not a folder inside the project; pass --dir DIR for the record folder" % work)
    return work


def record_name(sha):
    return sha + ".json"


def _folder_inside(root, folder):
    if not safefs.inside(root, folder):
        raise Refused("the record folder is not inside %s" % ("the project" if root != folder else "itself"))


# ---------------------------------------------------------------- the record

def build_record(a, now):
    return {
        "version": VERSION,
        "kind": KIND,
        "sha256": a.sha,
        "file": gcode_check.shown(os.path.basename(a.path), 200),
        "bytes": len(a.data),
        "lines": len(a.lines),
        "bounds_mm": {axis.lower(): list(a.bounds[axis]) for axis in gcode_check.AXES},
        "checker": {"tool": TOOL, "verdict": "PASS", "findings": 0},
        "approved_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "signed": SIGNED,
    }


def _unique(pairs):
    out = dict(pairs)
    if len(out) != len(pairs):
        raise ValueError("a key is repeated")
    return out


def parse_record(raw, a):
    """The record's bounds as {axis: (lo, hi)}; ValueError with a fixed phrase when the record is not valid for `a`."""
    try:
        rec = json.loads(raw.decode("utf-8"), object_pairs_hook=_unique)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise ValueError("the record is not valid JSON")
    if not isinstance(rec, dict) or set(rec) != RECORD_KEYS:
        raise ValueError("the record does not have exactly the expected keys")
    if rec["version"] != VERSION or type(rec["version"]) is not int or rec["kind"] != KIND:
        raise ValueError("the record is of another kind or version")
    if rec["sha256"] != a.sha or not SHA_RX.match(rec["sha256"]):
        raise ValueError("the record names another hash")
    if type(rec["bytes"]) is not int or rec["bytes"] != len(a.data) or type(rec["lines"]) is not int \
            or rec["lines"] != len(a.lines):
        raise ValueError("the record's size does not match the file")
    if not (isinstance(rec["file"], str) and isinstance(rec["signed"], str) and isinstance(rec["approved_at"], str)
            and TIME_RX.match(rec["approved_at"])):
        raise ValueError("the record has a malformed field")
    if rec["checker"] != {"tool": TOOL, "verdict": "PASS", "findings": 0}:
        raise ValueError("the record does not show a checker pass")
    table = rec["bounds_mm"]
    if not isinstance(table, dict) or set(table) != {"x", "y", "z"}:
        raise ValueError("the record's bounds are malformed")
    bounds = {}
    for axis in "xyz":
        pair = table[axis]
        if not (isinstance(pair, list) and len(pair) == 2
                and all(type(v) in (int, float) and abs(v) <= gcode_check.MAX_VALUE for v in pair) and pair[0] < pair[1]):
            raise ValueError("the record's bounds are malformed")
        bounds[axis.upper()] = (float(pair[0]), float(pair[1]))
    return bounds, rec["approved_at"]


def verify(path, dir_arg):
    """-> (approved, text) for the exact bytes of `path`."""
    a = analyse(path, project_roots())
    root, folder = record_folder(dir_arg)
    target = os.path.join(folder, record_name(a.sha))
    head = "sha256 %s" % a.sha
    try:
        _folder_inside(root, folder)
        st = os.lstat(target)
        if st.st_nlink > 1:
            raise safefs.SafeFsError("hard-linked file", record_name(a.sha))
        raw = safefs.read_bytes(root, target, RECORD_BYTES)
    except FileNotFoundError:
        return False, "NOT approved: no record for this file's SHA-256, so the file changed or was never approved. %s" % head
    except (OSError, ValueError, Refused):
        return False, "NOT approved: the record cannot be read (a link, a hard link or not a regular file). %s" % head
    try:
        bounds, when = parse_record(raw, a)
    except ValueError as exc:
        return False, "NOT approved: %s. %s" % (exc, head)
    if a.bounds is None:
        return False, "NOT approved: the machine bounds cannot be read now (%s). %s" % (a.bounds_error, head)
    if bounds != a.bounds:
        return False, ("NOT approved: the machine bounds changed since the approval (then %s, now %s). %s"
                       % (bounds_text(bounds), bounds_text(a.bounds), head))
    if a.findings:
        return False, "NOT approved: the checker no longer passes this file. %s" % head
    return True, "APPROVED at %s. %s. Bounds %s. The checker passed; that is a text check, not proof the job is safe." \
        % (when, head, bounds_text(bounds))


def write_record(root, folder, a, now):
    """Create the record file; it must not exist. Refused for a link out of the root or an existing file."""
    _folder_inside(root, folder)
    real = safefs.make_dirs(root, folder)
    name = record_name(a.sha)
    text = json.dumps(build_record(a, now), indent=2, sort_keys=True) + "\n"
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    dir_fd = None
    try:
        if os.open in os.supports_dir_fd and hasattr(os, "O_DIRECTORY") and hasattr(os, "O_NOFOLLOW"):
            dir_fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            fd = os.open(name, flags, 0o644, dir_fd=dir_fd)
        else:
            fd = os.open(os.path.join(real, name), flags, 0o644)
    except FileExistsError:
        raise Refused("a record for this file already exists in %s; it is never replaced" % gcode_check.shown(real, 200))
    except OSError as exc:
        raise Refused("cannot create the record: %s" % gcode_check.shown(exc.strerror or type(exc).__name__, 100))
    finally:
        if dir_fd is not None:
            os.close(dir_fd)
    try:
        data = text.encode("utf-8")
        while data:
            data = data[os.write(fd, data):]
        os.fsync(fd)
    except OSError:
        os.close(fd)
        safefs.remove_file(real, os.path.join(real, name))
        raise Refused("cannot write the record")
    os.close(fd)
    return os.path.join(real, name)


# ---------------------------------------------------------------- the commands

def _at_terminal():
    """True only when stdin and stdout are both a terminal. A pseudo terminal passes this test too."""
    try:
        return bool(sys.stdin.isatty() and sys.stdout.isatty())
    except (AttributeError, ValueError):
        return False


def approve(path, dir_arg, ask=None, now=None):
    ask = ask or input
    if not _at_terminal():
        raise Refused("approve works only at a terminal: stdin and stdout must both be one. Run it yourself in your "
                      "own terminal window; nobody and nothing else can approve a file for you.")
    a = analyse(path, project_roots())
    if a.bounds is None:
        raise Refused(a.bounds_error)
    for line in report_lines(a):
        print(line)
    if not a.passes:
        print("NOT approved: nothing was written.")
        return 1
    root, folder = record_folder(dir_arg)
    _folder_inside(root, folder)
    if os.path.lexists(os.path.join(folder, record_name(a.sha))):
        raise Refused("a record for this file already exists in %s; it is never replaced"
                      % gcode_check.shown(folder, 200))
    print("")
    print("Approving means: you read the report above and you take this exact file, with these bounds, to your machine.")
    print("It is not a safety guarantee. Any change to the file ends the approval.")
    try:
        typed = ask("type the full SHA-256 of this file to approve it (anything else cancels): ")
    except (EOFError, KeyboardInterrupt):
        print("")
        raise Refused("cancelled: nothing was written")
    if not isinstance(typed, str) or typed.strip().lower() != a.sha:
        raise Refused("what you typed is not this file's full SHA-256: nothing was written")
    again = analyse(path, project_roots())  # the file or the bounds may have changed while the person typed
    if again.sha != a.sha or not again.passes or again.bounds != a.bounds:
        raise Refused("the file or the machine bounds changed while you typed: nothing was written")
    now = now or datetime.datetime.now(datetime.timezone.utc)
    written = write_record(root, folder, again, now)
    print("approved: %s" % gcode_check.shown(written, 300))
    print("This record covers only the bytes with sha256 %s. Check it with: design-cnc-approve check FILE" % a.sha)
    return 0


def check(path, dir_arg):
    ok, text = verify(path, dir_arg)
    print(text)
    return 0 if ok else 1


def report(path):
    a = analyse(path, project_roots())
    for line in report_lines(a):
        print(line)
    return 0 if a.passes else 1


# ---------------------------------------------------------------- command line

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "design-cnc-approve: %s\n" % gcode_check.shown(" ".join(message.split()), 300))


def _parser():
    ap = _Parser(
        prog="design-cnc-approve", allow_abbrev=False,
        description="The human gate for a G-code file: a record that this exact file, with these machine bounds, "
                    "passed design-gcode-check and that a person typed its SHA-256 at a terminal. It never talks to "
                    "a machine.",
        epilog="Machine bounds come only from ~/.config/value-harness/cnc-machine.json (the user's own file). "
               "Exit codes: 0 done, 1 the checker found something or the file is not approved, 2 refused, bad "
               "usage or not at a terminal. A record shows that the checker passed, not that the job is safe.")
    sub = ap.add_subparsers(dest="command", required=True, metavar="{report,check,approve}")
    rep = sub.add_parser("report", allow_abbrev=False, help="show the checker report, the file hash and the bounds",
                         description="Show the checker report, the SHA-256 and the machine bounds of one file. "
                                     "Changes nothing. Exit 0 when the file passes the checker.")
    rep.add_argument("file", metavar="FILE")
    chk = sub.add_parser("check", allow_abbrev=False, help="say whether this exact file is approved",
                         description="Say whether the exact bytes of FILE have a valid record, with the machine "
                                     "bounds unchanged and a checker pass. Exit 0 approved, 1 not approved.")
    chk.add_argument("file", metavar="FILE")
    chk.add_argument("--dir", metavar="DIR", help="record folder (default: WORKDIR/<active work>/cnc)")
    app = sub.add_parser(
        "approve", allow_abbrev=False, help="write the approval record after you type the hash",
        description="Show the report, then ask you to type the file's full SHA-256. Run this yourself, in your own "
                    "terminal window: it works only when stdin and stdout are a terminal, and the hash is never an "
                    "argument, flag or environment value. It refuses a file the checker fails, missing or invalid "
                    "machine bounds, a link, and an existing record (a record is never replaced). "
                    "Limit: a pseudo terminal (script, expect, a pty library) passes the terminal test and can type "
                    "the hash, and the record is plain JSON that any process with write access to the folder can "
                    "write. So the agent must never run this, and you should run it yourself.")
    app.add_argument("file", metavar="FILE")
    app.add_argument("--dir", metavar="DIR", help="record folder (default: WORKDIR/<active work>/cnc)")
    return ap


def main(argv=None):
    args = _parser().parse_args(list(sys.argv[1:] if argv is None else argv))
    try:
        if args.command == "report":
            return report(args.file)
        if args.command == "check":
            return check(args.file, args.dir)
        return approve(args.file, args.dir)
    except Refused as exc:
        print("design-cnc-approve: %s" % exc, file=sys.stderr)
        return 2
    except (ValueError, OSError) as exc:
        print("design-cnc-approve: refused: %s" % gcode_check.shown(str(exc), 200), file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - anything unforeseen refuses and writes nothing
        print("design-cnc-approve: refused: unexpected %s" % type(exc).__name__, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
