"""Fixes of the security audit of 2026-11-20 (M3, M1, H2, M2, C1): each test failed before its fix."""
import json
import os
import unittest

from _afk_helpers import commit, git, sl, wf_afk, write
from _loop_helpers import GUARD_HOOK, STOP_HOOK, afk_dir, decision, edit_event, load, put_state, run_hook, state_path, stop_event
from _run_helpers import read, wf_run
from test_afk_loop import LoopEnv, two_slices

import wf_loop  # noqa: E402
import wf_paths  # noqa: E402


class OneSlicePerIterationTests(unittest.TestCase):
    """M3: the count is bound to the loop record, not to the --session value of the caller."""

    def test_another_session_id_cannot_start_a_slice_while_a_loop_is_active(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop("--max", "1")[0], 0)
            env.build_through("A", "fix/me/tool/a")
            self.assertEqual(env.finish("A")[0], 0)
            rc, out, err = env.start("B", "FAKE1")
            self.assertEqual(rc, 1, out + err)
            self.assertIn("loop", out)
            self.assertIn("s1", out)
            self.assertEqual(env.status("B"), "ready")
            self.assertFalse(os.path.exists(state_path(env.root, "FAKE1")))
        finally:
            env.close()

    def test_another_session_id_cannot_start_the_first_slice_either(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            rc, out, err = env.start("A", "FAKE1")
            self.assertEqual(rc, 1, out + err)
            self.assertEqual(env.status("A"), "ready")
        finally:
            env.close()

    def test_a_once_run_still_works_when_no_loop_is_active(self):
        env = LoopEnv(two_slices())
        try:
            put_state(env.root, sid="old", mode="done")
            self.assertEqual(env.start("A", "FAKE1")[0], 0)
            self.assertEqual(load(env.root, "FAKE1")["mode"], "once")
        finally:
            env.close()

    def test_stop_lets_a_once_run_start_again(self):
        env = LoopEnv(two_slices())
        try:
            self.assertEqual(env.loop()[0], 0)
            self.assertEqual(wf_afk("stop", "--root", env.root)[0], 0)
            self.assertEqual(env.start("A", "FAKE1")[0], 0)
        finally:
            env.close()


if __name__ == "__main__":
    unittest.main()
