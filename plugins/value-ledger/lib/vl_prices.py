"""vl_prices: dollar cost of a ledger row from a dated price table (stdlib only, Python 3.9).

Purpose: turn token counts into USD, and say "unknown" (None) when no price applies. A missing price is never 0.

Price file (data/prices.json), USD per million tokens:
  {"currency": "USD", "tables": [{"from": "YYYY-MM-DD", "models": {"<model id>": {"input": x, "output": y,
    "cache_read": z, "cache_write_5m": a, "cache_write_1h": b}}}]}
  Tables are sorted by "from", strictly ascending (a duplicate or unsorted date is an error). Every model entry has
  exactly those five prices, each a non-negative number (not a string, bool, NaN or infinity). The shipped file has
  "tables": [] because no price is invented; the user fills it in.

cost(model, usage, prices, day) -> Decimal or None
  day is "YYYY-MM-DD". The table with the latest "from" on or before day applies, alone: a model missing from it is
  unknown, with no fallback to an older table. A day before the first table, an unreadable day, or an empty table
  list gives None.
  Model match: the exact id first; else the longest listed id P such that model starts with P + "-" (so
  "claude-sonnet-5-5-20261001" matches "claude-sonnet-5-5", but "model-ax" does not match "model-a"); else None.
  usage keys (missing means 0): input, output, cache_read, cache_write_5m, cache_write_1h. A row with only the
  unsplit "cache_creation" (what vl-ingest stores) has it priced at the 5m write price; when either
  cache_write_5m or cache_write_1h is present, cache_creation is ignored.
  Arithmetic is decimal: tokens * price / 1,000,000, so sums do not drift. A known model with no tokens costs 0.

load(path) reads and validates the file through safefs (links refused) and returns tables with Decimal prices;
raises PriceError on any problem. validate(obj) does the same check on parsed JSON.
CLI: python3 vl_prices.py [FILE] checks the file (default data/prices.json). Exit 0 valid, 2 invalid.
"""
from __future__ import annotations

import datetime
import json
import os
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
    """The price file is unreadable or invalid."""


def _date(s):
    if not isinstance(s, str) or len(s) != 10:
        return None
    try:
        return datetime.date(int(s[0:4]), int(s[5:7]), int(s[8:10])) if (s[4] == "-" and s[7] == "-"
                                                                          and s[:4].isdigit() and s[5:7].isdigit()
                                                                          and s[8:].isdigit()) else None
    except ValueError:
        return None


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
            w = "%s model %r" % (where, mid)
            if not isinstance(p, dict) or set(p) != set(PRICE_KEYS):
                raise PriceError("%s: needs exactly %s" % (w, ", ".join(PRICE_KEYS)))
            mm[mid] = {k: _num(p[k], "%s %s" % (w, k)) for k in PRICE_KEYS}
        out.append({"from": f, "models": mm})
    return {"currency": "USD", "tables": out}


def load(path=DEFAULT_PATH):
    """Read, parse and validate the price file. Raises PriceError (a link, a missing file and bad content included)."""
    path = os.path.abspath(path)
    try:
        text = safefs.read_text(os.path.dirname(path), os.path.basename(path), limit=LIMIT, errors="strict")
        obj = json.loads(text, object_pairs_hook=_pairs, parse_constant=_bad_const)
    except PriceError:
        raise
    except (OSError, ValueError, RecursionError) as e:  # SafeFsError and JSON errors are ValueError
        raise PriceError("%s: %s" % (path, e))
    try:
        return validate(obj)
    except PriceError as e:
        raise PriceError("%s: %s" % (path, e))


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


def _tokens(usage, key):
    v = usage.get(key, 0)
    return v if isinstance(v, int) and not isinstance(v, bool) and v > 0 else 0


def cost(model, usage, prices, day):
    """USD cost as Decimal, or None when the model or the day has no price. See the module docstring."""
    if not isinstance(model, str) or not model or _date(day) is None or not isinstance(usage, dict):
        return None
    table = None
    for t in prices.get("tables", []):  # ascending by "from" (validated)
        if t["from"] <= day:
            table = t
        else:
            break
    if table is None:
        return None
    p = _pick(table["models"], model)
    if p is None:
        return None
    w5, w1 = _tokens(usage, "cache_write_5m"), _tokens(usage, "cache_write_1h")
    if "cache_write_5m" not in usage and "cache_write_1h" not in usage:
        w5 = _tokens(usage, "cache_creation")
    total = (_tokens(usage, "input") * Decimal(p["input"]) + _tokens(usage, "output") * Decimal(p["output"])
             + _tokens(usage, "cache_read") * Decimal(p["cache_read"])
             + w5 * Decimal(p["cache_write_5m"]) + w1 * Decimal(p["cache_write_1h"]))
    return total / PER


def main(argv=None):
    args = sys.argv[1:] if argv is None else argv
    if len(args) > 1:
        print("usage: vl_prices.py [FILE]", file=sys.stderr)
        return 2
    try:
        t = load(args[0] if args else DEFAULT_PATH)
    except PriceError as e:
        print("error: %s" % e, file=sys.stderr)
        return 2
    print("prices ok: tables=%d" % len(t["tables"]))
    return 0


if __name__ == "__main__":
    sys.exit(main())
