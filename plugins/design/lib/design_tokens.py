"""design-tokens: write one token file with light and dark colours, and check it for WCAG AA (stdlib only, Python 3.9).

Purpose: every page of a project shares one look, and no text and background pair in it is guessed.

Contract:
  design-tokens init --out DIR [--look neutral|warm|cool] [--from-css FILE]
    Writes DIR/tokens.json and DIR/tokens.css (format: references/tokens-format.md). --look picks the starting values
    (default neutral). --from-css reads the CSS custom properties of FILE, which is never changed, over that look.
    A pair under AA means exit 1 and nothing written. Existing token files are replaced, and the output says so.
    A FILE that is one of those two token files is refused.
  design-tokens check FILE
    FILE is a tokens.json. Prints one line per text and background pair and mode, with the ratio.
  Exit codes: 0 done and every pair passes AA normal text (4.5), 1 a pair is under it, 2 bad input, usage or a
  refused path (one line on stderr).

Both inputs are untrusted. Files are read and written through safefs, so a linked file is refused and nothing is
written outside DIR. Only hex colours and plain values (no url(), var(), braces, escapes) reach the CSS.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import design_contrast  # noqa: E402
from _vendor import safefs  # noqa: E402

AA = design_contrast.LEVELS[0][1]
MODES = ("light", "dark")
GROUPS = ("type", "space", "radius")
JSON_NAME, CSS_NAME = "tokens.json", "tokens.css"
MAX_PER_GROUP = 200


def _colours(**pairs):
    return {name.replace("_", "-"): {"light": light, "dark": dark} for name, (light, dark) in pairs.items()}


def _look(colour, heading, radius):
    sans = "system-ui, sans-serif"
    return {
        "version": 1,
        "colour": colour,
        "type": {"font-body": sans, "font-heading": heading, "font-mono": "ui-monospace, monospace",
                 "size-sm": "0.875rem", "size-base": "1rem", "size-lg": "1.25rem", "size-xl": "1.75rem",
                 "line-height": "1.5"},
        "space": {"xs": "0.25rem", "sm": "0.5rem", "md": "1rem", "lg": "1.5rem", "xl": "2.5rem"},
        "radius": dict(zip(("sm", "md", "lg"), radius)),
    }


LOOKS = {
    "neutral": _look(_colours(
        bg=("#ffffff", "#121212"), surface=("#f4f4f5", "#1e1e1f"), text=("#18181b", "#f4f4f5"),
        text_muted=("#52525b", "#b4b4bb"), link=("#1d4ed8", "#93c5fd"), accent=("#1d4ed8", "#93c5fd"),
        on_accent=("#ffffff", "#0b1220"), border=("#d4d4d8", "#3f3f46")),
        "system-ui, sans-serif", ("4px", "8px", "16px")),
    "warm": _look(_colours(
        bg=("#fdf8f1", "#1a1512"), surface=("#f6ede0", "#26201b"), text=("#2b211a", "#f5ebdd"),
        text_muted=("#5f5044", "#c4b5a5"), link=("#9a3412", "#fdba74"), accent=("#9a3412", "#fdba74"),
        on_accent=("#ffffff", "#2b1608"), border=("#e0d3c1", "#4a3f35")),
        "Georgia, serif", ("6px", "12px", "24px")),
    "cool": _look(_colours(
        bg=("#f8fbfc", "#0c1418"), surface=("#eaf2f4", "#152127"), text=("#0f2a33", "#e6f1f4"),
        text_muted=("#43616b", "#a3bec7"), link=("#0f5e6e", "#67d4e8"), accent=("#0f5e6e", "#67d4e8"),
        on_accent=("#ffffff", "#06232a"), border=("#c9dade", "#2f444c")),
        "system-ui, sans-serif", ("2px", "4px", "8px")),
}

_NAME = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
_HEX = re.compile(r"#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})")
_PLAIN = re.compile(r"[A-Za-z0-9 #,.%'\"()+*/_-]{1,200}")
_FUNCTIONS = ("calc", "clamp", "min", "max", "")  # "" is a bare group, allowed only inside one of the others
_ALIASES = {"background": "bg", "foreground": "text", "fg": "text"}


class _Parser(design_contrast._Parser):
    def error(self, message):
        self.exit(2, "design-tokens: %s\n" % " ".join(message.split()))  # one prefix for every subcommand


class TokensError(ValueError):
    """Bad input: one line on stderr, exit 2."""


def safe_value(value):
    """True when `value` can be written after `--name: ` without ending the declaration or loading anything."""
    if not isinstance(value, str) or not _PLAIN.fullmatch(value) or "/*" in value or "*/" in value:
        return False
    quote, depth = "", 0
    for i, char in enumerate(value):
        if quote:
            quote = "" if char == quote else quote
        elif char in "'\"":
            quote = char
        elif char == "(":
            name = re.search(r"[A-Za-z0-9_-]*$", value[:i]).group().lower()
            if name not in _FUNCTIONS or (not name and not depth):
                return False
            depth += 1
        elif char == ")":
            depth -= 1
            if depth < 0:
                return False
    return not quote and not depth


# ---------------------------------------------------------------- contrast gate

def _role(name, role):
    return name == role or name.startswith(role + "-")


def pairs_of(colour):
    """(text name, background name) for every pair the names promise, and the colours in no pair."""
    texts = [n for n in colour if _role(n, "text") or _role(n, "link")]
    grounds = [n for n in colour if _role(n, "bg") or _role(n, "surface")]
    pairs = [(t, g) for g in grounds for t in texts]
    pairs += [(n, n[3:]) for n in colour if n.startswith("on-")]
    used = {n for pair in pairs for n in pair}
    return pairs, [n for n in colour if n not in used]


def contrast_rows(colour):
    """[(mode, text, background, ratio)] for every pair in both modes."""
    rows = []
    for mode in MODES:
        for fg, bg in pairs_of(colour)[0]:
            ratio = design_contrast.contrast_ratio(design_contrast.parse_colour(colour[fg][mode]),
                                                   design_contrast.parse_colour(colour[bg][mode]))
            rows.append((mode, fg, bg, ratio))
    return rows


def row_line(row):
    mode, fg, bg, ratio = row
    return "%s  %s on %s  %s:1  %s" % (mode, fg, bg, design_contrast.format_ratio(ratio),
                                       "pass" if ratio >= AA else "fail")


def validate(data):
    """TokensError unless `data` has the documented shape."""
    if not isinstance(data, dict) or data.get("version") != 1:
        raise TokensError('not a version 1 token file')
    for group in ("colour",) + GROUPS:
        entries = data.get(group)
        if not isinstance(entries, dict) or len(entries) > MAX_PER_GROUP:
            raise TokensError("%s must be an object of at most %d tokens" % (group, MAX_PER_GROUP))
        for name, value in entries.items():
            if not _NAME.fullmatch(name):
                raise TokensError("bad token name in %s: %s (use a-z, 0-9 and -)" % (group, ascii(name[:80])))
            if group != "colour":
                if not safe_value(value):
                    raise TokensError("%s.%s is not a plain CSS value" % (group, name))
            elif not (isinstance(value, dict) and sorted(value) == ["dark", "light"]
                      and all(isinstance(v, str) and _HEX.fullmatch(v) for v in value.values())):
                raise TokensError("colour.%s needs light and dark, each #rgb or #rrggbb" % name)
    colour = data["colour"]
    for needed in ("text", "bg"):
        if needed not in colour:
            raise TokensError("colour.%s is missing" % needed)
    for name in colour:
        if name.startswith("on-") and name[3:] not in colour:
            raise TokensError("colour.%s has no colour.%s to sit on" % (name, ascii(name[3:])))


# ---------------------------------------------------------------- reading CSS

def declarations(css):
    """Yield (preludes of the enclosing blocks, declaration text) for the custom properties in `css`."""
    stack, buf, parens, i, n = [], [], 0, 0, len(css)
    while i < n:
        char = css[i]
        if css.startswith("/*", i):
            end = css.find("*/", i + 2)
            i = n if end < 0 else end + 2
            buf.append(" ")
            continue
        if char == "\\":  # an escaped quote or brace in a selector opens nothing
            buf.append(css[i:i + 2])
            i += 2
            continue
        if char in "'\"":
            j = i + 1
            while j < n and css[j] not in (char, "\n"):
                j += 2 if css[j] == "\\" else 1
            buf.append(css[i:j + 1])
            if j >= n or css[j] != char:
                buf.append("\\")  # an unterminated string: the backslash makes safe_value refuse it
            i = j + 1
            continue
        if char in "{}" or (char == ";" and not parens):
            text = "".join(buf).strip()
            if char == "{":
                stack.append(text)
            else:
                if text.startswith("--") and 0 < len(stack) <= 8:
                    yield tuple(stack), text
                if char == "}" and stack:
                    stack.pop()
            buf, parens = [], 0
        else:
            parens += {"(": 1, ")": -1 if parens else 0}.get(char, 0)
            buf.append(char)
        i += 1


def _scope(preludes):
    """(mode, rank) of a rule that sets page-wide values, else None. Rank 1 (:root, html) beats rank 0 (theme)."""
    media = None
    for prelude in preludes[:-1]:
        at = re.sub(r"\s+", "", prelude.lower())
        found = re.fullmatch(r"@media(?:screenand)?\(prefers-color-scheme:(light|dark)\)", at)
        if found:
            media = found.group(1)
        elif not at.startswith("@layer"):
            return None
    best = None
    for selector in preludes[-1].split(","):
        selector = re.sub(r"[\s'\"]+", "", selector.lower())
        scope = None
        if selector in (":root", "html"):
            scope = (media or "light", 1)
        elif media == "dark" and selector in (":root:not([data-theme=light])", "html:not([data-theme=light])"):
            scope = ("dark", 1)
        elif media is None:
            found = re.fullmatch(r"(?::root|html)?(?:\[data-theme=(light|dark)\]|\.(light|dark))", selector)
            if found:
                scope = (found.group(1) or found.group(2), 0)
        if scope and (best is None or scope[1] > best[1]):
            best = scope
    return best


def _token(name, value):
    """(group, token name) for a custom property, or None when it is not one this tool can hold."""
    if name == "radius":
        return "radius", "md"
    for prefix, group, keep in (("color-", "colour", False), ("colour-", "colour", False), ("type-", "type", False),
                                ("font-", "type", True), ("space-", "space", False), ("spacing-", "space", False),
                                ("radius-", "radius", False)):
        if name.startswith(prefix):
            short = name if keep else name[len(prefix):]
            break
    else:
        if not _HEX.fullmatch(value):
            return None
        group, short = "colour", name
    if group == "colour":
        if not _HEX.fullmatch(value):
            return None
        if short.startswith("on-"):
            short = "on-" + _ALIASES.get(short[3:], short[3:])
        short = _ALIASES.get(short, short)
    elif not safe_value(value):
        return None
    return (group, short) if _NAME.fullmatch(short) else None


def read_css(css):
    """-> ({mode: {(group, name): value}}, names of the skipped custom properties)."""
    found = {mode: {} for mode in MODES}
    skipped = []
    for preludes, text in declarations(css):
        scope = _scope(preludes)
        if not scope:
            continue
        prop, colon, value = text[2:].partition(":")
        if not colon:
            continue
        prop = prop.strip().lower()
        value = re.sub(r"\s*!\s*important$", "", " ".join(value.split()), flags=re.I)
        key = _token(prop, value) if _NAME.fullmatch(prop) else None
        if key is None:
            shown = "--" + prop if _NAME.fullmatch(prop) else "(a name with other characters)"
            if shown not in skipped:
                skipped.append(shown)
            continue
        mode, rank = scope
        if key not in found[mode] or rank >= found[mode][key][0]:
            found[mode][key] = (rank, value)
    return {mode: {k: v[1] for k, v in found[mode].items()} for mode in MODES}, skipped


def build(look, css=None):
    """-> (token data, notes for the user). `css` is the text of a project's style sheet."""
    data = json.loads(json.dumps(LOOKS[look]))
    if css is None:
        return data, []
    values, skipped = read_css(css)
    notes, filled = [], {mode: [] for mode in MODES}
    keys = list(values["light"]) + [k for k in values["dark"] if k not in values["light"]]
    for group, name in keys:
        light, dark = values["light"].get((group, name)), values["dark"].get((group, name))
        if group != "colour":
            if light is not None:
                data[group][name] = light
            continue
        pair = data["colour"].get(name)
        if pair is None:
            data["colour"][name] = {"light": light or dark, "dark": dark or light}
            continue
        for mode, value in (("light", light), ("dark", dark)):
            if value is None:
                filled[mode].append(name)
            else:
                pair[mode] = value
    notes.append("read %d value(s) from the CSS" % sum(len(values[mode]) for mode in MODES))
    for mode in MODES:
        if filled[mode]:
            notes.append("no %s value in the CSS, kept the %s look for: %s" % (mode, look, ", ".join(filled[mode])))
    if skipped:
        more = " and %d more" % (len(skipped) - 10) if len(skipped) > 10 else ""
        notes.append("skipped (not a hex colour or plain value): %s%s" % (", ".join(skipped[:10]), more))
    return data, notes


