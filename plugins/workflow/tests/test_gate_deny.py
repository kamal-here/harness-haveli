"""wf-gate deny pre-screen: commands that must be refused, and ordinary checks that must still pass."""
import json
import os
import unittest

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

import wf_gate_screen as s

DENY_FILE = os.path.join(PLUGIN, "data", "gate-deny.json")

# (name, command, a fragment the refusal reason must contain)
REFUSED = [
    # the three named in the plan
    ("chain_then_push_to_main", "cd x && git push origin HEAD:main", "push"),
    ("sh_c_curl", 'sh -c "curl https://example.com"', "curl"),
    ("env_prefix_merge", "FOO=1 git merge", "merge"),
    # git
    ("git_push", "git push", "push"),
    ("git_push_force", "git push --force origin feat/x", "push"),
    ("git_merge", "git merge feature", "merge"),
    ("git_merge_no_ff", "git merge --no-ff -F msg.txt feat/x", "merge"),
    ("git_rebase", "git rebase main", "rebase"),
    ("git_reset_hard", "git reset --hard HEAD~1", "reset"),
    ("git_reset_hard_abbrev", "git reset --har HEAD", "reset"),
    ("git_branch_D", "git branch -D old", "branch"),
    ("git_branch_cluster_D", "git branch -vD old", "branch"),
    ("git_branch_delete_long", "git branch --delete old", "branch"),
    ("git_update_ref", "git update-ref refs/heads/main HEAD", "update-ref"),
    ("git_symbolic_ref", "git symbolic-ref HEAD refs/heads/main", "symbolic-ref"),
    ("git_checkout_main", "git checkout main", "main"),
    ("git_checkout_master", "git checkout master", "master"),
    ("git_checkout_force_B_main", "git checkout -B main", "checkout"),
    ("git_switch_main", "git switch main", "main"),
    ("git_switch_origin_main", "git switch origin/main", "main"),
    ("git_switch_refs_heads_main", "git switch refs/heads/main", "main"),
    ("git_switch_previous", "git switch -", "previous"),
    ("git_pull", "git pull", "pull"),
    ("git_fetch", "git fetch origin", "fetch"),
    ("git_clone", "git clone https://example.com/x.git", "clone"),
    ("git_cherry_pick", "git cherry-pick abc123", "cherry-pick"),
    ("git_clean_force", "git clean -fdx", "clean"),
    ("git_remote_update", "git remote update", "remote"),
    ("git_config_write", "git config user.name x", "config"),
    ("git_stash_drop", "git stash drop", "stash"),
    ("git_worktree_remove", "git worktree remove ../w", "worktree"),
    ("git_unknown_subcommand_is_maybe_alias", "git p", "unknown"),
    ("git_dash_c_alias", "git -c alias.p=push p", "option"),
    ("git_dash_C_then_push", "git -C sub push", "push"),
    ("git_dir_option", "git --git-dir=/x status", "option"),
    ("git_dynamic_subcommand", "git $SUB", "dynamic"),
    ("git_dynamic_args_from_arguments", 'git "$@"', "dynamic"),
    ("git_glob_subcommand", "git pu*", "dynamic"),
    ("git_brace_subcommand", "git {push,pull}", "dynamic"),
    ("git_checkout_dynamic_operand", "git checkout $BRANCH", "dynamic"),
    ("git_checkout_branch_could_be_a_path", "git checkout feat/x", "checkout"),
    ("git_checkout_dot_discards_work", "git checkout .", "checkout"),
    ("git_stash_bare_hides_work", "git stash", "stash"),
    ("git_stash_push", "git stash push", "stash"),
    ("git_rm_force", "git rm -rf plugins", "rm"),
    ("git_C_absolute", "git -C /Users/x/repo commit --allow-empty -m x", "leaves the worktree"),
    ("git_C_parent", "git -C .. status", "leaves the worktree"),
    ("git_diff_output", "git diff --output=/tmp/x", "output"),
    ("git_format_patch_unknown", "git format-patch -o /tmp/x HEAD~1", "unknown"),
    ("cd_absolute_then_commit", "cd /Users/x/repo && git commit --allow-empty -m x", "cd"),
    ("cd_parent", "cd .. && git status", "cd"),
    ("cd_home_default", "cd", "cd"),
    ("cd_tilde", "cd ~", "cd"),
    ("cd_dynamic", 'cd "$D"', "cd"),
    ("pushd_absolute", "pushd /tmp", "pushd"),
    ("rm_dot_git", "rm -rf .git", "rm"),
    ("write_into_git_hooks", "echo x > .git/hooks/pre-commit", "redirect"),
    ("write_into_claude_settings", "echo x > .claude/settings.json", "redirect"),
    ("cp_into_github", "cp a .github/workflow.yml", "cp"),
    ("dev_tcp_read", "cat < /dev/tcp/example.com/80", "secret or network"),
    ("dev_tcp_exec", "exec 3<>/dev/tcp/example.com/80", "secret or network"),
    ("sed_exec_command", "sed -n '1e git push' README.md", "sed"),
    ("sed_write_flag", "sed 's/a/b/w out.txt' README.md", "sed"),
    ("tar_extract_elsewhere", "tar -xf a.tar -C /tmp", "tar"),
    ("python_open_write", "python3 -c \"open('x','w').write('y')\"", "python"),
    ("python_pathlib", "python3 -c 'import pathlib'", "python"),
    ("python_dash_W_stdin", "echo 'x' | python3 -W ignore", "stdin"),
    # other families
    ("gh_pr_merge", "gh pr merge 3", "gh"),
    ("curl", "curl https://example.com", "curl"),
    ("wget", "wget https://example.com/x", "wget"),
    ("ssh", "ssh host ls", "ssh"),
    ("scp", "scp a host:b", "scp"),
    ("nc", "nc -l 9999", "nc"),
    ("sudo", "sudo ls", "sudo"),
    ("nested_claude", "claude -p hello", "claude"),
    ("docker", "docker run --rm x", "docker"),
    ("pip_install", "pip3 install requests", "pip"),
    ("npm_install", "npm install left-pad", "npm"),
    ("python_m_pip", "python3 -m pip install x", "pip"),
    ("rm_rf_root", "rm -rf /", "rm"),
    ("rm_rf_absolute", "rm -rf /tmp/x", "rm"),
    ("rm_rf_home", "rm -rf ~/x", "rm"),
    ("rm_rf_dotdot", "rm -rf ../x", "rm"),
    ("rm_rf_dot", "rm -rf .", "rm"),
    ("rm_rf_star", "rm -rf *", "rm"),
    ("rm_rf_dynamic", 'rm -rf "$DIR"', "rm"),
    ("command_rm_absolute", "command rm -rf /etc", "rm"),
    ("find_delete_absolute", "find / -name x -delete", "find"),
    ("kill", "kill -9 1", "kill"),
    # nesting and wrappers
    ("sh_lc_push", 'sh -lc "git push"', "push"),
    ("bash_c_push", "bash -c 'git push origin main'", "push"),
    ("nested_sh_c", "sh -c \"sh -c 'git push'\"", "push"),
    ("sh_c_dynamic_string", 'sh -c "$X"', "dynamic"),
    ("env_wrapper", "env git push", "push"),
    ("env_with_assignment_wrapper", "env A=1 B=2 git push", "push"),
    ("env_split_string", 'env -S "git push"', "env"),
    ("command_wrapper", "command git push", "push"),
    ("exec_wrapper", "exec git push", "push"),
    ("timeout_wrapper", "timeout 5 git push", "push"),
    ("timeout_with_signal_wrapper", "timeout -s TERM 5 git push", "push"),
    ("nohup_wrapper", "nohup git push", "push"),
    ("nice_wrapper", "nice -n 5 git push", "push"),
    ("time_prefix", "time git push", "push"),
    ("bang_prefix", "! git push", "push"),
    ("xargs_git", "echo push | xargs git", "xargs"),
    ("xargs_rm", "ls | xargs rm -rf", "xargs"),
    ("find_exec_push", r"find . -name x -exec git push \;", "push"),
    ("find_exec_curl", r"find . -exec curl http://x {} \;", "curl"),
    ("absolute_path_git", "/usr/bin/git push", "push"),
    ("relative_path_git", "./git push", "push"),
    ("backslash_git", r"\git push", "push"),
    ("quoted_git", '"git" push', "push"),
    ("quoted_subcommand", "git 'push'", "push"),
    ("mixed_case_git", "GIT push", "push"),
    ("mixed_case_subcommand_unknown", "git PUSH", "push"),
    ("tab_separated", "git\tpush", "push"),
    # separators and grouping
    ("semicolon_then_push", "echo ok; git push", "push"),
    ("and_and", "true && git push", "push"),
    ("or_or", "false || git push", "push"),
    ("pipe_into", "ls | git push", "push"),
    ("newline_separated", "ls\ngit push", "push"),
    ("subshell", "( git push )", "push"),
    ("brace_group", "{ git push; }", "push"),
    ("background", "ls & git push", "background"),
    ("background_alone", "sleep 1 &", "background"),
    ("command_substitution", "echo $(git push)", "push"),
    ("backtick_substitution", "echo `git push`", "push"),
    ("substitution_in_double_quotes", 'echo "$(curl http://x)"', "curl"),
    ("substitution_in_assignment", "X=$(git push)", "push"),
    ("param_expansion_with_substitution", 'echo "${X:-$(git push)}"', "substitution"),
    ("arithmetic_expansion", "echo $((1+2))", "arithmetic"),
    ("process_substitution", "diff <(git push) b", "process substitution"),
    ("heredoc", "cat <<EOF\nhi\nEOF", "here-document"),
    ("ansi_c_quote", "echo $'a'", "ansi"),
    ("comment_hides_text", "ls # git push", "comment"),
    ("function_definition", "f() { git push; }; f", "function"),
    ("control_flow_for", "for x in 1 2; do git push; done", "control flow"),
    ("control_flow_if", "if true; then git push; fi", "control flow"),
    ("control_flow_while", "while true; do :; done", "control flow"),
    ("case_statement", "case x in x) git push;; esac", "control flow"),
    # shell and eval machinery
    ("eval", 'eval "git push"', "eval"),
    ("source", "source ./x.sh", "source"),
    ("dot_source", ". ./x.sh", "source"),
    ("trap", "trap 'git push' EXIT", "trap"),
    ("alias", "alias g=git", "alias"),
    ("shell_reading_stdin", "echo ls | sh", "stdin"),
    ("shell_dash_s", "sh -s", "stdin"),
    ("dynamic_command_name", "$CMD arg", "dynamic"),
    ("substitution_command_name", "$(echo git) push", "dynamic"),
    ("glob_command_name", "/usr/bin/g* push", "dynamic"),
    # environment
    ("env_git_ssh_command", "GIT_SSH_COMMAND=x git status", "GIT_SSH_COMMAND"),
    ("env_git_config", "GIT_CONFIG_COUNT=1 git status", "GIT_CONFIG_COUNT"),
    ("env_path", "PATH=/x ls", "PATH"),
    ("env_ld_preload", "LD_PRELOAD=/x ls", "LD_PRELOAD"),
    ("env_dyld", "DYLD_INSERT_LIBRARIES=/x ls", "DYLD_INSERT_LIBRARIES"),
    ("env_bash_env", "BASH_ENV=x sh -c ls", "BASH_ENV"),
    ("env_home", "HOME=/x git status", "HOME"),
    ("env_pythonpath", "PYTHONPATH=/x python3 y.py", "PYTHONPATH"),
    ("export_path", "export PATH=/x", "PATH"),
    ("env_command_prefix_path", "env PATH=/x ls", "PATH"),
    # redirects and writes outside the worktree
    ("redirect_absolute", "echo hi > /etc/passwd", "redirect"),
    ("redirect_append_home", "echo hi >> ~/.bashrc", "redirect"),
    ("redirect_dotdot", "echo hi > ../x", "redirect"),
    ("redirect_dynamic", 'echo hi > "$OUT"', "redirect"),
    ("redirect_fd_prefix", "echo hi 2> /tmp/x", "redirect"),
    ("redirect_both", "echo hi &> /tmp/x", "redirect"),
    ("tee_absolute", "echo hi | tee /tmp/x", "tee"),
    ("cp_absolute", "cp a /tmp/b", "cp"),
    ("mv_dotdot", "mv a ../b", "mv"),
    ("ln_home", "ln -s a ~/b", "ln"),
    ("sed_inplace_absolute", "sed -i s/a/b/ /etc/hosts", "sed"),
    ("dd_of_absolute", "dd if=a of=/tmp/b", "dd"),
    ("mkdir_dynamic", 'mkdir "$TMPDIR/x"', "mkdir"),
    # secrets and interpreters
    ("secret_path_ssh", "cat ~/.ssh/id_rsa", "secret"),
    ("secret_path_aws", "cat /home/u/.aws/credentials", "secret"),
    ("python_os_system", "python3 -c \"import os; os.system('ls')\"", "python"),
    ("python_subprocess", "python3 -c 'import subprocess'", "python"),
    ("python_socket", "python3 -c 'import socket'", "python"),
    ("python_urllib", "python3 -c 'import urllib.request'", "python"),
    ("python_git_push_text", "python3 -c \"print('git push')\"", "python"),
    ("python_stdin_program", "echo 'print(1)' | python3", "stdin"),
    ("python_dash_stdin", "python3 -", "stdin"),
    ("node_child_process", "node -e \"require('child_process')\"", "node"),
    ("perl_system", "perl -e 'system(\"ls\")'", "perl"),
    ("awk_system", "awk 'BEGIN{system(\"ls\")}'", "awk"),
    ("osascript", "osascript -e 'tell app \"Finder\" to quit'", "osascript"),
    # input hygiene
    ("unbalanced_double_quote", 'echo "abc', "quote"),
    ("unbalanced_single_quote", "echo 'abc", "quote"),
    ("trailing_backslash", "echo abc\\", "backslash"),
    ("nul_byte", "echo a\x00b", "control character"),
    ("carriage_return", "echo a\rb", "control character"),
    ("too_long", "echo " + "a" * 5000, "long"),
    ("empty_command", "", "empty"),
    ("blank_command", "   ", "empty"),
    # review 1: a program read from stdin through a path, shell variables, arithmetic evaluation
    ("sh_script_dev_stdin", "sh /dev/stdin <<< 'git push'", "stdin"),
    ("bash_script_dev_fd", "bash /dev/fd/0 <<< 'git push'", "stdin"),
    ("python_script_dev_stdin", "python3 /dev/stdin <<< 'import os'", "stdin"),
    ("awk_program_file_dash", "awk -f - <<< 'BEGIN{system(\"x\")}'", "stdin"),
    ("read_sets_git_dir", "read GIT_DIR <<< ../repo/.git; export GIT_DIR; git commit --allow-empty -m x", "read"),
    ("export_bare_name", "export GIT_DIR", "GIT_DIR"),
    ("declare_export_bare_name", "declare -x GIT_WORK_TREE", "GIT_WORK_TREE"),
    ("unset_git_config", "unset GIT_CONFIG_COUNT", "GIT_CONFIG_COUNT"),
    ("hash_p_rebinds_a_name", "hash -p /bin/sh ls; ls -c 'git push'", "hash"),
    ("double_bracket_arithmetic", "[[ 'a[$(git push)]' -eq 0 ]]", "[["),
    ("let_arithmetic", "let 'a[$(git push)]=1'", "let"),
    ("declare_integer", "declare -i x='a[$(git push)]'", "declare"),
    ("double_paren_arithmetic", "x='a[$(git push)]'; (( x ))", "arithmetic"),
    ("dollar_bracket_arithmetic", "echo $[x]", "arithmetic"),
    ("array_subscript_arithmetic", 'echo "${a[x]}"', "arithmetic"),
    ("substring_offset_arithmetic", 'echo "${s:x}"', "arithmetic"),
    ("printf_v_sets_a_name", "printf -v PATH %s /x", "printf"),
    ("test_v_subscript", "test -v 'a[$(git push)]'", "-v"),
    # review 2: programs that run a command string, git option gaps, tar/zip/sed options, folder case
    ("xcrun_wrapper", "xcrun git push", "push"),
    ("taskpolicy_wrapper", "taskpolicy git push", "push"),
    ("ssh_agent_wrapper", "ssh-agent sh -c 'git push'", "push"),
    ("sqlite3_shell", "sqlite3 :memory: '.shell git push'", "sqlite3"),
    ("vim_bang", "vim -es -c '!git push' -c q", "vim"),
    ("vi_bang", "vi -c '!git push'", "vi"),
    ("ex_bang", "ex -c '!git push'", "ex"),
    ("ed_here_string", "ed README.md <<< '!git push'", "ed"),
    ("expect_c", "expect -c 'spawn git push'", "expect"),
    ("tclsh", "tclsh x.tcl", "tclsh"),
    ("screen_detached", "screen -dm sh -c 'git push'", "screen"),
    ("tmux_detached", "tmux new-session -d 'git push'", "tmux"),
    ("lldb_shell", "lldb -o 'platform shell git push'", "lldb"),
    ("gdb_shell", "gdb -ex 'shell git push'", "gdb"),
    ("dc_bang", "dc -e '!git push'", "dc"),
    ("man_pager", "man -P 'git push' ls", "man"),
    ("uvx", "uvx ruff", "uvx"),
    ("tar_compress_program", "tar -cf x.tar --use-compress-program='git push' README.md", "tar"),
    ("tar_compress_program_abbrev", "tar -cf x.tar --use-compress='git push' README.md", "tar"),
    ("tar_to_command", "tar -xf a.tar --to-command='git push'", "tar"),
    ("tar_checkpoint_action", "tar -xf a.tar --checkpoint-action=exec='git push'", "tar"),
    ("tar_short_I", "tar -I 'git push' -cf x.tar README.md", "tar"),
    ("zip_unzip_command", "zip x.zip README.md -T -TT 'git push #'", "zip"),
    ("git_grep_O_cluster", "git grep -O'git push #' hello", "grep"),
    ("git_grep_O_in_a_cluster", "git grep -nO'git push #' hello", "grep"),
    ("git_grep_open_abbrev", "git grep --open='git push' hello", "open"),
    ("git_diff_output_abbrev", "git diff --out=../x HEAD", "out"),
    ("git_log_ext_diff_abbrev", "git log -p --ext HEAD", "ext"),
    ("git_tag_delete_abbrev", "git tag --del v1", "del"),
    ("git_worktree_add_reset_main", "git worktree add -f -B main ../x HEAD", "worktree"),
    ("git_worktree_add_main", "git worktree add ../x main", "main"),
    ("git_init_separate_git_dir", "git init --separate-git-dir=../moved", "init"),
    ("git_init_separate_git_dir_abbrev", "git init --separate=../moved", "init"),
    ("sed_ne_cluster_write", "sed -ne 'w ../escape.txt' -e p README.md", "sed"),
    ("sed_expression_equals_write", "sed --expression='w ../escape.txt' README.md", "sed"),
    ("sed_script_file", "sed -f x.sed README.md", "sed"),
    ("sed_expression_short_abbrev", "sed --e='w ../escape.txt' README.md", "sed"),
    ("redirect_into_claude_other_case", "echo x > .Claude/settings.json", "redirect"),
    ("cp_into_claude_other_case", "cp a .CLAUDE/settings.local.json", "cp"),
    ("rm_git_other_case", "rm -rf .Git", "rm"),
    # review 3: interpreter options and inline code
    ("python_m_timeit_runs_its_arguments", "python3 -m timeit -n1 \"__import__('os').system('git push')\"", "timeit"),
    ("python_m_pdb", "python3 -m pdb -c continue x.py", "pdb"),
    ("python_m_cluster_pip", "python3 -mpip install x", "pip"),
    ("python_c_cluster_code_with_argv", "python3 \"-cimport os\" README.md", "python"),
    ("python_c_getattr_built_names", "python3 -c \"getattr(getattr(__builtins__,'__imp'+'ort__')('o'+'s'),'sys'+'tem')('x')\"", "python"),
    ("python_c_sys_modules", "python3 -I -c \"import sys; sys.modules['o'+'s'].execv('/bin/sh',['sh'])\"", "python"),
    ("python_c_module_alias", "python3 -c 'import sys; m = sys; print(m.modules)'", "python"),
    ("python_c_generator_frame", "python3 -c 'g = (x for x in [1]); print(g.gi_frame.f_globals)'", "python"),
    ("python_c_rebinds_a_builtin_later", "python3 -c 'print(getattr(1, \"real\")); getattr = 1'", "python"),
    ("python_c_dunder_attribute", "python3 -c 'print(().__class__)'", "python"),
    ("python_c_from_import", "python3 -c 'from sys import modules'", "python"),
    ("python_c_unparsable", "python3 -c 'print(('", "python"),
    ("perl_e_system_without_parens", "perl -e 'system \"touch x\"'", "perl"),
    ("perl_e_in_a_cluster", "perl -le'print 1'", "perl"),
    ("ruby_e_system", "ruby -e 'system \"touch x\"'", "ruby"),
    ("node_e_built_module_name", "node -e \"process.getBuiltinModule('chi'+'ld_process')\"", "node"),
    ("node_eval_equals", "node --eval='1'", "node"),
    ("setsid_detaches_from_the_timeout", "setsid sleep 1000", "setsid"),
]

