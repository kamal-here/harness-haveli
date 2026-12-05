"""design-theme: put a token set into one marked block of an existing page (stdlib only, Python 3.9).

Purpose: an existing page takes a project's colour and type variables without any other edit to it.

Contract:
  design-theme apply TOKENS PAGE [--out FILE | --in-place] [--dry-run]
    TOKENS is a tokens.json (format: references/tokens-format.md). PAGE is an HTML file of at most 8 MiB in an
    ASCII-compatible encoding. Only the text between `/* design-tokens:start */` and `/* design-tokens:end */`
    inside a <style> element is replaced, by the CSS that design-tokens writes for TOKENS. With neither marker,
    the marked block is added at the end of the first <style> element, and the output says so. Every other byte
    stays.
    The result goes to a new file: FILE, or PAGE with `.themed` before its extension. An existing file is never
    replaced. --in-place replaces PAGE itself, and writes nothing when it already holds the block.
    --dry-run prints the diff of the block and writes nothing.
    Refused: no closed <style> element, a first <style> that would swallow an added block, markers that are not
    one top-level pair in one <style>, a <script> with `<!--` then `<script` (its end is unclear), a linked or
    non-regular file, bad tokens.
  Exit codes: 0 done, 1 a token pair is under AA normal text (4.5), 2 bad input, usage or a refused file or page
  (one line on stderr). Nothing is written on 1 or 2.

Both inputs are untrusted. Files are read and written through safefs, writes are atomic, and page text reaches the
output only with every non-ASCII and control character escaped.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import difflib
import json
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import design_contrast  # noqa: E402
import design_tokens  # noqa: E402
from _vendor import safefs  # noqa: E402

START, END = "/* design-tokens:start */", "/* design-tokens:end */"
LIMIT = 8 * 1024 * 1024
ENCODING = "latin-1"  # one character per byte, so what is not rewritten comes back exactly

# a comment, a declaration, a whole tag, or (last) a tag that never ends. An unquoted value is taken whole, so a quote
# inside it opens nothing. The two (?!...) after the name and that value stop backtracking into them.
_TAG = re.compile(r"""<!--(?:-?>|.*?(?:--!?>|\Z))|<[!?][^>]*>?|</(?![A-Za-z])[^>]*>?"""
                  r"""|<(/?)([A-Za-z][^\s/>]*)(?![^\s/>])"""
                  r"""((?:=\s*"[^"]*"|=\s*'[^']*'|=(?!\s*["'])\s*(?!\s)[^\s>]*(?![^\s>])|[^>=])*)>"""
                  r"""|(</?[A-Za-z])""", re.S | re.A)
_RAW = ("style", "script", "textarea", "title", "xmp", "iframe", "noembed", "noframes", "noscript")
_SPACE = " \t\r\n\f"
_SCRIPT_MARK = re.compile(r"<!--|-->|<script(?=[\s/>])", re.I | re.A)


class ThemeError(ValueError):
    """A refused page or file: one line on stderr, exit 2."""


def _check_script(script):
    """ThemeError when `<script` follows an open `<!--`: a browser may then read on past this script's </script>."""
    escaped = False
    for mark in _SCRIPT_MARK.findall(script):
        if mark in ("<!--", "-->"):
            escaped = mark == "<!--"
        elif escaped:
            raise ThemeError("a <script> holds `<!--` then `<script`, so where it ends is unclear")


def styles(page):
    """[(attributes, content start, content end)] of the closed <style> elements a browser would apply."""
    found, pos, templates = [], 0, 0
    while True:
        tag = _TAG.search(page, pos)
        if not tag or tag.group(4):
            return found
        pos = tag.end()
        name = (tag.group(2) or "").lower()
        if name == "template":
            templates = max(0, templates + (-1 if tag.group(1) else 1))
        if tag.group(1):
            continue
        if name == "plaintext":
            return found
        if name in _RAW:
            close = re.compile(r"</%s(?=[\s/>])" % name, re.I | re.A).search(page, pos)
            if not close:
                return found
            if name == "script":
                _check_script(page[pos:close.start()])
            if name == "style" and not templates:
                found.append((tag.group(3), pos, close.start()))
            pos = close.start()


