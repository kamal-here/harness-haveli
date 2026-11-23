"""vl-report --payoff: cost per outcome kind, untagged spend and the top untagged sessions (stdlib only, Python 3.9).

Purpose: set the cost of sessions beside what the user recorded for them with vl-outcome. Nothing here computes
or invents a value: no "saved", "ROI" or "return" figure, no counterfactual, no estimate divided by cost, no
estimate converted to money. A recorded estimate is printed as entered (exact sum, unit, confidence).

Contract:
  vl-report --payoff --data DIR [--days N] [--prices FILE]
    Reads DIR/rows.jsonl (vl_ingest.load_rows) and DIR/outcomes.jsonl (vl_outcomes.iter_outcomes, streaming). Cost,
    tokens, names, the UTC --days window, "undated" rows and the unknown-cost rules are those of vl-report (the
    aggregation is vl_report.build, so a payoff table and the report agree on cost for the same rows). A
    session's cost includes its subagent rows. --prices defaults to data/prices.json in the plugin.
    Tables:
      1. cost per outcome kind (revenue, time-saved, reach, quality, none, in that fixed order): the sessions
         carrying that kind, their tokens and cost, then the recorded estimates summed per (kind, unit,
         confidence), never across different units. A session with several outcomes is counted ONCE for the cost
         of each kind it carries (so the same session can appear under two kinds, and the kind rows do not add up
         to the total); a session that carries the same kind twice is still counted once for that kind.
         The estimates of such outcomes are all summed (they are separate entries by the user).
      2. untagged spend: sessions with no outcome of any kind (kind none counts as tagged: the user judged the
         session), their share of all tokens and of the known cost, in integer tenths of a percent.
      3. top untagged sessions by known cost, then tokens, then name (so a session whose cost is unknown is
         ordered by tokens), at most 10: session, tokens, cost.
    --days N applies to rows by their UTC day and to outcomes by their own ts (outcomes carry one); an outcome
    with no usable ts is counted and left out when --days is given. An outcome for a session with no rows in the
    window is not an error: it is counted on one `no rows` line and its estimate is left out of table 1.
    Lines only when they apply: no outcomes at all (one line, all spend is untagged), corrupt outcome lines skipped
    and counted, estimates that are not a plain decimal (left out and counted), unknown cost, undated rows.
    Notes written by the user are never printed. Names are cleaned and cut like the report.
Exit codes: 0 ok, 2 usage error, a bad price file, or a ledger that cannot be read (one stderr line).
"""
from __future__ import annotations

import datetime
import os
import re
import sys
from decimal import Decimal

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402
import vl_outcomes  # noqa: E402
import vl_prices  # noqa: E402
import vl_report  # noqa: E402
from vl_ingest import load_rows  # noqa: E402
from vl_report import Group, clean, cost_text, exact_sum, shown, share_text, table  # noqa: E402

KINDS = vl_outcomes.KINDS
TOP = vl_report.TOP
_ESTIMATE = re.compile(r"[0-9]{1,12}(?:\.[0-9]{1,6})?")


def _scaled(d, exp):
    """d as an integer count of 10**exp units (exp <= d's exponent)."""
    sign, digits, e = d.as_tuple()
    n = int("".join(map(str, digits)) or "0") * 10 ** (e - exp)
    return -n if sign else n


def known_share(part, whole):
    """Share of known cost in integer tenths of a percent; '' when nothing is priced."""
    if whole <= 0:
        return ""
    exp = min(part.as_tuple().exponent, whole.as_tuple().exponent)
    return share_text(_scaled(part, exp), _scaled(whole, exp))


def merge(groups):
    """One Group with the exact sum of the given groups (cost stays exact; unknown rows stay counted)."""
    g = Group()
    for x in groups:
        g.tokens += x.tokens
        g.rows += x.rows
        g.n_known += x.n_known
        g.n_unknown += x.n_unknown
        g.known = exact_sum(g.known, x.known)
    return g


def read_outcomes(data, days, first):
    """-> (by_session, info). by_session maps session -> list of (kind, estimate Decimal or None, unit, confidence).
    Lines skipped by the reader, outcomes with no usable ts under --days and estimates that are not a plain
    decimal are counted in info; outcomes before the window are dropped."""
    counts = {}
    by_session = {}
    info = {"skipped": 0, "undated": 0, "bad_estimate": 0, "total": 0}
    for o in vl_outcomes.iter_outcomes(data, counts):
        if days is not None:
            day = vl_report.row_day({"ts": o.get("ts")})
            if day is None:
                info["undated"] += 1
                continue
            if day < first:
                continue
        est = o.get("estimate")
        d = None
        if o["kind"] != "none" and est is not None:
            s = est.strip()
            if _ESTIMATE.fullmatch(s):
                d = Decimal(s)
            else:
                info["bad_estimate"] += 1
        info["total"] += 1
        by_session.setdefault(o["session"], []).append(
            (o["kind"], d, clean(o.get("unit")) if d is not None else None,
             clean(o.get("confidence")) if d is not None else None))
    info["skipped"] = counts["skipped"]
    return by_session, info


