"""V9: vl-html writes one self-contained HTML page with the report and payoff numbers."""
import contextlib
import datetime
import html.parser
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
import vl_html  # noqa: E402
import vl_report  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "html", "SKILL.md")
BIN = os.path.join(PLUGIN, "scripts", "vl-html")
TODAY = datetime.date(2026, 11, 20)
# obviously fake prices, USD per million tokens
FAKE = {"currency": "USD", "tables": [{"from": "2026-01-01", "models": {"model-alpha": {
    "input": 1, "output": 2, "cache_read": 3, "cache_write_5m": 4, "cache_write_1h": 5}}}]}
M = 1000000


def row(session="s1", model="model-alpha", ts="2026-11-20T12:00:00.000Z", i=M, **extra):
    d = {"ts": ts, "session": session, "project": "p", "request_id": "r", "model": model, "effort": "",
         "input": i, "output": 0, "cache_read": 0, "cache_creation": 0}
    d.update(extra)
    return d


def out(session="s1", kind="revenue", est="10", unit="USD", conf="low", ts="2026-11-20T10:00:00Z", **extra):
    d = {"ts": ts, "session": session, "kind": kind, "estimate": est, "unit": unit, "confidence": conf, "note": ""}
    if kind == "none":
        d.update(estimate=None, unit=None)
    d.update(extra)
    return d


class Cells(html.parser.HTMLParser):
    """Table rows as lists of cell text, plus every tag seen."""

    def __init__(self):
        super().__init__()
        self.rows, self.tags, self.title = [], [], ""
        self._row = self._cell = None
        self._in_title = self._seen_title = False

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        if tag == "tr":
            self._row = []
        elif tag in ("td", "th") and self._row is not None:
            self._cell = []
        elif tag == "title" and not self._seen_title:
            self._in_title = self._seen_title = True

    def handle_endtag(self, tag):
        if tag in ("td", "th") and self._cell is not None:
            self._row.append("".join(self._cell))
            self._cell = None
        elif tag == "tr" and self._row is not None:
            self.rows.append(self._row)
            self._row = None
        elif tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._cell is not None:
            self._cell.append(data)
        if self._in_title:
            self.title += data


