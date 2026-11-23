"""vl-report: print tokens, share of tokens and cost from the ledger (stdlib only, Python 3.9).

Purpose: show where usage goes, by model (main session vs subagents), by subagent type and by session.

Contract:
  vl-report --data DIR [--session ID] [--days N] [--prices FILE]
    Reads DIR/rows.jsonl (written by vl-ingest). With neither --days nor --prices it prints the V1 table: one line
    per model with input, output, cache_read, cache_creation and a total line. With --days or --prices it prints
    the report: tables by model (main session vs subagents), by subagent type and the top 10 sessions, each with
    tokens, share of all tokens (the Pro-limit view) and cost, then a total line.
    --days N keeps the rows of the last N UTC days: today and the N-1 days before it, from 00:00:00Z of the first
    day (N is 1 to 36500; 0, a negative, a larger or a non-numeric value exits 2 with one line). A timestamp is read
    as UTC: one with an offset (+05:30, -0800) is converted to UTC first, one with no offset counts as UTC. A row
    whose timestamp is missing or is not YYYY-MM-DD, optionally followed by a time and an offset, is counted,
    listed as "undated" and left out of the tables.
    --prices FILE (default data/prices.json in the plugin) is read with vl_prices.load; a bad file exits 2 with one
    line. Cost per row is vl_prices.cost_detail at the row's UTC day. A model or day with no price makes that
    row's cost unknown (never 0, never a guess); a PriceError for a row does the same and is counted. A group
    whose rows are all unknown prints "unknown"; with some unknown it prints ">= $X (some unknown)". When a
    cost was priced from an unsplit cache write (cache_tier_assumed) one line says it may be an undercount.
    A name longer than 40 characters is cut to 37 plus "..." in the tables. Money is Decimal; no float is used, and sums are exact. Rounding happens only when printing, to 4 decimals
    (hundredths of a cent): an exact cost rounds half up; the known part of a ">= $X" total rounds DOWN, so it never
    claims more than was priced. Shares of tokens use integer arithmetic, in tenths of a percent rounded half up,
    so the rows of a table add to 100 within rounding (the top-sessions table shows only 10 sessions). No savings or counterfactual figure is ever printed.
    --payoff [--days N] [--prices FILE] prints the payoff tables instead (see vl_payoff.py).
    --session limits it to one session. With no rows it prints "no rows".
Exit codes: 0 ok, 2 usage error, a bad price file or a ledger that cannot be read (too big, a link).
"""
from __future__ import annotations

import argparse
import datetime
import decimal
import os
import re
import sys
from decimal import Decimal

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402
from vl_ingest import load_rows  # noqa: E402
import vl_prices  # noqa: E402

FIELDS = ("input", "output", "cache_read", "cache_creation")


def by_model(rows):
    acc = {}
    for r in rows:
        m = r.get("model") or "unknown"
        t = acc.setdefault(m, dict.fromkeys(FIELDS, 0))
        for k in FIELDS:
            v = r.get(k)
            t[k] += v if isinstance(v, int) else 0
    return acc


def render(rows):
    if not rows:
        return "no rows"
    acc = by_model(rows)
    out = ["%-24s %12s %12s %12s %14s" % ("model", "input", "output", "cache_read", "cache_creation")]
    total = dict.fromkeys(FIELDS, 0)
    for m in sorted(acc):
        t = acc[m]
        out.append("%-24s %12d %12d %12d %14d" % ((m,) + tuple(t[k] for k in FIELDS)))
        for k in FIELDS:
            total[k] += t[k]
    out.append("%-24s %12d %12d %12d %14d" % (("total",) + tuple(total[k] for k in FIELDS)))
    return "\n".join(out)


STAMP = re.compile(r"([0-9]{4})-([0-9]{2})-([0-9]{2})(?:[T ]([0-9]{2}):([0-9]{2})(?::([0-9]{2})(?:\.[0-9]+)?)?"
                   r"(?:Z|([+-])([0-9]{2})(?::?([0-9]{2}))?)?)?")
MAX_DAYS = 36500
SHOWN = 40
TOP = 10
FOUR_DP = Decimal("0.0001")
ASSUMED_NOTE = ("note: cost of unsplit cache writes is priced at the 5m write price, "
                "so it may be an undercount if some were 1h writes")


