"""research-note: write a dated research note with a verdict, and check its quotes (stdlib only, Python 3.9).

Purpose: a research note must say what may be done with a source (adapt, study-only, reject) and under which license
and commit, and must not carry a quote that its saved source does not contain. `new` writes the fixed header and the
empty sections; the author fills the body; `check` verifies the filled note.

Contract:
  research-note new --title T --verdict V --license L --commit C --source ID [--source ID ...] [--dir DIR]
  research-note check NOTE [--dir DIR]
    new writes <research>/YYYY-MM-DD-<slug>.md (UTC date; -2, -3, ... when the name is taken, never overwriting) with
    the header title, date, verdict, license, commit, sources, in that order. V is adapt, study-only or reject. L is
    the license of the source; unless it is one of KNOWN_LICENSES (SPDX ids, any case) the license counts as unlicensed
    or unknown and the verdict is forced to study-only (a `forced` line says so). C is a git commit hash (7 to 64 hex
    digits) or `none` for a source that has none. Every ID must be in the source ledger. Prints the note path.
    check reads NOTE (a file directly in the research folder), re-checks the header (every field filled, a real date,
    every source in the ledger, the license rule), and verifies the quotes. A quote is one blockquote line ending in its source id: `> exact words [s1]`. The id must be listed in the
    header, the next line must be blank or another `>` line (so no text joins the quote), and a note needs at least one
    quote. Other quote forms are refused: two or more words in double quotes (code included), a blockquote inside a
    list item, <blockquote>, <q> and HTML comments. Single quotes and italics are not detected. Each source is verified by research-sources, which prints FOUND, NOT FOUND, CHANGED or STALE.
  The research folder is --dir, else WORKDIR/<current work>/research. All note I/O goes through safefs.
Exit codes: 0 ok, 1 check: a quote or the license rule failed, 2 usage error, unknown source id, a bad header, or a
file that cannot be read or written (one line on stderr).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import research_sources  # noqa: E402
from _vendor import safefs  # noqa: E402

PROG = "research-note"
VERDICTS = ("adapt", "study-only", "reject")
# An allow-list, so a license the script does not recognise fails closed to study-only.
KNOWN_LICENSES = frozenset(x.lower() for x in (
    "MIT", "MIT-0", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD", "Zlib", "BSL-1.0", "Unlicense",
    "CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "MPL-2.0", "EPL-2.0",
    "GPL-2.0-only", "GPL-2.0-or-later", "GPL-3.0-only", "GPL-3.0-or-later",
    "LGPL-2.1-only", "LGPL-2.1-or-later", "LGPL-3.0-only", "LGPL-3.0-or-later",
    "AGPL-3.0-only", "AGPL-3.0-or-later",
))
FIELDS = ("title", "date", "verdict", "license", "commit", "sources")
COMMIT_RX = re.compile(r"^(none|[0-9a-fA-F]{7,64})$")
QUOTE_RX = re.compile(r"^>\s*(.*\S)\s*\[(s[1-9][0-9]{0,5})\]$")
# Quote forms that QUOTE_RX never sees: each is refused, so no quote goes unverified.
LISTED_QUOTE_RX = re.compile(r"^(?:(?:[-*+]|[0-9]{1,9}[.)])\s+)+>")
HTML_RX = re.compile(r"<!--|<\s*/?\s*(?:blockquote|q)\b", re.IGNORECASE)
INLINE_RX = re.compile('"([^"]*)"|\u201c([^\u201d]*)\u201d|\u00ab([^\u00bb]*)\u00bb')
MAX_TITLE = 200
MAX_LICENSE = 100
MAX_NOTE = 1024 * 1024
MAX_SLUG = 48

Fail = research_sources.Fail


def license_known(name):
    return name.strip().lower() in KNOWN_LICENSES


def slugify(title):
    return re.sub(r"[^a-z0-9]+", "-", title.lower())[:MAX_SLUG].strip("-") or "note"


def one_line(value, flag, limit):
    value = value.strip()
    if not value or len(value) > limit or len(value.splitlines()) != 1 or research_sources.CTRL_RX.search(value):
        raise Fail("bad %s (one line, 1 to %d characters)" % (flag, limit))
    return value


# ---------------------------------------------------------------- new

def free_path(folder, stem):
    path, n = os.path.join(folder, stem + ".md"), 1
    while os.path.lexists(path):
        n += 1
        path = os.path.join(folder, "%s-%d.md" % (stem, n))
    return path


def source_line(r):
    return "- %s [%s] %s (%s)" % (
        r["id"], r.get("grade", "?"), research_sources.normalise(str(r.get("url", ""))),
        research_sources.normalise(str(r.get("title", ""))))


def render(header, rows):
    lines = ["---"] + ["%s: %s" % (k, header[k]) for k in FIELDS] + ["---", "# " + header["title"], "", "Sources:"]
    lines += [source_line(r) for r in rows]
    lines += ["", "## Summary", "", "## Evidence", "", "## Reason for the verdict", ""]
    return "\n".join(lines)


def cmd_new(args):
    title = one_line(args.title, "--title", MAX_TITLE)
    lic = one_line(args.license, "--license", MAX_LICENSE)
    verdict = args.verdict
    if verdict not in VERDICTS:
        raise Fail("bad --verdict %s (one of %s)" % (ascii(verdict), ", ".join(VERDICTS)))
    if not COMMIT_RX.match(args.commit):
        raise Fail("bad --commit %s (7 to 64 hex digits, or none)" % ascii(args.commit))
    root, folder = research_sources.research_folder(args.dir)
    ledger = research_sources.read_ledger(root, folder)
    ids = list(dict.fromkeys(args.source))
    rows = [research_sources.find_row(ledger, sid) for sid in ids]
    forced = verdict != "study-only" and not license_known(lic)
    if forced:
        verdict = "study-only"
    date = research_sources.today().isoformat()
    header = {"title": title, "date": date, "verdict": verdict, "license": lic, "commit": args.commit,
              "sources": ", ".join(ids)}
    path = free_path(folder, "%s-%s" % (date, slugify(title)))
    try:
        safefs.write_text_atomic(root, path, render(header, rows))
    except (OSError, ValueError) as e:
        raise Fail("cannot write under %s: %s" % (ascii(folder), research_sources._why(e)))
    if forced:
        print("forced verdict study-only: license %s is not a recognised license" % ascii(lic))
    print("wrote %s verdict=%s" % (path, verdict))
    return 0


# ---------------------------------------------------------------- check

def parse_note(text):
    """-> (header dict, body lines with their line numbers); Fail when the fixed header is not there."""
    lines = text.splitlines()
    try:
        if lines[0] != "---":
            raise ValueError
        end = lines.index("---", 1)
    except (IndexError, ValueError):
        raise Fail("the note has no header")
    pairs = [line.partition(": ") for line in lines[1:end]]
    if tuple(p[0] for p in pairs) != FIELDS:
        raise Fail("the note header must hold exactly: %s" % ", ".join(FIELDS))
    header = {k: v.strip() for k, _, v in pairs}
    if header["verdict"] not in VERDICTS or not COMMIT_RX.match(header["commit"]) or not header["sources"]:
        raise Fail("the note header has a bad verdict, commit or sources")
    if not header["title"] or not header["license"]:
        raise Fail("the note header has an empty title or license")
    try:
        research_sources.parse_date(header["date"])
    except ValueError:
        raise Fail("the note header has a bad date")
    return header, list(enumerate(lines[end + 1:], end + 2))


def find_quotes(body, listed):
    """-> ({source id: [quote, ...]}, [problem line, ...])."""
    quotes, problems = {}, []
    for i, (n, line) in enumerate(body):
        line = line.strip()
        if not line.startswith(">") or not line.strip("> \t"):
            continue
        m = QUOTE_RX.match(line)
        after = body[i + 1][1].strip() if i + 1 < len(body) else ""
        if not m:
            problems.append("UNVERIFIED line %d: a quote must end with its source id, like [s1]" % n)
        elif m.group(2) not in listed:
            problems.append("UNVERIFIED line %d: %s is not in the sources of the header" % (n, m.group(2)))
        elif after and not after.startswith(">"):
            problems.append("UNVERIFIED line %d: leave a blank line after the quote" % n)
        else:
            quotes.setdefault(m.group(2), []).append(m.group(1).strip())
    return quotes, problems


def unread_quotes(body, fixed):
    """-> [problem line, ...] for quote forms outside `>` lines; `fixed` holds the lines `new` wrote itself."""
    problems, para = [], []

    def end_paragraph():
        for m in INLINE_RX.finditer(" ".join(text for _, text in para)):
            if len(m.group(m.lastindex).split()) > 1:
                problems.append("UNVERIFIED line %d: words in double quotes; use a `> words [s1]` line" % para[0][0])
                break
        del para[:]

    for n, line in body:
        line = line.strip()
        if not line or line.startswith(">") or line in fixed:
            end_paragraph()
            continue
        if LISTED_QUOTE_RX.match(line) or HTML_RX.search(line):
            problems.append("UNVERIFIED line %d: no quote in a list item, an HTML tag or a comment" % n)
        para.append((n, line))
    end_paragraph()
    return problems


def cmd_check(args):
    root, folder = research_sources.research_folder(args.dir)
    path = os.path.abspath(args.note)
    # the safefs root can be the whole work folder, so the note's own folder is checked here
    if os.path.realpath(os.path.dirname(path)) != os.path.realpath(folder):
        raise Fail("note %s is not in the research folder" % ascii(args.note))
    try:
        text = safefs.read_text(root, path, limit=MAX_NOTE, errors="strict")
    except (OSError, ValueError) as e:
        raise Fail("cannot read note %s: %s" % (ascii(args.note), research_sources._why(e)))
    header, body = parse_note(text)
    listed = [s.strip() for s in header["sources"].split(",")]
    ledger = research_sources.read_ledger(root, folder)
    # find_row refuses a source the ledger does not hold, so a forged header stops here
    rows = [research_sources.find_row(ledger, sid) for sid in listed]
    quotes, problems = find_quotes(body, listed)
    problems += unread_quotes(body, {"# " + header["title"]} | {source_line(r) for r in rows})
    if header["verdict"] != "study-only" and not license_known(header["license"]):
        problems.append("license %s is not recognised: the verdict must be study-only" % ascii(header["license"]))
    if not quotes and not problems:
        problems.append("no quotes: a note needs at least one verified quote")
    for p in problems:
        print(p)
    sys.stdout.flush()
    failed = bool(problems)
    total = 0
    for sid, found in quotes.items():
        argv = ["verify", sid] + ["--quote=" + q for q in found]
        if args.dir:
            argv += ["--dir", args.dir]
        code = research_sources.main(argv)
        if code == 2:
            return 2
        failed = failed or code != 0
        total += len(found)
    if failed:
        print("%s: FAILED" % PROG)
        return 1
    print("%s: %d quotes verified" % (PROG, total))
    return 0


# ---------------------------------------------------------------- entry

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: %s\n" % (PROG, message))
        raise SystemExit(2)


def build_parser():
    p = _Parser(prog=PROG, description="Write a dated research note with a verdict, and check its quotes.")
    sub = p.add_subparsers(dest="cmd", metavar="{new,check}")
    sub.required = True
    d = "research folder (default: WORKDIR/<current work>/research)"
    n = sub.add_parser("new", help="write a note file with the fixed header")
    n.add_argument("--title", required=True, help="note title, one line")
    n.add_argument("--verdict", required=True, help="one of: " + ", ".join(VERDICTS))
    n.add_argument("--license", required=True, help="SPDX license id of the source, or unknown")
    n.add_argument("--commit", required=True, help="commit hash of the source, or none")
    n.add_argument("--source", action="append", required=True, help="source id, like s1; repeat for several")
    n.add_argument("--dir", help=d)
    c = sub.add_parser("check", help="verify the quotes and the license rule of a filled note")
    c.add_argument("note", help="path of the note file")
    c.add_argument("--dir", help=d)
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return {"new": cmd_new, "check": cmd_check}[args.cmd](args)
    except Fail as e:
        sys.stderr.write("%s: %s\n" % (PROG, e.msg))
        return e.code


if __name__ == "__main__":
    sys.exit(main())