# ---------------------------------------------------------------- output

def render_css(data):
    def colours(mode, indent):
        return ["%s--color-%s: %s;" % (indent, name, pair[mode]) for name, pair in data["colour"].items()]

    def rule(selector, mode, scheme, indent="", extra=()):
        inner = indent + "  "
        return (["%s%s {" % (indent, selector), "%scolor-scheme: %s;" % (inner, scheme)]
                + colours(mode, inner) + [inner + line for line in extra] + [indent + "}"])

    rest = ["--%s-%s: %s;" % (group, name, value) for group in GROUPS for name, value in data[group].items()]
    lines = ["/* Written by design-tokens. */"]
    lines += rule(":root", "light", "light dark", extra=rest)
    lines += ["@media (prefers-color-scheme: dark) {"] + rule(":root", "dark", "dark", indent="  ") + ["}"]
    lines += rule(':root[data-theme="light"]', "light", "light") + rule(':root[data-theme="dark"]', "dark", "dark")
    return "\n".join(lines) + "\n"


def _read(path):
    full = os.path.abspath(path)
    try:
        return safefs.read_text(os.path.dirname(full), full).lstrip("﻿")
    except (OSError, safefs.SafeFsError) as exc:
        raise TokensError("cannot read %s: %s" % (ascii(path), getattr(exc, "reason", None) or exc.strerror))


