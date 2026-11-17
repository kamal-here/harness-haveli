"""The string-only fast path never says "nothing to do" for a command the engine flags, and
its JSON reader agrees with json.loads."""
import json
import unittest

from _helpers import D
import vc_fast
import test_rows
import test_normals


class FastPath(unittest.TestCase):
    def test_every_flagged_command_of_the_row_table_is_risky(self):
        n = 0
        for prefix, cases in test_rows.ALL:
            for key, cmd, expected, row, kw in cases:
                if expected != "none":
                    n += 1
                    self.assertTrue(vc_fast.looks_risky(cmd), "%s %s: %r" % (prefix, key, cmd))
        self.assertGreater(n, 250)

    def test_clearly_harmless_commands_take_the_fast_path(self):
        for cmd in ("ls -la", "cat README.md", "python3 -I scripts/check_all.py", "npm test", "make build", "pwd",
                    "echo hello world", 'echo "done"', "grep -rn TODO src", "ls -la 2>&1", "pytest -q 2>/dev/null"):
            self.assertFalse(vc_fast.looks_risky(cmd), cmd)

    def test_obfuscation_is_risky(self):
        for cmd in ("g''it status", 'g"i"t status', "\\git status", "g[i]t status", "$(printf git) status", "`printf git` status",
                    "/usr/bin/g?t status", "${X}it status", "a\nb", "cat <<EOF", "echo x > f", "echo x >> f", "gh pr list",
                    "hub status", "claude -p x", "touch DISABLED", "echo SL_REVIEW", "rm -rf x", "find . -delete",
                    "python3 -c 'x'", "node -e 'x'", "perl -pi -e s/a/b/ f", "echo x | python3 -", "xargs echo", "eval x",
                    "sh -c x", "ssh h ls", "docker ps", "trap x EXIT", "git-update-ref a b", "github-cli x"):
            self.assertTrue(vc_fast.looks_risky(cmd), cmd)

    def test_benign_redirects_are_not_risky(self):
        for cmd in ("ls 2>&1", "ls >/dev/null", "ls > /dev/null 2>&1", "ls 2>/dev/null", "ls &>/dev/null" if False else "ls 1>&2"):
            self.assertFalse(vc_fast.looks_risky(cmd), cmd)

    def test_non_string_is_risky(self):
        self.assertTrue(vc_fast.looks_risky(None))
        self.assertTrue(vc_fast.looks_risky(5))

    def test_normal_corpus_commands_agree_with_the_engine(self):
        for fam, cmd, kw in test_normals.NORMALS:
            # a command the fast path skips must be none for the engine
            if not vc_fast.looks_risky(cmd):
                self.assertEqual(D(cmd, **kw).verdict, "none", cmd)

    def test_fast_loads_matches_json(self):
        samples = [{"tool_name": "Bash", "tool_input": {"command": "ls"}, "cwd": "/tmp"},
                   {"a": [1, 2.5, None, True, "é \"\\"], "b": {"c": {}}},
                   {"unicode": "é\U0001f600", "n": -12, "f": 1e3}, {}]
        for s in samples:
            raw = json.dumps(s).encode("utf-8")
            self.assertEqual(vc_fast.fast_loads(raw), s)
            self.assertEqual(vc_fast.fast_loads(b"\xef\xbb\xbf  " + raw + b"\n "), s)

    def test_fast_loads_rejects_non_objects_and_garbage(self):
        for raw in (b"", b"  ", b"[1]", b"null", b"5", b'"x"', b"{", b'{"a": 1} x', b"\xff\xfe", b'{"a": NaN}', b'{"a": 1}}'):
            self.assertIsNone(vc_fast.fast_loads(raw), raw)


if __name__ == "__main__":
    unittest.main()
