"""Regression tests for the U1 review findings (reports/u1-review.md), one test per finding ID."""
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

from shared import brieflint as bl
from shared import doclint  # noqa: F401  (imported to keep the package import graph exercised)
from shared import frontmatter as fm
from shared import hookio
from shared import ruleengine as re_
from shared import secretscan as ss
from shared import skillcheck as sk
from shared import workdir as wd

REPO = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
SYNC = os.path.join(REPO, "scripts", "sync_shared.py")
PYRUN = os.path.join(REPO, "plugins", "utility", "scripts", "pyrun")
ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def body(n, alphabet=ALNUM):
    return (alphabet * 4)[:n]


def codes(issues, level=None):
    return sorted({i.code for i in issues if level is None or i.level == level})


# ------------------------------------------------------------------ hookio

def capture(fn):
    buf = io.StringIO()
    with mock.patch("sys.stdout", buf):
        try:
            fn()
        except SystemExit as e:
            return buf.getvalue(), e.code
    return buf.getvalue(), None


def feed(raw):
    class In(object):
        buffer = io.BytesIO(raw if isinstance(raw, bytes) else raw.encode())
    return mock.patch("sys.stdin", In())


def objects(out):
    return [json.loads(l) for l in out.splitlines() if l.strip()]


class HookioFindings(unittest.TestCase):
    def test_H1_sys_exit_becomes_ask(self):
        for code in (1, 2, "boom"):
            out, rc = capture(lambda: hookio.run_guard(lambda: sys.exit(code)))
            self.assertEqual(rc, 0)
            objs = objects(out)
            self.assertEqual(len(objs), 1, out)
            self.assertEqual(objs[0]["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_H1_exit_zero_and_none_stay_silent(self):
        for code in (0, None):
            out, rc = capture(lambda: hookio.run_guard(lambda: sys.exit(code)))
            self.assertEqual((out, rc), ("", 0))

    def test_H2_emit_then_raise_prints_one_object(self):
        def fn():
            hookio.pre_tool_decision("deny", "no")
            raise RuntimeError("x")
        out, rc = capture(lambda: hookio.run_guard(fn))
        objs = objects(out)
        self.assertEqual(rc, 0)
        self.assertEqual(len(objs), 1, out)
        self.assertEqual(objs[0]["hookSpecificOutput"]["permissionDecision"], "deny")

    def test_H2_emit_then_nonzero_exit_prints_one_object(self):
        def fn():
            hookio.pre_tool_decision("deny", "no")
            sys.exit(2)
        out, _ = capture(lambda: hookio.run_guard(fn))
        self.assertEqual(len(objects(out)), 1, out)

    def test_M14_read_event_strict(self):
        with feed('{"a": 1}'):
            self.assertEqual(hookio.read_event_strict(), {"a": 1})
        for raw in ("", "not json", "[1]", '{"a": "' + "x" * 50 + '"}'):
            with feed(raw):
                self.assertIsNone(hookio.read_event_strict(max_bytes=20))
        with feed(b'\xef\xbb\xbf{"a": 1}'):
            self.assertEqual(hookio.read_event_strict(), {"a": 1})
        with feed(b'\xef\xbb\xbf{"a": 1}'):
            self.assertEqual(hookio.read_event(), {"a": 1})

    def test_M14_require_event_asks_on_bad_input(self):
        ran = []
        for raw in ("", "garbage", "[1]"):
            with feed(raw):
                out, rc = capture(lambda: hookio.run_guard(lambda: ran.append(1), require_event=True))
            self.assertEqual(rc, 0)
            objs = objects(out)
            self.assertEqual(len(objs), 1, out)
            self.assertEqual(objs[0]["hookSpecificOutput"]["permissionDecision"], "ask")
        self.assertEqual(ran, [])

    def test_M14_require_event_runs_guard_on_good_input(self):
        seen = []
        with feed('{"tool_name": "Bash"}'):
            out, rc = capture(lambda: hookio.run_guard(lambda: seen.append(hookio.read_event()), require_event=True))
        self.assertEqual((out, rc), ("", 0))
        self.assertEqual(seen, [{"tool_name": "Bash"}])


# -------------------------------------------------------------- ruleengine

RULE = """---
name: %(name)s
kind: %(kind)s
enabled: true
event: %(event)s
action: ask
when:
  - field: command
    regex: %(regex)s
---
A message.

## Tests
```json
%(tests)s
```
"""


def rule_text(**kw):
    d = dict(name="r1", kind="guard", event="bash", regex="'rm -rf'", tests='{"match":[{"command":"rm -rf x"}],"nomatch":[{"command":"ls"}]}')
    d.update(kw)
    return RULE % d


class RuleFindings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, name, text):
        with open(os.path.join(self.d, name), "w") as f:
            f.write(text)

    def load(self, text, name="a.md"):
        self.put(name, text)
        return re_.load_rules(self.d)

    def test_H3_event_list_or_map_is_load_error(self):
        for ev in ("[bash]", "{a: b}", "{}"):
            try:
                rules, errors = self.load(rule_text(event=ev))
            except TypeError as exc:   # old behaviour: unhashable crash
                self.fail("load_rules raised %r" % exc)
            self.assertEqual(rules, [])
            self.assertTrue(errors)

    def test_H4_empty_regex_is_load_error(self):
        for rx in ("''", '""', "", "foo|", "(?:)", "x*"):
            rules, errors = self.load(rule_text(regex=rx))
            self.assertEqual(rules, [], rx)
            self.assertTrue(errors, rx)

    def test_H4_non_string_regex_is_load_error(self):
        for rx in ("5", "[a, b]", "true"):
            rules, errors = self.load(rule_text(regex=rx))
            self.assertEqual(rules, [], rx)
            self.assertTrue(errors, rx)

    def test_H4_good_regex_still_loads(self):
        rules, errors = self.load(rule_text())
        self.assertEqual((len(rules), errors), (1, []))

    def test_M11_missing_or_typo_kind_is_error(self):
        for kind in ("gaurd", "Guard", "GUARD"):
            rules, errors = self.load(rule_text(kind=kind))
            self.assertEqual(rules, [], kind)
            self.assertTrue(any("kind" in e for e in errors), kind)
        rules, errors = self.load(rule_text().replace("kind: guard\n", ""))
        self.assertEqual(rules, [])
        self.assertTrue(any("kind" in e for e in errors))

    def test_M11_other_kind_without_event_is_skipped(self):
        rules, errors = self.load("---\nname: x\nkind: context\n---\nhello\n")
        self.assertEqual((rules, errors), ([], []))

    def test_LOW6_malformed_tests_is_load_error(self):
        for t in ('{"match":"abc"}', '{"match":["x"]}', '{"nomatch":[1]}', '{"match":{"a":1}}'):
            rules, errors = self.load(rule_text(tests=t))
            self.assertEqual(rules, [], t)
            self.assertTrue(errors, t)

    def test_LOW7_duplicate_names_is_load_error(self):
        self.put("a.md", rule_text())
        self.put("b.md", rule_text())
        rules, errors = re_.load_rules(self.d)
        self.assertEqual(len(rules), 1)
        self.assertTrue(any("duplicate" in e for e in errors))


# ------------------------------------------------------------- secretscan

class SecretFindings(unittest.TestCase):
    def ids(self, text):
        return [f.rule_id for f in ss.scan_text(text)]

    def test_M6_token_after_underscore_or_letter(self):
        gh = "gh" + "p_" + body(36)
        aws = "AK" + "IA" + body(16)
        self.assertIn("github-token", self.ids("X_" + gh))
        self.assertIn("github-token", self.ids("GITHUB_TOKEN_" + gh))
        self.assertIn("aws-access-key", self.ids("KEY_" + aws))
        self.assertEqual(self.ids("KEY=" + aws), ["aws-access-key"])

    def test_M6_no_hit_when_glued_to_alnum(self):
        aws = "AK" + "IA" + body(16)
        self.assertEqual(self.ids("x" + aws + "9"), [])

    def test_M7_form_feed_and_unicode_separators_do_not_split_lines(self):
        key = "gh" + "p_" + body(36)
        for sep in ("\x0c", "\x85", " ", " "):
            f = ss.scan_text("a" + sep + "b\n" + key + "\n")
            self.assertEqual([x.line for x in f], [2], repr(sep))
            f = ss.scan_text("first" + sep + "token=" + key)
            self.assertEqual([x.line for x in f], [1], repr(sep))

    def test_M7_crlf_still_ok(self):
        key = "gh" + "p_" + body(36)
        self.assertEqual([x.line for x in ss.scan_text("a\r\n" + key + "\r\n")], [2])

    def test_M8_plus_plus_content_does_not_reset_hunk(self):
        key = "gh" + "p_" + body(36)
        diff = ("--- a/f.txt\n+++ b/f.txt\n@@ -1,1 +1,4 @@\n x\n+++ not a header\n+" + key + "\n+tail\n")
        f = ss.scan_added_lines(diff)
        self.assertEqual([(x.path, x.line) for x in f], [("f.txt", 3)])

    def test_M8_timestamp_and_quoted_paths(self):
        key = "gh" + "p_" + body(36)
        diff = "--- a/x\t2024-01-01\n+++ b/x.txt\t2024-01-01 10:00:00\n@@ -0,0 +1 @@\n+" + key + "\n"
        self.assertEqual(ss.scan_added_lines(diff)[0].path, "x.txt")
        diff = '--- "a/sp ace"\n+++ "b/sp ace"\n@@ -0,0 +1 @@\n+' + key + "\n"
        self.assertEqual(ss.scan_added_lines(diff)[0].path, "sp ace")

    def test_M8_second_file_still_scanned(self):
        key = "gh" + "p_" + body(36)
        diff = ("--- a/a\n+++ b/a\n@@ -1 +1 @@\n-x\n+y\n"
                "--- a/b\n+++ b/b\n@@ -0,0 +1 @@\n+" + key + "\n")
        f = ss.scan_added_lines(diff)
        self.assertEqual([(x.path, x.line) for x in f], [("b", 1)])

    def test_M9_openai_lookalikes_do_not_hit(self):
        for text in ("sk-learn-pipeline-transformer-v2", ".sk-circle-bounce-animation-delay",
                     "my-sk-" + body(40), "task-sk-" + body(45)):
            self.assertEqual(self.ids(text), [], text)

    def test_M9_real_shaped_openai_keys_hit(self):
        self.assertEqual(self.ids("sk" + "-" + body(48)), ["openai-key"])
        self.assertEqual(self.ids("sk" + "-proj-" + body(48)), ["openai-project-key"])
        self.assertEqual(self.ids("k = sk" + "-" + body(40)), ["openai-key"])

    def test_M10_generic_json_and_secret_key(self):
        f = ss.scan_text('{"api_key": "' + body(20) + '"}')
        self.assertEqual([(x.rule_id, x.confidence) for x in f], [("generic-secret", "low")])
        f = ss.scan_text("SECRET_KEY = '" + body(20) + "'")
        self.assertEqual([(x.rule_id, x.confidence) for x in f], [("generic-secret", "low")])

    def test_M10_new_high_rules(self):
        cases = {
            "-----BEGIN " + "ENCRYPTED PRIVATE" + " KEY-----": "private-key",
            "-----BEGIN " + "PGP PRIVATE KEY" + " BLOCK-----": "pgp-private-key",
            "xo" + "xe-" + "1234567890-" + body(12): "slack-token-new",
            "xa" + "pp-" + "1-" + body(20): "slack-token-new",
        }
        for text, rid in cases.items():
            f = ss.scan_text(text)
            self.assertEqual([(x.rule_id, x.confidence) for x in f], [(rid, "high")], text)

    def test_M10_stripe_test_keys_low(self):
        for pre in ("sk", "rk"):
            f = ss.scan_text(pre + "_test_" + body(24))
            self.assertEqual([x.confidence for x in f], ["low"])

    def test_M10_risky_filenames(self):
        self.assertEqual(ss.risky_filename("home/.ssh/id_ecdsa"), "ssh-private-key")
        self.assertEqual(ss.risky_filename("id_dsa"), "ssh-private-key")
        self.assertIsNone(ss.risky_filename("id_ecdsa.pub"))
        self.assertIsNone(ss.risky_filename("id_dsa.pub"))

    def test_GAP_each_high_rule_hits_exactly_once_and_truncated_key_does_not(self):
        fakes = {
            "aws-access-key": ("AK" + "IA" + body(16), "AK" + "IA" + body(10)),
            "github-token": ("gh" + "p_" + body(36), "gh" + "p_" + body(10)),
            "github-fine-grained": ("github" + "_pat_" + body(40), "github" + "_pat_" + body(5)),
            "slack-token": ("xo" + "xb-" + "1234567890-" + body(12), "xo" + "xb-12"),
            "stripe-live-key": ("sk" + "_live_" + body(24), "sk" + "_live_" + body(5)),
            "stripe-restricted-key": ("rk" + "_live_" + body(24), "rk" + "_live_" + body(5)),
            "anthropic-key": ("sk" + "-ant-" + body(40), "sk" + "-ant-" + body(5)),
            "openai-key": ("sk" + "-" + body(40), "sk" + "-" + body(10)),
            "openai-project-key": ("sk" + "-proj-" + body(40), "sk" + "-proj-" + body(10)),
            "google-api-key": ("AI" + "za" + body(35), "AI" + "za" + body(10)),
            "private-key": ("-----BEGIN " + "RSA PRIVATE" + " KEY-----", "-----BEGIN " + "RSA PUBLIC" + " KEY-----"),
        }
        for rid, (good, short) in fakes.items():
            self.assertEqual(self.ids(good), [rid], rid)
            self.assertEqual(self.ids(short), [], rid)

    def test_LOW1_allow_marker_is_whole_token(self):
        key = "gh" + "p_" + body(36)
        self.assertEqual(self.ids(key + "  # secretscan: allow"), [])
        self.assertEqual(self.ids(key + "  # secretscan: allow-not"), ["github-token"])
        self.assertEqual(self.ids(key + "  # secretscan: allowed"), ["github-token"])


# ------------------------------------------------------------ frontmatter

class FrontmatterFindings(unittest.TestCase):
    def test_M12_capitalised_booleans(self):
        meta, _ = fm.parse("---\na: True\nb: TRUE\nc: False\nd: FALSE\ne: yes\nf: null\n---\n")
        self.assertIs(meta["a"], True)
        self.assertIs(meta["b"], True)
        self.assertIs(meta["c"], False)
        self.assertIs(meta["d"], False)
        self.assertEqual((meta["e"], meta["f"]), ("yes", "null"))

    def test_M13_dedented_block_scalar_line_errors(self):
        with self.assertRaises(fm.FrontmatterError):
            fm.parse("---\nd: |\n    first\n  second\n---\n")

    def test_M13_well_formed_block_scalar_ok(self):
        meta, _ = fm.parse("---\nd: |\n    first\n      deeper\n    last\n---\n")
        self.assertEqual(meta["d"], "first\n  deeper\nlast\n")

    def test_LOW8_flow_collections_in_block_list_rejected(self):
        for item in ("[1, 2]", "{}", "{a: b}"):
            with self.assertRaises(fm.FrontmatterError, msg=item):
                fm.parse("---\nl:\n  - %s\n---\n" % item)

    def test_LOW8_quoted_and_plain_items_still_ok(self):
        meta, _ = fm.parse("---\nl:\n  - '[1, 2]'\n  - plain\n---\n")
        self.assertEqual(fm.parse(fm.dump(meta))[0], meta)


# -------------------------------------------------------------- skillcheck

def make_skill(root, name="demo", fm_extra="", body_text="Body\n", raw=None):
    d = os.path.join(root, name)
    os.makedirs(d, exist_ok=True)
    with open(os.path.join(d, "SKILL.md"), "wb") as f:
        if raw is not None:
            f.write(raw)
        else:
            f.write(("---\nname: %s\ndescription: Demo skill.\n%s---\n%s" % (name, fm_extra, body_text)).encode("utf-8"))
    return d


class SkillFindings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_M15_exactly_500_lines_with_trailing_newline_ok(self):
        head = "---\nname: demo\ndescription: Demo skill.\n---\n"
        n = 500 - head.count("\n")
        text = head + "line\n" * n
        self.assertEqual(text.count("\n"), 500)
        d = make_skill(self.root, raw=text.encode())
        self.assertNotIn("SK011", codes(sk.check_skill(d)))
        d = make_skill(self.root, raw=(text + "one more\n").encode())
        self.assertIn("SK011", codes(sk.check_skill(d)))

    def test_M16_single_ampersand_separates_commands(self):
        d = make_skill(self.root, fm_extra="allowed-tools: Bash(git status *)\n",
                       body_text="Now: !`git status & rm -rf x`\n")
        self.assertIn("SK010", codes(sk.check_skill(d)))

    def test_M16_quoted_separators_are_not_split(self):
        d = make_skill(self.root, fm_extra="allowed-tools: Bash(git log *)\n",
                       body_text='Now: !`git log --grep="a;b|c&d"`\n')
        self.assertNotIn("SK010", codes(sk.check_skill(d)))

    def test_M16_double_ampersand_and_pipes_still_split(self):
        d = make_skill(self.root, fm_extra="allowed-tools: Bash(git status *)\n",
                       body_text="Now: !`git status && ls || true | cat`\n")
        msgs = [i.msg for i in sk.check_skill(d) if i.code == "SK010"]
        self.assertEqual(len(msgs), 3, msgs)

    def test_LOW3_non_utf8_skill_reports_issue(self):
        d = make_skill(self.root, raw=b"---\nname: demo\ndescription: caf\xe9\n---\nx\n")
        try:
            issues = sk.check_skill(d)
        except UnicodeDecodeError:
            self.fail("UnicodeDecodeError escaped check_skill")
        self.assertIn("SK001", codes(issues, "error"))


# ----------------------------------------------------------------- workdir

class WorkdirFindings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "WORKDIR", ".sessions"))

    def tearDown(self):
        self.tmp.cleanup()

    def test_LOW4_current_rejects_dot_names(self):
        for bad in (".", "..", ".sessions"):
            with open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w") as f:
                f.write(bad + "\n")
            self.assertIsNone(wd.current_work(self.root), bad)

    def test_LOW4_create_work_rejects_impossible_date(self):
        for day in ("2026-13-45", "2026-02-30", "2026-00-10"):
            with self.assertRaises(ValueError, msg=day):
                wd.create_work(self.root, "slug", "T", date=day)
        self.assertEqual(wd.create_work(self.root, "slug", "T", date="2026-02-28"), "2026-02-28-slug")

    def test_LOW4_multiline_title_rejected(self):
        for title in ("a\n## Injected", "a\rb", "a b"):
            with self.assertRaises(ValueError, msg=repr(title)):
                wd.create_work(self.root, "slug", title)

    def test_LOW4_path_rejects_traversal(self):
        for work in ("../../etc", "..", ".hidden", "a/b", ""):
            with self.assertRaises(ValueError, msg=work):
                wd.path(self.root, work, "state")
        self.assertTrue(wd.path(self.root, "2026-01-01-ok", "state").endswith("STATE.md"))


