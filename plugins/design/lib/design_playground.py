"""design-playground: write one self-contained HTML explorer with controls and a live preview (stdlib only, Python 3.9).

Purpose: a visual choice is made by moving controls in a browser, and the choice comes back as text for Claude.

Contract:
  design-playground init --title T --out FILE [--force]
    T is 1 to 80 printable characters, HTML-escaped into the page; the page script reads it from the heading.
    Writes FILE: a controls panel, a preview and a "Copy settings" button that copies plain text. CSS and JS are
    inline, the page names no external URL, it follows light and dark, and it is one column at phone width. Its
    Content-Security-Policy stops it loading an outside resource, but not a link, a refresh or a script from
    leaving the page. The skill fills the four marked regions (controls, preview, preview-style, render).
    Refused: a FILE that exists (unless --force), a link (even with --force), anything that is not a regular file,
    a FILE that starts with a `~` the shell did not expand.
  Exit codes: 0 done, 2 bad input, usage or a refused path (one line on stderr, nothing written).

The file is written atomically through safefs.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import html
import os
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

MAX_TITLE = 80

# no `//`, link or address anywhere below: a test holds the page to that
PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:; form-action 'none'; base-uri 'none'">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>__TITLE__</title>
<style>
:root { color-scheme: light dark; }
* { box-sizing: border-box; }
body { margin: 0; padding: 1rem; font-family: system-ui, sans-serif; line-height: 1.5;
  background: Canvas; color: CanvasText; overflow-wrap: anywhere; }
h1 { margin: 0 0 1rem; font-size: 1.5rem; }
h2 { margin: 0 0 .5rem; font-size: 1.1rem; }
.layout { display: grid; gap: 1rem; grid-template-columns: minmax(0, 18rem) minmax(0, 1fr); align-items: start; }
.panel { border: 1px solid GrayText; border-radius: .5rem; padding: 1rem; min-width: 0; }
label { display: block; margin-bottom: .75rem; }
input, select, textarea, button { font: inherit; max-width: 100%; }
input[type="range"], select, textarea { width: 100%; }
button { min-height: 2.75rem; padding: 0 1rem; }
:focus-visible { outline: 3px solid Highlight; outline-offset: 2px; }
.copy { margin-top: 1rem; }
@media (max-width: 40rem) { .layout { grid-template-columns: minmax(0, 1fr); } }
/* preview-style:start */
#preview .sample { border: 1px dashed GrayText; padding: var(--spacing, 16px); }
/* preview-style:end */
</style>
</head>
<body>
<h1>__TITLE__</h1>
<main class="layout">
<section class="panel" aria-labelledby="controls-heading">
<h2 id="controls-heading">Controls</h2>
<form id="controls" autocomplete="off">
<!-- controls:start -->
<label>Spacing
<input type="range" name="spacing" min="0" max="48" value="16" data-unit="px">
</label>
<!-- controls:end -->
</form>
</section>
<section class="panel" aria-labelledby="preview-heading">
<h2 id="preview-heading">Preview</h2>
<div id="preview">
<!-- preview:start -->
<div class="sample">Stub. Replace this with the preview.</div>
<!-- preview:end -->
</div>
</section>
</main>
<section class="panel copy" aria-labelledby="settings-heading">
<h2 id="settings-heading">Settings</h2>
<textarea id="settings" readonly rows="6" aria-labelledby="settings-heading"></textarea>
<button type="button" id="copy">Copy settings</button>
<p id="status" role="status" aria-live="polite"></p>
</section>
<script>
(function () {
  "use strict";
  var form = document.getElementById("controls");
  var preview = document.getElementById("preview");
  var output = document.getElementById("settings");
  var status = document.getElementById("status");
  var title = document.querySelector("h1").textContent;
  var SKIP = ["fieldset", "button", "submit", "reset"];

  /* each named control is one setting; data-unit is added to its value */
  function read() {
    var found = Object.create(null);
    Array.prototype.forEach.call(form.elements, function (control) {
      var name = control.name, type = control.type;
      if (!name || control.disabled || SKIP.indexOf(type) >= 0) { return; }
      if (type === "radio" && !control.checked) { return; }
      if (type === "checkbox") { found[name] = control.checked ? "on" : "off"; return; }
      found[name] = control.value + (control.getAttribute("data-unit") || "");
    });
    return found;
  }

  function asText(settings) {
    var lines = Object.keys(settings).map(function (name) {
      return "- " + name + ": " + settings[name].replace(/[\\r\\n]+/g, " ");
    });
    return ["Settings for " + title + ":"].concat(lines).join("\\n");
  }

  /* render:start */
  function render(settings, preview) {}
  /* render:end */

  function update() {
    var settings = read();
    output.value = asText(settings);
    Object.keys(settings).forEach(function (name) {
      preview.style.setProperty("--" + name, settings[name]);
      preview.setAttribute("data-" + name, settings[name]);
    });
    render(settings, preview);
  }

  function byHand() {
    output.focus();
    output.select();
    status.textContent = "Copying is blocked here. The text is selected: copy it by hand.";
  }

  function changed() {
    status.textContent = "";
    update();
  }

  form.addEventListener("input", changed);
  form.addEventListener("change", changed);
  form.addEventListener("submit", function (event) { event.preventDefault(); });
  document.getElementById("copy").addEventListener("click", function () {
    update();
    if (!navigator.clipboard) { byHand(); return; }
    navigator.clipboard.writeText(output.value).then(function () { status.textContent = "Copied."; }, byHand);
  });
  update();
}());
</script>
</body>
</html>
"""