def write_files(out, texts):
    """Write {file name: text} into `out`; look at every target first, so a refusal leaves nothing half written."""
    paths = [os.path.join(out, name) for name in texts]
    for path in paths:
        if os.path.islink(path) or (os.path.exists(path) and not os.path.isfile(path)):
            raise TokensError("refused %s: it is a link or not a regular file" % ascii(path))
    done = []
    try:
        for name, text in texts.items():
            existed = os.path.lexists(os.path.join(out, name))
            path = safefs.write_text_atomic(out, name, text)
            done.append("wrote %s%s" % (path, " (replaced)" if existed else ""))
    except (OSError, safefs.SafeFsError) as exc:
        raise TokensError("cannot write in %s: %s" % (ascii(out), getattr(exc, "reason", None) or exc.strerror))
    return done


def _refuse_own_source(out, source):
    """TokensError when `source` is a file init would replace: it is read-only."""
    for name in (JSON_NAME, CSS_NAME):
        try:
            same = os.path.samefile(os.path.abspath(source), os.path.join(os.path.realpath(out), name))
        except OSError:  # no such target yet
            continue
        if same:
            raise TokensError("refused --from-css %s: init would replace it, so read a copy or use another --out"
                              % ascii(source))


def run_init(out, look, from_css):
    if not out:
        raise TokensError("--out needs a folder")
    css = None
    if from_css is not None:
        css = _read(from_css)
        _refuse_own_source(out, from_css)
    data, notes = build(look, css)
    validate(data)
    for note in notes:
        print(note)
    failed = [row for row in contrast_rows(data["colour"]) if row[3] < AA]
    if failed:
        for row in failed:
            print(row_line(row))
        print("%d pair(s) under AA, nothing written" % len(failed))
        return 1
    for line in write_files(out, {JSON_NAME: json.dumps(data, indent=2) + "\n", CSS_NAME: render_css(data)}):
        print(line)
    return 0