def kind_groups(sessions, by_session):
    """-> (kind_sessions, estimates, tagged): per kind the session Groups carrying it (once each), the recorded
    estimates as {(kind, unit, confidence): [exact sum, count]}, and the set of tagged sessions in the window."""
    kind_sessions = {k: [] for k in KINDS}
    estimates = {}
    tagged = set()
    for sid, outs in by_session.items():
        if sid not in sessions:
            continue
        tagged.add(sid)
        seen = set()
        for kind, d, unit, conf in outs:
            if kind not in seen:
                seen.add(kind)
                kind_sessions[kind].append(sessions[sid])
            if d is not None:
                e = estimates.setdefault((kind, unit, conf), [Decimal(0), 0])
                e[0] = exact_sum(e[0], d)
                e[1] += 1
    return kind_sessions, estimates, tagged


def render_payoff(rows, by_session, oinfo, prices, days=None, today=None):
    _, _, sessions, total, info = vl_report.build(rows, prices, days, today)
    out = []
    if total.rows == 0:
        out.append("no rows" if not info["undated"] else "no dated rows")
    else:
        kind_sessions, estimates, tagged = kind_groups(sessions, by_session)
        if not tagged and oinfo["total"] == 0:
            out.append("no outcomes recorded%s: all spend is untagged (tag a session with /value-ledger:log)"
                       % (" in this window" if days is not None else ""))
        body = []
        for kind in KINDS:
            gs = kind_sessions[kind]
            if not gs:
                continue
            g = merge(gs)
            ests = sorted((k[1], k[2]) for k in estimates if k[0] == kind)
            first = [kind, str(len(gs)), str(g.tokens), cost_text(g)]
            if not ests:
                body.append(first + ["-", "-", "-", "-"])
            for i, (unit, conf) in enumerate(ests):
                tot, n = estimates[(kind, unit, conf)]
                body.append((first if i == 0 else ["", "", "", ""]) + [format(tot, "f"), shown(unit), shown(conf),
                                                                       str(n)])
        if body:
            out.append("cost per outcome kind (a session counts once per kind it carries; "
                       "estimates are as you recorded them, never added across units)")
            out.extend(table(["kind", "sessions", "tokens", "cost", "estimate", "unit", "confidence",
                              "outcomes"], body, 1))
            out.append("")
        untagged = {k: g for k, g in sessions.items() if k not in tagged}
        if untagged:
            ug = merge(untagged.values())
            kshare = known_share(ug.known, total.known) if ug.n_known else ""
            out.append("untagged spend: %d of %d sessions, %d of %d tokens (%s), cost %s of %s%s" % (
                len(untagged), len(sessions), ug.tokens, total.tokens, share_text(ug.tokens, total.tokens),
                cost_text(ug), cost_text(total), " (%s of known cost)" % kshare if kshare else ""))
            out.append("")
            top = sorted(untagged.items(), key=lambda kv: (-kv[1].known, -kv[1].tokens, kv[0]))[:TOP]
            out.append("top untagged sessions")
            out.extend(table(["session", "tokens", "cost"],
                             [[shown(k), str(g.tokens), cost_text(g)] for k, g in top], 1))
        else:
            out.append("untagged spend: none, every session has an outcome")
        out.append("")
        out.append("total tokens %d, cost %s" % (total.tokens, cost_text(total)))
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
    return "\n".join(out).strip("\n")


def main(argv=None, today=None):
    ap = vl_report.OneLineParser(prog="vl-report", description="Cost per outcome kind and untagged spend.")
    ap.add_argument("--data", required=True, help="data folder (rows.jsonl, outcomes.jsonl)")
    ap.add_argument("--days", metavar="N", help="only the last N UTC days (today included)")
    ap.add_argument("--prices", metavar="FILE", help="price table (default data/prices.json in the plugin)")
    args = ap.parse_args(argv)
    days = None
    if args.days is not None:
        if not re.fullmatch(r"[0-9]{1,9}", args.days) or not 1 <= int(args.days) <= vl_report.MAX_DAYS:
            ap.error("--days must be a whole number from 1 to %d" % vl_report.MAX_DAYS)
        days = int(args.days)
    try:
        prices = vl_prices.load(args.prices or vl_prices.DEFAULT_PATH)
    except vl_prices.PriceError as e:
        print("vl-report: bad price file: %s" % " ".join(str(e).split()), file=sys.stderr)
        return 2
    today = today or datetime.datetime.now(datetime.timezone.utc).date()
    first = (today - datetime.timedelta(days=days - 1)).isoformat() if days is not None else None
    try:
        rows = load_rows(args.data)
    except (OSError, safefs.SafeFsError) as e:
        print("vl-report: cannot read %s: %s" % (os.path.join(args.data, "rows.jsonl"), e), file=sys.stderr)
        return 2
    try:
        by_session, oinfo = read_outcomes(args.data, days, first)
    except (OSError, safefs.SafeFsError, vl_outcomes.Refused) as e:
        print("vl-report: cannot read %s: %s" % (vl_outcomes.FILE, e), file=sys.stderr)
        return 2
    print(render_payoff(rows, by_session, oinfo, prices, days, today))
    return 0


if __name__ == "__main__":
    sys.exit(main())