def at_top_level(css):
    """True when a rule written after `css` starts afresh: nothing is left open or half written."""
    css = css.replace("<!--", " ").replace("-->", " ")
    stack, head, i, n = [], "", 0, len(css)  # head: first character of the unfinished top-level statement
    while i < n:
        char = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            if end < 0:
                return False
            i = end + 2
            continue
        if char not in _SPACE and not head:
            head = char
        if char == "\\":
            i += 2
            continue
        if char in "'\"":
            j = i + 1
            while j < n and css[j] not in (char, "\n"):
                j += 2 if css[j] == "\\" else 1
            if j >= n or css[j] != char:
                return False
            i = j + 1
            continue
        if char in "([{":
            stack.append({"(": ")", "[": "]", "{": "}"}[char])
        elif char in ")]}":
            if not stack or stack.pop() != char:
                return False
            if char == "}" and not stack:
                head = ""
        elif char == ";" and not stack and head in ("@", ";"):
            head = ""
        i += 1
    return not stack and not head


def _line_start(page, index):
    return page.rfind("\n", 0, index) + 1


def _marked(css, indent, newline):
    lines = css.rstrip("\n").split("\n")
    return START + "".join(newline + indent + line for line in lines) + newline + indent + END


def _find_block(page, found):
    """(start, end) of the existing marked block, or None when no <style> holds a marker."""
    marks = [(first + m.start(), marker, number) for number, (_, first, last) in enumerate(found)
             for marker in (START, END) for m in re.finditer(re.escape(marker), page[first:last])]
    if not marks:
        return None
    marks.sort()
    if [m[1] for m in marks] != [START, END] or marks[0][2] != marks[1][2]:
        raise ThemeError("the page needs one start marker then one end marker in one <style>, or neither")
    start, end, first = marks[0][0], marks[1][0], found[marks[0][2]][1]
    if not (at_top_level(page[first:start]) and at_top_level(page[start:end])):
        raise ThemeError("a design-tokens marker sits inside a comment, string or rule; move it between rules")
    return start, end + len(END)


def themed(page, css):
    """-> (new page, old block text, new block text, notes). ThemeError when the page cannot take the block."""
    found = styles(page)
    if not found:
        raise ThemeError("the page has no <style> element with a closing tag")
    newline = "\r\n" if "\r\n" in page else "\n"
    notes = []
    block = _find_block(page, found)
    if block:
        start, end = block
        lead = page[_line_start(page, start):start]
        indent = "" if lead.strip(" \t") else lead
        old, new = page[start:end], _marked(css, indent, newline)
        result = page[:start] + new + page[end:]
    else:
        attributes, first, close = found[0]
        if not at_top_level(page[first:close]):
            raise ThemeError("the first <style> ends inside a comment, string or rule, so a new block would be lost")
        line = _line_start(page, close)
        if line >= first and not page[line:close].strip(" \t"):
            at, indent, before, after = line, page[line:close] + "  ", "", newline
        else:
            at, indent, before, after = close, "", newline, newline
        old, new = "", _marked(css, indent, newline)
        result = page[:at] + before + indent + new + after + page[at:]
        start = at + len(before) + len(indent)
        notes.append("added the design-tokens block at the end of the first <style>")
        for name, value in re.findall(r"""(?<![\w-])(media|type)\s*=\s*["']?([^"'>]*)""", attributes, re.I | re.A):
            if value.strip().lower() not in ("", "all" if name.lower() == "media" else "text/css"):
                notes.append("that <style> has a %s attribute, so check that the tokens apply" % name.lower())
    return result, old, new, notes + _cascade_notes(result, css, start, start + len(new))


def _cascade_notes(page, css, start, end):
    """What would keep the tokens from showing: a later declaration of one, or no var() that reads one."""
    names = set(re.findall(r"(--[a-z0-9-]+):", css))
    later = set()
    for _, first, last in styles(page):
        if last > end:
            for _, text in design_tokens.declarations(page[max(first, end):last]):
                later.add(text.partition(":")[0].strip())
    notes = []
    if later & names:
        notes.append("declared again after the block, so the page's value may win: %s"
                     % ", ".join(sorted(later & names)))
    read = set(re.findall(r"var\(\s*(--[A-Za-z0-9_-]+)", page[:start] + page[end:]))
    if not read & names:
        notes.append("the page reads no token variable (such as var(--color-text)), so it may look the same")
    return notes


def shown(text):
    """`text` safe for a terminal: printable ASCII and tabs stay, anything else is escaped."""
    return "".join(c if " " <= c <= "~" or c == "\t" else "\\x%02x" % ord(c) if ord(c) < 256 else ascii(c)[1:-1]
                   for c in text)


