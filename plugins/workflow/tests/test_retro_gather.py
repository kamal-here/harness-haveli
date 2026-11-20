"""wf-retro gather: exact JSON for a scratch repo, repeated findings, week edges, finished slices, gate fails,
multi-round runs, blockers and the promise that no prompt text is stored."""
import json
import os
import tempfile
import unittest

from _retro_helpers import NOW, PROMPT, WORK, commit, git, make_repo, wf_retro, write

import wf_retro as r  # noqa: E402  (lib/ is on sys.path through _helpers)


def gather(root, *args, env=None):
    rc, out, err = wf_retro("gather", "--root", root, "--now", NOW, "--json", *args, env=env)
    if rc != 0:
        raise AssertionError("wf-retro exited %d: %s" % (rc, out + err))
    return json.loads(out), out


def short(sha):
    return sha[:12]


class WeekTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.root, cls.sha = make_repo()
        cls.data, cls.raw = gather(cls.root, "--scope", "week")

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_exact_json(self):
        s = self.sha
        expected = {
            "version": 1,
            "work": "2026-11-18-demo",
            "range": {"scope": "week", "since": "2026-11-14T00:00:00Z", "until": "2026-11-21T00:00:00Z",
                      "branch": None, "base": "main"},
            "commits": [
                {"sha": short(s["c1"]), "ts": "2026-11-14T00:00:00Z", "subject": "feat: first of the week"},
                {"sha": short(s["tz_in"]), "ts": "2026-11-14T01:00:00Z", "subject": "feat: tz in"},
                {"sha": short(s["c2"]), "ts": "2026-11-20T23:59:59Z", "subject": "feat: last second"},
            ],
            "slices": {
                "finished": [
                    {"id": "A1", "title": "Slice A1", "status": "done", "branch": "feat/t/a1",
                     "finished_at": "2026-11-14T00:00:00Z", "source": "branch-tip", "closable": True},
                    {"id": "A3", "title": "Slice A3", "status": "merge-ready", "branch": "feat/t/a3",
                     "finished_at": "2026-11-16T09:00:00Z", "source": "branch-tip", "closable": False},
                ],
                "active": [{"id": "A4", "title": "Slice A4", "status": "in-progress"}],
            },
            "multi_round": [
                {"slice": "A1", "rounds": 2, "agents": ["builder", "builder", "builder"], "final_status": "done"},
                {"slice": "A3", "rounds": 3, "agents": ["builder", "builder", "builder", "builder", "specialist", "specialist"],
                 "final_status": "merge-ready"},
            ],
            "gate_fails": [
                {"slice": "A1", "fail_events": 1, "verdict": "fail",
                 "failed_items": [{"n": 1, "text": "`make x` exits 0"}]},
            ],
            "review_findings": {
                "by_slice": {
                    "A1": ["Missing test for the empty-input case.", "`foo.py` leaks a handle after 3 retries",
                           "Rename the helper", "missing TEST for the empty input case"],
                    "A3": ["Missing test for the empty-input case!", "Only A3 has this other finding in its text"],
                    "A4": ["Missing test, for the empty input case"],
                },
                "repeated": [{"finding": "Missing test for the empty-input case.", "slices": ["A1", "A3", "A4"]}],
            },
            "blockers": [{"id": "000000b1", "ts": "2026-11-15T10:00:00.000Z", "text": "A9 blocked: tests hang", "source": "wf-run"}],
            "notes": ["A7: finished, but no branch tip or run record dates it; left out"],
        }
        self.assertEqual(self.data, expected)

    def test_output_is_deterministic_and_sorted(self):
        _, raw = gather(self.root, "--scope", "week")
        self.assertEqual(raw, self.raw)
        self.assertEqual(self.raw, json.dumps(self.data, indent=2, sort_keys=True, ensure_ascii=False) + "\n")

    def test_no_prompt_text_is_stored(self):
        self.assertNotIn("ZZPROMPTZZ", self.raw)
        self.assertNotIn(PROMPT, self.raw)

    def test_edges_since_inclusive_until_exclusive(self):
        subjects = [c["subject"] for c in self.data["commits"]]
        self.assertIn("feat: first of the week", subjects)      # exactly since
        self.assertIn("feat: last second", subjects)            # one second before until
        self.assertNotIn("feat: next week", subjects)           # exactly until
        self.assertNotIn("chore: before the week", subjects)    # one second before since

    def test_time_zones_use_the_instant_not_the_local_clock(self):
        subjects = [c["subject"] for c in self.data["commits"]]
        self.assertIn("feat: tz in", subjects)        # 20:00 at -05:00 is 01:00Z on the 14th
        self.assertNotIn("feat: tz out", subjects)    # 01:00 at +02:00 is 23:00Z on the 13th
        self.assertNotIn("feat: tz out late", subjects)

    def test_the_machine_time_zone_changes_nothing(self):
        for tz in ("Pacific/Auckland", "America/Los_Angeles"):
            _, raw = gather(self.root, "--scope", "week", env={"TZ": tz})
            self.assertEqual(raw, self.raw)

    def test_finished_slices_are_those_dated_inside_the_range(self):
        ids = [x["id"] for x in self.data["slices"]["finished"]]
        self.assertEqual(ids, ["A1", "A3"])   # A2 finished before, A6 after, A7 cannot be dated, A5 never started

    def test_only_done_slices_are_closable(self):
        by = {x["id"]: x["closable"] for x in self.data["slices"]["finished"]}
        self.assertEqual(by, {"A1": True, "A3": False})

    def test_repeated_finding_needs_two_slices_not_two_files(self):
        rep = self.data["review_findings"]["repeated"]
        self.assertEqual(len(rep), 1)
        self.assertEqual(rep[0]["slices"], ["A1", "A3", "A4"])

    def test_resolved_blockers_are_dropped(self):
        self.assertEqual([b["id"] for b in self.data["blockers"]], ["000000b1"])


class ScopeTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.tmp, cls.root, cls.sha = make_repo()

    @classmethod
    def tearDownClass(cls):
        cls.tmp.cleanup()

    def test_pr_scope_uses_the_branch_range_and_its_slice_only(self):
        d, _ = gather(self.root, "--scope", "pr", "--branch", "feat/t/a3")
        self.assertEqual(d["range"], {"scope": "pr", "since": None, "until": None, "branch": "feat/t/a3", "base": "main"})
        self.assertEqual(d["commits"], [{"sha": short(self.sha["a3"]), "ts": "2026-11-16T09:00:00Z", "subject": "feat: a3 work"}])
        self.assertEqual([x["id"] for x in d["slices"]["finished"]], ["A3"])
        self.assertEqual(d["slices"]["active"], [])
        self.assertEqual([m["slice"] for m in d["multi_round"]], ["A3"])
        self.assertEqual(d["gate_fails"], [])
        self.assertEqual(d["review_findings"]["repeated"], [])

    def test_pr_needs_a_branch_that_exists(self):
        rc, _, _ = wf_retro("gather", "--root", self.root, "--scope", "pr", "--json")
        self.assertEqual(rc, 2)
        rc, _, err = wf_retro("gather", "--root", self.root, "--scope", "pr", "--branch", "nope", "--json")
        self.assertEqual(rc, 2)
        self.assertIn("nope", err)

    def test_session_scope_is_the_last_24_hours_unless_since_is_given(self):
        d, _ = gather(self.root, "--scope", "session")
        self.assertEqual(d["range"]["since"], "2026-11-19T12:00:00Z")
        self.assertEqual(d["range"]["until"], NOW)
        self.assertEqual(d["commits"], [])
        d, _ = gather(self.root, "--scope", "session", "--since", "2026-11-14T00:00:00Z")
        self.assertEqual(d["range"]["since"], "2026-11-14T00:00:00Z")
        self.assertEqual(len(d["commits"]), 2)   # until is now, so the last-second commit is not in yet

    def test_since_and_until_accept_a_date_or_an_offset_time(self):
        d, _ = gather(self.root, "--scope", "week", "--since", "2026-11-13", "--until", "2026-11-14T03:00:00+02:00")
        self.assertEqual(d["range"]["since"], "2026-11-13T00:00:00Z")
        self.assertEqual(d["range"]["until"], "2026-11-14T01:00:00Z")
        self.assertEqual([c["subject"] for c in d["commits"]],
                         ["feat: tz out", "chore: before the week", "feat: first of the week"])

    def test_bad_dates_are_a_usage_error(self):
        rc, _, _ = wf_retro("gather", "--root", self.root, "--scope", "week", "--since", "yesterday", "--json")
        self.assertEqual(rc, 2)
        rc, _, _ = wf_retro("gather", "--root", self.root, "--scope", "week", "--since", "2026-11-20", "--until", "2026-11-19", "--json")
        self.assertEqual(rc, 2)

    def test_a_repo_without_a_work_folder_still_gathers(self):
        with tempfile.TemporaryDirectory() as t:
            git(t, "init", "-q", "-b", "main")
            git(t, "commit", "--allow-empty", "-m", "x: y", date="2026-11-18T00:00:00Z")
            d, _ = gather(t, "--scope", "week")
            self.assertIsNone(d["work"])
            self.assertEqual(len(d["commits"]), 1)
            self.assertEqual(d["slices"], {"finished": [], "active": []})
            self.assertEqual(d["blockers"], [])


