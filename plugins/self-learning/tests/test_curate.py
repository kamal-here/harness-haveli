"""sl-curate: old lessons are reported, and moved to .archive/ only with --apply; nothing is lost, no link followed."""
from __future__ import annotations

import calendar
import contextlib
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import curate  # noqa: E402
import ledger  # noqa: E402
import promote  # noqa: E402

AGENT = "scout"
RULE = "Grep the tests for a symbol before changing its signature"
OTHER_RULE = "Read a file again before editing it after a long pause"
WHY = "hand-written mocks keep the old shape and break later"
DAY = 86400


def read(path):
    with open(path, "rb") as fh:
        return fh.read()


def write(path, raw):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "wb") as fh:
        fh.write(raw)
    return path


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.project = os.path.join(self.tmp, "zeta-widget")
        os.makedirs(self.project)
        ledger.record(self.data, AGENT, "start", session="s1", run="r1")
        write(os.path.join(self.data, "agents", AGENT, "GOAL.md"), b"---\nmoney_path: false\n---\n")
        self.count = 0

    def add(self, name="grep-first", level="project", rule=RULE, replace=False, path=None):
        """Verify and promote one lesson. -> its bytes"""
        if path is None:
            self.count += 1
            d = {"version": 1, "name": name, "agent": AGENT, "level": level, "rule": rule, "why": WHY, "cites": [1]}
            path = write(os.path.join(self.tmp, "draft%d.json" % self.count), json.dumps(d, indent=2).encode())
        raw = read(path)
        sha = promote.digest(raw)
        reply = write(os.path.join(self.tmp, "reply.json"),
                      json.dumps({"draft": sha, "verdict": "pass", "reason": "general and safe"}).encode())
        promote.verify(self.data, path, reply, project=self.project)
        promote.promote(self.data, path, sha, project=self.project, replace=replace)
        return raw

    def base(self, level="project"):
        if level == "user":
            return os.path.join(self.data, "agents", AGENT)
        return os.path.join(self.project, ".claude", "self-learning", "scout-zeta-widget")

    def learned(self, level="project", name="grep-first"):
        return os.path.join(self.base(level), "learned", name + ".json")

    def archived(self, raw, level="project", name="grep-first"):
        return os.path.join(self.base(level), ".archive", "%s.%s.json" % (name, promote.digest(raw)))

    def run_at(self, days, **kw):
        """curate as it would run `days` after the newest ledger row."""
        newest = max(r["ts"] for r in promote.history(self.data, AGENT))
        now = calendar.timegm(time.strptime(newest, "%Y-%m-%dT%H:%M:%SZ")) + days * DAY
        kw.setdefault("project", self.project)
        kw.setdefault("apply", True)
        return curate.curate(self.data, now=now, **kw)

    def tree(self):
        """Every file and link under the temporary folder: path -> (modified, bytes or link target)."""
        out = {}
        for folder, dirs, files in os.walk(self.tmp):
            for name in dirs + files:
                path = os.path.join(folder, name)
                held = (os.readlink(path) if os.path.islink(path) else None if os.path.isdir(path) else read(path))
                out[path] = (os.lstat(path).st_mtime_ns, held)
        return out

    def age(self, days):
        """Date every ledger row `days` ago."""
        path = os.path.join(self.data, "agents", AGENT, "ledger.jsonl")
        ts = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - days * DAY))
        rows = [dict(json.loads(line), ts=ts) for line in read(path).decode().splitlines()]
        write(path, "".join(json.dumps(r) + "\n" for r in rows).encode())

    def newest_promotion(self):
        return max(r["n"] for r in promote.history(self.data, AGENT) if r["action"] == "promote")

    def states(self, report):
        return {(i["level"], i["name"]): i["state"] for i in report["lessons"]}

    def names(self):
        return [item["name"] for item in promote.approved(self.data, AGENT, project=self.project)]


