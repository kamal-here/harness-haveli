"""wf-gate allow-list: a command name that is not on data/gate-allow.json is refused, on top of the deny screen.

The deny screen (test_gate_deny.py) says what must never run. The allow-list says what may run at all, so a check
cannot write a script and then run it (`printf 'git push' > p.sh; sh p.sh`), start an unlisted runner (`make
--eval=...`) or call a file by path. These tests use the production rules (deny file plus allow file)."""
import json
import os
import unittest

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

import wf_gate_screen as s

ALLOW_FILE = os.path.join(PLUGIN, "data", "gate-allow.json")

# (name, command, a fragment the refusal reason must contain)
REFUSED = [
    # concern A: a check writes a file that a later check runs
    ("write_script_then_run", "printf 'git push\\n' > p.sh; sh p.sh", "allow-list"),
    ("write_script_then_run_and", "printf 'git push\\n' > p.sh && sh p.sh", "allow-list"),
    ("write_script_with_echo_append", "echo 'git push' >> bin/tool; sh bin/tool", "allow-list"),
    ("write_python_then_run", "echo 'print(1)' > p.py; python3 p.py", "allow-list"),
    ("redirect_to_file", "cat README.md > out.txt", "allow-list"),
    ("redirect_append", "echo hi >> notes.txt", "allow-list"),
    ("redirect_stderr_to_file", "ls 2> err.txt", "allow-list"),
    ("redirect_both_to_file", "ls &> all.txt", "allow-list"),
    ("redirect_clobber", "ls >| out.txt", "allow-list"),
    ("redirect_read_write", "ls <> f.txt", "allow-list"),
    ("tee_a_script_then_run", "echo 'git push' | tee p.sh", "allow-list"),
    ("cp_a_script", "cp a.sh p.sh", "allow-list"),
    ("mv_a_script", "mv a.sh p.sh", "allow-list"),
    ("touch", "touch x.txt", "allow-list"),
    ("mkdir", "mkdir -p build/out", "allow-list"),
    ("ln", "ln -s a b", "allow-list"),
    ("chmod", "chmod +x p.sh", "allow-list"),
    ("rm_relative", "rm -f out.txt", "allow-list"),
    ("rm_rf_relative", "rm -rf build", "allow-list"),
    ("command_rm", "command rm -rf build", "allow-list"),
    ("install", "install a b", "allow-list"),
    ("tar_extract", "tar -xf a.tar", "allow-list"),
    ("sed_in_place", "sed -i s/a/b/ bin/tool", "allow-list"),
    ("sed_in_place_backup", "sed -i.bak s/a/b/ bin/tool", "allow-list"),
    ("sort_output_file", "sort -o out.txt in.txt", "allow-list"),
    ("sort_output_long", "sort --output=out.txt in.txt", "allow-list"),
    ("sort_compress_program", "sort --compress-program=sh in.txt", "allow-list"),
    ("date_set", "date -s 2020-01-01", "allow-list"),
    ("uniq_output_operand", "uniq in.txt out.sh", "written"),
    ("mktemp", "mktemp -d", "allow-list"),
    ("git_add", "git add .", "allow-list"),
    ("git_commit", "git commit -m x", "allow-list"),
    ("git_init", "git init", "allow-list"),
    ("git_mv", "git mv a b", "allow-list"),
    ("git_rm", "git rm x", "allow-list"),
    ("git_checkout_new_branch", "git checkout -b feat/x", "allow-list"),
    ("git_switch_new_branch", "git switch -c feat/x", "allow-list"),
    ("git_reset_soft", "git reset --soft HEAD~1", "allow-list"),
    ("git_apply", "git apply p.diff", "allow-list"),
    ("git_clean_dry_run", "git clean -n", "allow-list"),
    ("git_worktree_add", "git worktree add ../w -b feat/x", "allow-list"),
    ("git_branch_create", "git branch newbranch", "allow-list"),
    ("git_branch_create_from", "git branch newbranch HEAD", "allow-list"),
    ("git_tag_create", "git tag v1", "allow-list"),
    ("git_stash_push", "git stash push", "stash"),
    # concern B: runners and interpreters that are not listed
    ("make_eval", "make --eval='all: ; git push'", "allow-list"),
    ("make", "make check", "allow-list"),
    ("make_f", "make -f p.mk", "allow-list"),
    ("gmake", "gmake", "allow-list"),
    ("npm_test", "npm test", "allow-list"),
    ("npm_run", "npm run build", "allow-list"),
    ("cargo", "cargo test", "allow-list"),
    ("go_test", "go test ./...", "allow-list"),
    ("node_file", "node x.js", "allow-list"),
    ("perl_file", "perl x.pl", "allow-list"),
    ("ruby_file", "ruby x.rb", "allow-list"),
    ("just", "just test", "allow-list"),
    ("tox", "tox", "allow-list"),
    # called by path, or not named at all
    ("relative_script", "./run-tests.sh", "allow-list"),
    ("bin_script_by_path", "bin/tool --check", "allow-list"),
    ("planted_ls", "./ls", "path"),
    ("planted_grep", "./grep foo bar", "path"),
    ("tmp_ls", "/tmp/x/ls", "path"),
    ("unlisted_name", "frobnicate --now", "allow-list"),
    ("yes", "yes", "allow-list"),
    ("xargs", "ls | xargs wc -l", "allow-list"),
    ("find_exec", "find . -name '*.py' -exec wc -l {} +", "allow-list"),
    ("find_delete", "find . -name '*.pyc' -delete", "allow-list"),
    ("env_wrapper", "env FOO=1 ls", "allow-list"),
    ("timeout_wrapper", "timeout 5 ls", "allow-list"),
    ("nice_wrapper", "nice ls", "allow-list"),
    ("time_wrapper", "time ls", "allow-list"),
    ("pushd", "pushd plugins", "allow-list"),
    ("tar_list", "tar -tf a.tar", "allow-list"),
    # shells and python on files that are not the repo's tools
    ("sh_written_file", "sh p.sh", "allow-list"),
    ("sh_dot_slash_written_file", "sh ./p.sh", "allow-list"),
    ("sh_in_tests", "sh tests/run.sh", "allow-list"),
    ("sh_dotdot", "sh plugins/../p.sh", "path"),
    ("sh_absolute", "sh /tmp/x.sh", "path"),
    ("bash_written_file", "bash p.sh", "allow-list"),
    ("sh_in_bin_dir_of_tests", "sh plugins/workflow/tests/x.sh", "allow-list"),
    ("sh_dynamic_script", "sh $SCRIPT", "dynamic"),
    ("fish", "fish -c ls", "allow-list"),
    ("python_text_file", "python3 p.txt", "allow-list"),
    ("python_absolute_script", "python3 /tmp/p.py", "path"),
    ("python_dotdot_script", "python3 ../p.py", "path"),
    ("python_module_py_compile", "python3 -m py_compile x.py", "allow-list"),
    ("python_module_runpy", "python3 -m runpy x", "runpy"),
    ("python_module_dynamic", "python3 -m $MOD", "dynamic"),
    # repo tools that write, or take a mode that writes
    ("wf_dag_build", "wf-dag build WORKDIR/x/WORK-PLAN", "allow-list"),
    ("wf_dag_set_status", "wf-dag set-status DIR A done", "allow-list"),
    ("sm_index_writes", "sm-index", "allow-list"),
    ("wf_gate_inside_the_gate", "wf-gate x.md", "allow-list"),
    ("repo_tool_by_path", "plugins/workflow/scripts/wf-dag check DIR", "allow-list"),
    ("repo_tool_dot_slash", "./wf-dag check DIR", "allow-list"),
    ("util_state_writes", "util-state add --kind fact x", "allow-list"),
]

