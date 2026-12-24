"""vc-msglint: check a commit message against the harness format.

Purpose: the commit skill runs this before `git commit -F`; exit 1 names each broken rule.

Contract:
  vc-msglint [FILE]      FILE or stdin. Lines starting with `#` are ignored (git comments).
  Rules (printed as `RULE message`, exit 1 if any error):
    MSG001 header is not `type(scope): subject` (type: feat fix docs style refactor perf test build ci chore revert)
    MSG002 header is longer than 72 characters
    MSG003 the second line is not blank
    MSG004 a trailer line (Co-Authored-By, Signed-off-by, ... or any `Hyphen-Key: value`); only `Refs:` is allowed
    MSG005 a `Refs:` line does not read `Refs: <id>[, <id>]`
  Warning MSG006 (exit stays 0): no body. The body should say why.
"""
import re
import sys

TYPES = "feat|fix|docs|style|refactor|perf|test|build|ci|chore|revert"
HEADER = re.compile(r"^(%s)(\([a-z0-9][a-z0-9._/-]*\))?!?: \S.*$" % TYPES)
REFS = re.compile(r"^Refs: [A-Za-z0-9#._/-]+(, [A-Za-z0-9#._/-]+)*$")
TRAILER = re.compile(
    r"^(Co-Authored-By|Signed-off-by|Reviewed-by|Acked-by|Tested-by|Reported-by|Suggested-by|Helped-by|Cc|"
    r"Change-Id|Fixes|Closes|Resolves|[A-Za-z]+(-[A-Za-z]+)+): \S", re.I)
GENERATED = re.compile(r"generated with|claude\.com/claude-code", re.I)


def lint(text):
    """Return a list of (level, rule, message) for the commit message `text`."""
    lines = [l.rstrip("\r\n") for l in text.splitlines() if not l.startswith("#")]
    while lines and not lines[0].strip():
        lines.pop(0)
    while lines and not lines[-1].strip():
        lines.pop()
    out = []
    if not lines:
        return [("error", "MSG001", "message is empty")]
    head = lines[0]
    if not HEADER.match(head):
        out.append(("error", "MSG001", "header must be `type(scope): subject` with type one of %s: %r"
                    % (TYPES.replace("|", ", "), head)))
    if len(head) > 72:
        out.append(("error", "MSG002", "header is %d characters; the limit is 72" % len(head)))
    if len(lines) > 1 and lines[1].strip():
        out.append(("error", "MSG003", "the second line must be blank"))
    for n, line in enumerate(lines[1:], 2):
        if line.startswith("Refs"):
            if not REFS.match(line):
                out.append(("error", "MSG005", "line %d: `Refs:` must read `Refs: <id>[, <id>]`" % n))
        elif TRAILER.match(line) or GENERATED.search(line):
            out.append(("error", "MSG004", "line %d: no trailers; drop %r" % (n, line.split(":")[0])))
    body = [l for l in lines[1:] if l.strip() and not l.startswith("Refs")]
    if not body:
        out.append(("warn", "MSG006", "no body; say why the change is needed"))
    return out


def main(argv):
    if len(argv) > 1 and argv[1] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        text = open(argv[1], encoding="utf-8").read() if len(argv) > 1 else sys.stdin.read()
    except OSError as exc:
        print("vc-msglint: %s" % exc, file=sys.stderr)
        return 2
    results = lint(text)
    for level, rule, msg in results:
        print("%s %s %s" % (rule, level, msg))
    errors = [r for r in results if r[0] == "error"]
    if not errors:
        print("vc-msglint: ok")
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
