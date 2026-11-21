"""Held leads of the final W8 review (2026-11-21) on the gate screen: sed commands and options, and dynamic words where only
listed options may stand. Each refused case was accepted before its fix; the allowed cases are ordinary checks."""
import unittest

from _helpers import LIB  # noqa: F401  (puts lib/ on sys.path)

import wf_gate_screen as s  # noqa: E402

SED_REFUSED = [
    # e (GNU: run a command) after address flags or a custom delimiter
    "sed '/x/I e id' README.md",
    "sed '/x/Ie id' README.md",
    "sed '/x/Me id' README.md",
    "sed '\\%x%e id' README.md",
    "sed 'b end;e id' README.md",
    # w / W glued to an address (BSD and GNU sed both write)
    "sed -n '$w/tmp/o' README.md",
    "sed -n '1W/tmp/o' README.md",
    "sed -n '/x/w/tmp/o' README.md",
    "sed -n '\\%x%Iw/tmp/o' README.md",
    "sed -n '1,$w/tmp/o' README.md",
    "sed -n '1~2w/tmp/o' README.md",
    "sed -n '1,/x/ w/tmp/o' README.md",
    # commands outside the read-only set
    "sed '1r /etc/hosts' README.md",
    "sed '1a text' README.md",
    # a delimiter inside a bracket expression: GNU and BSD sed split the script differently
    "sed 's/[/]/x/;e id' README.md",
    # BSD in-place: -I EXT
    "sed -I '' 's/^/id;/' scripts/p.sh",
    "sed -nI '' p scripts/p.sh",
    # options that are not listed
    "sed -l 5 p README.md",
    "sed --line-length=5 p README.md",
    # dynamic or glob words: a script, or an option such as -i, the screen cannot see
    'sed "$S" README.md',
    'sed -e "$S" README.md',
    "sed 's/a/b/' $X scripts/p.sh",
    "sed 's/a/b/' *",
    "sed s/a*/b/ README.md",
    # a glob or dynamic word that becomes the script through -e, --expression, --expression= or -e<rest>: with a file named
    # s,a,x,wout,p in the folder the shell expands s,a,*,p to a script whose w flag writes a file
    "sed -n -e s,a,*,p README.md",
    "sed -e s:a:*:p README.md",
    "sed --expression s,a,*,p README.md",
    "sed --expression=s,a,*,p README.md",
    "sed -nes,a,*,p README.md",
    "sed -e s,a,?,p README.md",
    "sed -e s,a,[xw],p README.md",
    "sed -e s/a/*/p README.md",
    'sed -e "$S" -e p README.md',
    'sed --expression="$S" README.md',
    'sed -ne"$S" README.md',
    # bracket, brace and tilde forms the shell expands but the glob flag missed
    "sed -e s,a,[]w],p README.md",
    "sed -e s,a,[!]w],p README.md",
    "sed -e s,a,[[],p README.md",
    "sed --expression s,a,{x,y},p README.md",
    "sed --expression=s,a,[]w],p README.md",
    "sed -e ~ README.md",
    "sed s,a,[]w],p README.md",
    "sed s,a,{x,w},p README.md",
    "sed ~/s README.md",
]

SED_ALLOWED = [
    "sed -n p README.md",
    "sed 's/e/E/' README.md",
    "sed -n '/^ver/p' README.md",
    "sed -E 's/(a)+/b/g' README.md",
    "sed -n '/x/Ip' README.md",
    "sed '$d' README.md",
    "sed -n '1~2p' README.md",
    "sed 's|a|b|g' README.md",
    "sed 'y/abc/xyz/' README.md",
    "sed -n '/a/,/b/{/c/!p;}' README.md",
    "sed ':a;N;$!ba;s/\\n/ /g' README.md",
    "sed -ne 's/a/b/p' README.md",
    "sed --quiet -e p README.md",
    "sed = README.md",
    "sed -n '$=' README.md",
    "sed 10q README.md",
    "sed -n 's/[0-9]\\{3\\}/x/p' README.md",
    "sed 's/[[:space:]]*$//' README.md",
    "sed -n '/begin/,/end/{p}' README.md",
    "sed -n '2,+3p' README.md",
    "sed 's/a/b/2' README.md",
    "sed -n 1p docs/*.md",
    "sed -e 's,a,[]w],p' README.md",
    "sed 's/{x}/[y]/' README.md",
    "sed -e s/a/b/ README.md",
]

FLAGS_ONLY_REFUSED = [
    'export X=--junitxml=/tmp/o.xml; pytest $X',
    'pytest "$X"',
    'pytest $(echo --junitxml=/tmp/o)',
    'pytest `echo -p` evil',
    'python3 -m pytest $X',
    'pytest *',
    "awk '{print}' $F",
]

FLAGS_ONLY_ALLOWED = [
    "pytest -q tests/test_a.py",
    "pytest tests/*.py",
    "pytest -k 'not slow' -q",
    "awk '{print $1}' README.md",
]


# Bracket forms the shell expands (a `]` first, after `!` or `^`, or `[[]`): every place that refuses an unsure word must see
# them. Judged by the deny screen alone (no allow-list), where rm, redirects, find and `-m` decide on the word itself.
BRACKET_REFUSED_DENY_ONLY = [
    "rm []x]",
    "rm -rf x[]y]",
    "echo hi > []x]",
    "echo hi > [^]x]",
    "find []x] -delete",
    "python3 -m []x]",
    "python3 -m [[]",
]
BRACKET_REFUSED = [
    "python3 [[].py",
    "python3 []x].py",
]


class BracketGlobTests(unittest.TestCase):
    def test_bracket_forms_are_unsure_words(self):
        deny_only = s.load_rules(path=s.DEFAULT_RULES)
        for c in BRACKET_REFUSED_DENY_ONLY:
            with self.subTest(c=c):
                self.assertFalse(s.screen(c, deny_only).ok, "expected a refusal for %r" % c)
        full = s.load_rules()
        for c in BRACKET_REFUSED:
            with self.subTest(c=c):
                self.assertFalse(s.screen(c, full).ok, "expected a refusal for %r" % c)

    def test_plain_words_and_lone_brackets_still_pass(self):
        full = s.load_rules()
        for c in ("pytest tests/*.py", "test -f README.md", "[ -f README.md ]", "cat README.md", "ls docs"):
            with self.subTest(c=c):
                v = s.screen(c, full)
                self.assertTrue(v.ok, "%r was refused: %s" % (c, v.reason))


class GateLeadTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules()

    def test_sed_refused(self):
        for c in SED_REFUSED:
            with self.subTest(c=c):
                self.assertFalse(s.screen(c, self.rules).ok, "expected a refusal for %r" % c)

    def test_sed_allowed(self):
        for c in SED_ALLOWED:
            with self.subTest(c=c):
                v = s.screen(c, self.rules)
                self.assertTrue(v.ok, "%r was refused: %s" % (c, v.reason))

    def test_flags_only_dynamic_words_refused(self):
        for c in FLAGS_ONLY_REFUSED:
            with self.subTest(c=c):
                self.assertFalse(s.screen(c, self.rules).ok, "expected a refusal for %r" % c)

    def test_flags_only_plain_words_allowed(self):
        for c in FLAGS_ONLY_ALLOWED:
            with self.subTest(c=c):
                v = s.screen(c, self.rules)
                self.assertTrue(v.ok, "%r was refused: %s" % (c, v.reason))


if __name__ == "__main__":
    unittest.main()