# --------------------------------------------------------------- brieflint

def brief(done_items, extra="", obj="Ship the parser module with tests."):
    return ("## OBJECTIVE\n%s\n\n## CONTEXT\nThe parser feeds every plugin, so it must stay dependency free and fast.\n\n"
            "## DONE-WHEN\n%s\n%s" % (obj, "\n".join("- [ ] " + i for i in done_items), extra))


class BriefFindings(unittest.TestCase):
    def test_M1_vague_items_with_incidental_tokens_error(self):
        vague = [
            "output is correct and/or reasonable",
            "`parse` works correctly",
            "git history looks good",
            "users can exit and everything works properly",
            "results look good, e.g. approx 3.5 returns sensible output",
            "`<command>` exits 0",
        ]
        for item in vague:
            issues = bl.lint(brief([item, "Report evidence"]), "plan")
            self.assertIn("L4", codes(issues, "error"), item)

    def test_M1_vague_items_next_to_a_checkable_one_hit_L5(self):
        for item in ("output is correct and/or reasonable", "`parse` works correctly", "git history looks good",
                     "users can exit and everything works properly",
                     "results look good, e.g. approx 3.5 returns sensible output"):
            issues = bl.lint(brief(["`python3 -m unittest` exits 0", item, "Report evidence"]), "plan")
            self.assertIn("L5", codes(issues, "error"), item)

    def test_M1_new_vague_words(self):
        for item in ("no regressions", "acceptable", "robust", "handles edge cases", "sensible", "correct"):
            issues = bl.lint(brief(["`python3 -m unittest` exits 0", item, "Report evidence"]), "plan")
            self.assertIn("L5", codes(issues, "error"), item)

    def test_M1_concrete_items_still_pass(self):
        items = ["`python3 -m unittest` exits 0", "file `src/parser.py` exists", "`git status` prints nothing",
                 "src/parser.py exists", "Report evidence: paste the output"]
        self.assertEqual(codes(bl.lint(brief(items), "plan"), "error"), [])

    def test_M2_empty_or_list_type_is_L10_not_crash(self):
        for ty in ("type:", "type: [AFK]", "type: ''"):
            text = "---\nid: S1\n%s\n---\n" % ty + brief(["`x y` exits 0", "Report evidence"])
            try:
                issues = bl.lint(text, "slice")
            except AttributeError as exc:
                self.fail("crash for %r: %s" % (ty, exc))
            self.assertIn("L10", codes(issues, "error"), ty)

    def test_M3_checkbox_in_code_fence_is_not_an_item(self):
        text = brief([], extra="```\n- [ ] `python3 -m unittest` exits 0\n```\n")
        self.assertIn("L4", codes(bl.lint(text, "plan"), "error"))

    def test_M3_unknown_heading_ends_done_when(self):
        text = brief(["`python3 -m unittest` exits 0", "Report evidence"], extra="\n## Notes\n- [ ] works properly\n")
        self.assertNotIn("L5", codes(bl.lint(text, "plan")))

    def test_M4_understand_the_plugin_system_warns_L6(self):
        text = brief(["`x y` exits 0", "Report evidence"], obj="Understand how the plugin system works.")
        self.assertIn("L6", codes(bl.lint(text, "plan")))

    def test_M4_vague_verb_with_real_deliverable_ok(self):
        text = brief(["`x y` exits 0", "Report evidence"], obj="Investigate the cache and write a summary of findings.")
        self.assertNotIn("L6", codes(bl.lint(text, "plan")))

    def _slice(self, fm_blocked, section=None):
        text = "---\nid: S5\ntype: AFK\n%s---\n" % fm_blocked + brief(["`x y` exits 0", "Report evidence"])
        if section is not None:
            text += "\n## BLOCKED-BY\n%s\n" % section
        return text

    def test_M5_scalar_and_prose_blocked_by(self):
        known = {"S1", "S3", "S5"}
        text = self._slice("blocked-by: S1, S3\n")
        self.assertEqual(codes(bl.lint(text, "slice", known_ids=known), "error"), [])
        text = self._slice("", "None, standalone slice.")
        self.assertEqual(codes(bl.lint(text, "slice", known_ids=known), "error"), [])
        text = self._slice("blocked-by: S1, S9\n")
        msgs = [i.msg for i in bl.lint(text, "slice", known_ids=known) if i.code == "L10"]
        self.assertEqual(len(msgs), 1, msgs)
        self.assertIn("S9", msgs[0])

    def test_LOW2_bad_tiers_and_missing_file_exit_2(self):
        script = os.path.join(REPO, "shared", "brieflint.py")
        with tempfile.TemporaryDirectory() as d:
            good = os.path.join(d, "b.md")
            with open(good, "w") as f:
                f.write(brief(["`x y` exits 0", "Report evidence"]))
            bad = os.path.join(d, "t.json")
            with open(bad, "w") as f:
                f.write("{not json")
            for args in (["--tiers", bad, good], ["--tiers", os.path.join(d, "nope.json"), good],
                         [os.path.join(d, "missing.md")]):
                r = subprocess.run([sys.executable, "-I", script] + args, capture_output=True, text=True)
                self.assertEqual(r.returncode, 2, (args, r.stdout, r.stderr))
                self.assertNotIn("Traceback", r.stderr)

    def test_LOW2_non_dict_tier_is_issue_not_crash(self):
        text = brief(["`x y` exits 0", "Report evidence"], extra="\n## MODEL\nbuilder / sonnet-medium\n")
        try:
            issues = bl.lint(text, "plan", tiers={"builder": "sonnet"})
        except AttributeError as exc:
            self.fail("crash: %s" % exc)
        self.assertIn("L8", codes(issues, "error"))

    def test_LOW2_empty_model_section_is_error(self):
        text = brief(["`x y` exits 0", "Report evidence"], extra="\n## MODEL\n\n")
        self.assertIn("L8", codes(bl.lint(text, "plan"), "error"))


