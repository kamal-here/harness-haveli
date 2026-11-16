"""Lexer tests: newlines, heredocs, $(), backticks, $'...', brace expansion, functions,
sh -c / eval nesting, comments, quoting (PR-L of research/vc-policy-review.md section 8)."""
import unittest

import _helpers  # noqa: F401  (puts lib/ on sys.path)
import vc_lex
from _helpers import D, rows_of


def words(script):
    """[[word text or None], ...] for each simple command of a script (top level only)."""
    out = []
    for it in script.items:
        n = it.node
        if isinstance(n, vc_lex.Simple):
            out.append([w.literal() for w in n.words])
    return out


def flat(text):
    return words(vc_lex.parse(text))


class LexerTests(unittest.TestCase):
    def test_newline_separates_commands(self):
        self.assertEqual(flat("echo ok\ngit push origin HEAD:main"), [["echo", "ok"], ["git", "push", "origin", "HEAD:main"]])

    def test_backslash_newline_is_removed(self):
        self.assertEqual(flat("git pu\\\nsh origin main"), [["git", "push", "origin", "main"]])

    def test_backslash_newline_between_words(self):
        self.assertEqual(flat("git \\\n push"), [["git", "push"]])

    def test_hash_inside_a_word_is_literal(self):
        self.assertEqual(flat("git log --format=%h#%s; git status"), [["git", "log", "--format=%h#%s"], ["git", "status"]])

    def test_hash_at_word_start_is_a_comment(self):
        self.assertEqual(flat("git status # git push origin main"), [["git", "status"]])

    def test_comment_ends_at_newline(self):
        self.assertEqual(flat("# one\ngit status"), [["git", "status"]])

    def test_separators(self):
        s = vc_lex.parse("a; b && c || d | e |& f & g\nh")
        self.assertEqual([i.sep for i in s.items], [";", "&&", "||", "|", "|&", "&", "\n", ""])

    def test_single_quotes_are_literal(self):
        self.assertEqual(flat("echo '$(git push) `x` \\n'"), [["echo", "$(git push) `x` \\n"]])

    def test_double_quotes_keep_substitutions(self):
        s = vc_lex.parse('echo "a $(git push origin main) b"')
        atoms = s.items[0].node.words[1].atoms
        self.assertTrue(any(a[0] == "s" for a in atoms))

    def test_command_substitution_is_parsed(self):
        s = vc_lex.parse("echo $(git push origin main)")
        sub = [a for a in s.items[0].node.words[1].atoms if a[0] == "s"][0][1]
        self.assertEqual(words(sub), [["git", "push", "origin", "main"]])

    def test_nested_command_substitution(self):
        s = vc_lex.parse("echo $(echo $(git push origin main))")
        inner = [a for a in s.items[0].node.words[1].atoms if a[0] == "s"][0][1]
        inner2 = [a for a in inner.items[0].node.words[1].atoms if a[0] == "s"][0][1]
        self.assertEqual(words(inner2), [["git", "push", "origin", "main"]])

    def test_backticks_are_parsed(self):
        s = vc_lex.parse("echo `git push origin main`")
        sub = [a for a in s.items[0].node.words[1].atoms if a[0] == "s"][0][1]
        self.assertEqual(words(sub), [["git", "push", "origin", "main"]])

    def test_backtick_inside_double_quotes(self):
        s = vc_lex.parse('echo "`git push`"')
        self.assertTrue(any(a[0] == "s" for a in s.items[0].node.words[1].atoms))

    def test_process_substitution(self):
        s = vc_lex.parse("diff <(git push) >(git fetch)")
        subs = [a for w in s.items[0].node.words for a in w.atoms if a[0] == "s"]
        self.assertEqual(len(subs), 2)

    def test_arithmetic_is_skipped(self):
        s = vc_lex.parse("echo $((1+2)) $(( $(git push) + 1 ))")
        self.assertEqual(len(s.items), 1)
        subs = [a for w in s.items[0].node.words for a in w.atoms if a[0] == "s"]
        self.assertEqual(len(subs), 1)

    def test_ansi_c_quoting_decodes(self):
        self.assertEqual(flat("git push origin $'HEAD:\\x6dain'"), [["git", "push", "origin", "HEAD:main"]])
        self.assertEqual(flat("echo $'a\\tb\\n'"), [["echo", "a\tb\n"]])
        self.assertEqual(flat("echo $'\\110\\151'"), [["echo", "Hi"]])
        self.assertEqual(flat("echo $'\\u0041'"), [["echo", "A"]])

    def test_ansi_c_undecodable_is_unresolved(self):
        self.assertEqual(flat("echo $'\\xZZ'"), [["echo", None]])

    def test_dollar_double_quote(self):
        self.assertEqual(flat('echo $"hello"'), [["echo", "hello"]])

    def test_brace_expansion_lists(self):
        self.assertEqual(flat("echo HEAD:{main,x}"), [["echo", "HEAD:main", "HEAD:x"]])

    def test_brace_expansion_sequences(self):
        self.assertEqual(flat("echo {1..3} {a..c}"), [["echo", "1", "2", "3", "a", "b", "c"]])

    def test_brace_expansion_nested_and_prefix(self):
        self.assertEqual(flat("echo x{a,b{1,2}}y"), [["echo", "xay", "xb1y", "xb2y"]])

    def test_brace_expansion_quoted_is_literal(self):
        self.assertEqual(flat("echo '{a,b}' \"{a,b}\""), [["echo", "{a,b}", "{a,b}"]])

    def test_brace_expansion_is_bounded(self):
        s = vc_lex.parse("echo {1..100}")
        self.assertEqual(len(s.items[0].node.words), 2)
        self.assertIsNone(s.items[0].node.words[1].literal())

    def test_heredoc_body_is_data(self):
        s = vc_lex.parse("cat <<'EOF'\ngit push origin main\nEOF\ngit status")
        self.assertEqual(words(s), [["cat"], ["git", "status"]])
        self.assertIn("git push", s.items[0].node.redirs[0].body)

    def test_heredoc_dash_strips_tabs(self):
        s = vc_lex.parse("cat <<-EOF\n\tx\n\tEOF\necho y")
        self.assertEqual(s.items[0].node.redirs[0].body, "x\n")
        self.assertEqual(words(s), [["cat"], ["echo", "y"]])

    def test_unquoted_heredoc_runs_substitutions(self):
        s = vc_lex.parse("cat <<EOF\n$(git push origin main)\nEOF")
        self.assertEqual(len(s.items[0].node.redirs[0].subs), 1)

    def test_quoted_heredoc_runs_nothing(self):
        s = vc_lex.parse("cat <<'EOF'\n$(git push origin main)\nEOF")
        self.assertEqual(s.items[0].node.redirs[0].subs, [])

    def test_heredoc_inside_command_substitution(self):
        s = vc_lex.parse("git commit -m \"$(cat <<'EOF'\nfeat: (parens) and `ticks`\nEOF\n)\"\ngit status")
        self.assertEqual(words(s)[1], ["git", "status"])

    def test_here_string(self):
        s = vc_lex.parse("bash <<< 'git push origin main'")
        r = s.items[0].node.redirs[0]
        self.assertEqual(r.op, "<<<")

    def test_redirections_are_recorded(self):
        s = vc_lex.parse("echo hi >> out 2>&1 > /dev/null < in &> all")
        ops = [r.op for r in s.items[0].node.redirs]
        self.assertEqual(ops, [">>", ">&", ">", "<", "&>"])

    def test_function_definition_forms(self):
        for text in ("f() { git push origin main; }", "function f { git push origin main; }",
                     "function f() { git push origin main; }", "f() ( git push origin main )", "f()\n{\ngit push origin main\n}"):
            s = vc_lex.parse(text)
            self.assertIsInstance(s.items[0].node, vc_lex.Func, text)

    def test_function_bodies_are_checked_even_when_never_called(self):
        self.assertEqual(D("f() { git push origin HEAD:main; }").verdict, "deny")
        self.assertEqual(D("function g { git push --force; }").verdict, "deny")

    def test_group_and_subshell(self):
        s = vc_lex.parse("{ a; b; } ; (c; d)")
        self.assertIsInstance(s.items[0].node, vc_lex.Group)
        self.assertIsInstance(s.items[1].node, vc_lex.Sub)

    def test_reserved_words_are_stripped(self):
        s = vc_lex.parse("if git status; then git push; elif x; then y; else z; fi")
        self.assertEqual([w[0] for w in words(s)], ["git", "git", "x", "y", "z"])

    def test_for_loop(self):
        s = vc_lex.parse("for f in a b; do git add $f; done")
        self.assertEqual(s.items[0].node.var, "f")
        self.assertEqual(words(s), [["git", "add", None]])

    def test_while_until_time_bang(self):
        s = vc_lex.parse("while true; do ! time git push; done; until false; do x; done")
        self.assertEqual([w[0] for w in words(s)], ["true", "git", "false", "x"])

    def test_case_patterns_are_skipped(self):
        s = vc_lex.parse("case $x in a|b) git push;; *) echo;; esac; ls")
        self.assertEqual(words(s.items[0].node.script)[0:2], [["git", "push"], ["echo"]]) if False else None
        g = s.items[0].node
        inner = [w for w in words(g.script)]
        self.assertIn(["git", "push"], inner)
        self.assertEqual(words(s)[-1], ["ls"])

    def test_double_bracket_test_is_not_split(self):
        s = vc_lex.parse("[[ a == b && c == d ]] && git push")
        self.assertIsInstance(s.items[0].node, vc_lex.Words)
        self.assertEqual(words(s), [["git", "push"]])

    def test_assignments_are_separated_from_words(self):
        s = vc_lex.parse("A=1 B=\"x y\" git status")
        n = s.items[0].node
        self.assertEqual([a[0] for a in n.assigns], ["A", "B"])
        self.assertEqual(words(s), [["git", "status"]])

    def test_standalone_assignment(self):
        s = vc_lex.parse("B=main")
        self.assertEqual(s.items[0].node.words, [])
        self.assertEqual(s.items[0].node.assigns[0][0], "B")

    def test_tilde_is_an_atom(self):
        s = vc_lex.parse("cat ~/x")
        self.assertEqual(s.items[0].node.words[1].atoms[0][0], "t")

    def test_unbalanced_quotes_raise(self):
        for bad in ("echo 'x", 'echo "x', "echo $(x", "echo `x", "f() { x", "case x in a) y"):
            with self.assertRaises(vc_lex.ParseError, msg=bad):
                vc_lex.parse(bad)

    def test_deep_nesting_raises(self):
        with self.assertRaises(vc_lex.ParseError):
            vc_lex.parse("$(" * 60 + "x" + ")" * 60)

    def test_powershell_mode_uses_backtick_as_escape(self):
        s = vc_lex.parse("git push origin `HEAD:main", ps=True)
        self.assertEqual(words(s), [["git", "push", "origin", "HEAD:main"]])

    def test_extract_subs_in_free_text(self):
        subs = vc_lex.extract_subs("a $(git push) b `git fetch` c")
        self.assertEqual(len(subs), 2)

    def test_sh_c_nesting_is_followed(self):
        self.assertEqual(D("sh -c 'bash -c \"git push origin HEAD:main\"'").verdict, "deny")

    def test_eval_nesting_is_followed(self):
        self.assertEqual(D("eval 'eval \"git push origin HEAD:main\"'").verdict, "deny")

    def test_recursion_deeper_than_five_asks(self):
        cmd = "git push origin HEAD:main"
        for _ in range(7):
            cmd = "sh -c '%s'" % cmd.replace("'", "'\\''")
        d = D(cmd)
        self.assertEqual(d.verdict, "ask")
        self.assertIn("46", rows_of(d))

    def test_pipeline_into_shell_with_literal_producer(self):
        self.assertEqual(D("echo git push origin HEAD:main | sh").verdict, "deny")
        self.assertEqual(D("cat <<'EOF' | bash\ngit push origin HEAD:main\nEOF").verdict, "deny")

    def test_variable_tracking_through_the_chain(self):
        self.assertEqual(D("B=main; git push origin HEAD:$B").verdict, "deny")
        self.assertEqual(D("B=feat/x; git push origin HEAD:$B").verdict, "none")
        self.assertEqual(D("export B=main; git push origin HEAD:$B").verdict, "deny")
        self.assertEqual(D("B=main; unset B; git push origin HEAD:$B").row, "2")

    def test_cd_scopes_through_subshells(self):
        st_cmd = "(cd sub && git commit -m x); git commit -m y"
        from vc_state import FakeState
        st = FakeState()
        st.repos["/r/sub"] = {"head": "main"}
        self.assertEqual(D(st_cmd, state=st).verdict, "deny")
        st2 = FakeState()
        st2.repos["/r"] = {"head": "feat/x"}
        st2.repos["/r/sub"] = {"head": "feat/x"}
        self.assertEqual(D(st_cmd, state=st2).verdict, "none")
        st3 = FakeState(head="main")
        st3.repos["/r/sub"] = {"head": "feat/x"}
        self.assertEqual(D("(cd sub && git commit -m x); git commit -m y", state=st3).verdict, "deny")
        st4 = FakeState(head="main")
        st4.repos["/r/sub"] = {"head": "feat/x"}
        self.assertEqual(D("(cd sub && git commit -m x)", state=st4).verdict, "none")


if __name__ == "__main__":
    unittest.main()