ALLOWED = [
    # read and inspect
    "ls",
    "ls -la plugins/workflow",
    "ls 2>&1",
    "ls 2>/dev/null",
    "ls | head -3",
    "cat README.md",
    "cat README.md 2>/dev/null",
    "head -3 README.md",
    "tail -n 5 README.md",
    "wc -l README.md",
    "wc -l < README.md",
    "grep -c foo README.md",
    "grep -rn \"git push\" README.md | wc -l",
    "grep -c '\"verdict\": \"pass\"' a.json",
    "egrep -c foo README.md",
    "diff -u a b",
    "cmp a b",
    "sort a | uniq -c",
    "uniq -c in.txt",
    "uniq -f 1 in.txt",
    "cut -d, -f1 a",
    "tr a-z A-Z < README.md",
    "jq . dag.json",
    "jq -r '.verdict' report.json",
    "echo hi",
    "printf '%s\\n' hi",
    "echo $HOME",
    "awk '{print $1}' README.md",
    "sed -n 1,3p README.md",
    "sed 's/a/b/' README.md",
    "stat README.md",
    "sha256sum README.md",
    "which git",
    "date +%Y",
    "sleep 1",
    "true",
    "false",
    "pwd",
    "test -f README.md && echo ok",
    "[ -d plugins ] && echo yes",
    "cd plugins && ls",
    "( cd plugins && ls )",
    "FOO=1 ls",
    "export FOO=bar",
    "/bin/ls",
    "/usr/bin/grep -c foo README.md",
    "find . -name '*.py' -type f",
    "find plugins/utility/lib/_vendor -newer README.md -type f",
    "find . -maxdepth 2 -name SKILL.md",
    # python
    "python3 -I -m unittest discover -s plugins/workflow/tests",
    "python3 -I -m unittest discover -s plugins/utility/tests -p 'test_sm*.py'",
    "/usr/bin/python3 -I -m unittest discover -s plugins/utility/tests",
    "python3 -m unittest discover -s tests",
    "python3 -m json.tool dag.json",
    "python3 -m pytest -q",
    "pytest -q",
    "/usr/bin/python3 -I scripts/check_all.py",
    "python3 plugins/workflow/lib/wf_dag.py check x",
    "python3 -I -c 'import sys; print(sys.version_info[:2])'",
    "python3 tools/mark.py",
    # shells on the repo's own tools
    "sh plugins/utility/scripts/sm-validate plugins/workflow",
    "sh plugins/utility/scripts/pyrun -c 'import sys; print(sys.version_info[:2])'",
    "sh -n plugins/utility/scripts/pyrun",
    "sh -n p.sh",
    "sh bin/tool --help",
    "sh ./bin/tool --help",
    "sh scripts/check.sh",
    "sh plugins/workflow/scripts/wf-dag board --batches WORKDIR/x/WORK-PLAN",
    "sh -c 'ls | wc -l'",
    "bash -lc 'test -d plugins'",
    # the plugin's own tools, by bare name
    "wf-dag check WORKDIR/x/WORK-PLAN",
    "wf-dag board WORKDIR/x/WORK-PLAN --batches",
    "wf-dag next-id WORKDIR/x/WORK-PLAN",
    "sm-validate plugins/workflow",
    "sm-index --check",
    "sm-budget --root .",
    "brief-lint --kind slice x.md",
    "doc-lint README.md",
    "util-state search blocker",
    "wf-plan lint WORKDIR/x/WORK-PLAN",
    # git, read only
    "git status --short",
    "git log --oneline -5",
    "git diff --stat main...HEAD",
    "git diff main",
    "git show HEAD:README.md",
    "git rev-parse --show-toplevel",
    "git rev-parse HEAD",
    "git ls-files plugins",
    "git merge-base main HEAD",
    "git branch",
    "git branch -a",
    "git branch --show-current",
    "git branch --merged main",
    "git branch --list 'feat/*'",
    "git tag -l",
    "git tag --contains HEAD",
    "git config --get user.name",
    "git stash list",
    "git worktree list",
    "git remote -v",
    "git -C sub status",
    "git diff --quiet",
    "git log --format='%H %s' -n 3",
]


