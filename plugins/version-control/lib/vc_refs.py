"""Protected-ref logic (D1, D2) and small helpers shared by the git rules (stdlib only, Python 3.9).

Contract:
  protected_set(cfg, remote_heads) -> [casefolded pattern]       D1
  is_protected(ref, prot) -> bool                                D2 (ref may be a pattern)
  has_glob(s) -> bool
  short_branch(ref) -> name without refs/heads/
  expiry_is_recent(value) -> bool                                gc --prune / repack expiry under 2 weeks
  split_cmdline(s) -> [str] | None                               git's alias word splitting

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import re
import shlex

__all__ = ["protected_set", "is_protected", "has_glob", "short_branch", "expiry_is_recent", "split_cmdline",
           "DEFAULT_PROTECTED"]

DEFAULT_PROTECTED = ("main", "master")
_GLOB = re.compile(r"[*?\[]")


def has_glob(s):
    return bool(_GLOB.search(s))


def protected_set(cfg, remote_heads):
    out = []
    for p in DEFAULT_PROTECTED:
        out.append(p)
    for v in (cfg.all("vc.protected") if cfg is not None else []):
        for part in re.split(r"[\s,]+", v):
            if part:
                out.append(part.lower())
    for h in remote_heads or []:
        out.append(h.lower())
    seen, res = set(), []
    for p in out:
        if p not in seen:
            seen.add(p)
            res.append(p)
    return res


def short_branch(ref):
    r = ref
    if r.startswith("refs/heads/"):
        return r[len("refs/heads/"):]
    if r.startswith("heads/"):
        return r[len("heads/"):]
    return r


def _forms(p):
    return (p, "heads/" + p, "refs/heads/" + p)


def is_protected(ref, prot):
    """D2: casefolded `ref` equals p, heads/p or refs/heads/p for some p in prot, or `ref` is a
    pattern that can match one of these. Patterns in prot (globs) match the literal ref."""
    r = ref.lower().lstrip("+")
    if not r:
        return False
    for p in prot:
        for cand in _forms(p):
            if fnmatch.fnmatchcase(r, cand):
                return True
    if has_glob(r):
        for p in prot:
            if has_glob(p):
                continue
            for cand in _forms(p):
                if fnmatch.fnmatchcase(cand, r):
                    return True
    return False


_UNITS = {"second": 1, "minute": 60, "hour": 3600, "day": 86400, "week": 7 * 86400,
          "month": 30 * 86400, "year": 365 * 86400}
TWO_WEEKS = 14 * 86400


def expiry_is_recent(value):
    """True when a gc/repack expiry means 'now', 'all' or a date less than two weeks old.
    Unparseable values count as recent (strict)."""
    v = (value or "").strip().lower().replace(" ", ".")
    if v in ("now", "all", "yesterday", "today"):
        return True
    m = re.match(r"^(\d+)\.(second|minute|hour|day|week|month|year)s?\.ago$", v)
    if m:
        return int(m.group(1)) * _UNITS[m.group(2)] < TWO_WEEKS
    m = re.match(r"^(\d{4})-(\d{2})-(\d{2})", v)
    if m:
        import datetime
        try:
            d = datetime.datetime(int(m.group(1)), int(m.group(2)), int(m.group(3)))
        except ValueError:
            return True
        return (datetime.datetime.now() - d).total_seconds() < TWO_WEEKS
    m = re.match(r"^@?(\d{9,11})$", v)
    if m:
        import time
        return time.time() - int(m.group(1)) < TWO_WEEKS
    return True


def split_cmdline(s):
    try:
        return shlex.split(s, posix=True)
    except ValueError:
        return None
