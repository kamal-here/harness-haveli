"""sm-budget: estimate the always-on token cost of each plugin and compare it with its cap.

Purpose: always-on text (descriptions, agents, context rules) is paid on every
turn, so each plugin stays under a cap and the marketplace under a total.

Contract:
  estimate_plugin(plugin_dir) -> {"total": int, "items": [{"kind","name","tokens"}]}
      model-invoked skill: max(20, int((name + description + when_to_use) chars / 2.5))
      user-invoked skill: 0
      agent: int((name + description) chars / 2.0)
      (constants fitted to real /context in tests/data/context-baseline.json and
      context-after.json: every plugin within 10 percent on both; SR12 refit. A single
      per-item overhead could not fit both fixtures, so the formula is chars per token
      with a floor of 20 for skills, since /context shows no listing under about 20 tokens.)
      context rule: body chars / 4
  Each plugin's declared per-session injections (budget.json "dynamic": {plugin: tokens})
      are added to its estimate and shown in a separate "dynamic" column.
  CLI: sm-budget [--root <repo>] [--json] [--details] [--budget FILE]
      Reads data/budget.json (plugins -> cap, total). Exit 1 over any cap, over the
      total, or for a plugin without a cap. --details also runs
      `claude --plugin-dir <p> plugin details <name>` and prints its always-on number
      (skipped with a note when `claude` is missing).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import frontmatter, safefs  # noqa: E402
import sm_common  # noqa: E402

SKILL_CHARS_PER_TOKEN = 2.5  # fitted to /context
SKILL_MIN_TOKENS = 20        # /context rounds a skill row up to 20 at least
AGENT_CHARS_PER_TOKEN = 2.0  # fitted to /context


def skill_tokens(chars):
    return max(SKILL_MIN_TOKENS, int(chars / SKILL_CHARS_PER_TOKEN))


def agent_tokens(chars):
    return int(chars / AGENT_CHARS_PER_TOKEN)


__all__ = ["estimate_plugin", "main"]


def _parse(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return frontmatter.parse(fh.read())
    except (OSError, UnicodeDecodeError, frontmatter.FrontmatterError):
        return None, None


def estimate_plugin(plugin_dir):
    items = []
    sdir = os.path.join(plugin_dir, "skills")
    if os.path.isdir(sdir):
        for name in sorted(os.listdir(sdir)):
            meta, _ = _parse(os.path.join(sdir, name, "SKILL.md"))
            if not meta:
                continue
            if meta.get("disable-model-invocation") is True:
                items.append({"kind": "skill-U", "name": name, "tokens": 0})
                continue
            text = "".join(str(meta.get(k) or "") for k in ("name", "description", "when_to_use"))
            items.append({"kind": "skill-M", "name": name, "tokens": skill_tokens(len(text))})
    adir = os.path.join(plugin_dir, "agents")
    if os.path.isdir(adir):
        for fname in sorted(os.listdir(adir)):
            if not fname.endswith(".md") or fname.lower() == "readme.md":
                continue
            meta, _ = _parse(os.path.join(adir, fname))
            if not meta:
                continue
            text = "".join(str(meta.get(k) or "") for k in ("name", "description"))
            items.append({"kind": "agent", "name": fname[:-3], "tokens": agent_tokens(len(text))})
    rdir = os.path.join(plugin_dir, "rules")
    if os.path.isdir(rdir):
        for fname in sorted(os.listdir(rdir)):
            if not fname.endswith(".md") or fname.lower() == "readme.md":
                continue
            meta, body = _parse(os.path.join(rdir, fname))
            if meta and meta.get("kind") == "context" and meta.get("enabled", True) is not False:
                items.append({"kind": "context-rule", "name": fname[:-3], "tokens": len((body or "").strip()) // 4})
    return {"total": sum(i["tokens"] for i in items), "items": items}


def _find_root(start):
    d = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(d, ".claude-plugin", "marketplace.json")):
            return d
        parent = os.path.dirname(d)
        if parent == d:
            return None
        d = parent


def _plugin_dirs(root):
    found = sm_common.marketplace_plugins(root)
    if found:
        return [(n or os.path.basename(p), p) for n, p in found if os.path.isdir(p)]
    pdir = os.path.join(root, "plugins")
    return [(n, os.path.join(pdir, n)) for n in sorted(os.listdir(pdir))
            if os.path.isfile(os.path.join(pdir, n, ".claude-plugin", "plugin.json"))] if os.path.isdir(pdir) else []


def _claude_always_on(name, pdir):
    exe = safefs.safe_which("claude", plugin_root=pdir)  # never a claude from inside the project
    if not exe:
        return None, "claude not found; skipped"
    try:
        proc = subprocess.run([exe, "--plugin-dir", pdir, "plugin", "details", name],
                              capture_output=True, text=True, timeout=90)
    except (OSError, subprocess.SubprocessError) as exc:
        return None, "claude plugin details failed: %s" % type(exc).__name__
    m = re.search(r"Always-on:\s*~?(\d+)", proc.stdout)
    if not m:
        return None, "claude plugin details gave no Always-on line (exit %d)" % proc.returncode
    return int(m.group(1)), None


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-budget", description="Estimate always-on token cost per plugin")
    ap.add_argument("--root", help="marketplace repo root (default: nearest ancestor of the cwd)")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--details", action="store_true", help="per-item rows and the `claude plugin details` number")
    ap.add_argument("--budget", help="budget.json to use (default: data/budget.json of this plugin)")
    a = ap.parse_args(argv)
    root = os.path.abspath(a.root) if a.root else _find_root(os.getcwd())
    if not root or not os.path.isdir(root):
        print("sm-budget: no marketplace root found; pass --root <repo>", file=sys.stderr)
        return 2
    budget, err = sm_common.read_json(a.budget or os.path.join(sm_common.OWN_PLUGIN, "data", "budget.json"))
    if err or not isinstance(budget, dict):
        print("sm-budget: cannot read budget.json: %s" % err, file=sys.stderr)
        return 2
    caps = budget.get("plugins", {})
    dyn = budget.get("dynamic", {}) if isinstance(budget.get("dynamic"), dict) else {}
    rows, failed = [], False
    for name, pdir in _plugin_dirs(root):
        est = estimate_plugin(pdir)
        cap = caps.get(name)
        d = dyn.get(name, 0)
        d = d if isinstance(d, int) and not isinstance(d, bool) and d > 0 else 0
        total_est = est["total"] + d
        status = "ok"
        if cap is None:
            status, failed = "NO CAP", True
        elif total_est > cap:
            status, failed = "OVER", True
        row = {"plugin": name, "estimate": total_est, "static": est["total"], "dynamic": d, "cap": cap,
               "status": status, "items": est["items"]}
        if a.details:
            n, note = _claude_always_on(name, pdir)
            row["claude_details"] = n
            row["claude_details_note"] = note
        rows.append(row)
    total, total_cap = sum(r["estimate"] for r in rows), budget.get("total")
    if total_cap is not None and total > total_cap:
        failed = True
    if a.json:
        print(json.dumps({"plugins": rows, "total": total, "total_cap": total_cap, "ok": not failed}, indent=2))
    else:
        print("%-18s %8s %8s %6s  %s" % ("plugin", "estimate", "dynamic", "cap", "status"))
        for r in rows:
            print("%-18s %8d %8d %6s  %s" % (r["plugin"], r["estimate"], r["dynamic"],
                                             r["cap"] if r["cap"] is not None else "-", r["status"]))
            if a.details:
                for i in r["items"]:
                    print("    %-12s %-28s %5d" % (i["kind"], i["name"], i["tokens"]))
                if r.get("claude_details") is not None:
                    print("    reference only (counts user-invoked skills, leaves out rules and hooks): claude plugin details always-on ~%d tok; estimate above: %d" % (r["claude_details"], r["estimate"]))
                else:
                    print("    claude plugin details: %s" % r.get("claude_details_note"))
        print("%-18s %8d %8d %6s  %s" % ("total", total, sum(r["dynamic"] for r in rows), total_cap if total_cap is not None else "-",
                                     "OVER" if total_cap is not None and total > total_cap else "ok"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
