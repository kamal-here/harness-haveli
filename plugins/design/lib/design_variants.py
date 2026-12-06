"""design-variants: scaffold three static variants of one screen with an index to compare them (stdlib only, Python 3.9).

Purpose: a layout is picked by looking at real alternatives side by side, and the comparison files leave no trace.

Contract:
  design-variants init --name N --out DIR [--tokens FILE]
    N is the screen name, 1 to 80 printable characters. DIR must be missing or empty. Writes index.html (the three
    variants side by side), variant-a.html, variant-b.html, variant-c.html and the manifest .design-variants.json.
    Each stub links FILE by a relative path. Without --tokens, FILE is ./tokens.css when that is a regular file.
  design-variants clean --out DIR [--keep a|b|c]
    Deletes the files named in the manifest, then the manifest. Nothing else is touched and DIR stays.
    With --keep, the chosen variant is first copied to chosen.html in DIR (refused when chosen.html exists), so it
    survives; the other pages and the manifest are deleted as before.
  Exit codes: 0 done, 2 bad input, usage or a refused path (one line on stderr, nothing deleted on a refusal).

The manifest is untrusted: it may name only the four page files. Files are read, written and removed through safefs,
and a linked DIR or file is refused. FILE is linked, never read.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import urllib.parse

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

INDEX = "index.html"
VARIANTS = tuple(("variant-%s.html" % letter, "Variant %s" % letter.upper()) for letter in "abc")
PAGES = (INDEX,) + tuple(name for name, _ in VARIANTS)
MANIFEST = ".design-variants.json"
CHOSEN = "chosen.html"
KEEP_LIMIT = 1 << 20
MANIFEST_LIMIT = 4096
TOKENS = "tokens.css"
MAX_NAME = 80


class VariantsError(ValueError):
    """Bad input or a refused path: one line on stderr, exit 2."""


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "design-variants: %s\n" % " ".join(message.split()))  # one prefix for every subcommand


def _why(exc):
    return getattr(exc, "reason", None) or getattr(exc, "strerror", None) or type(exc).__name__


# ---------------------------------------------------------------- pages

def _page(title, head, body):
    return ("<!doctype html>\n"
            '<html lang="en">\n'
            "<head>\n"
            '<meta charset="utf-8">\n'
            '<meta name="viewport" content="width=device-width, initial-scale=1">\n'
            "<title>%s</title>\n%s</head>\n"
            "<body>\n%s</body>\n"
            "</html>\n" % (title, head, body))


def render_variant(screen, label, tokens_href):
    link = '<link rel="stylesheet" href="%s">\n' % html.escape(tokens_href) if tokens_href else ""
    style = ("<style>\n"
             "body { margin: 0; padding: var(--space-md, 1rem); font-family: var(--type-font-body, system-ui, sans-serif);\n"
             "  background: var(--color-bg, Canvas); color: var(--color-text, CanvasText); }\n"
             "</style>\n")
    title = "%s: %s" % (html.escape(screen), label)
    body = "<main>\n<h1>%s</h1>\n<p>Stub. Replace this with the layout.</p>\n</main>\n" % title
    return _page(title, link + style, body)


def render_index(screen):
    style = ("<style>\n"
             ":root { color-scheme: light dark; }\n"
             "body { margin: 0; padding: 1rem; font-family: system-ui, sans-serif; }\n"
             ".variants { display: grid; gap: 1rem; grid-template-columns: repeat(auto-fit, minmax(22rem, 1fr)); }\n"
             "iframe { width: 100%; height: 80vh; border: 1px solid GrayText; }\n"
             "</style>\n")
    cells = "".join(
        '<section>\n<h2><a href="%s">%s</a></h2>\n'
        '<iframe src="%s" title="%s" sandbox="allow-same-origin"></iframe>\n</section>\n' % (name, label, name, label)
        for name, label in VARIANTS)
    title = "%s: three variants" % html.escape(screen)
    return _page(title, style, '<h1>%s</h1>\n<div class="variants">\n%s</div>\n' % (title, cells))


# ---------------------------------------------------------------- init

def _folder(out):
    """The absolute out folder; refused when it is a link."""
    if not out:
        raise VariantsError("--out needs a folder")
    full = os.path.abspath(out)  # also drops a trailing separator, which would hide a link from islink
    if os.path.islink(full):
        raise VariantsError("refused %s: it is a link" % ascii(out))
    return full


def _require_empty(full):
    if not os.path.lexists(full):
        return
    if not os.path.isdir(full):
        raise VariantsError("refused %s: it is not a folder" % ascii(full))
    try:
        entries = os.listdir(full)
    except OSError as exc:
        raise VariantsError("cannot read %s: %s" % (ascii(full), _why(exc)))
    if entries:
        raise VariantsError("refused %s: --out must be a new or empty folder" % ascii(full))


def _is_plain_file(path):
    return os.path.isfile(path) and not os.path.islink(path)


def _find_tokens(tokens):
    """The absolute path of the token style sheet, or None. A named one that is not a plain file is refused."""
    if tokens is None:
        full = os.path.abspath(TOKENS)
        return full if _is_plain_file(full) else None
    if not _is_plain_file(tokens):
        raise VariantsError("refused --tokens %s: not a plain file" % ascii(tokens))
    return os.path.abspath(tokens)


def _href(tokens, folder):
    try:
        relative = os.path.relpath(os.path.realpath(tokens), os.path.realpath(folder))
        return urllib.parse.quote(relative.replace(os.sep, "/"))
    except ValueError as exc:  # another drive, or a name that is not valid text
        raise VariantsError("cannot link %s from %s: %s" % (ascii(tokens), ascii(folder), type(exc).__name__))


def run_init(name, out, tokens):
    screen = name.strip()
    if not screen or len(screen) > MAX_NAME or not screen.isprintable():
        raise VariantsError("--name needs 1 to %d printable characters" % MAX_NAME)
    folder = _folder(out)
    _require_empty(folder)
    found = _find_tokens(tokens)
    href = _href(found, folder) if found else None
    texts = {MANIFEST: json.dumps({"version": 1, "files": list(PAGES)}) + "\n", INDEX: render_index(screen)}
    for page, label in VARIANTS:
        texts[page] = render_variant(screen, label, href)
    try:
        for file_name, text in texts.items():  # the manifest first, so clean can remove a half-written set
            print("wrote %s" % safefs.write_text_atomic(folder, file_name, text))
    except (OSError, safefs.SafeFsError) as exc:
        raise VariantsError("cannot write in %s: %s" % (ascii(folder), _why(exc)))
    print("linked %s" % found if found else "no %s found, so the stubs link none" % TOKENS)
    return 0


# ---------------------------------------------------------------- clean

def _listed(folder):
    """The page files the manifest names; refused when it is missing, unreadable or names anything else."""
    try:
        data = json.loads(safefs.read_text(folder, MANIFEST, limit=MANIFEST_LIMIT))
    except FileNotFoundError:
        raise VariantsError("no %s in %s, nothing deleted" % (MANIFEST, ascii(folder)))
    except (OSError, ValueError, RecursionError) as exc:  # SafeFsError is a ValueError
        raise VariantsError("cannot read %s: %s, nothing deleted" % (MANIFEST, _why(exc)))
    files = data.get("files") if isinstance(data, dict) else None
    if not isinstance(files, list) or not all(isinstance(f, str) and f in PAGES for f in files):
        raise VariantsError("%s names other files than the four pages, nothing deleted" % MANIFEST)
    return files


def run_clean(out, keep=None):
    if keep is not None and keep not in ("a", "b", "c"):
        raise VariantsError("--keep takes a, b or c")
    folder = _folder(out)
    if not os.path.isdir(folder):
        raise VariantsError("no folder %s, nothing deleted" % ascii(out))
    present = [os.path.join(folder, name) for name in _listed(folder)]
    present = [path for path in present if os.path.lexists(path)]
    for path in present:  # look at every target first, so a refusal deletes nothing
        if not _is_plain_file(path):
            raise VariantsError("refused %s: not a plain file, nothing deleted" % ascii(path))
    picked = None
    if keep is not None:
        picked = os.path.join(folder, "variant-%s.html" % keep)
        if picked not in present:
            raise VariantsError("no variant-%s.html to keep, nothing deleted" % keep)
        if os.path.lexists(os.path.join(folder, CHOSEN)):
            raise VariantsError("refused: %s already exists, nothing deleted" % CHOSEN)
    if picked:  # the copy is whole before the original goes: a failure here leaves every page in place
        try:
            text = safefs.read_text(folder, picked, limit=KEEP_LIMIT, errors="strict")
            print("kept %s" % safefs.write_text_atomic(folder, CHOSEN, text))
        except (OSError, ValueError, safefs.SafeFsError) as exc:  # ValueError: not valid UTF-8
            raise VariantsError("cannot keep %s: %s, nothing deleted" % (ascii(picked), _why(exc)))
    try:
        for path in present + [os.path.join(folder, MANIFEST)]:
            if safefs.remove_file(folder, path):
                print("deleted %s" % path)
    except (OSError, safefs.SafeFsError) as exc:
        raise VariantsError("cannot delete in %s: %s" % (ascii(folder), _why(exc)))
    return 0


# ---------------------------------------------------------------- command line

def main(argv=None):
    parser = _Parser(prog="design-variants", description="Scaffold three static variants of one screen to compare.")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="write index.html and three variant stubs into a new or empty folder")
    init.add_argument("--name", required=True, help="the screen name")
    init.add_argument("--out", required=True, help="a new or empty folder")
    init.add_argument("--tokens", help="the tokens.css to link (default: ./tokens.css when present)")
    clean = commands.add_parser("clean", help="delete only the files init wrote")
    clean.add_argument("--out", required=True, help="the folder init wrote")
    clean.add_argument("--keep", help="a, b or c: keep that variant as %s" % CHOSEN)
    args = parser.parse_args(argv)
    try:
        if args.command == "init":
            return run_init(args.name, args.out, args.tokens)
        return run_clean(args.out, args.keep)
    except VariantsError as exc:
        print("design-variants: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
