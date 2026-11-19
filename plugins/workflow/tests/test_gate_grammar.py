"""wf-gate grammar: which DONE-WHEN item text becomes a checkable item and which stays manual."""
import unittest

from _helpers import LIB  # noqa: F401  (puts lib/ on sys.path)

import wf_gate_grammar as g


def cmd(command, exit=None, nonzero=False, prints=(), nothing=False):
    return {"kind": "cmd", "command": command, "exit": exit, "nonzero": nonzero,
            "prints": list(prints), "nothing": nothing}


def exists(path):
    return {"kind": "exists", "path": path}


def contains(path, text):
    return {"kind": "contains", "path": path, "text": text}


# (name, item text, expected checks or None for manual)
CASES = [
    # command forms
    ("exit_zero", "`ls` exits 0", [cmd("ls", 0)]),
    ("bare_command_defaults_to_exit_0", "`ls`", [cmd("ls", None)]),
    ("exit_one", "`sh bin/x` exits 1", [cmd("sh bin/x", 1)]),
    ("exit_with", "`sh bin/x` exits with 2", [cmd("sh bin/x", 2)]),
    ("exit_with_code", "`sh bin/x` exits with code 3", [cmd("sh bin/x", 3)]),
    ("exit_singular", "`sh bin/x` exit 4", [cmd("sh bin/x", 4)]),
    ("returns", "`sh bin/x` returns 5", [cmd("sh bin/x", 5)]),
    ("exits_nonzero_hyphen", "`false` exits non-zero", [cmd("false", nonzero=True)]),
    ("exits_nonzero", "`false` exits nonzero", [cmd("false", nonzero=True)]),
    ("passes", "`make check` passes", [cmd("make check", 0)]),
    ("succeeds", "`make check` succeeds", [cmd("make check", 0)]),
    ("prints", "`echo hi` prints `hi`", [cmd("echo hi", None, prints=["hi"])]),
    ("contains_output", "`echo hi there` contains `there`", [cmd("echo hi there", None, prints=["there"])]),
    ("outputs", "`echo hi` outputs `hi`", [cmd("echo hi", None, prints=["hi"])]),
    ("prints_nothing", "`true` prints nothing", [cmd("true", None, nothing=True)]),
    ("exit_and_prints", "`echo hi` exits 0 and prints `hi`", [cmd("echo hi", 0, prints=["hi"])]),
    ("exit_comma_and_prints", "`echo hi` exits 0, and prints `hi`", [cmd("echo hi", 0, prints=["hi"])]),
    ("prints_and_prints", "`echo a b` prints `a` and prints `b`", [cmd("echo a b", None, prints=["a", "b"])]),
    ("two_commands", "`a` exits 0 and `b` exits 1", [cmd("a", 0), cmd("b", 1)]),
    ("three_commands", "`a` passes, `b` passes, and `c` exits 0", [cmd("a", 0), cmd("b", 0), cmd("c", 0)]),
    ("semicolon_connector", "`a` exits 0; `b` exits 0", [cmd("a", 0), cmd("b", 0)]),
    ("run_prefix", "Run `ls` exits 0", [cmd("ls", 0)]),
    ("running_prefix", "Running `ls` passes", [cmd("ls", 0)]),
    ("trailing_period", "`ls` exits 0.", [cmd("ls", 0)]),
    ("keyword_case", "`ls` Exits 0", [cmd("ls", 0)]),
    ("quoted_args_kept", "`sh -c \"echo hi\"` prints `hi`", [cmd('sh -c "echo hi"', None, prints=["hi"])]),
    ("double_backtick_span", "`` echo a`b `` exits 0", [cmd("echo a`b", 0)]),
    ("bare_command_after_exit", "`a` exits 0 and `b`", [cmd("a", 0), cmd("b", None)]),
    # path forms
    ("path_exists", "`README.md` exists", [exists("README.md")]),
    ("two_paths_exist", "`a/b.txt` exists and `c.md` exists", [exists("a/b.txt"), exists("c.md")]),
    ("path_contains", "`README.md` contains `hello`", [contains("README.md", "hello")]),
    ("contains_then_exists", "`a.md` contains `x` and `b.md` exists", [contains("a.md", "x"), exists("b.md")]),
    ("command_then_path", "`ls` exits 0 and `a.md` exists", [cmd("ls", 0), exists("a.md")]),
    ("prints_then_path_exists", "`cat a` prints `x` and `b.md` exists", [cmd("cat a", None, prints=["x"]), exists("b.md")]),
    # manual
    ("manual_no_code", "Opus reviewer returns DONE with each finding applied", None),
    ("manual_placeholder_span", "`ls <dir>` exits 0", None),
    ("manual_placeholder_prose", "`ls` exits 0 for <the slice id>", None),
    ("manual_ellipsis", "`cmd ...` exits 0", None),
    ("manual_unknown_trailing_words", "`ls` exits 0 in under 10 s", None),
    ("manual_lists_all", "`ls plugins/x/skills` lists all nine skills", None),
    ("manual_prose_only_report", "The final report lists files changed and one status line", None),
    ("manual_empty_span", "`` exits 0", None),
    ("manual_conflicting_exit", "`a` exits 0 and exits 1", None),
    ("manual_exit_out_of_range", "`a` exits 300", None),
    ("manual_unclosed_backtick", "`ls exits 0", None),
    ("manual_exists_with_spaces", "`my file.md` exists", None),
    ("manual_exists_glob", "`skills/*/SKILL.md` exists", None),
    ("manual_exists_command", "`ls plugins` exists", None),
    ("manual_then_word", "`ls` exits 0 then `pwd`", None),
    ("manual_colon_note", "`ls` prints `x`: see the note", None),
    ("manual_parenthetical", "`ls` exits 0 (the slow one)", None),
    ("manual_prints_and_bare_span", "`cat a` prints `foo` and `bar`", None),
    ("manual_prints_without_arg", "`cat a` prints", None),
    ("manual_leading_prose", "Tests: `ls` exits 0", None),
    ("manual_dangling_connector", "`a` exits 0 and", None),
    ("manual_nothing_and_prints", "`a` prints nothing and prints `x`", None),
    ("manual_tilde_path", "`~/x` exists", None),
    ("manual_empty_text", "", None),
]


