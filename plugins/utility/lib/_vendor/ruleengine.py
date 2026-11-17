# vendored-from: shared/ruleengine.py sha256=8f2fdbf022a43fe3fcce4ee7e9cf8d0ac48ce508b5dba1ad12f27c74c587def5
"""Guard-rule loader and evaluator (stdlib only, Python 3.9).

Purpose: guard rules are markdown files (frontmatter + message + `## Tests`)
evaluated by hooks against bash commands, file writes, prompts or stop text.

Contract:
  load_rules(dir) -> (rules, errors)   rules: [Rule]; errors: [str]
  evaluate(rules, event, fields) -> [Rule]  hits: event matches, enabled, every
      `when` regex matches its field and no `unless` regex matches
  strongest(hits) -> 'block'|'ask'|'warn'|None
  messages(hits) -> str                    messages of hits with the strongest action
  self_test(rule) -> [str]                 failures from the rule's `## Tests`
Frontmatter: name, kind: guard, enabled, event (bash|file|stop|prompt),
action (warn|ask|block), when/unless: [{field, regex}]. Body = message
(<=300 chars). `## Tests` holds JSON {"match":[fields],"nomatch":[fields]} either
as a raw line or in a fenced json block. Bad regexes, `action: allow` and other
problems are load errors, never crashes. A file with `event` or `action` and a
missing or guard-lookalike `kind` (gaurd, Guard) is a load error; other kinds
are skipped. Empty or
non-string regexes, regexes that match the empty string, non-string `event`,
malformed `## Tests` and duplicate rule names are load errors.

Known limits: rule regexes have no timeout guard against catastrophic
backtracking (sm-validate should later warn on nested quantifiers).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys

try:
    from . import frontmatter
except ImportError:  # run outside a package
    sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
    import frontmatter  # type: ignore

__all__ = ["Rule", "load_rules", "evaluate", "strongest", "messages", "self_test"]

EVENT_FIELDS = {
    "bash": ("command",),
    "file": ("file_path", "content"),
    "prompt": ("prompt",),
    "stop": ("last_assistant_message",),
}
ACTIONS = ("warn", "ask", "block")
_RANK = {"warn": 1, "ask": 2, "block": 3}
MAX_MESSAGE = 300


class Rule(object):
    def __init__(self, name, event, action, when, unless, message, enabled=True, tests=None, path=""):
        self.name = name
        self.event = event
        self.action = action
        self.when = when      # [(field, compiled regex)]
        self.unless = unless
        self.message = message
        self.enabled = enabled
        self.tests = tests or {"match": [], "nomatch": []}
        self.path = path

    def __repr__(self):
        return "Rule(%s,%s,%s)" % (self.name, self.event, self.action)


def _compile_conds(items, label, event, errors_out):
    conds = []
    if items in (None, "", []):
        return conds
    if not isinstance(items, list):
        errors_out.append("%s must be a list of {field, regex}" % label)
        return conds
    for it in items:
        if not isinstance(it, dict) or "field" not in it or "regex" not in it:
            errors_out.append("%s entry needs field and regex" % label)
            continue
        field = str(it["field"])
        if field not in EVENT_FIELDS.get(event if isinstance(event, str) else None, ()):
            errors_out.append("%s field %r is not valid for event %r" % (label, field, event))
            continue
        rx_src = it["regex"]
        if not isinstance(rx_src, str) or not rx_src:
            errors_out.append("%s regex must be a non-empty string (got %r)" % (label, rx_src))
            continue
        try:
            rx = re.compile(rx_src)
        except re.error as exc:
            errors_out.append("%s regex %r does not compile: %s" % (label, rx_src, exc))
            continue
        if rx.search(""):
            errors_out.append("%s regex %r matches the empty string" % (label, rx_src))
            continue
        conds.append((field, rx))
    return conds


def _extract_tests(body):
    """Return (message, tests-dict-or-None, error-or-None)."""
    m = re.search(r"^##\s+Tests\s*$", body, re.M)
    if not m:
        return body.strip(), None, None
    message = body[:m.start()].strip()
    section = body[m.end():]
    fenced = re.search(r"```(?:json)?[ \t]*\n(.*?)\n```", section, re.S)
    raw = fenced.group(1) if fenced else None
    if raw is None:
        for line in section.splitlines():
            if line.strip().startswith("{"):
                raw = line.strip()
                break
    if raw is None:
        return message, None, "## Tests has no JSON"
    try:
        data = json.loads(raw)
        if not isinstance(data, dict):
            raise ValueError("not an object")
        tests = {}
        for key in ("match", "nomatch"):
            lst = data.get(key, [])
            if not isinstance(lst, list) or not all(isinstance(x, dict) for x in lst):
                raise ValueError("%s must be a list of field objects" % key)
            tests[key] = lst
    except Exception as exc:
        return message, None, "## Tests JSON invalid: %s" % exc
    return message, tests, None


def load_rules(directory):
    rules, errors, seen = [], [], {}
    if not os.path.isdir(directory):
        return rules, errors
    for fname in sorted(os.listdir(directory)):
        if not fname.endswith(".md") or fname.lower() == "readme.md":
            continue
        path = os.path.join(directory, fname)
        try:
            with open(path, encoding="utf-8") as fh:
                meta, body = frontmatter.parse(fh.read())
        except (OSError, UnicodeDecodeError, frontmatter.FrontmatterError) as exc:
            errors.append("%s: %s" % (fname, exc))
            continue
        kind = meta.get("kind")
        if kind != "guard":
            lookalike = isinstance(kind, str) and difflib.get_close_matches(kind.lower(), ["guard"], 1, 0.7)
            if ("event" in meta or "action" in meta) and (kind is None or lookalike):
                errors.append("%s: kind must be 'guard' (got %r)" % (fname, kind))
            continue
        errs = []
        name = meta.get("name")
        if not isinstance(name, str) or not name:
            errs.append("name is required")
            name = fname
        event = meta.get("event")
        if not isinstance(event, str) or event not in EVENT_FIELDS:
            errs.append("event must be one of bash|file|stop|prompt (got %r)" % (event,))
        action = meta.get("action")
        if action == "allow":
            errs.append("action 'allow' is not permitted")
        elif not isinstance(action, str) or action not in ACTIONS:
            errs.append("action must be one of warn|ask|block (got %r)" % (action,))
        enabled = meta.get("enabled", True)
        if not isinstance(enabled, bool):
            errs.append("enabled must be true or false")
        if not meta.get("when"):
            errs.append("when is required")
        when = _compile_conds(meta.get("when"), "when", event, errs)
        unless = _compile_conds(meta.get("unless"), "unless", event, errs)
        message, tests, terr = _extract_tests(body)
        if terr:
            errs.append(terr)
        if len(message) > MAX_MESSAGE:
            errs.append("message is %d chars; limit is %d" % (len(message), MAX_MESSAGE))
        if not message:
            errs.append("message is empty")
        if not errs:
            if name in seen:
                errs.append("duplicate rule name %r (also in %s)" % (name, seen[name]))
        if errs:
            errors.extend("%s: %s" % (fname, e) for e in errs)
            continue
        seen[name] = fname
        rules.append(Rule(name, event, action, when, unless, message, enabled, tests, path))
    return rules, errors


def _matches(rule, fields):
    for field, rx in rule.when:
        if not rx.search(str(fields.get(field, "") or "")):
            return False
    for field, rx in rule.unless:
        if rx.search(str(fields.get(field, "") or "")):
            return False
    return True


def evaluate(rules, event, fields):
    return [r for r in rules if r.enabled and r.event == event and _matches(r, fields)]


def strongest(hits):
    best = None
    for h in hits:
        if best is None or _RANK[h.action] > _RANK[best]:
            best = h.action
    return best


def messages(hits):
    top = strongest(hits)
    return "\n".join("[%s] %s" % (h.name, h.message) for h in hits if h.action == top)


def self_test(rule):
    failures = []
    tests = rule.tests or {}
    if not tests.get("match") and not tests.get("nomatch"):
        return ["%s: no tests in '## Tests'" % rule.name]
    for i, fields in enumerate(tests.get("match", [])):
        if not _matches(rule, fields):
            failures.append("%s: match[%d] did not match: %s" % (rule.name, i, json.dumps(fields)))
    for i, fields in enumerate(tests.get("nomatch", [])):
        if _matches(rule, fields):
            failures.append("%s: nomatch[%d] matched: %s" % (rule.name, i, json.dumps(fields)))
    return failures
