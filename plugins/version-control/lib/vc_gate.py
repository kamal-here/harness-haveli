"""Commit gate for rows 24, 25 and 28 (stdlib only, Python 3.9).

Purpose: before a `git commit` (or a `git add` of a secret-looking file) runs, scan what the
commit would contain. The changed paths come from D7: the index; the worktree content of
`commit <paths>`, `--only`, `--include`; tracked changes for `-a`; and paths staged earlier in
the same command chain. When the content cannot be known before the chain runs, the gate
denies and tells the caller to run `git add` and `git commit` as separate calls.

Contract:
  commit_gate(eng, repo, opts_a, path_specs, path_unknown) -> None   adds findings to `eng`
  add_filename_gate(eng, repo, scope, paths) -> None                 row 24 for `git add`
Never prints or stores a secret value: findings carry the rule id and the path only.
Scanning is bounded: at most MAX_FILES files, MAX_BYTES bytes read per file.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import os

__all__ = ["commit_gate", "add_filename_gate", "MAX_FILES", "MAX_BYTES"]

MAX_FILES = 400
MAX_BYTES = 2 * 1024 * 1024


def _scan_mod():
    from _vendor import secretscan
    return secretscan


def _max_mb(cfg):
    try:
        v = float(cfg.get("vc.maxfilemb", "5"))
        return v if v > 0 else 5.0
    except (TypeError, ValueError):
        return 5.0


def add_filename_gate(eng, paths):
    ss = _scan_mod()
    for p in paths:
        rid = ss.risky_filename(p)
        if rid:
            eng.deny("24", "a secret-looking file (%s) must not be staged" % rid)
            return


def _scan_file(eng, ss, full, rel, max_bytes_total):
    try:
        size = os.path.getsize(full)
    except OSError:
        return
    if size > max_bytes_total:
        eng.deny("25", "the file %s is over the size limit" % rel)
        return
    try:
        with open(full, "rb") as fh:
            data = fh.read(MAX_BYTES)
    except OSError:
        return
    text = data.decode("utf-8", "replace")
    found = ss.scan_text(text, rel)
    if found:
        f = found[0]
        eng.deny("25", "the commit gate found a possible secret (%s) at %s:%s" % (f.rule_id, rel, f.line))


def commit_gate(eng, repo, cfg, specs, specs_unknown, use_all, scope):
    """specs: pathspec strings from `commit <paths>/--only/--include`; use_all: `-a`."""
    ss = _scan_mod()
    st = eng.state
    top = st.toplevel(repo)
    max_bytes = int(_max_mb(cfg) * 1024 * 1024)
    chain = eng.chain
    unknown = False
    if specs_unknown or chain.add_unknown or chain.glob_unknown:
        unknown = True
    rels = []
    # 1. the index
    staged = st.staged_names(repo)
    if staged is None:
        unknown = True
        staged = []
    rels.extend(staged)
    # 2. commit <paths>
    if specs:
        ch = st.changes(repo, specs, untracked=False)
        if ch is None:
            unknown = True
        else:
            rels.extend(ch)
    # 3. -a
    if use_all:
        tc = st.tracked_changed_names(repo)
        if tc is None:
            unknown = True
        else:
            rels.extend(tc)
    # 4. staged earlier in the chain
    rk = eng.repo_key(repo)
    for key, spec in chain.staged:
        if key != rk:
            continue
        if isinstance(spec, tuple):
            ch = st.changes(repo, None, untracked=spec[1])
            if ch is None:
                unknown = True
            else:
                rels.extend(ch)
        else:
            ch = st.changes(repo, [spec], untracked=True)
            if ch is None:
                unknown = True
            else:
                rels.extend(ch)
    seen = []
    for r in rels:
        if r not in seen:
            seen.append(r)
    rels = seen
    # filenames (row 24)
    for r in rels:
        rid = ss.risky_filename(r)
        if rid:
            eng.deny("24", "a secret-looking file (%s) is part of this commit" % rid)
            return
    # files written earlier in this chain: content not knowable
    if chain.written and top:
        topn = os.path.realpath(top)
        inside = [w for w in chain.written if w == topn or w.startswith(topn + "/")]
        if inside:
            if use_all:
                unknown = True
            for key, spec in chain.staged:
                if key != rk:
                    continue
                if isinstance(spec, tuple):
                    unknown = True
                    continue
                for w in inside:
                    if w == spec or w.startswith(spec.rstrip("/") + "/") or fnmatch.fnmatchcase(w, spec):
                        unknown = True
            for sp in specs:
                absn = os.path.realpath(sp if os.path.isabs(sp) else os.path.join(scope.cwd or top, sp))
                for w in inside:
                    if w == absn or w.startswith(absn.rstrip("/") + "/") or fnmatch.fnmatchcase(w, absn):
                        unknown = True
    if top:
        for r in rels:
            full = os.path.realpath(os.path.join(top, r))
            if full in chain.written or os.path.join(top, r) in chain.written:
                unknown = True
    if unknown:
        eng.deny("25", "the commit content is not knowable before this command runs", hint="25u")
        return
    # content: worktree files
    for r in rels[:MAX_FILES]:
        if top:
            full = os.path.join(top, r)
            if os.path.isfile(full):
                _scan_file(eng, ss, full, r, max_bytes)
                if any(f.level == "deny" and f.row in ("25", "24") for f in eng.findings):
                    return
    # content: the index (added lines)
    diff = st.staged_diff(repo)
    if diff is None:
        eng.deny("25", "the staged content could not be read", hint="25u")
        return
    if diff:
        found = ss.scan_added_lines(diff)
        if found:
            f = found[0]
            eng.deny("25", "the commit gate found a possible secret (%s) at %s:%s" % (f.rule_id, f.path, f.line))
            return
    # row 28: money paths
    pats = []
    for v in cfg.all("vc.askpaths"):
        pats.extend(x for x in v.replace(",", " ").split() if x)
    if pats:
        for r in rels:
            for p in pats:
                if fnmatch.fnmatchcase(r, p) or fnmatch.fnmatchcase("/" + r, p):
                    eng.ask("28", "the commit touches a money path (%s)" % p)
                    return