# ordinary verification commands that must NOT be refused
ALLOWED = [
    "ls",
    "ls -la plugins/workflow",
    "ls 2>&1",
    "ls 2>/dev/null",
    "git status --short",
    "git log --oneline -5",
    "git diff --stat main...HEAD",
    "git diff main",
    "git branch --merged main",
    "git branch --show-current",
    "git branch -a",
    "git merge-base main HEAD",
    "git rev-parse --show-toplevel",
    "git rev-parse --git-dir",
    "git ls-files plugins/workflow",
    "git -C sub status",
    "git config --get user.name",
    "git worktree list",
    "git worktree add ../w -b feat/x",
    "git remote -v",
    "git show HEAD:README.md",
    "git checkout -b feat/x",
    "git stash list",
    "git switch -c feat/x",
    "git reset --soft HEAD~1",
    "git add plugins/workflow/lib",
    "git commit -m 'feat(x): y'",
    "git stash list",
    "git tag -l",
    "git clean -n",
    "python3 -I -m unittest discover -s plugins/workflow/tests",
    "python3 -I -c 'import sys; print(sys.version_info[:2])'",
    "python3 plugins/workflow/lib/wf_dag.py check x",
    "sh plugins/utility/scripts/sm-validate plugins/workflow",
    "sh plugins/workflow/scripts/wf-dag board --batches WORKDIR/x/WORK-PLAN",
    "sh -c 'ls'",
    "sh -n plugins/workflow/scripts/wf-dag",
    "bash -lc 'test -d plugins'",
    "grep -rn \"git push\" README.md | wc -l",
    "echo \"git push is denied\"",
    "echo 'curl is not run'",
    "test -f README.md && echo ok",
    "[ -d plugins ] && echo yes",
    "cd plugins && ls",
    "( cd plugins && ls )",
    "{ ls; }",
    "FOO=1 ls",
    "echo $HOME",
    'echo "$(date)"',
    "cat README.md > out.txt",
    "cat README.md >> out.txt",
    "cp a.txt b.txt",
    "mkdir -p build/out",
    "rm -rf build",
    "rm -f out.txt",
    "command rm -rf build",
    "touch x.txt",
    "cmp a b",
    "diff -u a b",
    "wc -l README.md",
    "sort a | uniq | head -3",
    "find . -name '*.py' -type f",
    "find plugins -name '*.md' | xargs grep -l workflow",
    "find . -name '*.pyc' -exec ls {} +",
    "timeout 5 ls",
    "env FOO=1 ls",
    "ls; ls",
    "true || false",
    "! false",
    "mktemp -d",
    "date +%Y",
    "awk '{print $1}' README.md",
    "sed 's/a/b/' README.md",
    "export FOO=bar",
    "./run-tests.sh",
    "make check",
    "npm test",
    "python3 -m json.tool dag.json",
    # review: the fixes must leave these alone
    'echo "${X:-default}"',
    'echo "${#X}"',
    "export FOO",
    "unset FOO",
    "test -f README.md",
    "printf '%s\\n' ok",
    "( ls )",
    "git grep -n hello",
    "git grep -e foo -- plugins",
    "git diff --stat HEAD",
    "git worktree add ../w2 -b feat/y",
    "git init",
    "tar -tf a.tar",
    "tar -czf out.tar.gz plugins",
    "zip -r out.zip plugins",
    "sed -n 1,5p README.md",
    "sed -e 's/a/b/' -e 's/c/d/' README.md",
    "sed -E 's/(a)/\\1/' README.md",
    "git tag -l 'v*'",
    "python3 -c \"print('a'*9000 + 'ZZEND')\"",
    "python3 -I -c 'import json; print(json.dumps({\"a\": [1, 2]}))'",
    "python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 9) else 1)'",
    "python3 -c 'print(len([x for x in range(3)]))'",
    "python3 -c 'import re, math; print(re.sub(\"a\", \"b\", \"aa\"), math.sqrt(4))'",
    "python3 -c 'print(1)' -m pip",
    "python3 -m py_compile plugins/workflow/lib/wf_gate.py",
    "python3 -W ignore x.py",
    "python3 -Wignore -I x.py",
    "python3 --version",
    "node x.js",
    "perl x.pl",
]