class Ages(Base):
    def test_young_lesson_is_left_alone(self):
        self.add()
        for days in (0, 13.9):
            report = self.run_at(days)
            self.assertEqual(self.states(report), {("project", "grep-first"): "active"})
        self.assertTrue(os.path.isfile(self.learned()))
        self.assertFalse(os.path.exists(os.path.join(self.base(), ".archive")))

    def test_stale_from_14_days_moves_nothing(self):
        self.add()
        for days in (14, 29.9):
            self.assertEqual(self.states(self.run_at(days)), {("project", "grep-first"): "stale"})
        self.assertTrue(os.path.isfile(self.learned()))
        self.assertEqual(self.names(), ["grep-first"])

    def test_archived_from_30_days_with_the_same_bytes(self):
        raw = self.add()
        user = self.add(name="reread", level="user", rule=OTHER_RULE)
        report = self.run_at(30)
        self.assertEqual(self.states(report), {("project", "grep-first"): "archived",
                                               ("user", "reread"): "archived"})
        self.assertEqual(read(self.archived(raw)), raw)
        self.assertEqual(read(self.archived(user, "user", "reread")), user)
        self.assertFalse(os.path.exists(self.learned()))
        self.assertFalse(os.path.exists(self.learned("user", "reread")))
        self.assertEqual(self.names(), [])
        self.assertEqual(report["problems"], [])

    def test_a_second_run_finds_nothing_left(self):
        raw = self.add()
        self.run_at(30)
        report = self.run_at(60)
        self.assertEqual((report["lessons"], report["problems"]), ([], []))
        self.assertEqual(read(self.archived(raw)), raw)

    def test_a_plain_run_reports_and_changes_no_file(self):
        raw = self.add()
        self.add(name="reread", level="user", rule=OTHER_RULE)
        before = self.tree()
        report = self.run_at(31, apply=False)
        self.assertEqual(self.states(report), {("project", "grep-first"): "due", ("user", "reread"): "due"})
        self.assertIn(self.archived(raw), [item["path"] for item in report["lessons"]])
        self.assertEqual(self.tree(), before)
        curate.curate(self.data, project=self.project, now=time.time() + 400 * DAY)      # the default moves nothing
        self.assertEqual(self.tree(), before)

    def test_money_path_lessons_follow_the_same_rule(self):
        raw = self.add()
        write(os.path.join(self.data, "agents", AGENT, "GOAL.md"), b"---\nmoney_path: true\n---\n")
        self.assertEqual(self.states(self.run_at(30, apply=False)), {("project", "grep-first"): "due"})
        self.assertEqual(self.states(self.run_at(30)), {("project", "grep-first"): "archived"})
        self.assertEqual(read(self.archived(raw)), raw)

    def test_age_counts_from_the_newest_promotion(self):
        self.add()
        self.age(40)
        self.add(rule=OTHER_RULE, replace=True)             # today
        report = curate.curate(self.data, project=self.project, apply=True)
        self.assertEqual(self.states(report), {("project", "grep-first"): "active"})

    def test_age_counts_from_a_newer_rollback(self):
        self.add()
        self.add(rule=OTHER_RULE, replace=True)
        self.age(40)
        promote.rollback(self.data, AGENT, self.newest_promotion(), project=self.project)    # today
        report = curate.curate(self.data, project=self.project, apply=True)
        self.assertEqual(self.states(report), {("project", "grep-first"): "active"})

    def test_other_projects_are_not_touched(self):
        self.add()
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        for project in (other, None):
            report = self.run_at(40, project=project)
            self.assertEqual((report["lessons"], report["elsewhere"]), ([], 1))
        self.assertTrue(os.path.isfile(self.learned()))

    def test_no_data_folder_is_nothing_to_do(self):
        missing = os.path.join(self.tmp, "nowhere")
        self.assertEqual(curate.curate(missing)["lessons"], [])
        self.assertFalse(os.path.exists(missing))


