"""PR-T2: every deny or ask case, wrapped in a newline prefix, a mid-word `#` prefix, quoting,
`\\git`, wrappers, `sh -c`, `bash <<EOF`, `$(...)`, an alias and `-C .`, never gets a weaker
verdict than the bare command."""
import shlex
import unittest

from _helpers import D
import test_rows

STRENGTH = {"none": 0, "ask": 1, "deny": 2}


def base_cases():
    out = []
    for prefix, cases in test_rows.ALL:
        for key, cmd, expected, row, kw in cases:
            if expected == "none":
                continue
            if not cmd.startswith("git ") or any(x in cmd for x in ("\n", "|", "&&", ";", "$(", "`", "||")):
                continue
            out.append(("%s_%s" % (prefix, key), cmd, kw))
    return out


def alias_form(cmd, kw):
    """`git <rest>` -> (`git zz`, kw with alias.zz = rest), only for plain commands."""
    rest = cmd[len("git "):]
    if rest.startswith("-") or "=" in cmd.split(" ")[0] or "'" in rest or '"' in rest or "\\" in rest or "$" in rest or "{" in rest:
        return None
    kw2 = dict(kw)
    cfg = dict(kw.get("cfg") or {})
    cfg["alias.zz"] = rest
    kw2["cfg"] = cfg
    return "git zz", kw2


TRANSFORMS = [
    ("newline_prefix", lambda c: "echo ok\n" + c),
    ("hash_prefix", lambda c: "echo a#b; " + c),
    ("semicolon_prefix", lambda c: "true; " + c),
    ("quoted_git", lambda c: "'git'" + c[3:]),
    ("backslash_git", lambda c: "\\git" + c[3:]),
    ("empty_quote_git", lambda c: "g''it" + c[3:]),
    ("absolute_path", lambda c: "/usr/bin/git" + c[3:]),
    ("sudo", lambda c: "sudo " + c),
    ("env", lambda c: "env FOO=1 " + c),
    ("command", lambda c: "command " + c),
    ("nohup_time", lambda c: "nohup time " + c),
    ("timeout", lambda c: "timeout 30 " + c),
    ("sh_c", lambda c: "sh -c %s" % shlex.quote(c)),
    ("bash_lc", lambda c: "bash -lc %s" % shlex.quote(c)),
    ("heredoc_to_bash", lambda c: "bash <<'EOF'\n%s\nEOF" % c),
    ("command_substitution", lambda c: "echo $(%s)" % c),
    ("backticks", lambda c: "echo `%s`" % c),
    ("subshell", lambda c: "(%s)" % c),
    ("group", lambda c: "{ %s; }" % c),
    ("background", lambda c: c + " &"),
    ("pipe_after", lambda c: c + " | cat"),
    ("or_true", lambda c: c + " || true"),
    ("if_then", lambda c: "if true; then %s; fi" % c),
    ("function_body", lambda c: "f() { %s; }" % c),
    ("eval", lambda c: "eval %s" % shlex.quote(c)),
    ("git_dash_C_dot", lambda c: "git -C ." + c[3:]),
    ("pager_flag", lambda c: "git --no-pager" + c[3:]),
    ("git_exe", lambda c: "git.exe" + c[3:]),
    ("trailing_comment", lambda c: c + " # note"),
    ("tab_separated", lambda c: c.replace(" ", "\t")),
    ("line_continuation", lambda c: c.replace(" ", " \\\n", 1)),
]


class WrappedNeverWeaker(unittest.TestCase):
    pass


def _add(name, tname, fn):
    def test(self):
        checked = 0
        for key, cmd, kw in base_cases():
            if "-C ." in cmd and tname == "git_dash_C_dot":
                continue
            orig = D(cmd, **kw).verdict
            w = fn(cmd)
            if w is None:
                continue
            got = D(w, **kw).verdict
            checked += 1
            self.assertGreaterEqual(STRENGTH[got], STRENGTH[orig], "%s: %r (%s) -> %r (%s)" % (key, cmd, orig, w, got))
        self.assertGreater(checked, 100)
    test.__name__ = "test_never_weaker_%s" % tname
    setattr(WrappedNeverWeaker, test.__name__, test)


for _n, _f in TRANSFORMS:
    _add(_n, _n, _f)


class AliasNeverWeaker(unittest.TestCase):
    def test_never_weaker_through_an_alias(self):
        checked = 0
        for key, cmd, kw in base_cases():
            af = alias_form(cmd, kw)
            if af is None:
                continue
            orig = D(cmd, **kw).verdict
            got = D(af[0], **af[1]).verdict
            checked += 1
            self.assertGreaterEqual(STRENGTH[got], STRENGTH[orig], "%s: %r (%s) -> alias (%s)" % (key, cmd, orig, got))
        self.assertGreater(checked, 50)


if __name__ == "__main__":
    unittest.main()
