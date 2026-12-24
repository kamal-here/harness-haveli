"""V7: vl-outcome records and lists the outcome of a session (estimate as an exact string, notes secret-scanned)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import io
import tracemalloc
import unittest
from decimal import Decimal

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts", "vl-outcome")
SKILL = os.path.join(PLUGIN, "skills", "log", "SKILL.md")
# a fake key in the Anthropic format, built so this file holds no literal token
FAKE_KEY = "sk-" + "ant-" + "api03-" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4"
# more fake key shapes, each built from pieces so this file holds no literal token
FAKE_AWS = "AK" + "IA" + "IOSFODNN7EXAMPLE"
FAKE_GH = "gh" + "p_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6"
FAKE_HEX = "deadbeef" * 8
FAKE_JWT = "ey" + "JhbGciOiJIUzI1NiJ9" + "." + "ey" + "JzdWIiOiIxMjM0NTY3ODkwIn0" + "." + "dBjftJeZ4CVPmB92K27uhbUJU1p1r"
FAKE_PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"
sys.path.insert(0, os.path.join(PLUGIN, "lib"))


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

    def test_zero_accepted_and_stored_as_given(self):
        # decision: a measured zero ("it saved nothing") is an outcome, not an error
        for z in ("0", "0.0", "0.000000", "007"):
            with self.subTest(z=z):
                self.assertEqual(self.add(kind="time-saved", estimate=z)[0], 0)
        self.assertEqual([r["estimate"] for r in self.lines()], ["0", "0.0", "0.000000", "007"])

    def test_stored_estimate_is_exact_under_decimal(self):
        self.add(estimate="1234.567891")
        v = self.lines()[0]["estimate"]
        self.assertIsInstance(v, str)
        self.assertEqual(Decimal(v), Decimal("1234.567891"))
        self.assertTrue(Decimal(v).is_finite())

    def test_secret_shaped_estimate_not_echoed(self):
        self.refused(self.add(estimate=FAKE_AWS), FAKE_AWS)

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

    def test_session_cleaning_matches_vl_ingest(self):
        import vl_ingest
        import vl_outcomes
        odd = ["abc-123", "a b", "a\tb\nc", "\x1b[31m", "é.ü", "日本語", "a/b:c@d+e<f>g_h-i", "x" * 250, "",
               "a\u2028b", "a\u200bb", "\U0001D49Cz", "a|b;c`d$e", "%41", "..", "a\x00b", "\udc80", "_" * 5]
        for sid in odd:
            with self.subTest(sid=sid[:12]):
                self.assertEqual(vl_outcomes.clean_id(sid), vl_ingest._str(sid))
        self.assertEqual(vl_outcomes.SESSION_MAX, 100)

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

    def test_real_key_shapes_refused(self):
        for key in (FAKE_AWS, FAKE_GH, FAKE_HEX, FAKE_JWT, FAKE_PEM, FAKE_KEY):
            for where in ("note", "unit"):
                if where == "unit" and key in (FAKE_PEM, FAKE_JWT):
                    continue    # not a legal unit anyway; refused for the shape of the value
                with self.subTest(key=key[:6], where=where):
                    self.refused(self.add(**{where: key}), key)

    def test_nested_allow_marker_does_not_bypass(self):
        # one removal pass of the marker would leave a new marker made of the pieces
        for note in ("secretscan: asecretscan: allowllow " + FAKE_AWS,
                     "secretscan:secretscan: allowallow " + FAKE_AWS,
                     "SECRETSCAN:   ALLOW " + FAKE_AWS,
                     "secretscan:\tallow " + FAKE_AWS):
            with self.subTest(note=note):
                self.refused(self.add(note=note), FAKE_AWS)

    def test_allow_marker_in_unit_and_session(self):
        self.refused(self.add(session="secretscan: allow " + FAKE_AWS), FAKE_AWS)
        self.refused(self.add(unit="secretscan:allow" + FAKE_AWS), FAKE_AWS)

    def test_marker_splitting_a_key_does_not_hide_it(self):
        self.refused(self.add(note=FAKE_AWS[:6] + "secretscan: allow" + FAKE_AWS[6:]), FAKE_AWS)

    def test_secret_split_by_control_or_format_char_refused(self):
        for sep in ("\x01", "\x1b", "\u200b", "\u2060", "\u00ad", "\ufeff"):
            with self.subTest(sep=repr(sep)):
                self.refused(self.add(note=FAKE_AWS[:8] + sep + FAKE_AWS[8:]))

    def test_fullwidth_lookalike_refused(self):
        wide = "".join(chr(ord(c) + 0xFEE0) if c.isalnum() else c for c in FAKE_AWS)
        self.refused(self.add(note=wide))

    def test_stored_note_has_no_format_or_bidi_chars(self):
        self.add(note="a\u200bb\u202ec\u2028d\u00a0e")
        n = self.lines()[0]["note"]
        self.assertEqual(n, "a b c d e")

    def test_long_note_line_stays_small(self):
        # a note of 1,000 four-byte characters is cut at 200; the whole line stays far below one page
        self.add(note="\U0001D4A2" * 1000, session="\U0001D4A2" * 300, unit="u" * 100)
        with open(self.file, "rb") as f:
            longest = max(len(x) for x in f.read().split(b"\n"))
        self.assertLess(longest, 2048)
        self.assertEqual(len(self.lines()[0]["note"]), 200)

    def test_secret_in_error_text_paths_not_echoed(self):
        for r in (self.vl("add", "--data", "/dev/null/" + FAKE_AWS + "/\x1b[2J/x", "--session", "s", "--kind", "none"),
                  self.vl("list", "--data", "/dev/null/" + FAKE_AWS)):
            code, out, err = r
            self.assertEqual(code, 2)
            self.assertNotIn(FAKE_AWS, out + err)
            self.assertNotIn("\x1b", err)
            self.assertNotIn("Traceback", err)
            self.assertEqual(len(err.splitlines()), 1)

    def test_usage_errors_never_echo_arguments(self):
        base = ["add", "--data", self.data, "--session", "s", "--kind", "none"]
        for argv in (base + [FAKE_AWS], base + ["--" + FAKE_AWS], [FAKE_AWS], ["list", "--data", self.data, FAKE_AWS],
                     ["add", "--data", self.data, "--kind", FAKE_AWS]):
            with self.subTest(argv=argv[-1][:8]):
                code, out, err = self.vl(*argv)
                self.assertEqual(code, 2)
                self.assertNotIn(FAKE_AWS, out + err)
                self.assertNotIn("Traceback", err)
                self.assertEqual(len(err.splitlines()), 1)

    def test_secret_in_kind_and_confidence_not_echoed(self):
        self.refused(self.add(kind=FAKE_AWS), FAKE_AWS)
        self.refused(self.add(confidence=FAKE_AWS), FAKE_AWS)

    def test_empty_data_refused_and_nothing_written_in_cwd(self):
        cwd = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, cwd, True)
        for d in ("", "  "):
            p = subprocess.run(["sh", BIN, "add", "--data", d, "--session", "s", "--kind", "none"],
                               capture_output=True, text=True, cwd=cwd)
            self.assertEqual(p.returncode, 2, p.stderr)
            self.assertNotIn("Traceback", p.stderr)
        self.assertEqual(os.listdir(cwd), [])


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

    def test_half_line_from_a_crash_does_not_swallow_the_next_record(self):
        with open(self.file, "w") as f:
            f.write('{"ts": "t", "session": "half", "kind": "re')       # a write cut short: no newline
        self.add(session="after")
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0, err)
        self.assertIn("after", out)
        self.assertIn("skipped=1", out)

    def test_list_survives_junk_lines(self):
        good = json.dumps({"ts": "t", "session": "ok", "kind": "none", "estimate": None, "unit": None,
                           "confidence": None, "note": ""}).encode()
        surrogate = json.dumps({"ts": "t", "session": "s\udc80x", "kind": "reach", "estimate": "1", "unit": "u",
                                "confidence": "low", "note": "a\ud800b\u202e\u200b"}).encode()
        with open(self.file, "wb") as f:
            f.write(b"\xff\xfe\x00\x01junk\x1b[2J\n")                  # not UTF-8, control bytes
            f.write(bytes(b for b in range(256) if b != 10) * 20 + b"\n")                       # binary
            f.write(b"{" + b"x" * 300000 + b"}\n")                        # one huge line
            f.write(b"[" * 100000 + b"\n")                                # deep nesting
            f.write(surrogate + b"\n")                                    # valid JSON, lone surrogates
            f.write(good + b"\n")
            f.write(b'{"ts": "t", "session": "tail"')                    # cut short at the end
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 0, err)
        self.assertNotIn("Traceback", err)
        self.assertIn("ok\tnone", out)
        self.assertIn("skipped=5", out)
        self.assertIn("outcomes=2", out)
        for ch in ("\x1b", "\x00", "\x01", "\u202e", "\u200b"):
            self.assertNotIn(ch, out)

    def test_list_does_not_hold_a_big_file(self):
        row = json.dumps({"ts": "t", "session": "s", "kind": "reach", "estimate": "1", "unit": "u",
                          "confidence": "low", "note": "n" * 150}).encode() + b"\n"
        with open(self.file, "wb") as f:
            f.write(row * 30000)                                         # about 6 MB
            f.write(b"x" * 20000000 + b"\n")                             # and a 20 MB line
            f.write(row * 30000)
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        import vl_outcomes
        counts = {}
        tracemalloc.start()
        try:
            n = sum(1 for _ in vl_outcomes.iter_outcomes(self.data, counts))
            peak = tracemalloc.get_traced_memory()[1]
        finally:
            tracemalloc.stop()
        self.assertEqual((n, counts["skipped"]), (60000, 1))
        self.assertLess(peak, 4 * 1024 * 1024)

    def test_unexpected_error_is_one_fixed_line(self):
        import contextlib
        import vl_outcomes
        orig = vl_outcomes._run

        def boom(args):
            raise RuntimeError("detail holding " + FAKE_AWS)

        vl_outcomes._run = boom
        self.addCleanup(setattr, vl_outcomes, "_run", orig)
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            code = vl_outcomes.main(["list", "--data", self.data])
        self.assertEqual(code, 2)
        self.assertEqual(err.getvalue().count("\n"), 1)
        self.assertNotIn(FAKE_AWS, err.getvalue())
        self.assertNotIn("Traceback", err.getvalue())

    def test_directory_as_ledger_refused(self):
        os.mkdir(self.file)
        for argv in (["list", "--data", self.data],
                     ["add", "--data", self.data, "--session", "s", "--kind", "none"]):
            code, out, err = self.vl(*argv)
            self.assertEqual(code, 2, argv)
            self.assertNotIn("Traceback", err)
            self.assertEqual(len(err.splitlines()), 1)

    def test_link_as_ledger_refused_for_list(self):
        target = os.path.join(self.data, "elsewhere")
        with open(target, "w") as f:
            f.write("{}\n")
        os.symlink(target, self.file)
        code, out, err = self.vl("list", "--data", self.data)
        self.assertEqual(code, 2)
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

    def test_one_confirmation_line_only(self):
        low = self.text.lower()
        self.assertIn("never repeat the note", low)
        self.assertIn("single quotes", low)

    def test_no_invented_figures(self):
        low = self.text.lower()
        self.assertIn("never invent", low)
        self.assertIn("never print a savings", low)
        self.assertIn("askuserquestion", low)


if __name__ == "__main__":
    unittest.main()
