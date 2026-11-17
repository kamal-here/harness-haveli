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
Scanning is bounded: at most MAX_FILES files and MAX_BYTES bytes per file are read. A commit that reads
worktree files (`commit -a`, `commit <paths>`, paths added earlier in the chain) and goes over either bound is
denied as "too large to scan; stage and commit in smaller parts" (hint 25s), never passed unscanned (audit
P2-3). A plain staged commit keeps its complete scan of the staged diff, so it has no such limit.

gitleaks (user choice R5.4): when `gitleaks` is on PATH and the index has changes, the gate runs
`gitleaks git --staged --redact --no-banner --exit-code 3` (with a JSON report on stdout) in the
repo top level. Exit 3 is a finding: deny with `file:line rule`, never a value. A timeout or any
other exit falls back to the regex scan and the reason says so. Its time comes out of the state's
6 s budget (settings key `gitleaks_timeout` caps it; GITLEAKS_RESERVE seconds stay for the
fallback). The regex scan always runs as well, because a repo's own `.gitleaks.toml` or
`.gitleaksignore` can allow-list findings: a clean gitleaks run never hides a regex finding.
The hook runs outside the sandbox, so a `gitleaks` found inside the repo or the session dir (a PATH
entry such as `<repo>/.venv/bin` that a sandboxed command can write) is never run: the regex scan is used.
It starts with the locked-down environment of lib/vc_exec.py (trusted PATH, so the git it starts is not a planted
one; no system config, empty attribute source, filter drivers of the repo emptied).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import os
import re

import vc_exec

__all__ = ["commit_gate", "add_filename_gate", "MAX_FILES", "MAX_BYTES", "GITLEAKS_TIMEOUT", "GITLEAKS_RESERVE"]

MAX_FILES = 400
MAX_BYTES = 2 * 1024 * 1024
GITLEAKS_TIMEOUT = 3.0      # seconds, at most
GITLEAKS_RESERVE = 1.0      # seconds of the budget kept for the regex fallback
GITLEAKS_ARGV = ["git", "--staged", "--redact", "--no-banner", "--exit-code", "3", "--report-format", "json",
                 "--report-path", "-"]


def _scan_mod():
    from _vendor import secretscan
    return secretscan


def _max_mb(cfg):
    try:
        v = float(cfg.get("vc.maxfilemb", "5"))
        return v if v > 0 else 5.0
    except (TypeError, ValueError):
        return 5.0


def _safe(text, limit):
    return re.sub(r"[^A-Za-z0-9._/@:+=~,-]", "?", str(text))[:limit]


def _findings_from_report(raw):
    """[(rule, file, line)] from gitleaks' JSON report; never reads the Secret or Match fields."""
    import json
    try:
        data = json.loads(raw.decode("utf-8", "replace"))
    except ValueError:
        return []
    out = []
    for e in data if isinstance(data, list) else []:
        if not isinstance(e, dict):
            continue
        line = e.get("StartLine")
        out.append((_safe(e.get("RuleID", "rule"), 40), _safe(e.get("File", "file"), 80),
                    line if isinstance(line, int) and not isinstance(line, bool) else "?"))
    return out


def _run_gitleaks(eng, top, repo=None):
    """('off', None) | ('clean', None) | ('found', [(rule, file, line)]) | ('fallback', why)."""
    exe, refused = vc_exec.resolve("gitleaks", (top, eng.root_cwd))
    if exe is None:
        if refused:
            return "fallback", "a gitleaks inside the project was not run"
        return "off", None
    import time
    st = eng.state
    try:
        cap = float(eng.settings.get("gitleaks_timeout", GITLEAKS_TIMEOUT))
    except (TypeError, ValueError):
        cap = GITLEAKS_TIMEOUT
    limit = min(cap, st.budget_left() - GITLEAKS_RESERVE)
    if limit < 0.2:
        return "fallback", "gitleaks was skipped because the time budget is spent"
    lock = st.neutral_config(repo, True) if repo is not None else ([], None)
    if lock is None:
        return "fallback", "the repo config could not be read, so gitleaks was not run"
    env = vc_exec.tool_env((top, eng.root_cwd), lock[0], lock[1])
    t0 = time.time()
    status, rc, out = vc_exec.run_tool(exe, GITLEAKS_ARGV, top, env, limit)
    st.spend(time.time() - t0)
    if status == "error":
        return "fallback", "gitleaks failed to start"
    if status == "timeout":
        return "fallback", "gitleaks timed out"
    if rc == 0:
        return "clean", None
    if rc == 3:
        return "found", _findings_from_report(out or b"")
    return "fallback", "gitleaks failed (exit %s)" % rc


