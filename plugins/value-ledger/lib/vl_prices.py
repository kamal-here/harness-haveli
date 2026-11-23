"""vl_prices: dollar cost of a ledger row from a dated price table (stdlib only, Python 3.9).

Purpose: turn token counts into USD, and say "unknown" (None) when no price applies. A missing price is never 0.

Price file (data/prices.json), USD per million tokens:
  {"currency": "USD", "tables": [{"from": "YYYY-MM-DD", "models": {"<model id>": {"input": x, "output": y,
    "cache_read": z, "cache_write_5m": a, "cache_write_1h": b}}}]}
  Tables are sorted by "from", strictly ascending (a duplicate or unsorted date is an error). Every model entry has
  exactly those five prices, each a non-negative number (not a string, bool, NaN or infinity). The shipped file has
  "tables": [] because no price is invented; the user fills it in.

cost(model, usage, prices, day) -> Decimal or None
cost_detail(model, usage, prices, day) -> {"usd": Decimal or None, "cache_tier_assumed": bool}
  cost is cost_detail(...)["usd"]. The caller (the report) picks the day, for example the date part of a row's ts.
  day is a "YYYY-MM-DD" string (ASCII digits) or a datetime.date (not a datetime). Anything else, or a date that
  does not exist, raises PriceError: a bad day is a caller bug, never a quiet "unknown".
  The table with the latest "from" on or before day applies, alone: a model missing from it is unknown, with no
  fallback to an older table. A day before the first table or an empty table list gives None.
  Model match: the exact id first; else the longest listed id P such that model starts with P + "-" (so
  "claude-sonnet-5-5-20261001" matches "claude-sonnet-5-5", but "model-ax" does not match "model-a"); else None.
  A model that is not a non-empty string is unknown (None), unless every count is 0 (see Zero tokens below).
  usage keys: input, output, cache_read, cache_write_5m, cache_write_1h, cache_creation. A key that is absent
  counts 0, but a usage with none of these keys is unknown (None). A key that is present must be a non-negative
  int (not a bool, float, string, None or negative number); otherwise the cost is unknown (None), never 0, because
  a corrupt count must not turn into a made-up dollar figure. Other keys are ignored.
  Zero tokens: when every present count is 0, the cost is Decimal(0) whatever the model or day (no price needed).
  A row with any token and no price stays unknown. The count check comes first and still applies: a usage that is
  not a dict, has none of the keys, or has a corrupt count is unknown, never 0, even when the other counts are 0.
  A bad day or an invalid price table still raises PriceError before any of this.
  Cache tier: a row with only the unsplit "cache_creation" (what vl-ingest stores) has it priced at the 5m write
  price, and cache_tier_assumed is True. That is an assumption: if some of those tokens were 1h writes, the
  cost is an undercount whenever the 1h price is above the 5m price (the usual case), and it is never an
  overcount in that case. When cache_write_5m or cache_write_1h is present, cache_creation is ignored and
  cache_tier_assumed is False.
  Arithmetic is exact decimal, whatever the size: tokens * price / 1,000,000 uses a precision wide enough that
  nothing rounds (no float arithmetic on money), so sums do not drift and 10**40 tokens do not lose digits.
  A known model with a usage of zeros costs 0.

load(path) reads and validates the file through safefs (4 MiB limit, links and non-regular files refused) and
returns the tables with Decimal prices; raises PriceError on any problem. validate(obj) does the same check on
parsed JSON. cost() on a table that is not from validate/load validates it first (floats become exact decimals).
CLI: python3 vl_prices.py [FILE] checks the file (default data/prices.json). Exit 0 valid; exit 2 for any bad
file or usage, with a one-line reason on stderr. No network access anywhere.
"""
from __future__ import annotations

import datetime
import decimal
import json
import os
import re
import sys
from decimal import Decimal

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

DEFAULT_PATH = os.path.join(os.path.dirname(LIB), "data", "prices.json")
LIMIT = 4 * 1024 * 1024
PRICE_KEYS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h")
PER = Decimal(1000000)


class PriceError(ValueError):
    """The price file is unreadable or invalid, or cost() got a bad day."""


class PriceTable(dict):
    """A validated price table: {"currency", "tables"} with Decimal prices. Only validate() makes one."""


_DATE = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")


def _date(s):
    """The ISO string s when it is an existing YYYY-MM-DD date (ASCII digits only), else None."""
    if not isinstance(s, str) or not _DATE.fullmatch(s):
        return None
    try:
        datetime.date(int(s[0:4]), int(s[5:7]), int(s[8:10]))
    except ValueError:
        return None
    return s


def _pairs(pairs):
    d = {}
    for k, v in pairs:
        if k in d:
            raise PriceError("duplicate key %r" % k)
        d[k] = v
    return d


def _num(v, where):
    if isinstance(v, bool) or not isinstance(v, (int, float, Decimal)):
        raise PriceError("%s: price must be a number" % where)
    d = Decimal(str(v)) if isinstance(v, float) else Decimal(v)
    if not d.is_finite():
        raise PriceError("%s: price must be finite" % where)
    if d < 0:
        raise PriceError("%s: price must not be negative" % where)
    return d