def _refused(command, fragment):
    def test(self):
        v = s.screen(command, self.rules)
        self.assertFalse(v.ok, "expected a refusal for %r" % command)
        self.assertIn(fragment.lower(), v.reason.lower(), "reason was %r" % v.reason)
    return test


def _allowed(command):
    def test(self):
        v = s.screen(command, self.rules)
        self.assertTrue(v.ok, "%r was refused: %s" % (command, v.reason))
    return test


class AllowCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules()

    def test_counts(self):
        self.assertGreaterEqual(len(REFUSED), 30)
        self.assertGreaterEqual(len(ALLOWED), 30)
        self.assertEqual(len({c[0] for c in REFUSED}), len(REFUSED))

    def test_the_default_rules_include_the_allow_list(self):
        self.assertTrue(self.rules.get("_allow"))

    def test_reason_tells_the_author_how_to_reword(self):
        v = s.screen("frobnicate --now", self.rules)
        self.assertIn("not on the allow-list", v.reason)
        self.assertIn("manual", v.reason)

    def test_the_deny_reason_still_wins_for_denied_commands(self):
        self.assertIn("push", s.screen("git push", self.rules).reason)
        self.assertIn("curl", s.screen("curl http://x", self.rules).reason)

    def test_every_listed_refusal_also_fails_without_the_allow_list_only_when_expected(self):
        deny_only = s.load_rules(os.path.join(PLUGIN, "data", "gate-deny.json"))
        # the three forms the user named must pass the deny screen alone, so the allow-list is what stops them
        for cmd in ("printf 'git push\\n' > p.sh; sh p.sh", "make --eval='all: ; git push'", "echo x | tee p.sh"):
            self.assertTrue(s.screen(cmd, deny_only).ok, cmd)
            self.assertFalse(s.screen(cmd, self.rules).ok, cmd)