class PlaygroundError(ValueError):
    """Bad input or a refused path: one line on stderr, exit 2."""


def render_page(title):
    return PAGE.replace("__TITLE__", html.escape(title))  # one pass, so a title holding the marker stays as typed


def _shown(path):
    return path if path.isprintable() else ascii(path)


def _full(path):
    """`path` made absolute as the system reads it: abspath would drop a `link/..` or a trailing slash, and so name
    another file."""
    head, name = os.path.split(os.path.join(os.getcwd(), path))
    if name in ("", ".", ".."):
        raise PlaygroundError("--out needs a file name, not %s" % ascii(path))
    return os.path.join(os.path.realpath(head), name)


def run_init(title, out, force):
    title = title.strip()
    if not title or len(title) > MAX_TITLE or not title.isprintable():
        raise PlaygroundError("--title needs 1 to %d printable characters" % MAX_TITLE)
    if not out:
        raise PlaygroundError("--out needs a file name")
    if out.startswith("~") and os.path.expanduser(out) != out:  # a shell leaves a quoted `~` as typed
        raise PlaygroundError("~ is not expanded in %s; write the home folder in full" % ascii(out))
    target = _full(out)
    if os.path.islink(target):
        raise PlaygroundError("refused %s: it is a link" % ascii(target))
    existed = os.path.exists(target)
    if existed and not os.path.isfile(target):
        raise PlaygroundError("refused %s: it is not a regular file" % ascii(target))
    if existed and not force:
        raise PlaygroundError("%s already exists; name another file, or pass --force to replace it" % ascii(target))
    try:
        safefs.write_text_atomic(os.path.dirname(target), target, render_page(title))
    except (OSError, safefs.SafeFsError) as exc:
        why = getattr(exc, "reason", None) or exc.strerror
        raise PlaygroundError("cannot write %s: %s" % (ascii(target), why))
    print("wrote %s%s" % (_shown(target), " (replaced)" if existed else ""))
    return 0


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "design-playground: %s\n" % " ".join(message.split()))  # one prefix for every subcommand


def main(argv=None):
    parser = _Parser(prog="design-playground", description="Write one self-contained HTML explorer for an idea.",
                     epilog="Exit codes: 0 done, 2 bad input or a refused path.")
    commands = parser.add_subparsers(dest="command", required=True)
    init = commands.add_parser("init", help="write the page: controls, preview and a copy button")
    init.add_argument("--title", required=True, help="the heading of the page")
    init.add_argument("--out", required=True, metavar="FILE", help="the HTML file to write")
    init.add_argument("--force", action="store_true", help="replace FILE when it exists")
    args = parser.parse_args(argv)
    try:
        return run_init(args.title, args.out, args.force)
    except PlaygroundError as exc:
        sys.stderr.write("design-playground: %s\n" % " ".join(str(exc).split()))
        return 2


if __name__ == "__main__":
    sys.exit(main())