class Env(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        os.makedirs(self.data)
        self.outdir = os.path.join(self.tmp, "o")
        os.makedirs(self.outdir)
        self.out = os.path.join(self.outdir, "r.html")

    def ledger(self, rows, outcomes=None):
        with open(os.path.join(self.data, "rows.jsonl"), "w") as f:
            for r in rows:
                f.write(json.dumps(r) + "\n")
        if outcomes is not None:
            with open(os.path.join(self.data, "outcomes.jsonl"), "w") as f:
                for o in outcomes:
                    f.write(json.dumps(o) + "\n")

    def prices(self, raw=None):
        p = os.path.join(self.tmp, "prices.json")
        with open(p, "w") as f:
            f.write(raw if raw is not None else json.dumps(FAKE))
        return p

    def run_main(self, mod, argv):
        o, e = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(o), contextlib.redirect_stderr(e):
            try:
                code = mod.main(argv, today=TODAY)
            except SystemExit as x:
                code = x.code
        return code, o.getvalue(), e.getvalue()

    def html(self, *args, out=None, prices=True, data=None):
        a = ["--data", data or self.data, "--out", self.out if out is None else out] + list(args)
        if prices:
            a += ["--prices", self.prices()]
        return self.run_main(vl_html, a)

    def page(self, *args):
        code, o, e = self.html(*args)
        self.assertEqual((code, e), (0, ""))
        with open(self.out, encoding="utf-8") as f:
            return f.read()

    def cells(self, page):
        p = Cells()
        p.feed(page)
        return p


ODD = ["<script>alert(1)</script>", "a\"b'c&d", "line1\nline2", "x y z", "<img src=x onerror=1>",
       "n" * 100000]


class Escaping(Env):
    def test_odd_names_are_escaped_and_cleaned_everywhere(self):
        rows = [row(session=n, model=n, agent="a%d" % i, agent_type=n) for i, n in enumerate(ODD)]
        outs = [out(session=n, unit=n, conf=n, note="SECRETNOTE <b>") for n in ODD]
        self.ledger(rows, outs)
        page = self.page("--days", "30")
        self.assertNotIn("<script", page)
        self.assertNotIn("<img", page)
        self.assertNotIn("onerror=1>", page)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", page)
        self.assertIn("a&quot;b&#x27;c&amp;d", page)
        self.assertNotIn(" ", page)
        self.assertNotIn(" ", page)
        self.assertNotIn("line1\nline2", page)
        self.assertIn("line1_line2", page)
        self.assertNotIn("n" * 41, page)          # huge names are cut
        self.assertLess(len(page), 200000)
        self.assertNotIn("SECRETNOTE", page)
        p = self.cells(page)
        self.assertEqual(p.tags.count("html"), 1)

    def test_quote_in_name_cannot_break_an_attribute(self):
        n = '"><svg onload=alert(1)>'
        self.ledger([row(session=n, model=n, agent="a", agent_type=n)])
        page = self.page()
        self.assertNotIn("<svg onload", page)
        self.assertNotIn('aria-label=""><', page)
        self.assertIn("&quot;&gt;&lt;svg", page)


NASTY = ["<", ">", '"', "'", "&", "`", "</svg>", "<!--", "--!>", "]]>", "<![CDATA[x]]>", "a\x00b", "a\x1bb",
         "a\u2028b", "\u202eevil", "</title><script>alert(1)</script>", '" onload="x', "' onmouseover='x",
         "javascript:alert(1)", "data:text/html,x", "<svg/onload=1>", "&lt;", "x" * 100000]
TAGS = {"html", "head", "meta", "title", "style", "body", "h1", "h2", "h3", "p", "section", "div", "table", "tr",
        "th", "td", "svg", "text", "rect", "ul", "li"}
ATTRS = {"lang", "charset", "name", "content", "class", "scope", "viewbox", "role", "aria-label", "x", "y", "width",
         "height", "rx"}


class Structure(html.parser.HTMLParser):
    """Records anything outside the page's own vocabulary: a tag, an attribute, a comment, a declaration, a bad nest."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.stack, self.bad, self.text = [], [], []

    def handle_starttag(self, tag, attrs):
        if tag not in TAGS:
            self.bad.append(("tag", tag))
        for k, v in attrs:
            if k not in ATTRS or v is None or "<" in v or ">" in v:
                self.bad.append(("attr", k, v))
        if tag != "meta":
            self.stack.append(tag)

    def handle_startendtag(self, tag, attrs):
        if tag != "rect":
            self.bad.append(("selfclosing", tag))
        self.handle_starttag(tag, attrs)
        self.stack.pop()

    def handle_endtag(self, tag):
        if not self.stack or self.stack[-1] != tag:
            self.bad.append(("nest", tag, self.stack[-2:]))
        else:
            self.stack.pop()

    def handle_comment(self, data):
        self.bad.append(("comment", data))

    def unknown_decl(self, data):
        self.bad.append(("decl", data))

    def handle_pi(self, data):
        self.bad.append(("pi", data))

    def handle_data(self, data):
        self.text.append(data)


class WellFormed(Env):
    def test_hostile_names_leave_the_tag_sequence_and_attributes_alone(self):
        rows = [row(session=n, model=n, agent="a%d" % i, agent_type=n) for i, n in enumerate(NASTY)]
        self.ledger(rows, [out(session=n, unit=n, conf=n, note="SECRETNOTE" + n) for n in NASTY])
        page = self.page("--days", "3650")
        st = Structure()
        st.feed(page)
        st.close()
        self.assertEqual(st.bad, [])
        self.assertEqual(st.stack, [])
        for raw in ("\x00", "\x1b", "\u2028", "\u202e", "<!--", "]]>", "SECRETNOTE"):
            self.assertNotIn(raw, page)
        # the only angle brackets left are tags; a name shows as text, never as markup
        self.assertEqual(len(re.findall(r"<script|<img|<iframe|<link|<object|<form", page, re.I)), 0)
        self.assertIn("&lt;/svg&gt;", page)
        self.assertEqual(page.count("</svg>"), page.count("<svg "))

    def test_value_text_in_svg_is_escaped(self):
        # the same model priced on one day and not priced (before the first table) on another: ">= $X (some unknown)"
        self.ledger([row(session="s1"), row(session="s1", ts="2025-12-31T00:00:00Z")])
        page = self.page("--days", "3650")
        svgs = re.findall(r"<svg.*?</svg>", page, re.S)
        self.assertTrue(svgs)
        self.assertTrue(any("&gt;= $" in svg for svg in svgs))
        for svg in svgs:
            self.assertNotIn(">= $", svg)
        st = Structure()
        st.feed(page)
        self.assertEqual(st.bad, [])


class SelfContained(Env):
    def setUp(self):
        super().setUp()
        self.ledger([row(session="s1", agent="a1", agent_type="reviewer"), row(session="s2", model="no-price")],
                    [out(session="s1")])
        self.page_text = self.page("--days", "30")

    def test_no_external_reference_or_script(self):
        for bad in ("http", "src=", "<script", "@import", "url(", "href", "<link", "<iframe", "<img", "<object",
                    "javascript:", "xlink"):
            self.assertNotIn(bad, self.page_text.lower(), bad)
        self.assertIsNone(re.search(r"\son[a-z]+\s*=", self.page_text))

    def test_title_viewport_and_color_schemes(self):
        p = self.cells(self.page_text)
        self.assertEqual(p.title.strip(), "value-ledger report")
        self.assertIn('name="viewport" content="width=device-width', self.page_text)
        self.assertIn("prefers-color-scheme: dark", self.page_text)
        self.assertTrue(self.page_text.startswith("<!DOCTYPE html>"))

    def test_every_bar_is_labelled_with_its_value(self):
        for svg in re.findall(r"<svg.*?</svg>", self.page_text, re.S):
            rects = svg.count("<rect")
            self.assertGreater(rects, 0)
            self.assertEqual(svg.count('class="val"'), rects)
            self.assertEqual(svg.count('class="lbl"'), rects)
        self.assertIn("unknown", re.findall(r"<svg.*?</svg>", self.page_text, re.S)[0])

    def test_no_savings_roi_or_counterfactual(self):
        low = self.page_text.lower()
        for bad in ("saved", "savings", "roi", "return on", "counterfactual", "would have"):
            self.assertNotIn(bad, low, bad)


class Contrast(unittest.TestCase):
    """Colours are checked with the WCAG 2.1 contrast ratio: text 4.5:1 and bar fill against the page 3:1."""

    @staticmethod
    def lum(h):
        c = [int(h[i:i + 2], 16) / 255 for i in (1, 3, 5)]
        c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
        return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]

    def ratio(self, a, b):
        la, lb = sorted((self.lum(a), self.lum(b)), reverse=True)
        return (la + 0.05) / (lb + 0.05)

    def themes(self):
        css = vl_html.CSS
        light = dict(re.findall(r"--([a-z]+):(#[0-9a-f]{6})", css.split("@media")[0]))
        dark = dict(re.findall(r"--([a-z]+):(#[0-9a-f]{6})", css.split("@media")[1].split("}")[0]))
        return {"light": light, "dark": dark}

    def test_ratios_in_both_themes(self):
        for name, t in self.themes().items():
            self.assertGreaterEqual(self.ratio(t["fg"], t["bg"]), 4.5, name)
            self.assertGreaterEqual(self.ratio(t["muted"], t["bg"]), 4.5, name)
            self.assertGreaterEqual(self.ratio(t["fg"], t["head"]), 4.5, name)
            self.assertGreaterEqual(self.ratio(t["bar"], t["bg"]), 3.0, name)
            self.assertGreaterEqual(self.ratio(t["line"], t["bg"]), 1.4, name)

    def test_no_text_sits_on_a_bar(self):
        # the value label starts after the bar (x = width + 6), so its colour is measured against the page
        page = vl_html.bars("t", [("n", 50, "v")])
        self.assertIn('<rect class="bar" x="0"', page)
        self.assertIn('<text class="val" x="56"', page)


class EmptyLedger(Env):
    def test_no_ledger_files(self):
        page = self.page()
        self.assertIn("no rows", page)
        self.assertIn("</html>", page)
        self.assertNotIn("<svg", page)

    def test_empty_rows_file_with_days(self):
        self.ledger([], [])
        page = self.page("--days", "7")
        self.assertIn("no rows", page)
        self.assertIn("last 7 UTC days", page)

    def test_only_old_rows_in_window(self):
        self.ledger([row(ts="2026-01-02T00:00:00Z")])
        self.assertIn("no rows", self.page("--days", "3"))

    def test_undated_only(self):
        self.ledger([row(ts="garbage")])
        page = self.page()
        self.assertEqual(page.count("no dated rows"), 2)        # the report part and the payoff part
        self.assertIn("undated: 1 rows", page)


class Agreement(Env):
    """The page shows the same numbers and wording as `vl-report` and `vl-report --payoff` on the same rows."""

    def setUp(self):
        super().setUp()
        rows = [row(session="s1", i=M), row(session="s1", model="model-alpha", i=3 * M, agent="g1",
                                              agent_type="reviewer"),
                row(session="s2", model="no-price", i=2 * M), row(session="s3", i=1234567, output=99),
                row(session="s3", model="no-price", i=5, agent="g2", agent_type="builder"),
                row(session="s4", i=7), row(session="s5", ts="nope", i=1)]
        outs = [out(session="s1", est="10.50"), out(session="s1", kind="quality", est="2", unit="pts", conf="med"),
                out(session="s2", kind="none"), out(session="s3", kind="revenue", est="5", unit="USD", conf="low"),
                out(session="ghost", kind="reach")]
        self.ledger(rows, outs)
        from vl_report import main as report_main  # noqa: F401
        self.report_main = report_main

    def text(self, *args):
        code, o, e = self.run_main(vl_report, ["--data", self.data, "--prices", self.prices()] + list(args))
        self.assertEqual(code, 0, e)
        return o

    def test_report_tables_match_line_for_line(self):
        text = self.text("--days", "30")
        p = self.cells(self.page("--days", "30"))
        norm = [" ".join(l.split()) for l in text.splitlines()]
        report_rows = [r for r in p.rows if r[0] not in ("model", "type", "session", "kind", "sessions")]
        self.assertGreaterEqual(len(report_rows), 8)
        matched = 0
        for r in report_rows:
            joined = " ".join(c for c in r if c)
            if joined in norm:
                matched += 1
        # by model (4), by type (2), top sessions (4) match the report line for line: one changed number fails this
        self.assertGreaterEqual(matched, 10)

    def test_payoff_tables_match_line_for_line(self):
        code, text, e = self.run_main(vl_report, ["--payoff", "--data", self.data, "--prices", self.prices(),
                                                    "--days", "30"])
        self.assertEqual(code, 0, e)
        norm = [" ".join(l.split()) for l in text.splitlines()]
        p = self.cells(self.page("--days", "30"))
        kind_rows = [r for r in p.rows if r[0] in ("revenue", "time-saved", "reach", "quality", "none")
                     or (r[0] == "" and len(r) == 8)]
        self.assertEqual(len(kind_rows), 3)
        for r in kind_rows:
            self.assertIn(" ".join(c for c in r if c), norm)
        untagged = [r for r in p.rows if len(r) == 8 and r[0].isdigit() and r[1].isdigit() and r[0] != ""
                    and r[2].isdigit() and r[3].isdigit()]
        self.assertEqual(len(untagged), 1)
        line = [l for l in norm if l.startswith("untagged spend:")][0]
        self.assertNotIn("-", untagged[0])
        self.assertEqual(line, "untagged spend: %s of %s sessions, %s of %s tokens (%s), cost %s of %s (%s of known cost)"
                         % tuple(untagged[0]))
        top = [r for r in p.rows if len(r) == 3 and r[0] not in ("session",)]
        for r in top:
            self.assertIn(" ".join(r), norm)
        self.assertIn("total tokens", line + " ".join(norm))
        for l in norm:
            if l.startswith(("unknown cost:", "undated:", "no rows:")):
                self.assertIn(l, self.cells_text())

    def cells_text(self):
        with open(self.out, encoding="utf-8") as f:
            return re.sub(r"<[^>]+>", "", f.read()).replace("&gt;", ">").replace("&#x27;", "'")

    def test_unknown_and_partial_unknown_costs_are_kept(self):
        page = self.page("--days", "30")
        self.assertIn(">unknown<", page)
        self.assertIn("&gt;= $", page)
        self.assertIn("(some unknown)", page)

    def test_shares_are_tenths_of_a_percent(self):
        p = self.cells(self.page("--days", "30"))
        shares = [c for r in p.rows for c in r if re.fullmatch(r"[0-9]+\.[0-9]%", c)]
        self.assertTrue(shares)
        for c in shares:
            self.assertRegex(c, r"^[0-9]{1,3}\.[0-9]%$")

    def test_bar_widths_follow_the_tokens(self):
        page = self.page("--days", "30")
        svg = re.findall(r"<svg.*?</svg>", page, re.S)[0]
        widths = [int(w) for w in re.findall(r'<rect class="bar" x="0" y="\d+" width="(\d+)"', svg)]
        p = self.cells(page)
        toks = [int(r[2]) for r in p.rows if r[1] in ("main", "subagent")]
        total = sum(toks)
        self.assertEqual(widths, [max((t * vl_html.BAR_MAX + total // 2) // total, 1) for t in toks])   # a bar is at least 1 wide
        self.assertEqual(vl_html.share_width(5, 0), 0)

    def test_cost_bar_widths(self):
        from decimal import Decimal
        a, b, c = vl_report.Group(), vl_report.Group(), vl_report.Group()
        a.add(1, Decimal("4"))
        b.add(1, Decimal("1"))
        c.add(1, None)
        top = Decimal("4")
        self.assertEqual([vl_html.cost_width(g, top) for g in (a, b, c)], [110, 28, 0])
        self.assertEqual(vl_html.cost_width(a, Decimal(0)), 0)

    def test_notes_and_labels_say_what_the_text_report_says(self):
        self.ledger([row(session="s1")], [])
        code, text, e = self.run_main(vl_report, ["--payoff", "--data", self.data, "--prices", self.prices(),
                                                    "--days", "30"])
        line = [l for l in text.splitlines() if l.startswith("no outcomes recorded")][0]
        self.assertIn(line, self.cells_text_of(self.page("--days", "30")))
        self.ledger([row(session="s1"), row(session="s2")], [out(session="s1", kind="none")])
        page = self.cells_text_of(self.page("--days", "30"))
        self.assertIn("kind none counts as tagged", page)
        self.ledger([row(session="s1")], [out(session="s1")])
        self.assertIn("none, every session has an outcome", self.cells_text_of(self.page("--days", "30")))

    @staticmethod
    def cells_text_of(page):
        return re.sub(r"<[^>]+>", "", page).replace("&gt;", ">").replace("&#x27;", "'")

    def test_without_days_matches_report_without_window(self):
        text = self.text("--days", "36500")
        p = self.cells(self.page())
        norm = [" ".join(l.split()) for l in text.splitlines()]
        first = [r for r in p.rows if r[1] in ("main", "subagent")]
        self.assertEqual(len(first), 4)
        for r in first:
            self.assertIn(" ".join(r), norm)


class OutRefusals(Env):
    def refused(self, out, *extra, data=None):
        code, o, e = self.html(*extra, out=out, data=data)
        self.assertEqual(code, 2, (out, e))
        self.assertEqual(o, "")
        self.assertEqual(len(e.strip().splitlines()), 1, e)
        self.assertNotIn("Traceback", e)
        self.assertTrue(e.startswith("vl-html:"))
        return e

    def test_empty_and_blank(self):
        self.refused("")
        self.refused("   ")

    def test_directory(self):
        self.refused(self.outdir)

    def test_link_even_to_a_file(self):
        target = os.path.join(self.outdir, "t.html")
        with open(target, "w") as f:
            f.write("keep")
        link = os.path.join(self.outdir, "l.html")
        os.symlink(target, link)
        self.refused(link)
        with open(target) as f:
            self.assertEqual(f.read(), "keep")

    def test_dangling_link(self):
        link = os.path.join(self.outdir, "d.html")
        os.symlink(os.path.join(self.outdir, "nowhere"), link)
        self.refused(link)
        self.assertFalse(os.path.exists(os.path.join(self.outdir, "nowhere")))

    def test_parent_missing(self):
        self.refused(os.path.join(self.tmp, "nope", "r.html"))
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nope")))

    def test_parent_is_a_file(self):
        f = os.path.join(self.tmp, "afile")
        open(f, "w").close()
        self.refused(os.path.join(f, "r.html"))

    def test_inside_data_folder(self):
        self.refused(os.path.join(self.data, "r.html"))
        self.assertEqual(os.listdir(self.data), [])

    def test_inside_data_folder_through_a_linked_parent(self):
        link = os.path.join(self.tmp, "dl")
        os.symlink(self.data, link)
        self.refused(os.path.join(link, "r.html"))
        self.assertEqual(os.listdir(self.data), [])

    def test_inside_data_folder_written_in_another_letter_case(self):
        other = os.path.join(self.tmp, "DATA")
        if not os.path.isdir(other):
            self.skipTest("the disk tells upper and lower case apart")
        self.refused(os.path.join(other, "r.html"))
        self.assertEqual(os.listdir(self.data), [])

    def test_inside_projects_folder_through_a_linked_home(self):
        home = os.path.join(self.tmp, "home")
        proj = os.path.join(home, ".claude", "projects")
        os.makedirs(proj)
        link = os.path.join(self.tmp, "pl")
        os.symlink(proj, link)
        with mock.patch.dict(os.environ, {"HOME": home}):
            self.refused(os.path.join(link, "r.html"))
        self.assertEqual(os.listdir(proj), [])

    def test_inside_projects_folder(self):
        home = os.path.join(self.tmp, "home")
        proj = os.path.join(home, ".claude", "projects")
        os.makedirs(proj)
        with mock.patch.dict(os.environ, {"HOME": home}):
            self.refused(os.path.join(proj, "r.html"))
        self.assertEqual(os.listdir(proj), [])

    def test_fifo(self):
        fifo = os.path.join(self.outdir, "f")
        os.mkfifo(fifo)
        self.refused(fifo)

    def test_missing_out_argument_is_a_usage_error(self):
        code, _, e = self.run_main(vl_html, ["--data", self.data])
        self.assertEqual(code, 2)
        self.assertEqual(len(e.strip().splitlines()), 1)


class BadArguments(Env):
    def test_bad_days(self):
        for d in ("0", "-1", "x", "36501", "", "1.5"):
            code, o, e = self.html("--days", d)
            self.assertEqual(code, 2, d)
            self.assertEqual(len(e.strip().splitlines()), 1, e)
        self.assertFalse(os.path.exists(self.out))

    def test_bad_prices(self):
        a = ["--data", self.data, "--out", self.out, "--prices", self.prices("{not json")]
        code, _, e = self.run_main(vl_html, a)
        self.assertEqual(code, 2)
        self.assertEqual(len(e.strip().splitlines()), 1, e)
        self.assertIn("bad price file", e)
        self.assertFalse(os.path.exists(self.out))
        a[-1] = os.path.join(self.tmp, "missing.json")
        self.assertEqual(self.run_main(vl_html, a)[0], 2)

    def test_bad_data(self):
        for d in (os.path.join(self.tmp, "nodata"), os.path.join(self.tmp, "o", "r.txt"), ""):
            code, _, e = self.run_main(vl_html, ["--data", d, "--out", self.out])
            self.assertEqual(code, 2, d)
            self.assertEqual(len(e.strip().splitlines()), 1, e)
            self.assertNotIn("Traceback", e)

    def test_unreadable_ledger_link(self):
        target = os.path.join(self.tmp, "t.jsonl")
        open(target, "w").close()
        os.symlink(target, os.path.join(self.data, "rows.jsonl"))
        code, _, e = self.html()
        self.assertEqual(code, 2)
        self.assertEqual(len(e.strip().splitlines()), 1, e)
        self.assertFalse(os.path.exists(self.out))


SECRET = "typed-value-0123456789-marker"   # any typed value: none may come back in an error line


class NoEcho(Env):
    """An error line never repeats a value the user typed (it may be secret-shaped), a path or an OS message."""

    def check(self, argv):
        code, o, e = self.run_main(vl_html, argv)
        self.assertEqual(code, 2, argv)
        self.assertEqual(o, "")
        self.assertEqual(len(e.strip().splitlines()), 1, e)
        self.assertNotIn("Traceback", e)
        self.assertNotIn(SECRET, e)
        self.assertNotIn(self.tmp, e)
        self.assertNotIn("Errno", e)
        return e

    def test_every_refusal_leaves_the_value_out(self):
        good = ["--data", self.data, "--out", self.out]
        bad_json = os.path.join(self.tmp, SECRET + ".json")
        with open(bad_json, "w") as f:
            f.write("{bad")
        self.check(good + ["--days", SECRET])
        self.check(["--data", os.path.join(self.tmp, SECRET), "--out", self.out])
        self.check(good + ["--prices", os.path.join(self.tmp, SECRET)])
        self.check(good + ["--prices", bad_json])
        self.check(["--data", self.data, "--out", os.path.join(self.outdir, SECRET, "r.html")])
        self.check(["--data", self.data, "--out", self.outdir])
        self.check(["--data", self.data, "--out", os.path.join(self.data, SECRET)])
        self.check(good + [SECRET])
        self.check(good + ["--bogus=" + SECRET])
        self.check(good + ["--d=" + SECRET])          # an abbreviation is not accepted, so it is not "ambiguous"
        self.check(good + ["--days"])
        self.check(["--data", self.data])

    def test_unreadable_ledger_and_write_failure_leave_paths_out(self):
        target = os.path.join(self.tmp, SECRET)
        open(target, "w").close()
        os.symlink(target, os.path.join(self.data, "rows.jsonl"))
        self.check(["--data", self.data, "--out", self.out, "--prices", self.prices()])
        os.unlink(os.path.join(self.data, "rows.jsonl"))
        with mock.patch("os.replace", side_effect=OSError(2, "No such file", self.out)):
            self.check(["--data", self.data, "--out", self.out, "--prices", self.prices()])


class AtomicWrite(Env):
    def test_new_file_has_mode_0600_and_no_temp_left(self):
        self.ledger([row()])
        self.page()
        self.assertEqual(stat.S_IMODE(os.stat(self.out).st_mode), 0o600)
        self.assertEqual(os.listdir(self.outdir), ["r.html"])

    def test_existing_file_is_replaced_with_mode_0600(self):
        with open(self.out, "w") as f:
            f.write("old")
        os.chmod(self.out, 0o644)
        self.ledger([row()])
        self.page()
        self.assertEqual(stat.S_IMODE(os.stat(self.out).st_mode), 0o600)
        with open(self.out) as f:
            self.assertTrue(f.read().startswith("<!DOCTYPE html>"))
        self.assertEqual(os.listdir(self.outdir), ["r.html"])

    def test_failed_rename_keeps_the_old_file_and_leaves_no_temp(self):
        with open(self.out, "w") as f:
            f.write("old")
        with mock.patch("os.replace", side_effect=OSError("boom")):
            code, _, e = self.html()
        self.assertEqual(code, 2)
        self.assertEqual(len(e.strip().splitlines()), 1)
        with open(self.out) as f:
            self.assertEqual(f.read(), "old")
        self.assertEqual(os.listdir(self.outdir), ["r.html"])

    def test_temp_is_in_the_same_folder_then_renamed(self):
        seen = []
        real = os.replace

        def spy(a, b, *x, **k):
            seen.append((a, b))
            return real(a, b, *x, **k)
        with mock.patch("os.replace", spy):
            self.html()
        self.assertEqual(len(seen), 1)
        self.assertEqual(os.path.dirname(seen[0][0]), os.path.dirname(seen[0][1]))
        self.assertNotEqual(seen[0][0], seen[0][1])

    def test_data_folder_is_not_written(self):
        self.ledger([row()], [out()])
        before = sorted(os.listdir(self.data))
        self.page()
        self.assertEqual(sorted(os.listdir(self.data)), before)


class Cli(Env):
    def sh(self, *args):
        return subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, timeout=60)

    def test_help(self):
        r = self.sh("--help")
        self.assertEqual(r.returncode, 0)
        self.assertIn("--out", r.stdout)

    def test_runs_and_writes(self):
        self.ledger([row(ts=datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"))])
        r = self.sh("--data", self.data, "--days", "1", "--prices", self.prices(), "--out", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout.strip(), "wrote %s" % self.out)
        with open(self.out) as f:
            self.assertIn("by model", f.read())

    def test_refusal_is_one_line_exit_2(self):
        r = self.sh("--data", self.data, "--out", self.outdir)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertNotIn("Traceback", r.stderr)


class Skill(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as f:
            self.t = f.read()

    def test_front_matter(self):
        t = self.t
        self.assertTrue(t.startswith("---\nname: html\n"))
        self.assertIn("\ndisable-model-invocation: true\n", t)
        self.assertIn("\nmodel: haiku\n", t)
        desc = re.search(r"^description: (.+)$", t, re.M).group(1)
        self.assertLess(len(desc), 100)
        self.assertIn("User-invoked", desc)

    def test_allowed_tools_are_scoped(self):
        raw = re.search(r"^allowed-tools: (.+)$", self.t, re.M).group(1)
        tools = re.findall(r"[A-Za-z]+(?:\([^)]*\))?", raw)
        self.assertNotIn("Bash", tools)
        self.assertEqual(sorted(tools), ["Bash(vl-html *)", "Bash(vl-ingest *)"])

    def test_ingest_then_html_default_30_days_and_never_opens(self):
        t = self.t
        i = t.index("vl-ingest --data")
        h = t.index("vl-html --data")
        self.assertLess(i, h)
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}" --project "$HOME/.claude/projects"', t[i:h])
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}" --days N --out FILE', t[h:])
        self.assertIn("use 30", t)
        self.assertIn("double quotes", t)
        self.assertIn("Never open the file, upload it, host it", t)
        self.assertIn("Never state or estimate a savings", t)


if __name__ == "__main__":
    unittest.main()