# -------------------------------------------------------------------- sync

class SyncFindings(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = self.tmp.name
        os.makedirs(os.path.join(self.root, "shared"))
        self.lib = os.path.join(self.root, "plugins", "p", "lib")
        os.makedirs(self.lib)
        self.vendor = os.path.join(self.lib, "_vendor")

    def tearDown(self):
        self.tmp.cleanup()

    def shared(self, name, text):
        with open(os.path.join(self.root, "shared", name + ".py"), "w") as f:
            f.write(text)

    def manifest(self, mods):
        with open(os.path.join(self.lib, "vendor.json"), "w") as f:
            json.dump({"modules": mods}, f)

    def run_sync(self, *args):
        return subprocess.run([sys.executable, "-I", SYNC, "--root", self.root] + list(args),
                              capture_output=True, text=True)

    def test_M18_alias_and_parenthesised_imports(self):
        self.shared("a", "from . import (b, c)\nfrom . import d as dd\n")
        for m in "bcd":
            self.shared(m, "X = 1\n")
        self.manifest(["a"])
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(sorted(os.listdir(self.vendor)), ["__init__.py", "a.py", "b.py", "c.py", "d.py"])

    def test_M18_alias_name_is_not_queued(self):
        self.shared("a", "from . import b as fm\n")
        self.shared("b", "X = 1\n")
        self.manifest(["a"])
        r = self.run_sync()
        self.assertEqual(r.returncode, 0, r.stderr)   # old code looked for shared/fm.py and failed
        self.assertNotIn("fm.py", os.listdir(self.vendor))

    def test_M19_stray_directory_is_cleaned_and_check_goes_green(self):
        self.shared("a", "X = 1\n")
        self.manifest(["a"])
        self.run_sync()
        os.makedirs(os.path.join(self.vendor, "stray_dir"))
        open(os.path.join(self.vendor, "stray_dir", "f.txt"), "w").close()
        open(os.path.join(self.vendor, ".DS_Store"), "w").close()
        os.makedirs(os.path.join(self.vendor, "__pycache__"))
        self.assertEqual(self.run_sync("--check").returncode, 1)
        self.assertTrue(os.path.isdir(os.path.join(self.vendor, "stray_dir")))   # check changes nothing
        self.assertEqual(self.run_sync().returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.vendor, "stray_dir")))
        self.assertFalse(os.path.exists(os.path.join(self.vendor, ".DS_Store")))
        self.assertEqual(self.run_sync("--check").returncode, 0)

    def test_LOW5_unknown_plugin_is_error(self):
        self.shared("a", "X = 1\n")
        self.manifest(["a"])
        for extra in ([], ["--check"]):
            r = self.run_sync("--plugin", "nope", *extra)
            self.assertEqual(r.returncode, 2, (r.stdout, r.stderr))
            self.assertNotIn("ok", r.stdout)

    def test_LOW5_path_traversal_module_name_is_error(self):
        self.shared("a", "X = 1\n")
        os.makedirs(os.path.join(self.root, "evil"))
        with open(os.path.join(self.root, "evil.py"), "w") as f:
            f.write("X = 2\n")
        self.manifest(["../evil"])
        r = self.run_sync()
        self.assertNotEqual(r.returncode, 0)
        self.assertFalse(os.path.exists(os.path.join(self.vendor, "evil.py")))
        self.assertFalse(os.path.exists(os.path.join(self.lib, "evil.py")))


# ------------------------------------------------------------------- pyrun

class PyrunFindings(unittest.TestCase):
    def test_M17_on_missing_ask_prints_ask_json(self):
        env = {"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent", "PYRUN_ON_MISSING": "ask"}
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0)
        out = json.loads(r.stdout)["hookSpecificOutput"]
        self.assertEqual(out["hookEventName"], "PreToolUse")
        self.assertEqual(out["permissionDecision"], "ask")
        self.assertIn("Python 3.9+ not found", out["permissionDecisionReason"])

    def test_M17_default_still_silent_exit_zero(self):
        r = subprocess.run(["/bin/sh", PYRUN, "-c", "1"], capture_output=True, text=True,
                           env={"PATH": "/nonexistent", "PYRUN_SYSTEM_DIRS": "/nonexistent"})
        self.assertEqual((r.returncode, r.stdout), (0, ""))


if __name__ == "__main__":
    unittest.main()