for _name, _cmd, _frag in REFUSED:
    setattr(AllowCases, "test_refuses_%s" % _name, _refused(_cmd, _frag))
for _i, _cmd in enumerate(ALLOWED):
    setattr(AllowCases, "test_allows_%03d" % _i, _allowed(_cmd))


class AllowFile(unittest.TestCase):
    def test_file_is_valid_json_with_the_required_keys(self):
        with open(ALLOW_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        for key in ("version", "commands", "git", "shell", "python", "system_dirs", "reword"):
            self.assertIn(key, data)
        for name in ("ls", "grep", "cat", "python3", "sh", "git", "wf-dag", "sm-validate"):
            self.assertTrue(name in data["commands"] or name in ("git", "sh", "python3"), name)

    def test_a_missing_or_broken_allow_file_is_an_error(self):
        import tempfile
        deny = os.path.join(PLUGIN, "data", "gate-deny.json")
        with self.assertRaises(s.RulesError):
            s.load_rules(deny, os.path.join(PLUGIN, "data", "no-such-allow.json"))
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "a.json")
            with open(p, "w") as fh:
                fh.write("{not json")
            with self.assertRaises(s.RulesError):
                s.load_rules(deny, p)
            with open(p, "w") as fh:
                fh.write("{}")
            with self.assertRaises(s.RulesError):
                s.load_rules(deny, p)

    def test_an_explicit_deny_file_alone_has_no_allow_layer(self):
        rules = s.load_rules(os.path.join(PLUGIN, "data", "gate-deny.json"))
        self.assertFalse(rules.get("_allow"))

    def test_every_listed_command_is_a_plain_name(self):
        with open(ALLOW_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        for name in data["commands"]:
            self.assertNotIn("/", name)
            self.assertEqual(name, name.lower())

    def test_no_listed_command_is_also_denied(self):
        with open(ALLOW_FILE, encoding="utf-8") as fh:
            allow = json.load(fh)
        with open(os.path.join(PLUGIN, "data", "gate-deny.json"), encoding="utf-8") as fh:
            deny = json.load(fh)
        both = set(allow["commands"]) & (set(deny["commands"]) | set(deny["wrappers"]) | set(deny.get("write_commands", [])))
        self.assertEqual(both, set())


class Robustness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules()

    def test_screen_never_raises_with_the_allow_list(self):
        for cmd in ["'", '"', "`", "$(", "${", "<<", ">", "|", "&&", ";;", "\\", "(", ")", "a b | | c", "> x", "2>", "<<< x",
                    "ls >", "sh", "python3", "git", "find", "sed", "sort -o", "jq", "wf-dag"]:
            v = s.screen(cmd, self.rules)
            self.assertIn(v.ok, (True, False), cmd)


if __name__ == "__main__":
    unittest.main()