def row_day(r):
    """The UTC day (YYYY-MM-DD) of a row's timestamp, or None when it is missing or not a valid timestamp."""
    ts = r.get("ts")
    m = STAMP.fullmatch(ts) if isinstance(ts, str) else None
    if not m:
        return None
    y, mo, d, hh, mm, ss, sign, oh, om = m.groups()
    try:
        t = datetime.datetime(int(y), int(mo), int(d), int(hh or 0), int(mm or 0), int(ss or 0))
        if oh is not None:
            off = datetime.timedelta(hours=int(oh), minutes=int(om or 0))
            if int(oh) > 23 or int(om or 0) > 59:
                return None
            t = t - off if sign == "+" else t + off
    except (ValueError, OverflowError):
        return None
    return t.date().isoformat()


def clean(v):
    """A name safe to print: one line, printable, no spaces."""
    s = v if isinstance(v, str) and v else "unknown"
    return "".join(c if c.isprintable() and not c.isspace() else "_" for c in s)


def shown(name):
    """A cleaned name cut to SHOWN characters for a table cell (groups still use the full name)."""
    return name if len(name) <= SHOWN else name[:SHOWN - 3] + "..."


def _int(v):
    return v if isinstance(v, int) and not isinstance(v, bool) and v >= 0 else 0


class Group:
    """Tokens and cost of a set of rows. Cost is a Decimal sum of the known rows plus a count of unknown rows."""

    def __init__(self):
        self.tokens = 0
        self.rows = 0
        self.known = Decimal(0)
        self.n_known = 0
        self.n_unknown = 0
        self.agents = set()

    def add(self, tokens, usd):
        self.tokens += tokens
        self.rows += 1
        if usd is None:
            self.n_unknown += 1
        else:
            self.known = exact_sum(self.known, usd)
            self.n_known += 1


def exact_sum(a, b):
    """a + b without rounding, whatever the size (the default context would cut at 28 digits)."""
    lo = min(a.as_tuple().exponent, b.as_tuple().exponent)
    hi = max(a.adjusted(), b.adjusted())
    ctx = decimal.Context(prec=max(hi - lo + 2, 1), Emax=decimal.MAX_EMAX, Emin=decimal.MIN_EMIN,
                          traps=[decimal.Inexact, decimal.Overflow, decimal.InvalidOperation])
    return ctx.add(a, b)


def money(d, rounding):
    with decimal.localcontext() as ctx:
        ctx.prec = max(d.adjusted(), 0) + 20
        return "$" + format(d.quantize(FOUR_DP, rounding=rounding), "f")


def cost_text(g):
    if g.n_known == 0:
        return "unknown"
    if g.n_unknown == 0:
        return money(g.known, decimal.ROUND_HALF_UP)
    return ">= %s (some unknown)" % money(g.known, decimal.ROUND_DOWN)