class Pins(Base):
    def test_pinned_lesson_is_never_archived_until_unpinned(self):
        self.add()
        self.add(name="reread", rule=OTHER_RULE)
        curate.pin(self.data, AGENT, "grep-first", project=self.project)
        self.assertEqual(self.states(self.run_at(400)), {("project", "grep-first"): "pinned",
                                                         ("project", "reread"): "archived"})
        self.assertEqual(self.names(), ["grep-first"])
        curate.unpin(self.data, AGENT, "grep-first", project=self.project)
        self.assertEqual(self.states(self.run_at(400)), {("project", "grep-first"): "archived"})

    def test_pin_needs_a_promoted_lesson(self):
        self.add()
        with self.assertRaises(ValueError):
            curate.pin(self.data, AGENT, "no-such", project=self.project)
        with self.assertRaises(ValueError):
            curate.pin(self.data, "nobody", "grep-first", project=self.project)
        self.assertFalse(os.path.exists(os.path.join(self.data, "agents", "nobody")))

    def test_unreadable_pins_stop_the_agent(self):
        self.add()
        for bad in (b"not json", b'{"v":1,"pinned":"grep-first"}'):
            write(os.path.join(self.data, "agents", AGENT, "pins.json"), bad)
            report = self.run_at(40)
            self.assertEqual(report["lessons"], [])
            self.assertEqual(len(report["problems"]), 1)
            self.assertTrue(os.path.isfile(self.learned()))


class Safety(Base):
    def test_changed_file_is_left_in_place(self):
        self.add()
        write(self.learned(), b"edited by hand")
        report = self.run_at(40)
        self.assertEqual(report["lessons"], [])
        self.assertEqual(len(report["problems"]), 1)
        self.assertEqual(read(self.learned()), b"edited by hand")

    def test_unknown_file_is_left_in_place(self):
        self.add()
        stray = write(os.path.join(self.base(), "learned", "stray.json"), b"{}")
        self.run_at(40)
        self.assertEqual(read(stray), b"{}")

    def test_linked_lesson_is_not_followed(self):
        raw = self.add()
        target = write(os.path.join(self.tmp, "outside.json"), raw)
        os.remove(self.learned())
        os.symlink(target, self.learned())
        report = self.run_at(40)
        self.assertEqual(len(report["problems"]), 1)
        self.assertTrue(os.path.islink(self.learned()))
        self.assertEqual(read(target), raw)

    def test_linked_archive_folder_is_not_followed(self):
        self.add()
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        os.symlink(outside, os.path.join(self.base(), ".archive"))
        report = self.run_at(40)
        self.assertEqual(len(report["problems"]), 1)
        self.assertEqual(os.listdir(outside), [])
        self.assertTrue(os.path.isfile(self.learned()))

    def test_an_archive_file_is_never_overwritten(self):
        raw = self.add()
        write(self.archived(raw), b"something else")
        report = self.run_at(40)
        self.assertEqual(len(report["problems"]), 1)
        self.assertEqual(read(self.archived(raw)), b"something else")
        self.assertEqual(read(self.learned()), raw)

    def test_a_failed_copy_leaves_the_lesson_in_learned(self):
        raw = self.add()
        for how in (mock.Mock(side_effect=OSError("disk full")), mock.Mock()):      # raises, or writes nothing
            with mock.patch.object(curate.safefs, "write_text_atomic", how):
                report = self.run_at(40)
            how.assert_called_once()
            self.assertEqual((report["lessons"], len(report["problems"])), ([], 1))
            self.assertEqual(read(self.learned()), raw)

    def test_a_run_cut_before_the_removal_is_finished_by_the_next(self):
        raw = self.add()
        with mock.patch.object(curate.safefs, "remove_file", side_effect=OSError("cut")):
            report = self.run_at(40)
        self.assertEqual((report["lessons"], len(report["problems"])), ([], 1))
        self.assertEqual((read(self.learned()), read(self.archived(raw))), (raw, raw))
        self.assertEqual(self.states(self.run_at(40)), {("project", "grep-first"): "archived"})
        self.assertFalse(os.path.exists(self.learned()))
        self.assertEqual(read(self.archived(raw)), raw)

    def test_broken_ledger_moves_nothing(self):
        self.add()
        with open(os.path.join(self.data, "agents", AGENT, "ledger.jsonl"), "ab") as fh:
            fh.write(b"{cut")
        report = curate.curate(self.data, project=self.project, now=time.time() + 400 * DAY)
        self.assertEqual(len(report["problems"]), 1)
        self.assertTrue(os.path.isfile(self.learned()))


