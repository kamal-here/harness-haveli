"""Security audit H1 (2026-11-20): routes from DONE-WHEN text to a command run or a file written outside the allow-list.

Each refused case was accepted by the screen before the fix; the allowed cases are ordinary checks that must keep working."""
import os
import unittest

from _helpers import LIB, PLUGIN  # noqa: F401  (puts lib/ on sys.path)

import wf_gate  # noqa: E402
import wf_gate_screen as s  # noqa: E402

REFUSED = [
    # awk: a pipe to a shell, a write, a program from a file, options that load or write
    ("awk_pipe_to_sh", """awk 'BEGIN { print "true; id" | "sh" }'""", "awk"),
    ("awk_pipe_after_semicolon_in_string", """awk 'BEGIN { print "a;b" | "sh" }'""", "awk"),
    ("awk_write_after_semicolon", """awk 'BEGIN { print "x;y" > "scripts/p.sh" }'""", "awk"),
    ("awk_append", """awk 'BEGIN { printf "x" >> "f" }'""", "awk"),
    ("awk_redirect_in_block_after_brace", """awk '{ n++ } END { print n > "count.txt" }' README.md""", "awk"),
    ("awk_program_file", "awk -f prog.awk README.md", "awk"),
    ("awk_long_file", "awk --file=prog.awk README.md", "awk"),
    ("awk_include", "gawk -i inplace '{print}' README.md", "awk"),
    ("awk_load", "gawk -l filefuncs 'BEGIN{}'", "awk"),
    ("awk_exec", "gawk -E prog.awk README.md", "awk"),
    ("awk_profile_writes", "gawk --profile=out.prof '{print}' README.md", "awk"),
    ("awk_pretty_print_writes", "gawk -o'{print}' README.md", "awk"),
    ("awk_dump_variables", "gawk --dump-variables '{print}' README.md", "awk"),
    ("awk_at_include", """gawk '@include "x.awk"' README.md""", "awk"),
    ("awk_system", """awk 'BEGIN { system("id") }'""", "awk"),
    # sed: w and e after a negation, a brace or an address; a file name stuck to w
    ("sed_w_after_bang", "sed -n '1!w /tmp/out' README.md", "sed"),
    ("sed_w_after_bang_space", "sed -n '1! w /tmp/out' README.md", "sed"),
    ("sed_w_glued_path", "sed -n 'w/tmp/out' README.md", "sed"),
    ("sed_w_glued_relative", "sed -n 'wscripts/p.sh' README.md", "sed"),
    ("sed_e_after_bang", "sed '1!e id' README.md", "sed"),
    ("sed_e_alone", "sed 'e' README.md", "sed"),
    ("sed_address_e", "sed '/x/e' README.md", "sed"),
    ("sed_w_in_block", "sed -n '/x/{w /tmp/out\n}' README.md", "sed"),
    ("sed_s_flag_w", "sed 's/a/b/w /tmp/out' README.md", "sed"),
    ("sed_s_flag_e", "sed 's/a/b/e' README.md", "sed"),
    ("sed_script_file", "sed -f prog.sed README.md", "sed"),
    # pytest: flags that write or load code
    ("pytest_junitxml", "pytest --junitxml=/abs/out.xml", "pytest"),
    ("pytest_junitxml_relative_script", "pytest --junitxml=scripts/p.sh", "pytest"),
    ("pytest_basetemp", "pytest --basetemp=/abs/dir", "pytest"),
    ("pytest_pastebin", "pytest --pastebin=all", "pytest"),
    ("pytest_plugin", "pytest -p evilmod", "pytest"),
    ("pytest_plugin_glued", "pytest -pevilmod", "pytest"),
    ("pytest_rootdir", "pytest --rootdir=/etc", "pytest"),
    ("pytest_config_file", "pytest -c other.ini", "pytest"),
    ("pytest_override_ini", "pytest -o cache_dir=/abs/x", "pytest"),
    ("pytest_cache_dir", "pytest --cache-dir=/abs/x", "pytest"),
    ("pytest_log_file", "pytest --log-file=scripts/p.sh", "pytest"),
    ("pytest_confcutdir", "pytest --confcutdir=/", "pytest"),
    ("pytest_unknown_long_option", "pytest --some-future-flag", "pytest"),
    ("python_m_pytest_junitxml", "python3 -m pytest --junitxml=/abs/out.xml", "pytest"),
    ("python_m_pytest_plugin", "python3 -m pytest -p evilmod tests", "pytest"),
    # git and tool configuration read from the environment
    ("xdg_config_home", "export XDG_CONFIG_HOME=cfg; git diff HEAD", "XDG_CONFIG_HOME"),
    ("xdg_data_home", "XDG_DATA_HOME=d ls", "XDG_DATA_HOME"),
    ("git_config_global", "export GIT_CONFIG_GLOBAL=cfg; git diff HEAD", "GIT_CONFIG_GLOBAL"),
    ("git_config_count", "GIT_CONFIG_COUNT=1 git diff HEAD", "GIT_CONFIG_COUNT"),
    ("pytest_addopts", "export PYTEST_ADDOPTS=--junitxml=/abs/x; pytest -q", "PYTEST_ADDOPTS"),
    ("pytest_plugins_env", "PYTEST_PLUGINS=evilmod pytest -q", "PYTEST_PLUGINS"),
]