def share_text(tokens, total):
    if total <= 0:
        return "0.0%"
    t = (tokens * 1000 + total // 2) // total   # integer tenths of a percent
    return "%d.%d%%" % (t // 10, t % 10)


def table(headers, body, left):
    """Plain text columns; the first `left` columns are left aligned, the rest right aligned."""
    cells = [headers] + body
    widths = [max(len(r[i]) for r in cells) for i in range(len(headers))]
    out = []
    for r in cells:
        out.append(" ".join((c.ljust(w) if i < left else c.rjust(w)) for i, (c, w) in enumerate(zip(r, widths))).rstrip())
    return out


def build(rows, prices, days=None, today=None):
    """Group rows for the report. Returns (groups, notes) where groups holds the three tables and the total."""
    first = None
    if days is not None:
        first = (today - datetime.timedelta(days=days - 1)).isoformat()
    models, types, sessions, total = {}, {}, {}, Group()
    undated = price_errors = 0
    assumed = False
    for r in rows:
        day = row_day(r)
        if day is None:
            undated += 1
            continue
        if first is not None and day < first:
            continue
        tokens = sum(_int(r.get(k)) for k in FIELDS)
        # The raw counts go to the price check: a corrupt or missing count must make the cost unknown there.
        # _int would turn it into 0, and a row of "zeros" costs 0 even with no price.
        usage = {k: r[k] for k in FIELDS if k in r}
        try:
            d = vl_prices.cost_detail(r.get("model"), usage, prices, day)
            usd = d["usd"]
            assumed = assumed or (usd is not None and d["cache_tier_assumed"])
        except vl_prices.PriceError:
            usd = None
            price_errors += 1
        sub = bool(r.get("agent"))
        models.setdefault((clean(r.get("model")), "subagent" if sub else "main"), Group()).add(tokens, usd)
        sessions.setdefault(clean(r.get("session")), Group()).add(tokens, usd)
        if sub:
            g = types.setdefault(clean(r.get("agent_type")), Group())
            g.add(tokens, usd)
            g.agents.add(clean(r.get("agent")))
        total.add(tokens, usd)
    return models, types, sessions, total, {"undated": undated, "price_errors": price_errors, "assumed": assumed}


def render_report(rows, prices, days=None, today=None):
    models, types, sessions, total, info = build(rows, prices, days, today)
    out = []
    if total.rows == 0:
        out.append("no rows" if not info["undated"] else "no dated rows")
    else:
        t = total.tokens

        def lines(title, headers, body, left):
            out.append(title)
            out.extend(table(headers, body, left))
            out.append("")

        lines("by model", ["model", "where", "tokens", "share", "cost"],
              [[shown(k[0]), k[1], str(g.tokens), share_text(g.tokens, t), cost_text(g)]
               for k, g in sorted(models.items())], 2)
        if types:
            lines("by subagent type", ["type", "agents", "tokens", "share", "cost"],
                  [[shown(k), str(len(g.agents)), str(g.tokens), share_text(g.tokens, t), cost_text(g)]
                   for k, g in sorted(types.items())], 1)
        top = sorted(sessions.items(), key=lambda kv: (-kv[1].tokens, kv[0]))[:TOP]
        lines("top sessions", ["session", "tokens", "share", "cost"],
              [[shown(k), str(g.tokens), share_text(g.tokens, t), cost_text(g)] for k, g in top], 1)
        out.append("total tokens %d, cost %s" % (t, cost_text(total)))
    if total.n_unknown:
        out.append("unknown cost: %d of %d rows (no price for the model or day)" % (total.n_unknown, total.rows))
    if info["price_errors"]:
        out.append("price errors: %d rows (cost left unknown)" % info["price_errors"])
    if info["assumed"]:
        out.append(ASSUMED_NOTE)
    if info["undated"]:
        out.append("undated: %d rows (no usable timestamp, left out of the tables)" % info["undated"])
    return "\n".join(out)


class OneLineParser(argparse.ArgumentParser):
    """A usage error is one line on stderr and exit 2 (argparse prints the usage block too by default)."""

    def error(self, message):
        print("vl-report: error: %s" % " ".join(message.split()), file=sys.stderr)
        raise SystemExit(2)


def main(argv=None, today=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if "--payoff" in argv:   # cost per outcome kind and untagged spend: see vl_payoff.py
        import vl_payoff
        return vl_payoff.main([a for a in argv if a != "--payoff"], today)
    ap = OneLineParser(prog="vl-report", description="Print tokens per model from the ledger.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl)")
    ap.add_argument("--session", help="only this session id")
    ap.add_argument("--days", metavar="N", help="only the last N UTC days (today included)")
    ap.add_argument("--prices", metavar="FILE", help="price table (default data/prices.json in the plugin)")
    args = ap.parse_args(argv)
    if args.days is not None:
        if not re.fullmatch(r"[0-9]{1,9}", args.days) or not 1 <= int(args.days) <= MAX_DAYS:
            ap.error("--days must be a whole number from 1 to %d" % MAX_DAYS)
        args.days = int(args.days)
    prices = None
    if args.days is not None or args.prices is not None:
        try:
            prices = vl_prices.load(args.prices or vl_prices.DEFAULT_PATH)
        except vl_prices.PriceError as e:
            print("vl-report: bad price file: %s" % " ".join(str(e).split()), file=sys.stderr)
            return 2
    try:
        rows = load_rows(args.data)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-report: cannot read %s: %s" % (os.path.join(args.data, "rows.jsonl"), e), file=sys.stderr)
        return 2
    if args.session:
        rows = [r for r in rows if r.get("session") == args.session]
    if prices is None:
        print(render(rows))
    else:
        today = today or datetime.datetime.now(datetime.timezone.utc).date()
        print(render_report(rows, prices, args.days, today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
