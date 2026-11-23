"""vl-html: one self-contained HTML page of the report and payoff tables (stdlib only, Python 3.9).

Purpose: the same numbers as `vl-report` and `vl-report --payoff`, as tables and inline SVG bars, to open in a browser.

Contract:
  vl-html --data DIR [--days N] [--prices FILE] --out FILE
    The numbers are those of vl_report.build and vl_payoff (cost_text, share_text, exact sums, unknown stays
    "unknown", ">= $X (some unknown)", shares in integer tenths of a percent, names cleaned and cut). Nothing is
    recomputed here. A note or other content is never read or printed, and no savings, ROI or counterfactual
    figure is shown. Every value is HTML-escaped. The page has inline CSS (light and dark through
    prefers-color-scheme), inline SVG bars each labelled with its value, a <title>, no script, no external link,
    font, image or stylesheet. An empty ledger gives a
    valid page that says "no rows".
    --days N and --prices FILE are as in vl-report (default prices: data/prices.json in the plugin).
    --out FILE must be a new or existing regular file in an existing folder. A link, a directory, an empty value,
    a folder that does not exist, and a path inside the data folder or the projects folder (judged by folder
    identity, so a link or another letter case does not hide it) are refused. The file is
    written to a temporary file in the same folder, then renamed, with mode 0600.
Exit codes: 0 ok, 2 usage error, bad price file, unreadable ledger or refused --out (one stderr line that
    never repeats an argument value, a path or file content).
"""
from __future__ import annotations

import datetime
import html
import os
import re
import stat
import sys
import tempfile
from decimal import Decimal

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402
import vl_outcomes  # noqa: E402
import vl_payoff  # noqa: E402
import vl_prices  # noqa: E402
import vl_report  # noqa: E402
from vl_ingest import load_rows  # noqa: E402
from vl_report import cost_text, shown, share_text  # noqa: E402

BAR_MAX = 110          # widest bar in SVG units
ROW_H = 38             # one chart row: a name line, then the bar with its value
CHART_W = 360

CSS = """
:root{color-scheme:light dark;--bg:#ffffff;--fg:#1a1a1a;--muted:#555555;--bar:#1f6feb;--line:#cccccc;--head:#f0f0f0}
@media (prefers-color-scheme: dark){:root{--bg:#121417;--fg:#e6e6e6;--muted:#a9b0b8;--bar:#58a6ff;--line:#3a3f45;--head:#1f2328}}
*{box-sizing:border-box}
body{margin:0 auto;padding:12px;max-width:60rem;background:var(--bg);color:var(--fg);font:16px/1.45 system-ui,sans-serif}
h1{font-size:1.4rem;margin:.2em 0}h2{font-size:1.15rem;margin:1.6em 0 .4em}h3{font-size:1rem}
p,li{overflow-wrap:anywhere}.muted{color:var(--muted)}
.wrap{overflow-x:auto}table{border-collapse:collapse;width:100%;font-size:.9rem}
th,td{border:1px solid var(--line);padding:4px 8px;text-align:left;overflow-wrap:anywhere}
th{background:var(--head)}td.n,th.n{text-align:right}
svg{display:block;width:100%;max-width:30rem;height:auto;margin:.5em 0}
.bar{fill:var(--bar)}.lbl{fill:var(--fg);font:12px system-ui,sans-serif}.val{fill:var(--fg);font:12px system-ui,sans-serif}
""".strip()


def e(v):
    return html.escape(str(v), quote=True)


def table(headers, body, left):
    out = ['<div class="wrap"><table>']
    out.append("<tr>%s</tr>" % "".join(
        '<th scope="col"%s>%s</th>' % ("" if i < left else ' class="n"', e(h)) for i, h in enumerate(headers)))
    for r in body:
        out.append("<tr>%s</tr>" % "".join(
            "<td%s>%s</td>" % ("" if i < left else ' class="n"', e(c)) for i, c in enumerate(r)))
    out.append("</table></div>")
    return "\n".join(out)