class RobustnessTests(unittest.TestCase):
    """Texts that leave the tool must be redacted, and odd input must not crash it."""

    def setUp(self):
        self.tmp, self.root, self.sha = make_repo()
        self.work = os.path.join(self.root, "WORKDIR", WORK)
        self.key = "ghp_" + "a" * 36   # built at run time so no scanner sees a literal key
        self.addCleanup(self.tmp.cleanup)

    def test_a_secret_in_a_commit_subject_a_title_or_a_gate_item_is_redacted(self):
        commit(self.root, "fix: drop " + self.key, "2026-11-18T00:00:00Z")
        write(os.path.join(self.work, "reports", "gate", "A1.json"), json.dumps({"slice": "A1", "verdict": "fail", "items": [
            {"n": 1, "text": "`echo %s` exits 0" % self.key, "status": "fail"}]}))
        path = os.path.join(self.work, "WORK-PLAN", "slices", "01-a1.md")
        with open(path, encoding="utf-8") as fh:
            text = fh.read()
        write(path, text.replace("title: Slice A1", "title: Slice " + self.key))
        _, raw = gather(self.root, "--scope", "week")
        self.assertNotIn(self.key, raw)
        self.assertIn("[redacted: looks like a secret]", raw)

    def test_an_extreme_date_is_a_usage_error_not_a_traceback(self):
        for args in (["--since", "0001-01-01T00:00:00+05:00"], ["--now", "9999-12-31T23:59:59Z"]):
            rc, _, err = wf_retro("gather", "--root", self.root, "--scope", "week", "--json", *args)
            self.assertEqual(rc, 2, err)
            self.assertNotIn("Traceback", err)

    def test_odd_fields_in_a_run_or_gate_record_are_cut_down(self):
        write(os.path.join(self.work, "reports", "run", "A3.json"), json.dumps({"events": [
            {"round": 1, "agent": "x" * 500, "gate": "pass", "review": None, "action": "dispatch-same", "tier": "builder"}]}))
        write(os.path.join(self.work, "reports", "gate", "A3.json"), json.dumps({"verdict": "fail", "items": [
            {"n": {"prompt": PROMPT}, "text": "t", "status": "fail"}]}))
        d, raw = gather(self.root, "--scope", "week")
        multi = {m["slice"]: m for m in d["multi_round"]}
        self.assertLessEqual(len(multi["A3"]["agents"][0]), 80)
        self.assertEqual([g for g in d["gate_fails"] if g["slice"] == "A3"][0]["failed_items"], [{"n": None, "text": "t"}])
        self.assertNotIn("ZZPROMPTZZ", raw.replace("Slice A1", ""))  # the dict in `n` is not copied

    def test_a_file_too_big_to_read_is_named_in_the_notes(self):
        write(os.path.join(self.work, "state-log.jsonl"), "x" * (17 * 1024 * 1024))
        write(os.path.join(self.work, "reports", "review", "A4-2.md"), "- " + "y" * (2 * 1024 * 1024) + "\n")
        d, _ = gather(self.root, "--scope", "week")
        self.assertEqual(d["blockers"], [])
        notes = " ".join(d["notes"])
        self.assertIn("state-log.jsonl", notes)
        self.assertIn("A4-2.md", notes)


class ThresholdTests(unittest.TestCase):
    def test_a_finding_on_exactly_two_slices_is_repeated(self):
        tmp, root, _ = make_repo()
        try:
            rv = os.path.join(root, "WORKDIR", WORK, "reports", "review")
            write(os.path.join(rv, "A1-3.md"), "- The config loader ignores the trailing newline\n")
            write(os.path.join(rv, "A3-2.md"), "- The config loader ignores the trailing newline.\n")
            d, _ = gather(root, "--scope", "week")
            rep = {tuple(x["slices"]) for x in d["review_findings"]["repeated"]}
            self.assertIn(("A1", "A3"), rep)
        finally:
            tmp.cleanup()


class UnitTests(unittest.TestCase):
    def test_finding_key_ignores_case_punctuation_and_hashes(self):
        k = r.finding_key
        self.assertEqual(k("Fixed: Missing test (abc1234def)."), k("missing TEST!"))
        self.assertNotEqual(k("missing test"), k("missing tests for foo"))

    def test_findings_skip_short_lines_and_the_status_line(self):
        text = "Intro line that is not a bullet\n- Short\n- A real finding about the parser\nDONE\n"
        self.assertEqual(r.findings_of(text), ["A real finding about the parser"])

    def test_a_secret_in_a_finding_is_redacted(self):
        out = r.findings_of("- token ghp_" + "a" * 36 + " is in the log output\n")
        self.assertEqual(out, ["[redacted: looks like a secret]"])

    def test_long_findings_are_cut(self):
        out = r.findings_of("- " + "word " * 100 + "\n")
        self.assertLessEqual(len(out[0]), 240)


if __name__ == "__main__":
    unittest.main()
