"""sm-validate: check a plugin (or a marketplace of plugins) against the harness rules.

Purpose: every skill, agent, hook and rule of value-harness passes the same
gate before it is merged. Codes are stable; tests and docs cite them.

Contract:
  validate_plugin(plugin_dir, routing=None, market_file=None) -> [Issue]
  validate_marketplace(root) -> [Issue]
  CLI: sm-validate <dir>... [--json]   exit 1 on any error.
      A dir with .claude-plugin/plugin.json is a plugin; a dir with
      .claude-plugin/marketplace.json is a marketplace (every listed plugin is checked).
Codes (error unless noted):
  SV001 plugin.json missing or unparseable   SV002 marketplace entry missing or name differs
  SV003 version differs from marketplace     SV004 license missing
  SV005 README.md missing                    SV006 manifest name missing or malformed
  SV101-SV107, SV109-SV112  skill rules SK001-SK007, SK009-SK012 (from skillcheck)
  SV120 `!` line does not end `|| true`     SV121 model-invoked description > 250 chars
  SV122 (warn) description does not start with its trigger
  SV301 agent frontmatter bad    SV302 model/effort missing or invalid
  SV303 model/effort match no routing tier   SV304 hooks/mcpServers/permissionMode key
  SV305 agent not read-only where required   SV306 Opus agent in the background
  SV401 hooks.json shape bad     SV402 unknown hook event
  SV403 hook command relies on PATH   SV404 hook handler has no timeout
  SV405 hook script missing      SV406 python script does not compile
  SV407 hook script has no test  SV408 guard handler not fail-closed or missing
  SV409 data/guards.json unreadable
  SV501 guard rule load error    SV502 guard rule self-test failed
  SV503 context rule or rule kind bad
  SV601 brief-lint error in a brief or example   SV602 adapted-from without a CREDITS row
  SV603 telemetry in code        SV604 vendored module hash mismatch
  SV605 network code in lib/hooks/checks (line marker `# net: allowed <reason>` exempts it)
  SV701 routing.json bad

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import shlex
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import brieflint, doclint, frontmatter, ruleengine, skillcheck  # noqa: E402
import sm_common  # noqa: E402
from sm_common import Issue  # noqa: E402

__all__ = ["validate_plugin", "validate_marketplace", "main"]

SKILL_CODE = {"SK001": "SV101", "SK002": "SV102", "SK003": "SV103", "SK004": "SV104", "SK005": "SV105",
              "SK006": "SV106", "SK007": "SV107", "SK008": "SV121", "SK009": "SV109", "SK010": "SV110",
              "SK011": "SV111", "SK012": "SV112"}
HOOK_EVENTS = {
    "SessionStart", "SessionEnd", "UserPromptSubmit", "UserPromptExpansion", "PreToolUse", "PostToolUse",
    "PostToolUseFailure", "PermissionRequest", "PermissionDenied", "Notification", "SubagentStart",
    "SubagentStop", "Stop", "StopFailure", "TeammateIdle", "TaskCreated", "TaskCompleted", "PreCompact",
    "PostCompact", "PreModelSwitch", "InstructionsLoaded", "ConfigChange", "CwdChanged", "FileChanged",
    "WorktreeCreate", "WorktreeRemove", "Elicitation", "ElicitationResult", "Setup",
}
WRITE_TOOLS = {"Edit", "Write", "NotebookEdit", "MultiEdit"}
EFFORTS = ("low", "medium", "high", "xhigh", "max")
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
ROOT_VAR = "${CLAUDE_PLUGIN_ROOT}/"
MAX_CONTEXT_RULE_CHARS = 240  # 60 tokens at 4 chars per token

_INLINE_BANG = re.compile(r"(?<![^\s])!`([^`]*)`")
_FENCE = re.compile(r"^\s*```(.*)$")
_ADOPT = re.compile("adapted" + "-from:" + r"[ \t]*([^\n]+)")
_NET = [  # net: allowed pattern definitions
    re.compile(r"\burllib\.request\b"),  # net: allowed pattern definition
    re.compile(r"\bhttp\.client\b"),  # net: allowed pattern definition
    re.compile(r"\bsocket\."),  # net: allowed pattern definition
    re.compile(r"(\bimport requests\b|\bfrom requests\b|\brequests\.[a-z]+\()"),  # net: allowed pattern definition
    re.compile(r"\bcurl "),  # net: allowed pattern definition
    re.compile(r"\bwget "),  # net: allowed pattern definition
]
_TELEMETRY = re.compile(  # telemetry: allowed pattern definition
    r"\b(posthog|mixpanel|sentry_sdk|amplitude|segment\.io|google-analytics|datadog|statsig)\b|"  # telemetry: allowed
    r"\b(send_analytics|track_event)\b", re.I)  # telemetry: allowed
_CODE_EXT = (".py", ".sh", ".js", ".ps1")
_SKIP_DIRS = {".git", "__pycache__", "node_modules", "_vendor", "tests", "results"}


# ---------------------------------------------------------------- helpers
def _read(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except (OSError, UnicodeDecodeError):
        return None


def _walk(root, skip=_SKIP_DIRS):
    for base, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in skip)
        for f in sorted(files):
            yield os.path.join(base, f)


def _tools(value):
    if isinstance(value, list):
        return {str(v).strip() for v in value if str(v).strip()}
    if isinstance(value, str):
        return {t.strip() for t in re.split(r"[,\s]+", value) if t.strip()}
    return set()


def _norm_model(model):
    m = str(model or "").lower()
    for fam in ("opus", "sonnet", "haiku"):
        if fam in m:
            return fam
    return m


class _Ctx(object):
    def __init__(self, plugin_dir):
        self.dir = os.path.abspath(plugin_dir)
        self.issues = []

    def add(self, code, level, path, line, msg):
        rel = os.path.relpath(path, self.dir) if path and os.path.isabs(path) else (path or "")
        self.issues.append(Issue(code, level, rel, line or 0, msg))

    def err(self, code, path, msg, line=0):
        self.add(code, "error", path, line, msg)

    def warn(self, code, path, msg, line=0):
        self.add(code, "warn", path, line, msg)


# ---------------------------------------------------------------- manifest
def _check_manifest(c, market_file):
    mpath = os.path.join(c.dir, ".claude-plugin", "plugin.json")
    manifest, err = sm_common.read_json(mpath)
    if err or not isinstance(manifest, dict):
        c.err("SV001", mpath, "plugin.json is missing or unparseable: %s" % (err or "not an object"))
        return None
    name = manifest.get("name")
    if not isinstance(name, str) or not NAME_RX.match(name):
        c.err("SV006", mpath, "plugin.json name is missing or not lowercase-hyphen: %r" % (name,))
    if not manifest.get("license"):
        c.err("SV004", mpath, 'plugin.json has no "license"')
    if not os.path.isfile(os.path.join(c.dir, "README.md")):
        c.err("SV005", c.dir, "README.md is missing")
    if market_file:
        mk, merr = sm_common.read_json(market_file)
        if merr or not isinstance(mk, dict):
            c.err("SV002", market_file, "marketplace.json unreadable: %s" % (merr or "not an object"))
        else:
            mroot = os.path.dirname(os.path.dirname(market_file))
            entry = None
            for e in mk.get("plugins", []) or []:
                if isinstance(e, dict) and isinstance(e.get("source"), str):
                    if os.path.normpath(os.path.join(mroot, e["source"])) == os.path.normpath(c.dir):
                        entry = e
                        break
            if entry is None:
                c.err("SV002", market_file, "plugin '%s' has no marketplace entry with source pointing at it" % name)
            else:
                if entry.get("name") != name:
                    c.err("SV002", market_file, "marketplace entry name %r differs from plugin.json name %r"
                          % (entry.get("name"), name))
                ev, pv = entry.get("version"), manifest.get("version")
                if ev is not None and pv is not None and ev != pv:
                    c.err("SV003", market_file, "marketplace version %r differs from plugin.json version %r" % (ev, pv))
    return manifest


# ---------------------------------------------------------------- skills
def _check_bang_lines(c, skill_md):
    text = _read(skill_md)
    if text is None:
        return
    try:
        meta, body = frontmatter.parse(text)
    except frontmatter.FrontmatterError:
        return
    total = len(text.replace("\r\n", "\n").split("\n"))
    lines = body.split("\n")
    offset = total - len(lines)
    in_bang = in_fence = False
    cmds = []
    for i, line in enumerate(lines):
        ln = offset + i + 1
        fence = _FENCE.match(line)
        if fence:
            if in_bang or in_fence:
                in_bang = in_fence = False
            elif fence.group(1).strip().startswith("!"):
                in_bang = True
            else:
                in_fence = True
            continue
        if in_bang:
            if line.strip():
                cmds.append((ln, line.strip()))
            continue
        if in_fence:
            continue
        for m in _INLINE_BANG.finditer(line):
            cmds.append((ln, m.group(1)))
    for ln, cmd in cmds:
        if not re.search(r"\|\|\s*true\s*$", cmd.strip()):
            c.err("SV120", skill_md, "`!` line must end with `|| true` (a failing command aborts the skill): %s"
                  % cmd[:50], ln)
    desc = meta.get("description")
    if isinstance(desc, str) and meta.get("disable-model-invocation") is not True:
        if re.match(r"^\s*(this skill|a skill|skill (to|for|that)|helps?|provides?|an? [a-z]+ (skill|tool) )", desc, re.I):
            c.warn("SV122", skill_md, "description should start with its trigger (for example 'Use when ...')")


def _check_skills(c):
    sdir = os.path.join(c.dir, "skills")
    if not os.path.isdir(sdir):
        return
    for name in sorted(os.listdir(sdir)):
        sub = os.path.join(sdir, name)
        if name.startswith(".") or not os.path.isdir(sub):
            continue
        for i in skillcheck.check_skill(sub):
            code = SKILL_CODE.get(i.code, "SV101")
            level = "error" if code == "SV121" else i.level
            c.add(code, level, os.path.join(sub, "SKILL.md"), i.line, "%s: %s" % (i.code, i.msg))
        _check_bang_lines(c, os.path.join(sub, "SKILL.md"))


# ---------------------------------------------------------------- agents
def _check_agents(c, routing):
    adir = os.path.join(c.dir, "agents")
    if not os.path.isdir(adir):
        return
    tiers = (routing or {}).get("tiers", {})
    for fname in sorted(os.listdir(adir)):
        if not fname.endswith(".md") or fname.lower() == "readme.md":
            continue
        path = os.path.join(adir, fname)
        text = _read(path)
        try:
            meta, _body = frontmatter.parse(text or "")
        except frontmatter.FrontmatterError as exc:
            c.err("SV301", path, "frontmatter does not parse: %s" % exc.msg, exc.line)
            continue
        name = meta.get("name")
        if not meta or not isinstance(name, str) or not isinstance(meta.get("description"), str):
            c.err("SV301", path, "agent needs frontmatter with name and description")
            continue
        model, effort = _norm_model(meta.get("model")), meta.get("effort")
        if not meta.get("model") or effort not in EFFORTS:
            c.err("SV302", path, "agent must declare model and effort (effort one of %s)" % "|".join(EFFORTS))
            continue
        if tiers:
            if name in tiers:
                t = tiers[name]
                if (t.get("model"), t.get("effort")) != (model, effort):
                    c.err("SV303", path, "tier agent '%s' must be %s/%s per routing.json, found %s/%s"
                          % (name, t.get("model"), t.get("effort"), model, effort))
            elif not any(t.get("model") == model and t.get("effort") == effort for t in tiers.values()):
                c.err("SV303", path, "%s/%s matches no tier in routing.json" % (model, effort))
        for bad in ("hooks", "mcpServers", "permissionMode"):
            if bad in meta:
                c.err("SV304", path, "plugin agents ignore '%s'; remove it" % bad)
        if name in tiers:
            must_ro = bool(tiers[name].get("read_only")) and not tiers[name].get("fix_mode")
        else:
            must_ro = bool(re.search(r"review|audit", name))
        if must_ro:
            tools = _tools(meta.get("tools"))
            denied = _tools(meta.get("disallowedTools"))
            if tools:
                bad = tools & WRITE_TOOLS
            else:
                bad = WRITE_TOOLS - denied
            if bad:
                c.err("SV305", path, "'%s' must be read-only but may use %s; list read-only tools in `tools`"
                      % (name, ", ".join(sorted(bad))))
        if meta.get("background") is True and model == "opus":
            c.err("SV306", path, "Opus agents must not run in the background")


# ---------------------------------------------------------------- hooks
def _handler_tokens(h):
    cmd = h.get("command")
    if not isinstance(cmd, str) or not cmd.strip():
        return None
    args = h.get("args")
    if isinstance(args, list):
        return [cmd] + [str(a) for a in args]
    try:
        return shlex.split(cmd)
    except ValueError:
        return cmd.split()


def _iter_handlers(hooks):
    """Yield (event, handler) or raise ValueError on a bad shape."""
    for event, groups in hooks.items():
        if not isinstance(groups, list):
            raise ValueError("event %s must hold a list" % event)
        for g in groups:
            if not isinstance(g, dict) or not isinstance(g.get("hooks"), list):
                raise ValueError("event %s entries need a 'hooks' list" % event)
            for h in g["hooks"]:
                if not isinstance(h, dict):
                    raise ValueError("event %s handler must be an object" % event)
                yield event, h


def _tests_mention(c, script_path):
    stem = os.path.splitext(os.path.basename(script_path))[0]
    base = os.path.basename(script_path)
    tdir = os.path.join(c.dir, "tests")
    if not os.path.isdir(tdir):
        return False
    for p in _walk(tdir, skip={".git", "__pycache__"}):
        if stem in os.path.basename(p) or base in os.path.basename(p):
            return True
        if os.path.getsize(p) < 300000:
            t = _read(p)
            if t and (base in t or stem in t):
                return True
    return False


def _check_hooks(c):
    hpath = os.path.join(c.dir, "hooks", "hooks.json")
    handlers = []
    if os.path.isfile(hpath):
        data, err = sm_common.read_json(hpath)
        if err or not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
            c.err("SV401", hpath, 'hooks.json must be {"hooks": {<Event>: [...]}}%s' % (": " + err if err else ""))
        else:
            try:
                for event, h in _iter_handlers(data["hooks"]):
                    handlers.append((event, h))
            except ValueError as exc:
                c.err("SV401", hpath, str(exc))
            for event in data["hooks"]:
                if event not in HOOK_EVENTS:
                    c.err("SV402", hpath, "unknown hook event '%s'" % event)
            seen_scripts = set()
            for event, h in handlers:
                if h.get("type", "command") != "command":
                    continue
                toks = _handler_tokens(h)
                if not toks:
                    c.err("SV403", hpath, "%s handler has no command" % event)
                    continue
                ok = (toks[0] == "/bin/sh" and len(toks) > 1 and toks[1].startswith(ROOT_VAR)) \
                    or toks[0].startswith(ROOT_VAR)
                if not ok:
                    c.err("SV403", hpath, "%s hook command %r relies on PATH; start with /bin/sh plus "
                          "a ${CLAUDE_PLUGIN_ROOT}/ script (a bare sh or python3 can be planted)" % (event, " ".join(toks[:3])))
                to = h.get("timeout")
                if not isinstance(to, (int, float)) or isinstance(to, bool) or to <= 0:
                    c.err("SV404", hpath, "%s handler needs a positive timeout (seconds)" % event)
                for t in toks:
                    if not t.startswith(ROOT_VAR):
                        continue
                    rel = t[len(ROOT_VAR):]
                    if any(ch in rel for ch in "*?${"):
                        continue
                    full = os.path.join(c.dir, rel)
                    if not os.path.isfile(full):
                        c.err("SV405", hpath, "hook script '%s' does not exist" % rel)
                    elif rel not in ("bin/pyrun", "scripts/pyrun") and rel not in seen_scripts:
                        seen_scripts.add(rel)
                        if not _tests_mention(c, full):
                            c.err("SV407", hpath, "hook script '%s' has no test under tests/" % rel)
    # guards
    gpath = os.path.join(c.dir, "data", "guards.json")
    if os.path.isfile(gpath):
        gdata, gerr = sm_common.read_json(gpath)
        names = []
        if gerr:
            c.err("SV409", gpath, "guards.json unreadable: %s" % gerr)
        else:
            items = gdata.get("guards") if isinstance(gdata, dict) and "guards" in gdata else gdata
            if isinstance(items, dict):
                items = list(items.keys())
            for it in items if isinstance(items, list) else []:
                if isinstance(it, dict):
                    it = it.get("name")
                if isinstance(it, str) and it:
                    names.append(it)
        for gname in names:
            variants = {gname, gname.replace("-", "_"), gname.replace("_", "-")}
            found = [h for _e, h in handlers if any(v in " ".join(_handler_tokens(h) or []) for v in variants)]
            if not found:
                c.err("SV408", gpath, "guard '%s' has no handler in hooks/hooks.json" % gname)
            for h in found:
                if h.get("onFailure") != "block":
                    c.err("SV408", gpath, 'guard \'%s\' handler needs "onFailure": "block"' % gname)
                to = h.get("timeout")
                if not isinstance(to, (int, float)) or isinstance(to, bool) or to <= 0:
                    c.err("SV408", gpath, "guard '%s' handler needs a timeout" % gname)


def _check_compile(c):
    for sub in ("hooks", "lib", "checks"):
        d = os.path.join(c.dir, sub)
        for p in _walk(d, skip={"__pycache__", ".git"}) if os.path.isdir(d) else []:
            if p.endswith(".py"):
                src = _read(p)
                if src is None:
                    continue
                try:
                    compile(src, p, "exec")
                except SyntaxError as exc:
                    c.err("SV406", p, "does not compile: %s" % exc.msg, exc.lineno or 0)


# ---------------------------------------------------------------- rules
def _check_rules(c):
    rdir = os.path.join(c.dir, "rules")
    if not os.path.isdir(rdir):
        return
    rules, errors = ruleengine.load_rules(rdir)
    for e in errors:
        c.err("SV501", os.path.join(rdir, e.split(":", 1)[0]), e)
    for r in rules:
        for f in ruleengine.self_test(r):
            c.err("SV502", r.path, f)
    for fname in sorted(os.listdir(rdir)):
        if not fname.endswith(".md") or fname.lower() == "readme.md":
            continue
        path = os.path.join(rdir, fname)
        try:
            meta, body = frontmatter.parse(_read(path) or "")
        except frontmatter.FrontmatterError:
            continue  # load_rules already reported it
        kind = meta.get("kind")
        if kind == "guard":
            continue
        if kind != "context":
            c.err("SV503", path, "rule kind must be 'guard' or 'context' (got %r)" % (kind,))
            continue
        if not isinstance(meta.get("name"), str) or not meta.get("name"):
            c.err("SV503", path, "context rule needs a name")
        n = len(body.strip())
        if n == 0:
            c.err("SV503", path, "context rule body is empty")
        elif n > MAX_CONTEXT_RULE_CHARS:
            c.err("SV503", path, "context rule body is %d chars; limit %d (about 60 tokens)" % (n, MAX_CONTEXT_RULE_CHARS))


# ---------------------------------------------------------------- briefs, provenance, code
def _check_briefs(c, routing):
    files = []
    for sub in ("briefs", os.path.join("templates", "examples")):
        d = os.path.join(c.dir, sub)
        if os.path.isdir(d):
            files += [os.path.join(d, f) for f in sorted(os.listdir(d)) if f.endswith(".md")]
    for p in files:
        text = _read(p)
        if text is None:
            continue
        kind = "agent"
        try:
            meta, _ = frontmatter.parse(text)
            if meta.get("kind") in brieflint.KINDS:
                kind = meta["kind"]
        except frontmatter.FrontmatterError:
            pass
        for i in brieflint.lint(text, kind, tiers=(routing or {}).get("tiers")):
            if i.level == "error":
                c.err("SV601", p, "brief-lint %s: %s" % (i.code, i.msg), i.line)


def _credits_text(c):
    for base in (os.path.dirname(os.path.dirname(c.dir)), c.dir):
        t = _read(os.path.join(base, "CREDITS.md"))
        if t is not None:
            return t
    return None


def _squash(s):
    return re.sub(r"[^a-z0-9]", "", s.lower())


def _check_provenance(c):
    credits = _credits_text(c)
    squashed = _squash(credits) if credits is not None else None
    for p in _walk(c.dir):
        if not (p.endswith((".md", ".py", ".sh", ".json", ".txt")) or os.path.basename(os.path.dirname(p)) in ("bin", "scripts")):
            continue
        if os.path.getsize(p) > 500000:
            continue
        text = _read(p)
        if not text:
            continue
        for ln, line in enumerate(text.split("\n"), 1):
            m = _ADOPT.search(line)
            if not m:
                continue
            val = m.group(1).strip()
            if not val or val.lower().startswith("none") or val[0] in "<`\"'{[":
                continue
            token = re.sub(r"^dump/", "", val.split()[0])
            key = _squash(token)
            if not key:
                continue
            if squashed is None:
                c.err("SV602", p, "adapted-from '%s' but no CREDITS.md was found" % token, ln)
            elif key not in squashed:
                c.err("SV602", p, "adapted-from '%s' has no row in CREDITS.md" % token, ln)
    vdir = os.path.join(c.dir, "lib", "_vendor")
    if os.path.isdir(vdir):
        shared = os.path.join(os.path.dirname(os.path.dirname(c.dir)), "shared")
        for fname in sorted(os.listdir(vdir)):
            if not fname.endswith(".py") or fname == "__init__.py":
                continue
            path = os.path.join(vdir, fname)
            with open(path, "rb") as fh:
                raw = fh.read()
            first, _, rest = raw.partition(b"\n")
            m = re.match(rb"# vendored-from: shared/(\S+) sha256=([0-9a-f]{64})$", first)
            if not m:
                c.err("SV604", path, "vendored file has no '# vendored-from: shared/<m>.py sha256=<hex>' header")
                continue
            if hashlib.sha256(rest).hexdigest() != m.group(2).decode():
                c.err("SV604", path, "content does not match the header hash; re-run scripts/sync_shared.py")
            sp = os.path.join(shared, m.group(1).decode())
            if os.path.isfile(sp):
                with open(sp, "rb") as fh:
                    if hashlib.sha256(fh.read()).hexdigest() != m.group(2).decode():
                        c.err("SV604", path, "differs from shared/%s; re-run scripts/sync_shared.py" % m.group(1).decode())


def _check_code_hygiene(c):
    for sub in ("lib", "hooks", "checks"):
        d = os.path.join(c.dir, sub)
        if not os.path.isdir(d):
            continue
        for p in _walk(d):
            if not (p.endswith(_CODE_EXT) or "." not in os.path.basename(p)):
                continue
            text = _read(p)
            if text is None:
                continue
            for ln, line in enumerate(text.split("\n"), 1):
                if "# net: allowed" not in line:
                    for rx in _NET:
                        if rx.search(line):
                            c.err("SV605", p, "network code (%s); add '# net: allowed <reason>' if intended"
                                  % rx.pattern[:30], ln)
                            break
                if "# telemetry: allowed" not in line and _TELEMETRY.search(line):
                    c.err("SV603", p, "telemetry or analytics reference", ln)


def _check_routing_file(c):
    p = os.path.join(c.dir, "data", "routing.json")
    if not os.path.isfile(p):
        return
    data, err = sm_common.read_json(p)
    if err or not isinstance(data, dict) or not isinstance(data.get("tiers"), dict):
        c.err("SV701", p, "routing.json unreadable or has no 'tiers': %s" % (err or ""))
        return
    need = ("model", "effort", "tools", "read_only", "fix_mode", "use_for", "never_for")
    for name, t in data["tiers"].items():
        miss = [k for k in need if not isinstance(t, dict) or k not in t]
        if miss:
            c.err("SV701", p, "tier '%s' lacks %s" % (name, ", ".join(miss)))
        elif t["model"] not in ("haiku", "sonnet", "opus") or t["effort"] not in EFFORTS:
            c.err("SV701", p, "tier '%s' has a bad model or effort" % name)
        esc = t.get("escalate") if isinstance(t, dict) else None
        if esc is not None and not (isinstance(esc, dict) and esc.get("model") in ("haiku", "sonnet", "opus")
                                    and esc.get("effort") in EFFORTS and isinstance(esc.get("when"), str)):
            c.err("SV701", p, "tier '%s' has a bad escalate block" % name)
    if not isinstance(data.get("reviewer_opus_triggers"), list):
        c.err("SV701", p, "routing.json needs a reviewer_opus_triggers list")


# ---------------------------------------------------------------- entry points
def validate_plugin(plugin_dir, routing=None, market_file=None):
    c = _Ctx(plugin_dir)
    if market_file is None:
        market_file = sm_common.find_marketplace_file(c.dir)
    manifest = _check_manifest(c, market_file)
    if manifest is None:
        return c.issues
    if routing is None:
        routing, rerr = sm_common.load_routing(sm_common.routing_path_for(c.dir))
        if rerr:
            c.err("SV701", sm_common.routing_path_for(c.dir), "routing table unreadable: %s" % rerr)
    _check_skills(c)
    _check_agents(c, routing)
    _check_hooks(c)
    _check_compile(c)
    _check_rules(c)
    _check_briefs(c, routing)
    _check_provenance(c)
    _check_code_hygiene(c)
    _check_routing_file(c)
    c.issues.sort(key=lambda i: (i.path, i.line, i.code))
    return c.issues


def validate_marketplace(root):
    root = os.path.abspath(root)
    mfile = os.path.join(root, ".claude-plugin", "marketplace.json")
    data, err = sm_common.read_json(mfile)
    if err or not isinstance(data, dict):
        return [Issue("SV002", "error", ".claude-plugin/marketplace.json", 0, "marketplace.json unreadable: %s" % err)]
    issues = []
    for entry in data.get("plugins", []) or []:
        src = entry.get("source") if isinstance(entry, dict) else None
        pdir = os.path.normpath(os.path.join(root, src)) if isinstance(src, str) else None
        if not pdir or not os.path.isdir(pdir):
            issues.append(Issue("SV002", "error", ".claude-plugin/marketplace.json", 0,
                                "entry %r points at a missing plugin dir" % (entry.get("name") if isinstance(entry, dict) else entry,)))
            continue
        for i in validate_plugin(pdir, market_file=mfile):
            issues.append(i._replace(path=os.path.relpath(os.path.join(pdir, i.path), root) if i.path else os.path.relpath(pdir, root)))
    return issues


def _validate_dir(d):
    d = os.path.abspath(d)
    if os.path.isfile(os.path.join(d, ".claude-plugin", "plugin.json")):
        return validate_plugin(d), d
    if os.path.isfile(os.path.join(d, ".claude-plugin", "marketplace.json")):
        return validate_marketplace(d), d
    if not os.path.isdir(d):
        return [Issue("SV001", "error", "", 0, "not a directory: %s" % d)], d
    return [Issue("SV001", "error", ".claude-plugin/plugin.json", 0, "no plugin.json or marketplace.json in %s" % d)], d


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-validate", description="Validate plugin dirs against the harness rules")
    ap.add_argument("dirs", nargs="+", help="plugin dir(s) or marketplace root(s)")
    ap.add_argument("--json", action="store_true", help="print a JSON report")
    a = ap.parse_args(argv)
    report, failed = [], False
    for d in a.dirs:
        issues, absd = _validate_dir(d)
        errs = [i for i in issues if i.level == "error"]
        failed = failed or bool(errs)
        report.append({"dir": d, "errors": len(errs), "warnings": len(issues) - len(errs),
                       "issues": [i._asdict() for i in issues]})
        if not a.json:
            for i in issues:
                where = "%s:%s" % (i.path, i.line) if i.line else i.path
                print("%s: %s %s %s [%s]" % (where or d, i.level, i.code, i.msg, d))
            print("sm-validate: %s: %d errors, %d warnings" % (d, len(errs), len(issues) - len(errs)))
    if a.json:
        print(json.dumps(report, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