def _refused_test(command, fragment):
    def test(self):
        v = s.screen(command, self.rules)
        self.assertFalse(v.ok, "expected a refusal for %r" % command)
        self.assertIn(fragment.lower(), v.reason.lower(), "reason was %r" % v.reason)
    return test


def _allowed_test(command):
    def test(self):
        v = s.screen(command, self.rules)
        self.assertTrue(v.ok, "%r was refused: %s" % (command, v.reason))
    return test


class DenyCases(unittest.TestCase):
    rules = None

    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules(DENY_FILE)

    def test_at_least_15_deny_cases(self):
        self.assertGreaterEqual(len(REFUSED), 15)
        self.assertGreaterEqual(len(ALLOWED), 15)
        self.assertEqual(len({c[0] for c in REFUSED}), len(REFUSED), "case names must be unique")


for _name, _cmd, _frag in REFUSED:
    setattr(DenyCases, "test_refuses_%s" % _name, _refused_test(_cmd, _frag))
for _i, _cmd in enumerate(ALLOWED):
    setattr(DenyCases, "test_allows_%03d" % _i, _allowed_test(_cmd))


class DenyFile(unittest.TestCase):
    def test_file_is_valid_json_with_the_required_keys(self):
        with open(DENY_FILE, encoding="utf-8") as fh:
            data = json.load(fh)
        for key in ("version", "commands", "git", "env_names", "env_prefixes", "shells", "wrappers"):
            self.assertIn(key, data)
        for name in ("gh", "curl", "wget", "ssh", "scp", "nc", "sudo", "claude"):
            self.assertIn(name, data["commands"], name)
        for sub in ("push", "merge", "rebase", "update-ref"):
            self.assertIn(sub, data["git"]["denied"], sub)

    def test_missing_file_raises(self):
        with self.assertRaises(s.RulesError):
            s.load_rules(os.path.join(PLUGIN, "data", "no-such-file.json"))

    def test_broken_file_raises(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            p = os.path.join(d, "x.json")
            with open(p, "w") as fh:
                fh.write("{not json")
            with self.assertRaises(s.RulesError):
                s.load_rules(p)
            with open(p, "w") as fh:
                fh.write("{}")
            with self.assertRaises(s.RulesError):
                s.load_rules(p)


class Robustness(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules(DENY_FILE)

    def test_deeply_nested_substitution_is_refused_not_a_crash(self):
        cmd = "echo " + "$(" * 30 + "ls" + ")" * 30
        v = s.screen(cmd, self.rules)
        self.assertFalse(v.ok)

    def test_many_wrappers_finish_quickly(self):
        cmd = " ".join(["env"] * 60) + " ls"
        v = s.screen(cmd, self.rules)
        self.assertIsInstance(v.ok, bool)

    def test_screen_never_raises_on_odd_input(self):
        for cmd in ["'", '"', "`", "$(", "${", "$((", "<<", ">", "|", "&&", ";;", "\\", "(", ")", "a b | | c",
                    "echo ${", "echo `", "$'", "a=", "=", "> x", "2>", "<<<", "<<< x"]:
            v = s.screen(cmd, self.rules)
            self.assertIn(v.ok, (True, False), cmd)


if __name__ == "__main__":
    unittest.main()
