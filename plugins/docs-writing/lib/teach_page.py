"""One teaching page: a lesson body wrapped with the style, the quiz script and the policy (stdlib only, Python 3.9).

Purpose: a page is one file, so a browser opens it without loading anything else. Its Content-Security-Policy allows
only the shipped quiz script, by hash. The browser applies that however it reads the body.

Contract:
  build(body, name) -> the whole page. The title is the first <h1>, else `name`.
  body_of(text) -> (body, None) for a body fragment or a built page, or (None, why) for a file that build must not
      rewrite because text outside the markers in <body> would be lost. A changed <head> is replaced.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import base64
import hashlib
import html
import os
import re

ASSET_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "teach_assets")
START = "<!-- teach:body -->"
END = "<!-- /teach:body -->"
_DOCUMENT = re.compile(r"\s*<!doctype", re.I)
_LEAD = re.compile(r"<body>\s*\Z")
_TAIL = re.compile(r"\s*<script>(?:(?!</script).)*</script>\s*</body>\s*</html>\s*", re.S)
_H1 = re.compile(r"<h1[^<>]*>(.*?)</h1>", re.S | re.I)


def _read(name):
    with open(os.path.join(ASSET_DIR, name), encoding="utf-8") as fh:
        return fh.read()


def _script():
    # The header comment shows <script> tags, which would end the element early.
    return "\n" + "".join(line for line in _read("quiz.js").splitlines(True) if not line.startswith("//"))


def _policy(script):
    digest = base64.b64encode(hashlib.sha256(script.encode("utf-8")).digest()).decode("ascii")
    return ("default-src 'none'; script-src 'sha256-%s'; style-src 'unsafe-inline'; img-src data:; "
            "base-uri 'none'; form-action 'none'" % digest)


def _title(body, name):
    match = _H1.search(body)
    text = " ".join(html.unescape(re.sub(r"<[^<>]*>", "", match.group(1))).split()) if match else ""
    return html.escape(text or name, quote=False)


def build(body, name):
    script = _script()
    return "".join((
        '<!doctype html>\n<html lang="en">\n<head>\n<meta charset="utf-8">\n',
        '<meta http-equiv="Content-Security-Policy" content="%s">\n' % _policy(script),
        '<meta name="viewport" content="width=device-width, initial-scale=1">\n',
        "<title>%s</title>\n<style>\n%s</style>\n</head>\n<body>\n" % (_title(body, name), _read("style.css")),
        "%s\n%s\n%s\n" % (START, body, END),
        "<script>%s</script>\n</body>\n</html>\n" % script,
    ))


def body_of(text):
    text = text.lstrip("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    if not _DOCUMENT.match(text):
        return text.strip("\n"), None
    start, end = text.find(START), text.rfind(END)
    if start < 0 or end < start:
        return None, "a whole document; write only the body, then run docs-teach build"
    if not _LEAD.search(text, 0, start) or not _TAIL.fullmatch(text, end + len(END)):
        return None, "text outside the body markers; move it between them"
    return text[start + len(START):end].strip("\n"), None
