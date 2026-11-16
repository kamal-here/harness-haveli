import io
import json
import os
import sys
import tempfile
import unittest
from unittest import mock

from shared import hookio


def capture(fn):
    buf = io.StringIO()
    with mock.patch("sys.stdout", buf):
        try:
            fn()
        except SystemExit as e:
            return buf.getvalue(), e.code
    return buf.getvalue(), None


class HookioTests(unittest.TestCase):
    def feed(self, text):
        class In(object):
            buffer = io.BytesIO(text.encode())
        return mock.patch("sys.stdin", In())

    def test_read_event(self):
        with self.feed('{"a": 1}'):
            self.assertEqual(hookio.read_event(), {"a": 1})

    def test_read_event_bad(self):
        for t in ("", "   ", "not json", "[1,2]"):
            with self.feed(t):
                self.assertEqual(hookio.read_event(), {})

    def test_read_event_max_bytes(self):
        with self.feed('{"a": "' + "x" * 100 + '"}'):
            self.assertEqual(hookio.read_event(max_bytes=10), {})

    def test_pre_tool_decision(self):
        out, _ = capture(lambda: hookio.pre_tool_decision("deny", "why"))
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["hookEventName"], "PreToolUse")
        self.assertEqual(d["permissionDecision"], "deny")
        self.assertEqual(d["permissionDecisionReason"], "why")
        self.assertEqual(out.count("\n"), 1)

    def test_never_allow(self):
        for bad in ("allow", "defer", ""):
            with self.assertRaises(ValueError):
                hookio.pre_tool_decision(bad, "x")

    def test_add_context_truncates(self):
        out, _ = capture(lambda: hookio.add_context("SessionStart", "a" * 20000))
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["hookEventName"], "SessionStart")
        self.assertEqual(len(d["additionalContext"]), 10000)

    def test_block_and_system_message(self):
        out, _ = capture(lambda: hookio.block("r"))
        self.assertEqual(json.loads(out), {"decision": "block", "reason": "r"})
        out, _ = capture(lambda: hookio.system_message("m"))
        self.assertEqual(json.loads(out), {"systemMessage": "m"})

    def test_should_skip(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.dict(os.environ, {}, clear=True):
            self.assertFalse(hookio.should_skip(d))
            open(os.path.join(d, "DISABLED"), "w").close()
            self.assertTrue(hookio.should_skip(d))
        with mock.patch.dict(os.environ, {"SL_REVIEW": "1"}):
            self.assertTrue(hookio.should_skip())

    def test_run_guard_exception_asks(self):
        def boom():
            raise RuntimeError("secret detail")
        out, code = capture(lambda: hookio.run_guard(boom))
        self.assertEqual(code, 0)
        d = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(d["permissionDecision"], "ask")
        self.assertNotIn("secret detail", out)

    def test_run_guard_ok_and_exit(self):
        out, code = capture(lambda: hookio.run_guard(lambda: hookio.block("x")))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["decision"], "block")
        out, code = capture(lambda: hookio.run_guard(lambda: sys.exit(0)))
        self.assertEqual((out, code), ("", 0))
        out, code = capture(lambda: hookio.run_guard(lambda: sys.exit(5)))
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "ask")

    def test_run_quiet(self):
        def boom():
            raise RuntimeError("x")
        out, code = capture(lambda: hookio.run_quiet(boom))
        self.assertEqual((out, code), ("", 0))


if __name__ == "__main__":
    unittest.main()