def validate(obj):
    """Check parsed JSON; return {"currency", "tables"} with Decimal prices. Raises PriceError."""
    if isinstance(obj, PriceTable):
        return obj
    if not isinstance(obj, dict):
        raise PriceError("price file must be a JSON object")
    if obj.get("currency") != "USD":
        raise PriceError('"currency" must be "USD"')
    tables = obj.get("tables")
    if not isinstance(tables, list):
        raise PriceError('"tables" must be a list')
    out, last = [], None
    for i, t in enumerate(tables):
        where = "tables[%d]" % i
        if not isinstance(t, dict):
            raise PriceError("%s must be an object" % where)
        f = t.get("from")
        if _date(f) is None:
            raise PriceError('%s: "from" must be a date YYYY-MM-DD' % where)
        if last is not None and f <= last:
            raise PriceError("%s: duplicate or unsorted \"from\" %s (dates must ascend)" % (where, f))
        last = f
        models = t.get("models")
        if not isinstance(models, dict):
            raise PriceError('%s: "models" must be an object' % where)
        mm = {}
        for mid, p in models.items():
            if not mid:
                raise PriceError("%s: empty model id" % where)
            w = "%s model %r" % (where, mid)
            if not isinstance(p, dict) or set(p) != set(PRICE_KEYS):
                raise PriceError("%s: needs exactly %s" % (w, ", ".join(PRICE_KEYS)))
            mm[mid] = {k: _num(p[k], "%s %s" % (w, k)) for k in PRICE_KEYS}
        out.append({"from": f, "models": mm})
    return PriceTable(currency="USD", tables=out)


def load(path=DEFAULT_PATH):
    """Read, parse and validate the price file. Raises PriceError (a link, a missing file and bad content included)."""
    path = os.path.abspath(path)
    try:
        text = safefs.read_text(os.path.dirname(path), os.path.basename(path), limit=LIMIT, errors="strict")
        obj = json.loads(text, object_pairs_hook=_pairs, parse_constant=_bad_const)
        return validate(obj)
    except (OSError, ValueError, RecursionError) as e:  # PriceError, SafeFsError and JSON errors are ValueError
        raise PriceError("%s: %s" % (path, " ".join(str(e).split())))


def _bad_const(name):
    raise PriceError("%s is not allowed" % name)


def _pick(models, model):
    if model in models:
        return models[model]
    best = None
    for pid in models:
        if model.startswith(pid + "-") and (best is None or len(pid) > len(best)):
            best = pid
    return models[best] if best is not None else None


USAGE_KEYS = ("input", "output", "cache_read", "cache_write_5m", "cache_write_1h", "cache_creation")


def _digits(n):
    return n.bit_length() * 30103 // 100000 + 1


def cost_detail(model, usage, prices, day):
    """{"usd": Decimal or None, "cache_tier_assumed": bool}. See the module docstring."""
    if isinstance(day, datetime.datetime):
        raise PriceError("day must be a YYYY-MM-DD string or a date, not a datetime")
    if isinstance(day, datetime.date):
        day = day.isoformat()
    if _date(day) is None:
        raise PriceError("day must be an existing date as YYYY-MM-DD, got %r" % (day,))
    unknown = {"usd": None, "cache_tier_assumed": False}
    prices = validate(prices)
    if not isinstance(usage, dict):
        return unknown
    n = {}
    for k in USAGE_KEYS:
        if k in usage:
            v = usage[k]
            if isinstance(v, bool) or not isinstance(v, int) or v < 0:
                return unknown  # a corrupt count is unknown, never 0
            n[k] = v
    if not n:
        return unknown
    if not any(n.values()):
        return {"usd": Decimal(0), "cache_tier_assumed": False}  # zero tokens cost nothing, whatever the model
    if not isinstance(model, str) or not model:
        return unknown
    table = None
    for t in prices["tables"]:  # ascending by "from" (validated)
        if t["from"] <= day:
            table = t
        else:
            break
    if table is None:
        return unknown
    p = _pick(table["models"], model)
    if p is None:
        return unknown
    split = "cache_write_5m" in n or "cache_write_1h" in n
    w5 = n.get("cache_write_5m", 0) if split else n.get("cache_creation", 0)
    w1 = n.get("cache_write_1h", 0)
    terms = [(n.get("input", 0), p["input"]), (n.get("output", 0), p["output"]),
             (n.get("cache_read", 0), p["cache_read"]), (w5, p["cache_write_5m"]), (w1, p["cache_write_1h"])]
    prec = max(_digits(t) for t, _ in terms) + max(len(q.as_tuple().digits) for _, q in terms) + 20
    ctx = decimal.Context(prec=prec, Emax=decimal.MAX_EMAX, Emin=decimal.MIN_EMIN,
                          traps=[decimal.Inexact, decimal.Overflow, decimal.InvalidOperation])
    try:
        total = Decimal(0)
        for t, q in terms:
            total = ctx.add(total, ctx.multiply(Decimal(t), q))
        total = ctx.divide(total, PER)
    except decimal.DecimalException as e:
        raise PriceError("cost cannot be computed exactly: %s" % type(e).__name__)
    return {"usd": total, "cache_tier_assumed": (not split) and w5 > 0}


def cost(model, usage, prices, day):
    """USD cost as Decimal, or None when the model, the day or a usage count has no valid price. See the docstring."""
    return cost_detail(model, usage, prices, day)["usd"]


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print("error: usage: vl_prices.py [FILE]", file=sys.stderr)
        return 2
    try:
        t = load(args[0] if args else DEFAULT_PATH)
    except PriceError as e:
        print("error: %s" % " ".join(str(e).split()), file=sys.stderr)
        return 2
    print("prices ok: tables=%d" % len(t["tables"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
