"""research-sources: record sources and verify quotes against the saved page text (stdlib only, Python 3.9).

Purpose: a research claim is only as good as its quote. `add` saves the page text a source gave and writes one ledger
row; `verify` checks that each quote really appears in that saved text, so a quote that was paraphrased, invented or
taken from a page that has since changed is rejected.

Contract:
  research-sources add --url URL --title TITLE --grade GRADE --file PAGE.txt [--fetched YYYY-MM-DD] [--dir DIR]
  research-sources verify ID --quote TEXT [--quote TEXT ...] [--dir DIR]
  research-sources list [--dir DIR]
    add copies PAGE.txt (UTF-8 text, at most 5 MiB, a regular file) to <research>/sources/<id>.txt and appends a row to
    <research>/sources.jsonl: id (s1, s2, ...), url (http or https), title, grade (primary, vendor, secondary, forum),
    fetched (default: today, UTC), sha256 (of the saved text), bytes, path (relative to the research folder). The
    ledger never holds page text, only the path of the saved file.
    verify reads the saved file of ID, refuses it when its SHA-256 no longer matches the ledger (changed: exit 1),
    then checks every quote. A quote is found when it appears verbatim in the saved text after both sides have their
    whitespace runs (spaces, tabs, line breaks) collapsed to one space; case and punctuation must match. Each quote
    prints FOUND or NOT FOUND. An id that is not in the ledger is refused (exit 2). A source fetched more than 12
    months ago prints a `STALE` line (a flag only, it does not change the exit code).
    list prints one line per source: id, grade, fetched, `stale` when older than 12 months, url, title.
  The research folder is --dir, else WORKDIR/<current work>/research of the project found from the working directory.
  Every read and write of the ledger and the saved text goes through safefs, so a link cannot lead out of the folder.
Exit codes: 0 ok (verify: every quote found), 1 verify: a quote not found or the saved text changed, 2 usage error, a
bad or oversize page file, an unknown id, or a ledger or folder that cannot be read or written (one line on stderr).

Idea from the grounded-citations tool of Hermes (MIT); this is original code.
adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import hashlib
import json
import os
import re
import stat
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

from _vendor import safefs, workdir  # noqa: E402

PROG = "research-sources"
GRADES = ("primary", "vendor", "secondary", "forum")
MAX_PAGE = 5 * 1024 * 1024      # one saved page
MAX_LEDGER = 4 * 1024 * 1024    # sources.jsonl is read whole
MAX_URL = 2000
MAX_TITLE = 300
MAX_QUOTE = 5000
STALE_MONTHS = 12
LEDGER = "sources.jsonl"
SAVED_DIR = "sources"
ID_RX = re.compile(r"^s[1-9][0-9]{0,5}$")
DATE_RX = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
CTRL_RX = re.compile(r"[\x00-\x1f\x7f]")


class Fail(Exception):
    """A refusal that ends the run with one line on stderr and the given exit code."""

    def __init__(self, msg, code=2):
        Exception.__init__(self, msg)
        self.msg = msg
        self.code = code


# ---------------------------------------------------------------- text helpers

def normalise(text):
    """Collapse every run of whitespace to one space and trim the ends."""
    return " ".join(text.split())


def show(text, n=70):
    """A quote for one output line: whitespace collapsed, cut to n characters, escaped by ascii()."""
    t = normalise(text)
    if len(t) > n:
        t = t[:n - 3] + "..."
    return ascii(t)


def parse_date(s):
    if not isinstance(s, str) or not DATE_RX.match(s):
        raise ValueError("not a date YYYY-MM-DD: %s" % ascii(s))
    return datetime.date(int(s[:4]), int(s[5:7]), int(s[8:]))  # ValueError for 2026-13-45


def today():
    return datetime.datetime.now(datetime.timezone.utc).date()


def stale_cutoff(now, months=STALE_MONTHS):
    """The day `months` months before now (Feb 29 becomes Feb 28)."""
    total = now.year * 12 + (now.month - 1) - months
    y, m = divmod(total, 12)
    m += 1
    day = now.day
    while True:
        try:
            return datetime.date(y, m, day)
        except ValueError:
            day -= 1


def is_stale(fetched, now=None):
    """True when the source was fetched before the day 12 months ago."""
    return fetched < stale_cutoff(now or today())


# ---------------------------------------------------------------- folder and ledger

def research_folder(dir_arg):
    """-> (root, folder): the root safefs keeps every access under, and the research folder inside it."""
    if dir_arg:
        d = os.path.abspath(dir_arg)
        return d, d
    try:
        root = workdir.find_root(os.getcwd())
        work = workdir.current_work(root)
    except (OSError, ValueError):
        work = None
        root = None
    if not work:
        raise Fail("no active work folder (WORKDIR/CURRENT); pass --dir DIR for the research folder")
    return os.path.join(root, "WORKDIR", work), workdir.path(root, work, "research")


def read_ledger(root, folder):
    """-> list of rows (dicts). A missing ledger is an empty list; a bad line is refused with its number."""
    path = os.path.join(folder, LEDGER)
    try:
        text = safefs.read_text(root, path, limit=MAX_LEDGER, errors="strict")
    except FileNotFoundError:
        return []
    except (OSError, ValueError) as e:  # SafeFsError and UnicodeDecodeError are ValueErrors
        raise Fail("cannot read %s: %s" % (LEDGER, _why(e)))
    rows = []
    for n, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        try:
            row = json.loads(line)
        except ValueError:
            row = None
        if not isinstance(row, dict) or not isinstance(row.get("id"), str):
            raise Fail("%s line %d is not a source row" % (LEDGER, n))
        rows.append(row)
    return rows


def _why(e):
    if isinstance(e, safefs.SafeFsError):
        return e.reason + ((" " + ascii(e.detail)) if e.detail else "")
    if isinstance(e, OSError):
        return e.strerror or type(e).__name__
    return str(e)


def next_id(rows):
    top = 0
    for r in rows:
        m = ID_RX.match(r["id"])
        if m:
            top = max(top, int(r["id"][1:]))
    return "s%d" % (top + 1)


def read_page(path):
    """Read the page file the user named: a regular file, at most MAX_PAGE bytes, UTF-8 text without NUL bytes."""
    try:
        fd = os.open(path, os.O_RDONLY | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_CLOEXEC", 0))
    except OSError as e:
        raise Fail("cannot read page file %s: %s" % (ascii(path), e.strerror or type(e).__name__))
    try:
        st = os.fstat(fd)
        if not stat.S_ISREG(st.st_mode):
            raise Fail("page file %s is not a regular file" % ascii(path))
        if st.st_size > MAX_PAGE:
            raise Fail("page file %s is larger than %d bytes" % (ascii(path), MAX_PAGE))
        chunks, total = [], 0
        while True:
            b = os.read(fd, min(65536, MAX_PAGE + 1 - total))
            if not b:
                break
            chunks.append(b)
            total += len(b)
            if total > MAX_PAGE:
                raise Fail("page file %s is larger than %d bytes" % (ascii(path), MAX_PAGE))
    except OSError as e:
        raise Fail("cannot read page file %s: %s" % (ascii(path), e.strerror or type(e).__name__))
    finally:
        os.close(fd)
    data = b"".join(chunks)
    if not data.strip():
        raise Fail("page file %s is empty" % ascii(path))
    if b"\0" in data:
        raise Fail("page file %s is not text (it has NUL bytes)" % ascii(path))
    try:
        data.decode("utf-8")
    except UnicodeDecodeError:
        raise Fail("page file %s is not UTF-8 text" % ascii(path))
    return data


# ---------------------------------------------------------------- commands

def cmd_add(args):
    url, title = args.url.strip(), args.title.strip()
    if not re.match(r"^https?://[^\s]+$", url) or len(url) > MAX_URL or CTRL_RX.search(url):
        raise Fail("bad --url (an http or https address without spaces, at most %d characters)" % MAX_URL)
    if not title or len(title) > MAX_TITLE or CTRL_RX.search(title):
        raise Fail("bad --title (one line, 1 to %d characters)" % MAX_TITLE)
    if args.grade not in GRADES:
        raise Fail("bad --grade %s (one of %s)" % (ascii(args.grade), ", ".join(GRADES)))
    now = today()
    if args.fetched is None:
        fetched = now
    else:
        try:
            fetched = parse_date(args.fetched)
        except ValueError as e:
            raise Fail("bad --fetched: %s" % e)
        if fetched > now:
            raise Fail("bad --fetched %s: that day has not come yet" % args.fetched)
    data = read_page(args.file)
    root, folder = research_folder(args.dir)
    rows = read_ledger(root, folder)
    sid = next_id(rows)
    rel = "%s/%s.txt" % (SAVED_DIR, sid)
    row = {
        "id": sid, "url": url, "title": title, "grade": args.grade, "fetched": fetched.isoformat(),
        "sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data), "path": rel,
    }
    try:
        safefs.write_text_atomic(root, os.path.join(folder, rel), data.decode("utf-8"))
        safefs.append_text(root, os.path.join(folder, LEDGER), json.dumps(row, sort_keys=True) + "\n")
    except (OSError, ValueError) as e:
        raise Fail("cannot write under %s: %s" % (ascii(folder), _why(e)))
    print("added %s grade=%s fetched=%s sha256=%s path=%s" % (sid, args.grade, row["fetched"], row["sha256"][:12], rel))
    return 0


def find_row(rows, sid):
    if not ID_RX.match(sid):
        raise Fail("bad id %s (like s1, s2)" % ascii(sid))
    for r in rows:
        if r["id"] == sid:
            return r
    raise Fail("no source %s in the ledger" % sid)


def cmd_verify(args):
    quotes = []
    for q in args.quote:
        if len(q) > MAX_QUOTE:
            raise Fail("a quote is longer than %d characters" % MAX_QUOTE)
        if not normalise(q):
            raise Fail("a quote is empty")
        quotes.append(q)
    root, folder = research_folder(args.dir)
    row = find_row(read_ledger(root, folder), args.id)
    rel, want = row.get("path"), row.get("sha256")
    if not isinstance(rel, str) or not rel or os.path.isabs(rel) or not isinstance(want, str):
        raise Fail("ledger row %s has no usable path or sha256" % args.id)
    try:
        data = safefs.read_bytes(root, os.path.join(folder, rel), limit=MAX_PAGE)
    except FileNotFoundError:
        raise Fail("saved text of %s is missing (%s)" % (args.id, ascii(rel)))
    except (OSError, ValueError) as e:
        raise Fail("cannot read saved text of %s: %s" % (args.id, _why(e)))
    if hashlib.sha256(data).hexdigest() != want:
        print("%s: CHANGED saved text no longer matches its SHA-256; no quote can be trusted" % args.id)
        return 1
    page = normalise(data.decode("utf-8", "replace"))
    missing = 0
    for q in quotes:
        if normalise(q) in page:
            print("FOUND      %s" % show(q))
        else:
            missing += 1
            print("NOT FOUND  %s" % show(q))
    print("%s: %d of %d quotes found" % (args.id, len(quotes) - missing, len(quotes)))
    fetched = _fetched(row)
    if fetched is not None and is_stale(fetched):
        print("STALE      %s fetched %s, more than %d months ago; fetch it again before relying on it"
              % (args.id, fetched.isoformat(), STALE_MONTHS))
    return 1 if missing else 0


def _fetched(row):
    try:
        return parse_date(row.get("fetched"))
    except ValueError:
        return None


def cmd_list(args):
    root, folder = research_folder(args.dir)
    rows = read_ledger(root, folder)
    if not rows:
        print("no sources")
        return 0
    for r in rows:
        f = _fetched(r)
        flag = "stale" if f is not None and is_stale(f) else "-"
        print("%s\t%s\t%s\t%s\t%s\t%s" % (
            r["id"], r.get("grade", "?"), r.get("fetched", "?"), flag,
            normalise(str(r.get("url", "")))[:200], normalise(str(r.get("title", "")))[:100]))
    return 0


# ---------------------------------------------------------------- entry

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: %s\n" % (PROG, message))
        raise SystemExit(2)


def build_parser():
    p = _Parser(prog=PROG, description="Record sources and verify quotes against the saved page text.")
    sub = p.add_subparsers(dest="cmd", metavar="{add,verify,list}")
    sub.required = True
    d = "research folder (default: WORKDIR/<current work>/research)"
    a = sub.add_parser("add", help="save a page text and add a ledger row")
    a.add_argument("--url", required=True, help="http or https address of the page")
    a.add_argument("--title", required=True, help="page title, one line")
    a.add_argument("--grade", required=True, help="one of: " + ", ".join(GRADES))
    a.add_argument("--file", required=True, help="the page text, a UTF-8 file of at most 5 MiB")
    a.add_argument("--fetched", help="day the page was fetched, YYYY-MM-DD (default: today, UTC)")
    a.add_argument("--dir", help=d)
    v = sub.add_parser("verify", help="check quotes against the saved text of a source")
    v.add_argument("id", help="source id, like s1")
    v.add_argument("--quote", action="append", required=True, help="a quote to look for; repeat for several")
    v.add_argument("--dir", help=d)
    ls = sub.add_parser("list", help="list the sources, with a stale flag")
    ls.add_argument("--dir", help=d)
    return p


def _glue_quotes(argv):
    """Turn `--quote TEXT` into `--quote=TEXT` so a quote that starts with a dash is not read as an option."""
    out, i = [], 0
    while i < len(argv):
        if argv[i] == "--quote" and i + 1 < len(argv):
            out.append("--quote=" + argv[i + 1])
            i += 2
        else:
            out.append(argv[i])
            i += 1
    return out


def main(argv=None):
    args = build_parser().parse_args(_glue_quotes(list(sys.argv[1:] if argv is None else argv)))
    try:
        return {"add": cmd_add, "verify": cmd_verify, "list": cmd_list}[args.cmd](args)
    except Fail as e:
        sys.stderr.write("%s: %s\n" % (PROG, e.msg))
        return e.code


if __name__ == "__main__":
    sys.exit(main())
