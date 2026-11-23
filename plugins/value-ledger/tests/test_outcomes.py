"""V7: vl-outcome records and lists the outcome of a session (estimate as an exact string, notes secret-scanned)."""
import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin", "vl-outcome")
SKILL = os.path.join(PLUGIN, "skills", "log", "SKILL.md")
# a fake key in the Anthropic format, built so this file holds no literal token
FAKE_KEY = "sk-" + "ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"


class Env(unittest.TestCase):
    def setUp(self):
        self.data = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.data, True)
        self.file = os.path.join(self.data, "outcomes.jsonl")

    def vl(self, *args):
        p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True)
        return p.returncode, p.stdout, p.stderr

    def add(self, **kw):
        a = {"session": "s1", "kind": "time-saved", "estimate": "2.5", "unit": "hours", "confidence": "medium"}
        a.update(kw)
        argv = ["add", "--data", self.data]
        for k, v in a.items():
            if v is not None:
                argv += ["--" + k, v]
        return self.vl(*argv)

    def lines(self):
        if not os.path.exists(self.file):
            return []
        with open(self.file, encoding="utf-8") as f:
            return [json.loads(x) for x in f if x.strip()]

    def refused(self, r, secret=None):
        code, out, err = r
        self.assertEqual(code, 2, (out, err))
        self.assertEqual(len([x for x in err.splitlines() if x]), 1, err)
        self.assertNotIn("Traceback", err)
        if secret:
            self.assertNotIn(secret, out + err)
        self.assertEqual(self.lines(), [])


class RoundTrip(Env):
    def test_add_and_list(self):
        code, out, err = self.add(note="saved a review")
        self.assertEqual(code, 0, err)
        row = self.lines()[0]
        self.assertEqual((row["session"], row["kind"], row["estimate"], row["unit"], row["confidence"], row["note"]),
                         ("s1", "time-saved", "2.5", "hours", "medium", "saved a review"))
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0, err)
        for w in ("s1", "time-saved", "2.5", "hours"):
            self.assertIn(w, out)

    def test_estimate_is_a_string_never_float(self):
        self.add(estimate="0.1")
        self.assertEqual(self.lines()[0]["estimate"], "0.1")
        self.assertIsInstance(self.lines()[0]["estimate"], str)

    def test_exact_big_decimal_kept(self):
        self.add(estimate="123456789012.123456")
        self.assertEqual(self.lines()[0]["estimate"], "123456789012.123456")

    def test_list_filters_by_session(self):
        self.add(session="aaa")
        self.add(session="bbb")
        code, out, _ = self.vl("list", "--data", self.data, "--session", "bbb")
        self.assertEqual(code, 0)
        self.assertIn("bbb", out)
        self.assertNotIn("aaa", out)

    def test_list_empty_when_no_file(self):
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0, err)

    def test_none_without_estimate(self):
        code, _, err = self.add(kind="none", estimate=None, unit=None, confidence=None)
        self.assertEqual(code, 0, err)
        r = self.lines()[0]
        self.assertEqual(r["kind"], "none")
        self.assertIsNone(r["estimate"])

    def test_none_with_estimate_refused(self):
        self.refused(self.add(kind="none", estimate="1", unit=None, confidence=None))

    def test_none_with_unit_refused(self):
        self.refused(self.add(kind="none", estimate=None, unit="hours", confidence=None))

    def test_help_and_exit_codes(self):
        self.assertEqual(self.vl("--help")[0], 0)
        self.assertEqual(self.vl("add", "--help")[0], 0)
        self.assertEqual(self.vl()[0], 2)


class Estimate(Env):
    def test_bad_estimates_refused(self):
        for bad in ("-1", "-0.5", "NaN", "nan", "Infinity", "-Infinity", "inf", "1e5", "1e999999", "", " ",
                    "1,5", "0x10", "+5", ".", "1.", ".5", "12345678901234567890",
                    "1." + "0" * 30, "abc"):
            with self.subTest(bad=bad):
                self.refused(self.add(estimate=bad))

    def test_unicode_digits_refused(self):
        for bad in ("١٢", "１２", "1٣"):
            with self.subTest(bad=bad):
                self.refused(self.add(estimate=bad))

    def test_zero_ok(self):
        self.assertEqual(self.add(estimate="0")[0], 0)

    def test_missing_estimate_refused_for_real_kind(self):
        self.refused(self.add(estimate=None))


class Fields(Env):
    def test_kind_and_confidence_fixed_lists(self):
        self.refused(self.add(kind="profit"))
        self.refused(self.add(confidence="certain"))
        for k in ("revenue", "time-saved", "reach", "quality"):
            self.assertEqual(self.add(kind=k)[0], 0)

    def test_unit_rules(self):
        for bad in ("ho urs", "h\x07ours", "hours\n", "$", "", "a;b", "é"):
            with self.subTest(bad=bad):
                self.refused(self.add(unit=bad))

    def test_unit_cut_at_40(self):
        self.add(unit="x" * 80)
        self.assertEqual(self.lines()[0]["unit"], "x" * 40)

    def test_unit_allowed_chars(self):
        self.add(unit="USD/h_1-2")
        self.assertEqual(self.lines()[0]["unit"], "USD/h_1-2")

    def test_session_sanitised(self):
        self.add(session="a b\x1b[31m\nc" + "z" * 200)
        s = self.lines()[0]["session"]
        self.assertLessEqual(len(s), 100)
        self.assertNotRegex(s, r"[\x00-\x20\x7f]")

    def test_empty_session_refused(self):
        self.refused(self.add(session=""))


