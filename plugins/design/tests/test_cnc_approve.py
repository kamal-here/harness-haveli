"""DV5: design-cnc-approve writes an approval record only when a person types the file's SHA-256 at a terminal."""
import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
sys.path.insert(0, os.path.join(PLUGIN, "hooks"))

import cnc_approve  # noqa: E402
import gcode_check  # noqa: E402
import gcode_hook  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-cnc-approve")
LIB_FILE = os.path.join(PLUGIN, "lib", "cnc_approve.py")

GOOD = b"""(a small part)
G21 ; millimetres
G90 G17 G94 G40 G49 G54
T1
M3 S10000
M8
G4 P2
G0 Z5
G0 X10 Y10
G1 Z-1 F100
X20 F300
G2 X30 Y20 I10 J0
G3 X20 Y10 R10
G0 Z5
M9
M5
M30
"""
BAD = GOOD.replace(b"G1 Z-1 F100", b"G1 Z-1 F100\nG1 X999")  # leaves the bounds
BOUNDS = {"bounds_mm": {"x": [0, 300], "y": [0, 200], "z": [-20, 10]}}


def sha(data):
    return hashlib.sha256(data).hexdigest()


class Env(unittest.TestCase):
    """A temporary HOME with the user's machine file, a project with a work folder, and a G-code file."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = os.path.realpath(self._tmp.name)
        self.home = os.path.join(base, "home")
        self.project = os.path.join(base, "project")
        self.work = os.path.join(self.project, "WORKDIR", "2026-12-06-test")
        os.makedirs(self.work)
        os.makedirs(os.path.join(self.home, ".config", "value-harness"))
        with open(os.path.join(self.project, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write("2026-12-06-test\n")
        self.records = os.path.join(self.work, "cnc")
        self.config = os.path.join(self.home, ".config", "value-harness", "cnc-machine.json")
        self.set_config(BOUNDS)
        self.nc = os.path.join(self.project, "part.nc")
        self.write(self.nc, GOOD)
        patcher = mock.patch.dict(os.environ, {"HOME": self.home, "CLAUDE_PROJECT_DIR": self.project})
        patcher.start()
        self.addCleanup(patcher.stop)
        for name in ("CNC_APPROVE_SHA256", "SHA256"):
            os.environ.pop(name, None)
        old = os.getcwd()
        os.chdir(self.project)
        self.addCleanup(os.chdir, old)

    def set_config(self, doc):
        with open(self.config, "w") as fh:
            fh.write(doc if isinstance(doc, str) else json.dumps(doc))

    @staticmethod
    def write(path, data):
        with open(path, "wb") as fh:
            fh.write(data)

    def run_main(self, *argv, typed=None, terminal=True):
        """-> (exit code, stdout, stderr, list of prompts shown). `typed` is what the person types."""
        out, err, prompts = io.StringIO(), io.StringIO(), []

        def ask(prompt=""):
            prompts.append(prompt)
            if isinstance(typed, BaseException):
                raise typed
            return typed(self) if callable(typed) else typed

        with mock.patch.object(cnc_approve, "_at_terminal", return_value=terminal), \
                mock.patch("builtins.input", ask), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cnc_approve.main(list(argv))
            except SystemExit as stop:
                code = stop.code
        return code, out.getvalue(), err.getvalue(), prompts

    def approve(self, typed, path=None, *extra, **kw):
        return self.run_main("approve", path or self.nc, *extra, typed=typed, **kw)

    def record_files(self):
        return sorted(os.listdir(self.records)) if os.path.isdir(self.records) else []

    def approved(self):
        code, out, err, _ = self.approve(sha(GOOD))
        self.assertEqual(code, 0, out + err)


class Approve(Env):
    def test_a_typed_hash_writes_one_record_with_the_hash_bounds_and_verdict(self):
        code, out, err, prompts = self.approve(sha(GOOD))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(self.record_files(), [sha(GOOD) + ".json"])
        with open(os.path.join(self.records, sha(GOOD) + ".json")) as fh:
            rec = json.load(fh)
        self.assertEqual(rec["sha256"], sha(GOOD))
        self.assertEqual(rec["file"], "part.nc")
        self.assertEqual(rec["bytes"], len(GOOD))
        self.assertEqual(rec["bounds_mm"], BOUNDS["bounds_mm"])
        self.assertEqual(rec["checker"], {"tool": "design-gcode-check", "verdict": "PASS", "findings": 0})
        self.assertRegex(rec["approved_at"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertIn("typed", rec["signed"])
        self.assertEqual(len(prompts), 1)
        self.assertIn("SHA-256", prompts[0])

    def test_it_shows_the_report_the_hash_and_the_bounds_before_it_asks(self):
        _, out, _, prompts = self.approve(sha(GOOD))
        for needle in (sha(GOOD), "PASS", "X 0 to 300", "Y 0 to 200", "Z -20 to 10", "part.nc", "cnc-machine.json",
                       "text check only"):
            self.assertIn(needle, out)
        self.assertEqual(len(prompts), 1)

    def test_the_hash_must_be_typed_in_full(self):
        for typed in (sha(GOOD)[:8], sha(GOOD)[:63], "", "yes", sha(GOOD) + "0", sha(BAD), None):
            code, out, err, prompts = self.approve(typed)
            self.assertEqual(code, 2, (typed, out, err))
            self.assertEqual(self.record_files(), [], typed)
            self.assertEqual(len(prompts), 1)

    def test_whitespace_and_capitals_around_the_full_hash_are_fine(self):
        code, _, err, _ = self.approve("  %s \n" % sha(GOOD).upper())
        self.assertEqual(code, 0, err)

    def test_end_of_input_or_interrupt_at_the_prompt_writes_nothing(self):
        for stop in (EOFError(), KeyboardInterrupt()):
            code, _, _, _ = self.approve(stop)
            self.assertEqual(code, 2)
            self.assertEqual(self.record_files(), [])

    def test_stdin_and_stdout_must_both_be_a_terminal(self):
        calls = []
        for stdin_tty, stdout_tty in ((False, False), (True, False), (False, True)):
            out, err = io.StringIO(), io.StringIO()
            with mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda v=stdin_tty: v)), \
                    mock.patch.object(sys, "stdout", mock.Mock(isatty=lambda v=stdout_tty: v, write=out.write,
                                                               flush=lambda: None)), \
                    contextlib.redirect_stderr(err), \
                    mock.patch("builtins.input", lambda *a: calls.append(a) or sha(GOOD)):
                code = cnc_approve.main(["approve", self.nc])
            self.assertEqual(code, 2, (stdin_tty, stdout_tty))
            self.assertIn("terminal", err.getvalue())
        self.assertEqual(calls, [])
        self.assertEqual(self.record_files(), [])

    def test_with_stdin_and_stdout_a_terminal_it_asks_and_writes(self):
        # the real terminal test, unmocked, for where the pseudo terminal tests below are skipped
        calls, out = [], io.StringIO()
        with mock.patch.object(sys, "stdin", mock.Mock(isatty=lambda: True)), \
                mock.patch.object(sys, "stdout", mock.Mock(isatty=lambda: True, write=out.write, flush=lambda: None)), \
                contextlib.redirect_stderr(io.StringIO()), \
                mock.patch("builtins.input", lambda *a: calls.append(a) or sha(GOOD)):
            code = cnc_approve.main(["approve", self.nc])
        self.assertEqual(code, 0, out.getvalue())
        self.assertEqual(len(calls), 1)
        self.assertEqual(self.record_files(), [sha(GOOD) + ".json"])

    def test_not_at_a_terminal_it_refuses_before_reading_anything(self):
        code, out, err, prompts = self.approve(sha(GOOD), terminal=False)
        self.assertEqual(code, 2)
        self.assertEqual(prompts, [])
        self.assertEqual(out, "")
        self.assertIn("terminal", err)
        self.assertEqual(self.record_files(), [])

    def test_the_hash_is_never_an_argument_flag_or_environment_value(self):
        for extra in (["--sha256", sha(GOOD)], ["--approve", sha(GOOD)], ["--yes"], [sha(GOOD)]):
            code, _, _, prompts = self.run_main("approve", self.nc, *extra, typed=None)
            self.assertEqual(code, 2, extra)
            self.assertEqual(prompts, [], extra)
        with mock.patch.dict(os.environ, {"CNC_APPROVE_SHA256": sha(GOOD), "SHA256": sha(GOOD), "APPROVE": sha(GOOD)}):
            code, _, _, _ = self.approve("not the hash")
            self.assertEqual(code, 2)
            code, _, _, _ = self.approve(sha(GOOD), terminal=False)
            self.assertEqual(code, 2)
        self.assertEqual(self.record_files(), [])
        with open(LIB_FILE, encoding="utf-8") as fh:
            source = fh.read()
        self.assertEqual(sorted(set(__import__("re").findall(r'environ(?:\.get)?\(?\[?"([A-Z_]+)"', source))),
                         ["CLAUDE_PROJECT_DIR"])

    def test_a_file_the_checker_fails_is_never_approved_or_asked_about(self):
        self.write(self.nc, BAD)
        code, out, _, prompts = self.approve(sha(BAD))
        self.assertEqual(code, 1)
        self.assertEqual(prompts, [])
        self.assertIn("FAIL", out)
        self.assertIn("line 11", out)
        self.assertEqual(self.record_files(), [])

    def test_with_no_bounds_file_nothing_is_approved(self):
        os.remove(self.config)
        code, out, err, prompts = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertEqual(prompts, [])
        self.assertIn("no config file", err)
        self.assertEqual(self.record_files(), [])

    def test_an_invalid_bounds_file_approves_nothing(self):
        cases = ["not json", "{}", json.dumps({"bounds_mm": {"x": [0, 1], "y": [0, 1]}}),
                 json.dumps({"bounds_mm": {"x": [5, 1], "y": [0, 1], "z": [0, 1]}}),
                 json.dumps({"bounds_mm": {"x": [0, 1e30], "y": [0, 1], "z": [0, 1]}}),
                 json.dumps({"bounds_mm": {"x": [0, 1], "y": [0, 1], "z": [0, 1]}, "extra": 1}),
                 '{"bounds_mm": {"x": [0, 9], "x": [0, 9], "y": [0, 9], "z": [0, 9]}}',
                 json.dumps({"bounds_mm": {"x": [0, True], "y": [0, 1], "z": [0, 1]}})]
        for text in cases:
            self.set_config(text)
            code, _, err, prompts = self.approve(sha(GOOD))
            self.assertEqual(code, 2, text)
            self.assertEqual(prompts, [], text)
            self.assertEqual(self.record_files(), [], text)

    def test_bounds_come_only_from_the_users_file_never_from_the_project(self):
        os.remove(self.config)
        planted = os.path.join(self.project, ".config", "value-harness")
        os.makedirs(planted)
        self.write(os.path.join(planted, "cnc-machine.json"), json.dumps(BOUNDS).encode())
        self.write(os.path.join(self.project, "cnc-machine.json"), json.dumps(BOUNDS).encode())
        code, _, _, prompts = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertEqual(prompts, [])

    def test_a_bounds_file_inside_the_project_is_not_trusted(self):
        # HOME pointing into the project
        inside = os.path.join(self.project, "fakehome")
        os.makedirs(os.path.join(inside, ".config", "value-harness"))
        self.write(os.path.join(inside, ".config", "value-harness", "cnc-machine.json"), json.dumps(BOUNDS).encode())
        with mock.patch.dict(os.environ, {"HOME": inside}):
            code, _, err, prompts = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertIn("inside the project", err)
        self.assertEqual(prompts, [])

    def test_a_linked_or_hard_linked_bounds_file_is_refused(self):
        real = os.path.join(self.home, "real.json")
        self.write(real, json.dumps(BOUNDS).encode())
        os.remove(self.config)
        os.symlink(real, self.config)
        self.assertEqual(self.approve(sha(GOOD))[0], 2)
        os.remove(self.config)
        os.link(real, self.config)
        self.assertEqual(self.approve(sha(GOOD))[0], 2)
        self.assertEqual(self.record_files(), [])

    def test_a_symlink_or_hard_link_as_the_program_is_refused(self):
        link = os.path.join(self.project, "link.nc")
        os.symlink(self.nc, link)
        code, _, err, prompts = self.approve(sha(GOOD), link)
        self.assertEqual(code, 2)
        self.assertEqual(prompts, [])
        hard = os.path.join(self.project, "hard.nc")
        os.link(self.nc, hard)
        for path in (hard, self.nc):  # both names now share one inode
            code, _, err, prompts = self.approve(sha(GOOD), path)
            self.assertEqual(code, 2)
            self.assertIn("hard link", err)
        self.assertEqual(self.record_files(), [])

    def test_a_missing_file_a_folder_and_an_oversize_file_are_refused(self):
        for path in (os.path.join(self.project, "none.nc"), self.project):
            self.assertEqual(self.approve(sha(GOOD), path)[0], 2)
        with mock.patch.object(gcode_check, "MAX_BYTES", 10):
            self.assertEqual(self.approve(sha(GOOD))[0], 2)
        self.assertEqual(self.record_files(), [])

    def test_an_existing_record_is_never_replaced(self):
        self.approved()
        path = os.path.join(self.records, sha(GOOD) + ".json")
        with open(path, "rb") as fh:
            before = fh.read()
        code, _, err, prompts = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertIn("already", err)
        self.assertEqual(prompts, [])
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), before)

    def test_a_link_or_other_thing_at_the_record_path_counts_as_existing(self):
        os.makedirs(self.records)
        target = os.path.join(self.project, "elsewhere")
        self.write(target, b"keep")
        os.symlink(target, os.path.join(self.records, sha(GOOD) + ".json"))
        code, _, err, _ = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"keep")

    def test_a_file_that_changes_while_the_person_types_is_not_approved(self):
        def swap(env):
            env.write(env.nc, GOOD + b"(extra)\n")
            return sha(GOOD)
        code, _, err, _ = self.approve(swap)
        self.assertEqual(code, 2)
        self.assertIn("changed", err)
        self.assertEqual(self.record_files(), [])

    def test_a_bounds_file_that_changes_while_the_person_types_is_not_approved(self):
        # wider bounds still pass the checker, so only the bounds comparison can stop this one
        for doc in ({"bounds_mm": {"x": [0, 400], "y": [0, 200], "z": [-20, 10]}},
                    {"bounds_mm": {"x": [0, 5], "y": [0, 5], "z": [-1, 1]}}):
            self.set_config(BOUNDS)

            def swap(env, doc=doc):
                env.set_config(doc)
                return sha(GOOD)
            code, _, err, _ = self.approve(swap)
            self.assertEqual(code, 2, doc)
            self.assertIn("changed", err)
            self.assertEqual(self.record_files(), [], doc)

    def test_a_record_or_link_planted_while_the_person_types_is_never_written_through(self):
        target = os.path.join(self.project, "elsewhere")
        self.write(target, b"keep")
        path = os.path.join(self.records, sha(GOOD) + ".json")

        def plant_link(env):
            os.makedirs(env.records, exist_ok=True)
            os.symlink(target, path)
            return sha(GOOD)
        code, _, err, _ = self.approve(plant_link)
        self.assertEqual(code, 2, err)
        self.assertTrue(os.path.islink(path))
        with open(target, "rb") as fh:
            self.assertEqual(fh.read(), b"keep")
        os.remove(path)

        def plant_file(env):
            env.write(path, b"planted")
            return sha(GOOD)
        code, _, err, _ = self.approve(plant_file)
        self.assertEqual(code, 2, err)
        self.assertIn("never replaced", err)
        with open(path, "rb") as fh:
            self.assertEqual(fh.read(), b"planted")

    def test_the_record_folder_defaults_to_the_active_work_folder(self):
        self.approved()
        self.assertTrue(os.path.isfile(os.path.join(self.work, "cnc", sha(GOOD) + ".json")))

    def test_dir_picks_another_record_folder(self):
        other = os.path.join(os.path.dirname(self.project), "records")
        code, out, err, _ = self.approve(sha(GOOD), None, "--dir", other)
        self.assertEqual(code, 0, err)
        self.assertEqual(os.listdir(other), [sha(GOOD) + ".json"])
        self.assertEqual(self.record_files(), [])

    def test_with_no_active_work_folder_and_no_dir_it_refuses(self):
        os.remove(os.path.join(self.project, "WORKDIR", "CURRENT"))
        code, _, err, _ = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertIn("--dir", err)

    def test_a_work_name_that_leaves_the_work_dir_is_refused(self):
        for name in ("../..", "../x", "/etc", ".hidden", "a/b", ""):
            with open(os.path.join(self.project, "WORKDIR", "CURRENT"), "w") as fh:
                fh.write(name + "\n")
            code, _, err, _ = self.approve(sha(GOOD))
            self.assertEqual(code, 2, name)
        self.assertEqual(self.record_files(), [])
        self.assertFalse(os.path.exists(os.path.join(self.project, "cnc")))

    def test_a_record_folder_that_is_a_link_out_of_the_project_is_refused(self):
        outside = os.path.join(os.path.dirname(self.project), "outside")
        os.makedirs(outside)
        os.symlink(outside, self.records)
        code, _, err, _ = self.approve(sha(GOOD))
        self.assertEqual(code, 2)
        self.assertEqual(os.listdir(outside), [])

    def test_a_path_with_control_characters_is_shown_as_plain_ascii(self):
        path = os.path.join(self.project, "a\x1b[31mb\x07.nc")
        self.write(path, GOOD)
        code, out, err, prompts = self.approve(sha(GOOD), path)
        self.assertEqual(code, 0, err)
        for text in (out, err, *prompts):
            self.assertNotIn("\x1b", text)
            self.assertNotIn("\x07", text)
        with open(os.path.join(self.records, sha(GOOD) + ".json")) as fh:
            self.assertEqual(json.load(fh)["file"], "a\\x1b[31mb\\x07.nc")

    def test_the_file_is_read_once_so_the_hash_is_of_the_bytes_that_were_checked(self):
        real, real_check = cnc_approve.read_program, gcode_check.check
        calls, checked = [], []
        expected = real(self.nc)[1]

        def spy(path):
            calls.append(path)
            return real(path)

        def check_spy(lines, bounds):
            checked.append(list(lines))
            return real_check(lines, bounds)

        def no_second_read(path):
            raise AssertionError("the checker must get the lines of the bytes that were hashed, not read the file again")
        with mock.patch.object(cnc_approve, "read_program", spy), \
                mock.patch.object(gcode_check, "read_file", no_second_read), \
                mock.patch.object(gcode_check, "check", check_spy):
            code, out, err, _ = self.approve(sha(GOOD))
        self.assertEqual(code, 0, out + err)
        self.assertEqual(len(calls), 2)  # once to check and show, once more right before the write
        self.assertEqual(checked, [expected, expected])


class Reading(Env):
    def test_the_program_is_split_into_lines_exactly_as_the_checker_does(self):
        for data in (GOOD, b"G1\r\nG1\rG1\n\n", b"", b"x", b"\n\n"):
            self.write(self.nc, data)
            self.assertEqual(cnc_approve.read_program(self.nc)[1], gcode_check.read_file(self.nc))

    def test_refusals_match_the_checkers(self):
        link = os.path.join(self.project, "l.nc")
        os.symlink(self.nc, link)
        for path in (link, self.project, os.path.join(self.project, "none.nc")):
            with self.assertRaises(gcode_check.Refused):
                gcode_check.read_file(path)
            with self.assertRaises(cnc_approve.Refused):
                cnc_approve.read_program(path)

    def test_the_bounds_rules_are_the_hooks(self):
        # the same file is accepted or refused by both, with the same numbers
        good = cnc_approve.load_bounds([self.project])
        self.assertEqual(good, gcode_hook.load_bounds([self.project], gcode_check.MAX_VALUE))
        for text in ("x", "{}", json.dumps({"bounds_mm": {"x": [3, 3], "y": [0, 1], "z": [0, 1]}})):
            self.set_config(text)
            with self.assertRaises(gcode_hook.BadConfig):
                gcode_hook.load_bounds([self.project], gcode_check.MAX_VALUE)
            with self.assertRaises(cnc_approve.Refused):
                cnc_approve.load_bounds([self.project])


class Check(Env):
    def test_an_approved_file_checks_out(self):
        self.approved()
        code, out, err, prompts = self.run_main("check", self.nc, terminal=False)
        self.assertEqual(code, 0, out + err)
        self.assertIn("APPROVED", out)
        self.assertIn(sha(GOOD), out)
        self.assertEqual(prompts, [])

    def test_a_file_never_approved_is_not_approved(self):
        code, out, _, _ = self.run_main("check", self.nc, terminal=False)
        self.assertEqual(code, 1)
        self.assertIn("NOT approved", out)

    def test_any_change_to_the_file_ends_the_approval(self):
        self.approved()
        for data in (GOOD + b" ", GOOD.replace(b"X10", b"X11"), GOOD.replace(b"\n", b"\r\n"), GOOD[:-1]):
            self.write(self.nc, data)
            code, out, _, _ = self.run_main("check", self.nc, terminal=False)
            self.assertEqual(code, 1, data)
            self.assertIn("NOT approved", out)
        self.write(self.nc, GOOD)
        self.assertEqual(self.run_main("check", self.nc)[0], 0)  # the exact bytes again are the approved file

    def test_a_copy_of_the_exact_bytes_under_another_name_is_the_same_file(self):
        self.approved()
        other = os.path.join(self.project, "copy.nc")
        self.write(other, GOOD)
        self.assertEqual(self.run_main("check", other)[0], 0)

    def test_changed_machine_bounds_end_the_approval(self):
        self.approved()
        self.set_config({"bounds_mm": {"x": [0, 400], "y": [0, 200], "z": [-20, 10]}})
        code, out, _, _ = self.run_main("check", self.nc)
        self.assertEqual(code, 1)
        self.assertIn("bounds", out)
        os.remove(self.config)
        self.assertEqual(self.run_main("check", self.nc)[0], 1)

    def test_a_record_in_another_folder_does_not_count(self):
        self.approved()
        self.assertEqual(self.run_main("check", self.nc, "--dir", os.path.join(self.project, "elsewhere"))[0], 1)

    def record(self):
        path = os.path.join(self.records, sha(GOOD) + ".json")
        with open(path) as fh:
            return path, json.load(fh)

    def test_a_record_that_was_altered_does_not_count(self):
        self.approved()
        path, rec = self.record()
        edits = [("checker", {"tool": "design-gcode-check", "verdict": "FAIL", "findings": 3}),
                 ("sha256", sha(BAD)), ("bounds_mm", {"x": [0, 400], "y": [0, 200], "z": [-20, 10]}),
                 ("version", 2), ("kind", "other"), ("bytes", 1), ("lines", 1), ("approved_at", "yesterday"),
                 ("extra", 1), ("signed", 5), ("file", 5)]
        for key, value in edits:
            bad = dict(rec)
            bad[key] = value
            self.write(path, json.dumps(bad).encode())
            code, out, _, _ = self.run_main("check", self.nc)
            self.assertEqual(code, 1, key)
            self.assertIn("NOT approved", out)
        for key in rec:
            bad = {k: v for k, v in rec.items() if k != key}
            self.write(path, json.dumps(bad).encode())
            self.assertEqual(self.run_main("check", self.nc)[0], 1, key)
        for text in (b"", b"[]", b"{", b'{"sha256": "a", "sha256": "a"}', b"\xff\xfe", b"x" * 100000):
            self.write(path, text)
            self.assertEqual(self.run_main("check", self.nc)[0], 1, text[:10])
        self.write(path, json.dumps(rec).encode())
        self.assertEqual(self.run_main("check", self.nc)[0], 0)

    def test_a_record_that_is_a_link_does_not_count(self):
        self.approved()
        path, rec = self.record()
        moved = path + ".real"
        os.rename(path, moved)
        os.symlink(moved, path)
        self.assertEqual(self.run_main("check", self.nc)[0], 1)

    def test_a_record_that_no_longer_passes_the_checker_does_not_count(self):
        self.approved()
        with mock.patch.object(gcode_check, "check", return_value=[(3, "now unsafe")]):
            code, out, _, _ = self.run_main("check", self.nc)
        self.assertEqual(code, 1)
        self.assertIn("checker", out)

    def test_check_refuses_a_link_as_the_program(self):
        link = os.path.join(self.project, "l.nc")
        os.symlink(self.nc, link)
        self.assertEqual(self.run_main("check", link)[0], 2)


class Report(Env):
    def test_report_shows_checker_hash_and_bounds_and_never_asks(self):
        code, out, err, prompts = self.run_main("report", self.nc, terminal=False)
        self.assertEqual(code, 0, out + err)
        for needle in (sha(GOOD), "PASS", "X 0 to 300", "cnc-machine.json", str(len(GOOD)), "text check only"):
            self.assertIn(needle, out)
        self.assertEqual(prompts, [])
        self.assertEqual(self.record_files(), [])

    def test_report_of_a_failing_file_lists_findings_and_exits_1(self):
        self.write(self.nc, BAD)
        code, out, _, _ = self.run_main("report", self.nc)
        self.assertEqual(code, 1)
        self.assertIn("FAIL", out)
        self.assertIn("line 11", out)
        self.assertIn(sha(BAD), out)

    def test_report_without_bounds_says_nothing_can_be_approved(self):
        os.remove(self.config)
        code, out, _, _ = self.run_main("report", self.nc)
        self.assertEqual(code, 1)
        self.assertIn("no config file", out)
        self.assertIn("Nothing can be approved", out)
        self.assertNotIn("PASS", out)
        self.assertIn(sha(GOOD), out)

    def test_a_long_findings_list_is_cut(self):
        self.write(self.nc, b"G1 X1\n" * 200)
        code, out, _, _ = self.run_main("report", self.nc)
        self.assertEqual(code, 1)
        self.assertIn("more findings not listed", out)


class Command(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        base = os.path.realpath(self._tmp.name)
        self.home = os.path.join(base, "home")
        self.project = os.path.join(base, "project")
        os.makedirs(os.path.join(self.home, ".config", "value-harness"))
        os.makedirs(os.path.join(self.project, "WORKDIR", "w1"))
        with open(os.path.join(self.project, "WORKDIR", "CURRENT"), "w") as fh:
            fh.write("w1\n")
        with open(os.path.join(self.home, ".config", "value-harness", "cnc-machine.json"), "w") as fh:
            json.dump(BOUNDS, fh)
        self.nc = os.path.join(self.project, "part.nc")
        with open(self.nc, "wb") as fh:
            fh.write(GOOD)
        self.env = {"PATH": os.environ.get("PATH", ""), "HOME": self.home, "CLAUDE_PROJECT_DIR": self.project}
        self.records = os.path.join(self.project, "WORKDIR", "w1", "cnc")

    def run_cmd(self, *args, stdin=subprocess.DEVNULL, **kw):
        return subprocess.run(["sh", BIN] + list(args), cwd=self.project, env=self.env, stdin=stdin,
                              stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60,
                              **kw)

    def test_help_exits_0_and_names_the_rules(self):
        r = self.run_cmd("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        for word in ("approve", "check", "report", "terminal", "SHA-256"):
            self.assertIn(word, r.stdout)
        for sub in ("approve", "check", "report"):
            self.assertEqual(self.run_cmd(sub, "--help").returncode, 0)

    def test_the_approve_help_says_what_a_pseudo_terminal_can_fake(self):
        out = self.run_cmd("approve", "--help").stdout
        self.assertIn("pseudo terminal", out)
        self.assertIn("yourself", out)

    def test_bad_usage_exits_2(self):
        self.assertEqual(self.run_cmd().returncode, 2)
        self.assertEqual(self.run_cmd("nope").returncode, 2)
        self.assertEqual(self.run_cmd("report").returncode, 2)

    def test_piped_stdin_cannot_approve(self):
        r = self.run_cmd("approve", self.nc, stdin=None, input=sha(GOOD) + "\n")
        self.assertEqual(r.returncode, 2)
        self.assertIn("terminal", r.stderr)
        self.assertFalse(os.path.exists(self.records))

    def test_redirected_stdout_cannot_approve(self):
        import pty
        try:
            master, slave = pty.openpty()
        except OSError:
            self.skipTest("no pseudo terminal here")
        try:
            r = subprocess.run(["sh", BIN, "approve", self.nc], cwd=self.project, env=self.env, stdin=slave,
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True, timeout=60)
        finally:
            os.close(master)
            os.close(slave)
        self.assertEqual(r.returncode, 2)
        self.assertFalse(os.path.exists(self.records))

    def test_report_and_check_run_from_the_command(self):
        r = self.run_cmd("report", self.nc)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(sha(GOOD), r.stdout)
        r = self.run_cmd("check", self.nc)
        self.assertEqual(r.returncode, 1)
        self.assertIn("NOT approved", r.stdout)

    def pty_run(self, typed):
        """Run approve on a pseudo terminal that types `typed`. -> (exit code, screen text)."""
        import pty
        import select
        try:
            pid, fd = pty.fork()
        except OSError:
            self.skipTest("no pseudo terminal here")
        if pid == 0:  # child: never fall back into the test run
            try:
                os.chdir(self.project)
                os.execve(sys.executable, [sys.executable, "-I", LIB_FILE, "approve", self.nc], self.env)
            finally:
                os._exit(127)
        screen = b""
        sent = False
        while True:
            ready, _, _ = select.select([fd], [], [], 30)
            if not ready:
                break
            try:
                chunk = os.read(fd, 4096)
            except OSError:
                break
            if not chunk:
                break
            screen += chunk
            if not sent and b"type the full" in screen:
                os.write(fd, typed.encode() + b"\n")
                sent = True
        _, status = os.waitpid(pid, 0)
        os.close(fd)
        return os.waitstatus_to_exitcode(status) if hasattr(os, "waitstatus_to_exitcode") else status >> 8, \
            screen.decode("utf-8", "replace")

    def test_a_pseudo_terminal_can_type_the_hash_so_the_test_is_not_proof_of_a_person(self):
        # This documents the limit: anything that can open a pty and compute a SHA-256 passes the terminal test.
        code, screen = self.pty_run(sha(GOOD))
        self.assertEqual(code, 0, screen)
        self.assertEqual(os.listdir(self.records), [sha(GOOD) + ".json"])

    def test_a_pseudo_terminal_that_types_something_else_writes_nothing(self):
        code, screen = self.pty_run("approved")
        self.assertEqual(code, 2, screen)
        self.assertFalse(os.path.exists(self.records))


if __name__ == "__main__":
    unittest.main()