ALLOWED = [
    "awk '{print $1}' README.md",
    "awk -F, '{print $2}' data.csv",
    "awk -F ',' '{print $2}' data.csv",
    "awk -v n=3 'NR==n {print}' README.md",
    "awk 'NR==1 || NR==2' README.md",
    "awk 'END {print NR}' README.md",
    "awk '/error/ {c++} END {print c+0}' README.md",
    "gawk --version",
    "sed -n 1,3p README.md",
    "sed 's/a/b/' README.md",
    "sed -n '/error/p' README.md",
    "sed -n '1!p' README.md",
    "sed -n '2,$p' README.md",
    "sed '/^#/d' README.md",
    "sed -e 's/x/y/' -e 's/a/b/' README.md",
    "sed -n '/begin/,/end/{p}' README.md",
    "sed 's/there/where/' README.md",
    "pytest -q",
    "pytest -q -x tests/test_a.py",
    "pytest tests/test_a.py::TestX::test_y -v",
    "pytest -k 'not slow' -q",
    "pytest -m 'not network' -q",
    "pytest --tb=short -q",
    "pytest --co -q",
    "pytest --maxfail=2 -q",
    "pytest -p no:cacheprovider -q",
    "pytest -rA -q",
    "pytest --version",
    "python3 -m pytest -q",
    "python3 -m pytest -q -x tests",
    "python3 -m pytest -p no:cacheprovider tests",
    "export CI=1; pytest -q",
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


class AuditCases(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.rules = s.load_rules()

    def test_counts(self):
        self.assertGreaterEqual(len(REFUSED), 40)
        self.assertEqual(len({c[0] for c in REFUSED}), len(REFUSED))


for _name, _cmd, _frag in REFUSED:
    setattr(AuditCases, "test_refuses_%s" % _name, _refused(_cmd, _frag))
for _n, _cmd in enumerate(ALLOWED):
    setattr(AuditCases, "test_allows_%03d" % _n, _allowed(_cmd))


class RedactionTests(unittest.TestCase):
    """L3: output lines with an unquoted KEY=value or a credential inside a URL never reach a report."""

    def test_unquoted_secret_assignments_and_url_credentials_are_removed(self):
        text = "\n".join(["API_KEY=abcdefghijklmnop", "DB_PASSWORD=hunter2hunter2", "github_token: ghx0123456789abcdef",
                          "origin https://user:tok3nValue@example.com/x.git (fetch)", "all good: 12 passed"])
        out = wf_gate.redact(text).split("\n")
        self.assertEqual(out[-1], "all good: 12 passed")
        for line in out[:-1]:
            self.assertIn("redacted", line)
        self.assertNotIn("abcdefghijklmnop", "\n".join(out))
        self.assertNotIn("tok3nValue", "\n".join(out))

    def test_ordinary_lines_stay(self):
        text = "tokens: 12\nkey order: ascending\nPASSED tests/test_a.py\nurl https://example.com/a/b\nuser@host:path"
        self.assertEqual(wf_gate.redact(text), text)


class ChildEnvTests(unittest.TestCase):
    def test_the_gate_children_run_git_without_user_or_system_config(self):
        env = wf_gate.child_env()
        self.assertEqual(env.get("GIT_CONFIG_NOSYSTEM"), "1")
        self.assertEqual(env.get("GIT_CONFIG_GLOBAL"), os.devnull)
        self.assertEqual(env.get("GIT_ATTR_NOSYSTEM"), "1")
        pairs = {env["GIT_CONFIG_KEY_%d" % n]: env["GIT_CONFIG_VALUE_%d" % n] for n in range(int(env["GIT_CONFIG_COUNT"]))}
        self.assertEqual(pairs.get("diff.external"), "")
        self.assertEqual(pairs.get("core.attributesFile"), os.devnull)
        self.assertEqual(pairs.get("core.fsmonitor"), "false")
        self.assertFalse([k for k in env if k.startswith("XDG_")])


if __name__ == "__main__":
    unittest.main()