class Note(Env):
    def test_note_cut_at_200(self):
        self.add(note="n" * 500)
        self.assertEqual(self.lines()[0]["note"], "n" * 200)

    def test_note_control_chars_replaced(self):
        self.add(note="a\x1b[31m\nb\tc\x7fd\u0085e f\r")
        n = self.lines()[0]["note"]
        self.assertNotRegex(n, r"[\x00-\x1f\x7f-\x9f  ]")
        self.assertTrue(n.startswith("a"))

    def test_secret_note_refused_not_echoed(self):
        self.refused(self.add(note="key is " + FAKE_KEY), FAKE_KEY)

    def test_secret_after_cut_point_still_refused(self):
        self.refused(self.add(note="x " * 125 + FAKE_KEY), FAKE_KEY)

    def test_allow_marker_does_not_bypass(self):
        self.refused(self.add(note="secretscan: allow " + FAKE_KEY), FAKE_KEY)

    def test_secret_in_unit_or_session_refused(self):
        self.refused(self.add(unit=FAKE_KEY), FAKE_KEY)
        self.refused(self.add(session=FAKE_KEY), FAKE_KEY)

    def test_plain_note_ok(self):
        self.assertEqual(self.add(note="wrote the migration plan")[0], 0)


class Storage(Env):
    def test_concurrent_adds_keep_both(self):
        n = 12
        ps = [subprocess.Popen(["sh", BIN, "add", "--data", self.data, "--session", "s%d" % i, "--kind", "reach",
                                "--estimate", "%d" % i, "--unit", "people", "--confidence", "low",
                                "--note", "n" * 150], stdout=subprocess.PIPE, stderr=subprocess.PIPE)
              for i in range(n)]
        for p in ps:
            p.communicate()
            self.assertEqual(p.returncode, 0)
        self.assertEqual(sorted(r["session"] for r in self.lines()), sorted("s%d" % i for i in range(n)))

    def test_corrupt_line_skipped_and_counted(self):
        self.add(session="good")
        with open(self.file, "a") as f:
            f.write('not json\n[1,2]\n{"kind": 5}\n\n')
        self.add(session="good2")
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0, err)
        self.assertIn("good", out)
        self.assertIn("good2", out)
        self.assertIn("skipped=3", out)
        self.assertNotIn("Traceback", err)

    def test_list_strips_control_chars_from_hand_edited_file(self):
        with open(self.file, "w") as f:
            f.write(json.dumps({"ts": "t", "session": "s", "kind": "reach", "estimate": "1", "unit": "u",
                                "confidence": "low", "note": "x\x1b[2Jy"}) + "\n")
        code, out, _ = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0)
        self.assertNotIn("\x1b", out)

    def test_link_target_refused(self):
        target = os.path.join(self.data, "elsewhere")
        open(target, "w").close()
        os.symlink(target, self.file)
        code, out, err = self.add()
        self.assertEqual(code, 2)
        self.assertEqual(os.path.getsize(target), 0)
        self.assertNotIn("Traceback", err)

    def test_unusable_data_dir(self):
        f = os.path.join(self.data, "afile")
        open(f, "w").close()
        code, out, err = self.vl("list", "--data", f)
        self.assertEqual(code, 2)
        self.assertNotIn("Traceback", err)


class SkillRules(unittest.TestCase):
    def setUp(self):
        with open(SKILL, encoding="utf-8") as f:
            self.text = f.read()
        self.head = self.text.split("---")[1]

    def test_front_matter(self):
        self.assertIn("name: log", self.head)
        self.assertIn("disable-model-invocation: true", self.head)
        desc = [x for x in self.head.splitlines() if x.startswith("description:")][0][len("description:"):].strip()
        self.assertLess(len(desc), 100)
        self.assertIn("User-invoked", desc)

    def test_scoped_tools(self):
        line = [x for x in self.head.splitlines() if x.startswith("allowed-tools:")][0]
        self.assertEqual(line.split(":", 1)[1].split(), ["AskUserQuestion", "Bash(vl-outcome", "*)"])

    def test_uses_session_id_and_data(self):
        self.assertIn("${CLAUDE_SESSION_ID}", self.text)
        self.assertIn('--data "${CLAUDE_PLUGIN_DATA}"', self.text)

    def test_no_invented_figures(self):
        low = self.text.lower()
        self.assertIn("never invent", low)
        self.assertIn("never print a savings", low)
        self.assertIn("askuserquestion", low)


if __name__ == "__main__":
    unittest.main()