def run_check(path):
    text = _read(path)
    try:
        data = json.loads(text)
    except (ValueError, RecursionError):
        raise TokensError("%s is not JSON" % ascii(path))
    validate(data)
    rows = contrast_rows(data["colour"])
    for row in rows:
        print(row_line(row))
    failed = sum(1 for row in rows if row[3] < AA)
    print("%d pairs, %d under AA" % (len(rows), failed))
    unchecked = pairs_of(data["colour"])[1]
    if unchecked:
        print("not checked: %s" % ", ".join(unchecked))
    return 1 if failed else 0


def main(argv=None):
    ap = _Parser(prog="design-tokens", description="Light and dark design tokens, checked for AA.",
                                 epilog="Exit codes: 0 every pair passes AA, 1 a pair is under it, 2 bad input.")
    sub = ap.add_subparsers(dest="command", metavar="init|check", parser_class=_Parser)
    init = sub.add_parser("init", help="write tokens.json and tokens.css")
    init.add_argument("--out", required=True, metavar="DIR", help="folder for the two files")
    init.add_argument("--look", choices=sorted(LOOKS), default="neutral", help="starting values")
    init.add_argument("--from-css", metavar="FILE", help="read this style sheet's variables over the look")
    check = sub.add_parser("check", help="check every text and background pair of a tokens.json")
    check.add_argument("file", metavar="FILE")
    a = ap.parse_args(argv)
    if a.command is None:
        ap.error("use init or check (see --help)")
    try:
        return run_init(a.out, a.look, a.from_css) if a.command == "init" else run_check(a.file)
    except TokensError as exc:
        sys.stderr.write("design-tokens: %s\n" % " ".join(str(exc).split()))
        return 2


if __name__ == "__main__":
    sys.exit(main())