def add_filename_gate(eng, paths):
    ss = _scan_mod()
    for p in paths:
        rid = ss.risky_filename(p)
        if rid:
            eng.deny("24", "a secret-looking file (%s) must not be staged" % rid)
            return


def _too_large(eng, what):
    eng.deny("25", what, hint="25s")


def _scan_file(eng, ss, full, rel, max_bytes_total, note="", worktree=False):
    """`worktree`: these bytes are what the commit takes (`-a`, `<paths>`); nothing else scans them, so a file the
    scan cannot read whole is denied. A file that is only staged is covered by the staged diff as well."""
    try:
        size = os.path.getsize(full)
    except OSError:
        return
    if size > max_bytes_total:
        eng.deny("25", "the file %s is over the size limit" % rel)
        return
    try:
        with open(full, "rb") as fh:
            data = fh.read(MAX_BYTES + 1)
    except OSError:
        return
    if len(data) > MAX_BYTES:
        if worktree:
            _too_large(eng, "the file %s is over %d MiB" % (rel, MAX_BYTES // (1024 * 1024)))
            return
        data = data[:MAX_BYTES]
    text = data.decode("utf-8", "replace")
    found = ss.scan_text(text, rel)
    if found:
        f = found[0]
        eng.deny("25", "the commit gate found a possible secret (%s) at %s:%s%s" % (f.rule_id, rel, f.line, note))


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
    wt = []          # paths whose worktree bytes the commit takes: nothing but this gate scans those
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
            wt.extend(ch)
    # 3. -a
    if use_all:
        tc = st.tracked_changed_names(repo)
        if tc is None:
            unknown = True
        else:
            rels.extend(tc)
            wt.extend(tc)
    # 4. staged earlier in the chain
    rk = eng.repo_key(repo)
    for key, spec in chain.staged:
        if key != rk:
            continue
        if isinstance(spec, tuple):
            ch = st.changes(repo, None, untracked=spec[1])
        else:
            ch = st.changes(repo, [spec], untracked=True)
        if ch is None:
            unknown = True
        else:
            rels.extend(ch)
            wt.extend(ch)
    seen = []
    for r in rels:
        if r not in seen:
            seen.append(r)
    rels = seen
    wt = set(wt)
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
    if len(wt) > MAX_FILES:
        _too_large(eng, "this commit takes more than %d files from the worktree" % MAX_FILES)
        return
    # gitleaks on the index, when it is installed
    note = ""
    if top and staged:
        status, detail = _run_gitleaks(eng, top, repo)
        if status == "found":
            if detail:
                rule, fpath, line = detail[0]
                more = " (+%d more)" % (len(detail) - 1) if len(detail) > 1 else ""
                eng.deny("25", "gitleaks found a possible secret (%s) at %s:%s%s" % (rule, fpath, line, more))
            else:
                eng.deny("25", "gitleaks found a possible secret in the staged changes")
            return
        if status == "fallback":
            note = " (%s, so the built-in scan was used)" % detail
    # content: worktree files (every file the commit takes from the worktree, then staged ones up to MAX_FILES)
    for r in [x for x in rels if x in wt] + [x for x in rels if x not in wt][:MAX_FILES]:
        if top:
            full = os.path.join(top, r)
            if os.path.isfile(full):
                _scan_file(eng, ss, full, r, max_bytes, note, worktree=r in wt)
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
            eng.deny("25", "the commit gate found a possible secret (%s) at %s:%s%s" % (f.rule_id, f.path, f.line, note))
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