def diff_lines(old, new):
    def lines(text):
        return [line.rstrip("\r") for line in text.split("\n")] if text else []

    return [shown(line) for line in difflib.unified_diff(lines(old), lines(new), "block now", "block new",
                                                         lineterm="", n=3)]


# ---------------------------------------------------------------- command line

def _full(path):
    """`path` made absolute as the system reads it: abspath would drop a `link/..` or a trailing slash, and so name
    another file."""
    head, name = os.path.split(os.path.join(os.getcwd(), path))
    return os.path.join(os.path.realpath(head), name)


def _load_tokens(path):
    text = design_tokens._read(_full(path))
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise ThemeError("%s is not JSON" % ascii(path))
    design_tokens.validate(data)
    return data


def _read_page(path):
    full = _full(path)
    try:
        return safefs.read_bytes(os.path.dirname(full), full, LIMIT).decode(ENCODING)
    except (OSError, safefs.SafeFsError) as exc:
        raise ThemeError("cannot read %s: %s" % (ascii(path), getattr(exc, "reason", None) or exc.strerror))


def _target(page, out, in_place):
    """The absolute path to write. Without in_place it must not exist yet, so no file is ever replaced."""
    if in_place:
        return _full(page)
    stem, extension = os.path.splitext(page)
    target = _full(stem + ".themed" + extension if out is None else out)
    if os.path.islink(target):
        raise ThemeError("refused %s: it is a link" % ascii(target))
    if os.path.exists(target):
        if os.path.samefile(target, page):
            raise ThemeError("%s is the page itself; use --in-place to change it" % ascii(target))
        raise ThemeError("%s already exists; name another file with --out" % ascii(target))
    return target


def run_apply(tokens, page_path, out, in_place, dry_run):
    if out == "":
        raise ThemeError("--out needs a file name")
    data = _load_tokens(tokens)
    failed = [row for row in design_tokens.contrast_rows(data["colour"]) if row[3] < design_tokens.AA]
    if failed:
        for row in failed:
            print(design_tokens.row_line(row))
        print("%d pair(s) under AA, nothing written" % len(failed))
        return 1
    page = _read_page(page_path)
    target = _target(page_path, out, in_place)
    result, old, new, notes = themed(page, design_tokens.render_css(data))
    for note in notes:
        print(note)
    if in_place and result == page:
        print("nothing to change: %s already holds this block" % shown(target))
        return 0
    if dry_run:
        for line in diff_lines(old, new):
            print(line)
        print("dry run: nothing written to %s" % shown(target))
        return 0
    try:
        safefs.write_text_atomic(os.path.dirname(target), target, result, encoding=ENCODING)
    except (OSError, safefs.SafeFsError) as exc:
        raise ThemeError("cannot write %s: %s" % (ascii(target), getattr(exc, "reason", None) or exc.strerror))
    print("wrote %s%s" % (shown(target), " (replaced the page)" if in_place else ""))
    return 0


class _Parser(design_contrast._Parser):
    def error(self, message):
        self.exit(2, "design-theme: %s\n" % " ".join(message.split()))


def main(argv=None):
    ap = _Parser(prog="design-theme", description="Put a token set into the marked block of an existing page.",
                 epilog="Exit codes: 0 done, 1 a token pair is under AA, 2 bad input or a refused file or page.")
    sub = ap.add_subparsers(dest="command", metavar="apply", parser_class=_Parser)
    apply = sub.add_parser("apply", help="replace or add the design-tokens block of a page")
    apply.add_argument("tokens", metavar="TOKENS", help="a tokens.json")
    apply.add_argument("page", metavar="PAGE", help="an HTML file with a <style> element")
    where = apply.add_mutually_exclusive_group()
    where.add_argument("--out", metavar="FILE", help="new file to write (default: PAGE with .themed)")
    where.add_argument("--in-place", action="store_true", help="replace PAGE itself")
    apply.add_argument("--dry-run", action="store_true", help="print the diff of the block and write nothing")
    a = ap.parse_args(argv)
    if a.command is None:
        ap.error("use apply (see --help)")
    try:
        return run_apply(a.tokens, a.page, a.out, a.in_place, a.dry_run)
    except (ThemeError, design_tokens.TokensError) as exc:
        sys.stderr.write("design-theme: %s\n" % " ".join(str(exc).split()))
        return 2


if __name__ == "__main__":
    sys.exit(main())
