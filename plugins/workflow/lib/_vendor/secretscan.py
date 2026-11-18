# vendored-from: shared/secretscan.py sha256=6da47ae5587984e724d1560b155047c8d399de3b7883cc16a0bb3ab1753eae04
"""Secret scanner for text, diffs and filenames (stdlib only, Python 3.9).

Purpose: detect likely credentials before they are written or committed.

Contract:
  scan_text(text, path=None) -> [Finding(rule_id, line, confidence, preview, path)]
  scan_added_lines(unified_diff) -> [Finding]   only '+' lines; file + new line no.
  risky_filename(path) -> rule_id | None
preview is redacted (first 4 chars + an ellipsis), never the value. A line that
contains the whole token `secretscan: allow` is skipped (`allow-not` does not count). An `sk-ant-` key does not also hit the
OpenAI rule. Findings carry confidence 'high' (known formats) or 'low' (generic).

Known limit: scan_added_lines ignores combined-diff hunks (@@@).

adapted-from: none (patterns are public token formats; original implementation)
"""
from __future__ import annotations

import os
import re
from collections import namedtuple

__all__ = ["Finding", "scan_text", "scan_added_lines", "risky_filename", "ALLOW_MARKER"]

Finding = namedtuple("Finding", "rule_id line confidence preview path")
Finding.__new__.__defaults__ = (None,)

ALLOW_MARKER = "secretscan: allow"

_B = r"(?<![A-Za-z0-9])"   # underscore counts as a separator, letters/digits do not
HIGH_RULES = [
    ("aws-access-key", re.compile(_B + r"AKIA[0-9A-Z]{16}(?![A-Za-z0-9])")),
    ("github-token", re.compile(_B + r"gh[pousr]_[A-Za-z0-9]{30,}")),
    ("github-fine-grained", re.compile(_B + r"github_pat_[A-Za-z0-9_]{22,}")),
    ("slack-token", re.compile(_B + r"xox[abprs]-[A-Za-z0-9-]{10,}")),
    ("slack-token-new", re.compile(_B + r"(?:xoxe-|xapp-)[A-Za-z0-9-]{10,}")),
    ("stripe-live-key", re.compile(_B + r"sk_live_[0-9A-Za-z]{16,}")),
    ("stripe-restricted-key", re.compile(_B + r"rk_live_[0-9A-Za-z]{16,}")),
    ("anthropic-key", re.compile(_B + r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("openai-key", re.compile(r"(?<![A-Za-z0-9_-])sk-(?!ant-)(?!proj-)(?=[A-Za-z0-9_-]*[0-9A-Z])[A-Za-z0-9_-]{40,}")),
    ("openai-project-key", re.compile(r"(?<![A-Za-z0-9_-])sk-proj-(?=[A-Za-z0-9_-]*[0-9A-Z])[A-Za-z0-9_-]{40,}")),
    ("google-api-key", re.compile(_B + r"AIza[0-9A-Za-z_-]{35}")),
    ("private-key", re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |ENCRYPTED |)PRIVATE KEY-----")),
    ("pgp-private-key", re.compile(r"-----BEGIN PGP PRIVATE KEY (?:BLOCK)-----")),
]
GENERIC = re.compile(r"""(?i)(api[_-]?key|secret|token|passw(?:or)?d)\s*[:=]\s*['"][^'"\s]{12,}['"]""")
# JSON style ("api_key": "...") and SECRET_KEY = '...'
GENERIC_JSON = re.compile(r"""(?i)["']?(?:api[_-]?key|secret(?:[_-]?key)?|token|passw(?:or)?d)["']?\s*[:=]\s*['"][^'"\s]{12,}['"]""")
LOW_RULES = [
    ("stripe-test-key", re.compile(_B + r"(?:sk|rk)_test_[0-9A-Za-z]{16,}")),
]
_ALLOW = re.compile(r"(?<![\w-])secretscan: allow(?![\w-])")


def _redact(s):
    return s[:4] + "…"


def _scan_line(line, lineno, path):
    if _ALLOW.search(line):
        return []
    found = []
    for rule_id, rx in HIGH_RULES:
        for m in rx.finditer(line):
            found.append(Finding(rule_id, lineno, "high", _redact(m.group(0)), path))
    if not found:
        for rule_id, rx in LOW_RULES:
            for m in rx.finditer(line):
                found.append(Finding(rule_id, lineno, "low", _redact(m.group(0)), path))
    if not found:
        for m in GENERIC_JSON.finditer(line):
            found.append(Finding("generic-secret", lineno, "low", _redact(m.group(0)), path))
    return found


def scan_text(text, path=None):
    out = []
    for n, line in enumerate(text.split("\n"), 1):
        out.extend(_scan_line(line.rstrip("\r"), n, path))
    return out


_HUNK = re.compile(r"^@@ -\d+(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")


def _diff_path(raw):
    p = raw.split("\t", 1)[0].rstrip()
    if len(p) >= 2 and p.startswith('"') and p.endswith('"'):
        try:
            p = p[1:-1].encode("latin-1", "backslashreplace").decode("unicode_escape").encode("latin-1").decode("utf-8")
        except Exception:
            p = p[1:-1]
    if p == "/dev/null":
        return None
    return p[2:] if p.startswith("b/") else p


def scan_added_lines(unified_diff):
    """Scan '+' lines of a unified diff. Hunk line counts from the @@ header decide
    where a hunk ends, so an added line like '++ x' is never read as a file header."""
    out, path = [], None
    old_left = new_left = 0
    new_no = None
    for line in unified_diff.split("\n"):
        line = line.rstrip("\r")
        in_hunk = new_no is not None and (old_left > 0 or new_left > 0)
        if not in_hunk:
            if line.startswith("+++ "):
                path = _diff_path(line[4:])
                new_no = None
                continue
            if line.startswith("--- "):
                continue
            m = _HUNK.match(line)
            if m:
                old_left = int(m.group(1)) if m.group(1) is not None else 1
                new_no = int(m.group(2))
                new_left = int(m.group(3)) if m.group(3) is not None else 1
            continue
        if line.startswith("+"):
            out.extend(_scan_line(line[1:], new_no, path))
            new_no += 1
            new_left -= 1
        elif line.startswith("-"):
            old_left -= 1
        elif line.startswith("\\"):
            continue
        else:
            new_no += 1
            new_left -= 1
            old_left -= 1
    return out


def risky_filename(path):
    name = os.path.basename(path.replace("\\", "/"))
    low = name.lower()
    if low.startswith(".env"):
        if re.search(r"\.env\.(example|sample|template)$", low) or low in (".env.example", ".env.sample", ".env.template"):
            return None
        return "env-file"
    if low.endswith(".pem"):
        return "pem-file"
    if low.startswith(("id_rsa", "id_ed25519", "id_ecdsa", "id_dsa")):
        return None if low.endswith(".pub") else "ssh-private-key"
    if low.endswith((".p12", ".pfx")):
        return "pkcs12-file"
    if low.endswith(".key"):
        return "key-file"
    if re.match(r"^credentials.*\.json$", low):
        return "credentials-json"
    return None
