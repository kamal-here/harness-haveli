"""vl-report: print tokens, share of tokens and cost from the ledger (stdlib only, Python 3.9).

Purpose: show where usage goes, by model (main session vs subagents), by subagent type and by session.

Contract:
  vl-report --data DIR [--session ID] [--days N] [--prices FILE]
    Reads DIR/rows.jsonl (written by vl-ingest). With neither --days nor --prices it prints the V1 table: one line
    per model with input, output, cache_read, cache_creation and a total line. With --days or --prices it prints
    the report: tables by model (main session vs subagents), by subagent type and the top 10 sessions, each with
    tokens, share of all tokens (the Pro-limit view) and cost, then a total line.
    --days N keeps the rows of the last N UTC days: today and the N-1 days before it (N >= 1). A row whose
    timestamp is missing or is not a YYYY-MM-DD date is counted, listed as "undated" and left out of the tables.
    --prices FILE (default data/prices.json in the plugin) is read with vl_prices.load; a bad file exits 2 with one
    line. Cost per row is vl_prices.cost_detail at the row's UTC day. A model or day with no price makes that
    row's cost unknown (never 0, never a guess); a PriceError for a row does the same and is counted. A group
    whose rows are all unknown prints "unknown"; with some unknown it prints ">= $X (some unknown)". When a
    cost was priced from an unsplit cache write (cache_tier_assumed) one line says it may be an undercount.
    Money is Decimal; no float is used. No savings or counterfactual figure is ever printed.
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


DAY = re.compile(r"([0-9]{4}-[0-9]{2}-[0-9]{2})(?:[T ]|$)")
TOP = 10
CENT = Decimal("0.0001")
ASSUMED_NOTE = ("note: cost of unsplit cache writes is priced at the 5m write price, "
                "so it may be an undercount if some were 1h writes")


def row_day(r):
    """The UTC day (YYYY-MM-DD) of a row's timestamp, or None when it is missing or not a date."""
    ts = r.get("ts")
    m = DAY.match(ts) if isinstance(ts, str) else None
    if not m:
        return None
    try:
        datetime.date(int(m.group(1)[0:4]), int(m.group(1)[5:7]), int(m.group(1)[8:10]))
    except ValueError:
        return None
    return m.group(1)


def clean(v):
    """A name safe to print: one line, printable, no spaces."""
    s = v if isinstance(v, str) and v else "unknown"
    return "".join(c if c.isprintable() and not c.isspace() else "_" for c in s)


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
            self.known += usd
            self.n_known += 1


def money(d, rounding):
    with decimal.localcontext() as ctx:
        ctx.prec = len(d.as_tuple().digits) + 10
        return "$" + format(d.quantize(CENT, rounding=rounding), "f")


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
        usage = {k: _int(r.get(k)) for k in FIELDS}
        tokens = sum(usage.values())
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
              [[k[0], k[1], str(g.tokens), share_text(g.tokens, t), cost_text(g)]
               for k, g in sorted(models.items())], 2)
        if types:
            lines("by subagent type", ["type", "agents", "tokens", "share", "cost"],
                  [[k, str(len(g.agents)), str(g.tokens), share_text(g.tokens, t), cost_text(g)]
                   for k, g in sorted(types.items())], 1)
        top = sorted(sessions.items(), key=lambda kv: (-kv[1].tokens, kv[0]))[:TOP]
        lines("top sessions", ["session", "tokens", "share", "cost"],
              [[k, str(g.tokens), share_text(g.tokens, t), cost_text(g)] for k, g in top], 1)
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


def main(argv=None, today=None):
    ap = argparse.ArgumentParser(prog="vl-report", description="Print tokens per model from the ledger.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl)")
    ap.add_argument("--session", help="only this session id")
    ap.add_argument("--days", type=int, metavar="N", help="only the last N UTC days (today included)")
    ap.add_argument("--prices", metavar="FILE", help="price table (default data/prices.json in the plugin)")
    args = ap.parse_args(argv)
    if args.days is not None and args.days < 1:
        ap.error("--days must be 1 or more")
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