def bars(title, items):
    """Inline SVG bar chart. items: (name, width 0..BAR_MAX, value text). Every bar carries its value as text."""
    if not items:
        return ""
    h = ROW_H * len(items) + 4
    out = ['<svg viewBox="0 0 %d %d" role="img" aria-label="%s">' % (CHART_W, h, e(title)),
           "<title>%s</title>" % e(title)]
    for i, (name, w, value) in enumerate(items):
        y = i * ROW_H
        out.append('<text class="lbl" x="0" y="%d">%s</text>' % (y + 14, e(shown(name))))
        out.append('<rect class="bar" x="0" y="%d" width="%d" height="12" rx="2"/>' % (y + 20, max(w, 1)))
        out.append('<text class="val" x="%d" y="%d">%s</text>' % (max(w, 1) + 6, y + 31, e(value)))
    out.append("</svg>")
    return "\n".join(out)


def share_width(tokens, total):
    return 0 if total <= 0 else (tokens * BAR_MAX + total // 2) // total


def cost_width(g, top):
    """Width of a cost bar relative to the largest known cost (integer arithmetic on exact decimals)."""
    if g.n_known == 0 or top <= 0:
        return 0
    exp = min(g.known.as_tuple().exponent, top.as_tuple().exponent)
    a, b = vl_payoff._scaled(g.known, exp), vl_payoff._scaled(top, exp)
    return (a * BAR_MAX + b // 2) // b


def section(title, *parts):
    return "<section>\n<h2>%s</h2>\n%s\n</section>" % (e(title), "\n".join(p for p in parts if p))


def note(text):
    return '<p class="muted">%s</p>' % e(text)


def report_sections(models, types, sessions, total, info):
    out = []
    t = total.tokens
    if total.rows == 0:
        out.append(note("no rows" if not info["undated"] else "no dated rows"))
        return out
    mrows = sorted(models.items())
    out.append(section(
        "by model",
        table(["model", "where", "tokens", "share", "cost"],
              [[shown(k[0]), k[1], str(g.tokens), share_text(g.tokens, t), cost_text(g)] for k, g in mrows], 2),
        bars("share of tokens by model", [("%s (%s)" % (k[0], k[1]), share_width(g.tokens, t),
                                           "%s  %s" % (share_text(g.tokens, t), cost_text(g)))
                                          for k, g in mrows])))
    if types:
        trows = sorted(types.items())
        out.append(section(
            "by subagent type",
            table(["type", "agents", "tokens", "share", "cost"],
                  [[shown(k), str(len(g.agents)), str(g.tokens), share_text(g.tokens, t), cost_text(g)]
                   for k, g in trows], 1),
            bars("share of tokens by subagent type", [(k, share_width(g.tokens, t),
                                                       "%s  %s" % (share_text(g.tokens, t), cost_text(g)))
                                                      for k, g in trows])))
    top = sorted(sessions.items(), key=lambda kv: (-kv[1].tokens, kv[0]))[:vl_report.TOP]
    out.append(section("top sessions", table(
        ["session", "tokens", "share", "cost"],
        [[shown(k), str(g.tokens), share_text(g.tokens, t), cost_text(g)] for k, g in top], 1)))
    out.append(note("total tokens %d, cost %s" % (t, cost_text(total))))
    return out


def payoff_sections(sessions, total, by_session, oinfo, days, info):
    out = []
    if total.rows == 0:
        return [note("no rows" if not info["undated"] else "no dated rows")]
    kind_sessions, estimates, tagged = vl_payoff.kind_groups(sessions, by_session)
    if not tagged and oinfo["total"] == 0:
        out.append(note("no outcomes recorded%s: all spend is untagged (tag a session with /value-ledger:log)"
                        % (" in this window" if days is not None else "")))
    body, merged = [], []
    for kind in vl_payoff.KINDS:
        gs = kind_sessions[kind]
        if not gs:
            continue
        g = vl_payoff.merge(gs)
        merged.append((kind, g))
        ests = sorted((k[1], k[2]) for k in estimates if k[0] == kind)
        first = [kind, str(len(gs)), str(g.tokens), cost_text(g)]
        if not ests:
            body.append(first + ["-", "-", "-", "-"])
        for i, (unit, conf) in enumerate(ests):
            tot, n = estimates[(kind, unit, conf)]
            body.append((first if i == 0 else ["", "", "", ""]) + [format(tot, "f"), shown(unit), shown(conf), str(n)])
    if body:
        top = max((g.known for _, g in merged if g.n_known), default=Decimal(0))
        out.append(section(
            "cost per outcome kind",
            note("a session counts once per kind it carries; estimates are as you recorded them, "
                 "never added across units"),
            table(["kind", "sessions", "tokens", "cost", "estimate", "unit", "confidence", "outcomes"], body, 1),
            bars("cost per outcome kind", [(k, cost_width(g, top), cost_text(g)) for k, g in merged])))
    untagged = {k: g for k, g in sessions.items() if k not in tagged}
    if untagged:
        ug = vl_payoff.merge(untagged.values())
        kshare = vl_payoff.known_share(ug.known, total.known) if ug.n_known else ""
        top = sorted(untagged.items(), key=lambda kv: (-kv[1].known, -kv[1].tokens, kv[0]))[:vl_report.TOP]
        out.append(section(
            "untagged spend",
            table(["sessions", "of sessions", "tokens", "of tokens", "share of tokens", "cost", "of cost",
                   "share of known cost"],
                  [[str(len(untagged)), str(len(sessions)), str(ug.tokens), str(total.tokens),
                    share_text(ug.tokens, total.tokens), cost_text(ug), cost_text(total), kshare or "-"]], 0),
            note("sessions with no outcome of any kind (kind none counts as tagged)"),
            "<h3>top untagged sessions</h3>",
            table(["session", "tokens", "cost"], [[shown(k), str(g.tokens), cost_text(g)] for k, g in top], 1)))
    else:
        out.append(section("untagged spend", note("none, every session has an outcome")))
    out.append(note("total tokens %d, cost %s" % (total.tokens, cost_text(total))))
    return out


def notes(by_session, sessions, oinfo, total, info):
    out = []
    norows = [s for s in by_session if s not in sessions]
    if norows:
        out.append("no rows: %d outcomes in %d sessions (left out of the tables)" % (
            sum(len(by_session[s]) for s in norows), len(norows)))
    if oinfo["skipped"]:
        out.append("skipped outcome lines: %d (not valid outcomes)" % oinfo["skipped"])
    if oinfo["undated"]:
        out.append("outcomes with no usable timestamp: %d (left out because of --days)" % oinfo["undated"])
    if oinfo["bad_estimate"]:
        out.append("estimates that are not a plain number: %d (left out of the sums)" % oinfo["bad_estimate"])
    if total.n_unknown:
        out.append("unknown cost: %d of %d rows (no price for the model or day)" % (total.n_unknown, total.rows))
    if info["price_errors"]:
        out.append("price errors: %d rows (cost left unknown)" % info["price_errors"])
    if info["assumed"]:
        out.append(vl_report.ASSUMED_NOTE)
    if info["undated"]:
        out.append("undated: %d rows (no usable timestamp, left out of the tables)" % info["undated"])
    return out


def render_page(rows, by_session, oinfo, prices, days=None, today=None):
    models, types, sessions, total, info = vl_report.build(rows, prices, days, today)
    window = "last %d UTC days (to %s)" % (days, today.isoformat()) if days is not None else "all days"
    body = ["<h1>value-ledger</h1>",
            note("window: %s. Costs are what the tokens would cost on the API at the dated prices; "
                 "unknown stays unknown." % window),
            "<h2>report</h2>"]
    body += report_sections(models, types, sessions, total, info)
    body.append("<h2>payoff</h2>")
    body += payoff_sections(sessions, total, by_session, oinfo, days, info)
    n = notes(by_session, sessions, oinfo, total, info)
    if n:
        body.append(section("notes", "<ul>%s</ul>" % "".join("<li>%s</li>" % e(x) for x in n)))
    return ("<!DOCTYPE html>\n<html lang=\"en\">\n<head>\n<meta charset=\"utf-8\">\n"
            "<meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">\n"
            "<title>value-ledger report</title>\n<style>\n%s\n</style>\n</head>\n<body>\n%s\n</body>\n</html>\n"
            % (CSS, "\n".join(body)))


def check_out(out, data):
    """Return an error text when --out is refused, else None."""
    if not out or not out.strip() or "\0" in out:
        return "--out needs a file path"
    if os.path.islink(out):
        return "--out is a link"
    if os.path.lexists(out) and not stat.S_ISREG(os.lstat(out).st_mode):
        return "--out is not a regular file"
    parent = os.path.dirname(os.path.abspath(out))
    if not os.path.isdir(parent):
        return "the folder of --out does not exist"
    real = os.path.join(os.path.realpath(parent), os.path.basename(out))
    projects = os.path.join(os.path.expanduser("~"), ".claude", "projects")
    for name, root in (("data", data), ("projects", projects)):
        if safefs.inside(root, real) or same_or_below(root, parent):
            return "--out must not be inside the %s folder" % name
    return None


def same_or_below(root, folder):
    """True when `folder` is `root` or lies below it, judged by the identity of each folder on the way up, so a
    link, a relative path or another letter case on a case-insensitive disk cannot hide it."""
    try:
        rs = os.stat(root)
    except OSError:
        return False
    p = os.path.realpath(folder)
    while True:
        try:
            if os.path.samestat(os.stat(p), rs):
                return True
        except OSError:
            pass
        up = os.path.dirname(p)
        if up == p:
            return False
        p = up


def why(ex):
    """A short reason for an error line: never a path or a value."""
    if isinstance(ex, safefs.SafeFsError):
        return ex.reason
    if isinstance(ex, OSError) and ex.strerror:
        return ex.strerror
    return "refused"


def write_atomic(path, text):
    parent = os.path.dirname(os.path.abspath(path))
    fd, tmp = tempfile.mkstemp(dir=parent, prefix=".vl-html.", suffix=".tmp")   # mode 0600
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(text.encode("utf-8"))
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise


SAFE_USAGE = re.compile(r"argument --(?:data|days|prices|out): expected one argument"
                        r"|the following arguments are required: (?:--(?:data|out)(?:, )?)+"
                        r"|--days must be a whole number from 1 to [0-9]+")


class Parser(vl_report.OneLineParser):
    """A usage error is one line and never repeats what the user typed (it could be secret-shaped)."""

    def error(self, message):
        msg = " ".join(message.split())
        if not SAFE_USAGE.fullmatch(msg):
            msg = "unrecognized or bad arguments (see --help)"
        print("vl-html: error: %s" % msg, file=sys.stderr)
        raise SystemExit(2)


def main(argv=None, today=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    ap = Parser(prog="vl-html", allow_abbrev=False,
                description="Write the report and payoff as one self-contained HTML file.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl, outcomes.jsonl)")
    ap.add_argument("--days", metavar="N", help="only the last N UTC days (today included)")
    ap.add_argument("--prices", metavar="FILE", help="price table (default data/prices.json in the plugin)")
    ap.add_argument("--out", required=True, metavar="FILE", help="the HTML file to write (new or existing file)")
    args = ap.parse_args(argv)
    days = None
    if args.days is not None:
        if not re.fullmatch(r"[0-9]{1,9}", args.days) or not 1 <= int(args.days) <= vl_report.MAX_DAYS:
            ap.error("--days must be a whole number from 1 to %d" % vl_report.MAX_DAYS)
        days = int(args.days)
    if not args.data or not os.path.isdir(args.data):
        print("vl-html: --data is not a folder", file=sys.stderr)
        return 2
    bad = check_out(args.out, args.data)
    if bad:
        print("vl-html: %s" % bad, file=sys.stderr)
        return 2
    try:
        prices = vl_prices.load(args.prices or vl_prices.DEFAULT_PATH)
    except vl_prices.PriceError as ex:
        print("vl-html: bad price file (it cannot be read or is not a valid price table)", file=sys.stderr)
        return 2
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    first = (today - datetime.timedelta(days=days - 1)).isoformat() if days is not None else None
    try:
        rows = load_rows(args.data)
        by_session, oinfo = vl_payoff.read_outcomes(args.data, days, first)
    except (OSError, safefs.SafeFsError, vl_outcomes.Refused) as ex:
        print("vl-html: cannot read the ledger in the data folder: %s" % why(ex), file=sys.stderr)
        return 2
    page = render_page(rows, by_session, oinfo, prices, days, today)
    try:
        write_atomic(args.out, page)
    except OSError as ex:
        print("vl-html: cannot write the page: %s" % why(ex), file=sys.stderr)
        return 2
    print("wrote %s" % vl_report.clean(args.out))
    return 0


if __name__ == "__main__":
    sys.exit(main())