def _make(text, expected):
    def test(self):
        checks, reason = g.parse_item(text)
        if expected is None:
            self.assertIsNone(checks, "expected manual, got %r" % (checks,))
            self.assertTrue(reason, "a manual item needs a reason")
        else:
            self.assertEqual(checks, expected, reason)
    return test


class GrammarCases(unittest.TestCase):
    def test_at_least_30_cases(self):
        self.assertGreaterEqual(len(CASES), 30)
        self.assertEqual(len({c[0] for c in CASES}), len(CASES), "case names must be unique")


for _name, _text, _expected in CASES:
    setattr(GrammarCases, "test_%s" % _name, _make(_text, _expected))


class ItemExtraction(unittest.TestCase):
    def items(self, text):
        return [(i.line, i.text, i.checked) for i in g.done_when_items(text)]

    def test_checkbox_forms(self):
        text = "## DONE-WHEN\n- [ ] one\n- [x] two\n* [X] three\n- not an item\n"
        self.assertEqual(self.items(text), [(2, "one", False), (3, "two", True), (4, "three", True)])

    def test_stops_at_next_heading(self):
        text = "## DONE-WHEN\n- [ ] a\n\n## BOUNDARIES\n- [ ] b\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["a"])

    def test_other_sections_ignored(self):
        text = "## CONTEXT\n- [ ] not ours\n## DONE-WHEN\n- [ ] ours\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["ours"])

    def test_fenced_checkboxes_ignored(self):
        text = "## DONE-WHEN\n```\n- [ ] in a fence\n```\n- [ ] real\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["real"])

    def test_continuation_lines_join(self):
        text = "## DONE-WHEN\n- [ ] `ls` exits 0\n  and `pwd` exits 0\n- [ ] next\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["`ls` exits 0 and `pwd` exits 0", "next"])

    def test_blank_line_ends_continuation(self):
        text = "## DONE-WHEN\n- [ ] first\n\n  stray text\n- [ ] second\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["first", "second"])

    def test_heading_levels_and_colon(self):
        text = "### DONE-WHEN:\n- [ ] a\n"
        self.assertEqual([t for _, t, _ in self.items(text)], ["a"])

    def test_no_section(self):
        self.assertEqual(self.items("# Title\n\nbody\n"), [])

    def test_frontmatter_is_skipped(self):
        text = "---\nid: A\n---\n## DONE-WHEN\n- [ ] x\n"
        self.assertEqual(self.items(text), [(5, "x", False)])


if __name__ == "__main__":
    unittest.main()