class AfterArchive(Base):
    def test_promoting_the_archived_copy_again_restores_it(self):
        raw = self.add()
        self.run_at(30)
        self.add(path=self.archived(raw), replace=True)
        self.assertEqual(self.names(), ["grep-first"])
        self.assertEqual(read(self.archived(raw)), raw)
        self.assertEqual(self.states(self.run_at(1)), {("project", "grep-first"): "active"})
        self.run_at(30)                                     # the same bytes again: the copy is already there
        self.assertFalse(os.path.exists(self.learned()))
        self.assertEqual(read(self.archived(raw)), raw)

    def test_restoring_a_user_lesson_needs_the_project_folder(self):
        raw = self.add(name="reread", level="user", rule=OTHER_RULE)
        self.run_at(30)
        path = self.archived(raw, "user", "reread")
        with self.assertRaisesRegex(promote.PromoteError, "--project"):
            promote.promote(self.data, path, promote.digest(raw), replace=True)
        promote.promote(self.data, path, promote.digest(raw), project=self.project, replace=True)
        self.assertEqual(self.names(), ["reread"])

    def test_rollback_of_a_replacement_is_refused(self):
        self.add()
        second = self.add(rule=OTHER_RULE, replace=True)
        newest = max(r["n"] for r in promote.history(self.data, AGENT) if r["action"] == "promote")
        self.run_at(30)
        with self.assertRaises(promote.PromoteError):
            promote.rollback(self.data, AGENT, newest, project=self.project)
        self.assertEqual(read(self.archived(second)), second)

    def test_rollback_of_a_first_promotion_does_not_bring_it_back(self):
        raw = self.add()
        first = max(r["n"] for r in promote.history(self.data, AGENT) if r["action"] == "promote")
        self.run_at(30)
        promote.rollback(self.data, AGENT, first, project=self.project)      # sl-promote accepts this one
        self.assertFalse(os.path.exists(self.learned()))
        self.assertEqual(read(self.archived(raw)), raw)


class Cli(Base):
    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = curate.main(list(argv) + ["--data", self.data, "--project", self.project])
        return code, out.getvalue(), err.getvalue()

    def test_output_says_what_archiving_costs(self):
        raw = self.add()
        self.age(31)
        code, out, _ = self.run_main("--apply")
        self.assertEqual(code, 0)
        self.assertIn("archived", out)
        self.assertIn("grep-first", out)
        self.assertIn("31 days", out)
        self.assertIn(self.archived(raw), out)
        self.assertIn("rollback", out)
        self.assertIn("--replace", out)
        self.assertIn("--data", out)
        self.assertIn("a user-level lesson needs --project too", out)
        self.assertIn("nothing was deleted", out)

    def test_plain_run_says_nothing_moved(self):
        self.add()
        self.age(31)
        before = self.tree()
        code, out, _ = self.run_main()
        self.assertEqual(code, 0)
        self.assertIn("due for archive", out)
        self.assertIn("nothing was moved", out)
        self.assertIn("--apply", out)
        self.assertNotIn("files were moved", out)
        self.assertEqual(self.tree(), before)

    def test_pin_and_unpin(self):
        self.add()
        self.age(31)
        self.assertEqual(self.run_main("pin", "grep-first", "--agent", AGENT)[0], 0)
        self.assertIn("pinned", self.run_main("--apply")[1])
        self.assertTrue(os.path.isfile(self.learned()))
        self.assertEqual(self.run_main("unpin", "grep-first", "--agent", AGENT)[0], 0)
        self.assertIn("due for archive", self.run_main()[1])
        self.assertTrue(os.path.isfile(self.learned()))
        self.assertIn("archived", self.run_main("--apply")[1])
        self.assertFalse(os.path.exists(self.learned()))

    def test_a_problem_exits_2(self):
        self.add()
        write(self.learned(), b"edited by hand")
        code, _, err = self.run_main()
        self.assertEqual(code, 2)
        self.assertIn("grep-first", err)

    def test_wrapper_help(self):
        done = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "sl-curate"), "--help"], capture_output=True,
                              text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("sl-curate", done.stdout)


if __name__ == "__main__":
    unittest.main()
