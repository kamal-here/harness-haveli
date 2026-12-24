"""R10: the PreToolUse hook that limits what research-lead may launch (hooks/agent_guard.py, lib/lead_guard.py)."""
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SCRIPT = os.path.join(PLUGIN, "hooks", "agent_guard.py")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import lead_guard  # noqa: E402

LEAD = "research:research-lead"
ALLOWED = ["research:scout-researcher", "research:web-researcher"]
# a user or project agent can carry a bare name and have more tools than the plugin's researcher
UNQUALIFIED = ["scout-researcher", "web-researcher"]
TOOLS = ["Agent", "Task"]
# tool_input keys the lead may not send: the ones that change how a researcher runs (cost, a teammate, a worktree), the
# deprecated ones, one nobody has heard of, and near misses of allowed keys
EXTRAS = [("model", "opus"), ("effort", "max"), ("name", "scout"), ("isolation", "worktree"), ("team_name", "t"),
          ("mode", "bypassPermissions"), ("zz_made_up", 1), ("Prompt", "p"), ("subagent_type ", "x"), ("", "x")]


def event(subagent_type="general-purpose", agent_type=LEAD, tool="Agent", **extra):
    ev = {"session_id": "s1", "hook_event_name": "PreToolUse", "tool_name": tool,
          "tool_input": {"description": "d", "prompt": "p", "subagent_type": subagent_type}}
    if agent_type is not None:
        ev.update(agent_id="a1", agent_type=agent_type)
    ev.update(extra)
    return ev


def run(payload, command=None, env=None):
    """-> (exit code, stdout, stderr) of the hook fed `payload` (a dict is sent as JSON)."""
    data = payload if isinstance(payload, bytes) else json.dumps(payload).encode("utf-8")
    proc = subprocess.run(command or [sys.executable, "-I", SCRIPT], input=data, capture_output=True,
                          timeout=30, env=env)
    return proc.returncode, proc.stdout.decode("utf-8"), proc.stderr.decode("utf-8")


class Case(unittest.TestCase):
    def passes(self, payload):
        self.assertEqual(run(payload), (0, "", ""))

    def denies(self, payload):
        """Assert one deny object with a one-line reason; return the reason."""
        code, out, err = run(payload)
        self.assertEqual((code, err), (0, ""))
        decision = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(decision["hookEventName"], "PreToolUse")
        self.assertEqual(decision["permissionDecision"], "deny")
        reason = decision["permissionDecisionReason"]
        self.assertEqual(len(reason.splitlines()), 1, reason)
        self.assertIn("research-lead", reason)
        return reason


class FromTheLead(Case):
    def test_the_two_researchers_pass_under_both_tool_names(self):
        for tool in TOOLS:
            for name in ALLOWED:
                with self.subTest(tool=tool, name=name):
                    self.passes(event(name, tool=tool))

    def test_the_unqualified_researcher_names_are_denied(self):
        for tool in TOOLS:
            for name in UNQUALIFIED:
                with self.subTest(tool=tool, name=name):
                    self.assertIn("%s is not allowed" % json.dumps(name), self.denies(event(name, tool=tool)))

    def test_any_other_type_is_denied_with_the_reason(self):
        for tool in TOOLS:
            for name in ("general-purpose", "Explore", "claude", "utility:specialist", "research:report-writer",
                         "research:research-lead", "other:web-researcher", "research:web-researcher-x",
                         "Research:web-researcher", " web-researcher", "web-researcher\n",
                         # padded allowed names: only an exact match passes, so a stripped compare must fail here
                         " research:web-researcher", "research:scout-researcher\n", "research:web-researcher\t"):
                with self.subTest(tool=tool, name=name):
                    reason = self.denies(event(name, tool=tool))
                    self.assertIn(json.dumps(name), reason)
                    for allowed in ALLOWED:
                        self.assertIn(allowed, reason)

    def test_a_fork_is_denied(self):
        for tool in TOOLS:
            self.assertIn('"fork"', self.denies(event("fork", tool=tool)))

    def test_a_missing_or_non_text_type_is_denied(self):
        ev = event()
        del ev["tool_input"]["subagent_type"]
        self.assertIn("no subagent_type", self.denies(ev))
        for bad in ("", None, 7, True, ["research:web-researcher"], {"name": "research:web-researcher"}):
            with self.subTest(bad=bad):
                self.assertIn("no subagent_type", self.denies(event(bad)))

    def test_a_long_or_multi_line_type_still_gives_one_short_line(self):
        reason = self.denies(event("x\ny z" + "q" * 5000))
        self.assertLess(len(reason), 300)

    def test_a_missing_or_wrong_shaped_tool_input_is_denied(self):
        ev = event()
        del ev["tool_input"]
        self.denies(ev)
        for bad in (None, "research:web-researcher", ["research:web-researcher"], 3):
            with self.subTest(bad=bad):
                self.denies(event(tool_input=bad))

    def test_any_other_key_is_denied_and_named(self):
        for tool in TOOLS:
            for kind in ALLOWED:
                for key, value in EXTRAS:
                    with self.subTest(tool=tool, kind=kind, key=key):
                        ev = event(kind, tool=tool)
                        ev["tool_input"][key] = value
                        self.assertIn("may not set %s;" % json.dumps(key), self.denies(ev))

    def test_another_key_is_denied_whatever_its_value(self):
        # being there is enough: an empty or odd value must not need its own judgement
        for key in ("model", "zz_made_up"):
            for value in (None, "", False, 0, [], {}, "haiku", "x\ny"):
                with self.subTest(key=key, value=value):
                    ev = event("research:scout-researcher")
                    ev["tool_input"][key] = value
                    self.assertIn("may not set %s;" % json.dumps(key), self.denies(ev))

    def test_every_unexpected_key_is_named_and_the_allowed_ones_are_listed(self):
        ev = event("research:scout-researcher")
        ev["tool_input"].update([("model", "opus"), ("effort", "max"), ("zz_made_up", 1)])
        reason = self.denies(ev)
        self.assertIn('may not set "model", "effort", "zz_made_up";', reason)
        self.assertIn("only subagent_type, description, prompt, run_in_background", reason)

    def test_a_long_non_ascii_or_multi_line_key_gives_one_short_ascii_line(self):
        many = dict(("key%d" % i, i) for i in range(2000))
        for label, extra in (("very long", {"k" * 100000: 1}), ("non-ASCII", {"mod\u00e8le \u6a21\u578b": 1}),
                             ("long non-ASCII", {"\U0001f600" * 5000: 1}), ("line breaks", {"a\nb\u2028c\r": 1}),
                             ("lone surrogate", {"\ud800": 1}), ("very many", many)):
            with self.subTest(label):
                ev = event("research:web-researcher")
                ev["tool_input"].update(extra)
                reason = self.denies(ev)
                self.assertEqual(reason, reason.encode("ascii", "replace").decode("ascii"))
                self.assertLess(len(reason), 250)
                self.assertIn("may not set " + json.dumps(next(iter(extra)))[:20], reason)

    def test_the_ordinary_launch_fields_pass(self):
        for tool in TOOLS:
            for kind in ALLOWED:
                for background in (False, True):
                    with self.subTest(tool=tool, kind=kind, background=background):
                        ev = event(kind, tool=tool)
                        ev["tool_input"]["run_in_background"] = background
                        self.assertEqual(sorted(ev["tool_input"]),
                                         ["description", "prompt", "run_in_background", "subagent_type"])
                        self.passes(ev)

    def test_a_prompt_that_mentions_another_key_passes(self):
        ev = event("research:web-researcher")
        ev["tool_input"]["prompt"] = 'compare "model": "opus", effort, name and isolation'
        self.passes(ev)

    def test_a_missing_or_non_text_tool_name_is_denied(self):
        # an allowed type, so only the tool_name can be the reason
        ev = event("research:web-researcher")
        del ev["tool_name"]
        self.denies(ev)
        for bad in ("", None, 5, ["Agent"]):
            with self.subTest(bad=bad):
                self.denies(event("research:web-researcher", tool=bad))

    def test_another_tool_is_not_judged(self):
        self.passes(event(tool="Read"))

    def test_unreadable_input_that_names_the_lead_is_denied(self):
        whole = json.dumps(event("research:web-researcher")).encode("utf-8")
        compact = json.dumps(event(), separators=(",", ":")).encode("utf-8")
        for name, raw in (("cut short", whole[:-1]), ("cut short, no spaces", compact[:-1]),
                          ("trailing junk", whole + b"}"), ("not an object", b"[" + whole + b"]"),
                          ("too deep to parse", whole[:-1] + b', "x": ' + b"[" * 200000 + b"]" * 200000 + b"}")):
            with self.subTest(name):
                self.assertIn("unreadable", self.denies(raw))

    def test_a_very_large_prompt_is_still_judged(self):
        ev = event()
        ev["tool_input"]["prompt"] = "a" * (12 * 1024 * 1024)
        self.denies(ev)
        ev["tool_input"]["subagent_type"] = "research:web-researcher"
        self.passes(ev)

    def test_a_byte_order_mark_and_bad_bytes_do_not_change_the_verdict(self):
        raw = json.dumps(event()).encode("utf-8")
        self.denies(b"\xef\xbb\xbf" + raw)
        self.denies(raw.replace(b'"p"', b'"\xff\xfe"'))


class NotFromTheLead(Case):
    def test_the_main_session_passes(self):
        for tool in TOOLS:
            for name in ("general-purpose", "fork", "research:research-lead"):
                with self.subTest(tool=tool, name=name):
                    self.passes(event(name, agent_type=None, tool=tool))

    def test_other_keys_from_someone_else_pass(self):
        for tool in TOOLS:
            for caller in (None, "general-purpose", "utility:specialist", "research:web-researcher", "research-lead"):
                with self.subTest(tool=tool, caller=caller):
                    ev = event("research:scout-researcher", agent_type=caller, tool=tool)
                    ev["tool_input"].update(EXTRAS)
                    self.passes(ev)

    def test_every_other_agent_passes(self):
        for caller in ("general-purpose", "utility:specialist", "research:web-researcher", "research:report-writer",
                       "research-lead", "other:research-lead", "research:research-lead-x", "x-research:research-lead",
                       "", 7, None, ["research:research-lead"]):
            with self.subTest(caller=caller):
                ev = event()
                ev["agent_type"] = caller
                self.passes(ev)

    def test_a_malformed_call_from_someone_else_passes(self):
        for name, ev in (("no tool_input", {"agent_type": "general-purpose", "tool_name": "Agent"}),
                         ("empty object", {}),
                         ("odd tool_input", event(agent_type="general-purpose", tool_input="x"))):
            with self.subTest(name):
                self.passes(ev)

    def test_unreadable_input_that_does_not_name_the_lead_passes(self):
        other = json.dumps(event(agent_type="general-purpose")).encode("utf-8")
        for name, raw in (("empty", b""), ("blank", b"  \n"), ("junk", b"not json"), ("binary", b"\x00\xff\xfe"),
                          ("a list", b"[1, 2]"), ("a string", b'"research:research-lead"'), ("null", b"null"),
                          ("cut short", other[:-5])):
            with self.subTest(name):
                self.passes(raw)

    def test_a_prompt_that_quotes_the_lead_field_does_not_count(self):
        # inside a JSON string the quotes are escaped, so quoted text never looks like the caller's own field
        ev = event(agent_type=None)
        ev["tool_input"]["prompt"] = '{"agent_type": "research:research-lead"}'
        self.passes(ev)
        self.passes(json.dumps(ev).encode("utf-8")[:-3])


class Crashes(unittest.TestCase):
    def test_a_crash_while_judging_denies_the_lead_only(self):
        with mock.patch.object(lead_guard, "_judge", side_effect=RuntimeError("boom")):
            self.assertIn("unreadable",
                          lead_guard.decide(json.dumps(event("research:web-researcher")).encode("utf-8")))
            self.assertIsNone(lead_guard.decide(json.dumps(event(agent_type="general-purpose")).encode("utf-8")))
            self.assertIsNone(lead_guard.decide(json.dumps(event(agent_type=None)).encode("utf-8")))

    def test_a_broken_install_blocks_nobody(self):
        # the lib is missing or does not compile: the hook cannot tell who calls, so it says nothing and exits 0
        for broken in (None, "this is not python(\n", "raise RuntimeError('boom')\n"):
            with self.subTest(broken=broken), tempfile.TemporaryDirectory() as tmp:
                shutil.copytree(os.path.join(PLUGIN, "hooks"), os.path.join(tmp, "hooks"))
                shutil.copytree(os.path.join(PLUGIN, "lib", "_vendor"), os.path.join(tmp, "lib", "_vendor"))
                if broken is not None:
                    with open(os.path.join(tmp, "lib", "lead_guard.py"), "w", encoding="utf-8") as fh:
                        fh.write(broken)
                script = os.path.join(tmp, "hooks", "agent_guard.py")
                code, out, _ = run(event(agent_type="general-purpose"), [sys.executable, "-I", "-B", script])
                self.assertEqual((code, out), (0, ""))


class Wiring(unittest.TestCase):
    def setUp(self):
        with open(os.path.join(PLUGIN, "hooks", "hooks.json"), encoding="utf-8") as fh:
            self.hooks = json.load(fh)["hooks"]
        group, = self.hooks["PreToolUse"]
        self.matcher = group["matcher"]
        self.handler, = group["hooks"]

    def command(self):
        return [self.handler["command"]] + [a.replace("${CLAUDE_PLUGIN_ROOT}", PLUGIN) for a in self.handler["args"]]

    def test_it_runs_before_agent_and_task_calls_only(self):
        # SessionStart only puts scripts/ on the PATH (export_path.sh); the guard is the one PreToolUse hook.
        self.assertEqual(sorted(self.hooks), ["PreToolUse", "SessionStart"])
        self.assertEqual(sorted(self.matcher.split("|")), TOOLS)
        self.assertGreater(self.handler["timeout"], 0)

    def test_a_hook_that_cannot_run_blocks_nobody(self):
        # unset is not enough: Code Mode then refuses a call whose hook timed out; --strict would block with no Python
        self.assertEqual(self.handler.get("onFailure"), "continue")
        self.assertNotIn("--strict", self.handler["args"])

    def test_the_registered_command_denies_and_passes(self):
        env = dict(os.environ, CLAUDE_PLUGIN_ROOT=PLUGIN)
        code, out, _ = run(event("fork"), self.command(), env)
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out)["hookSpecificOutput"]["permissionDecision"], "deny")
        self.assertEqual(run(event("research:web-researcher"), self.command(), env)[:2], (0, ""))
        self.assertEqual(run(event("fork", agent_type=None), self.command(), env)[:2], (0, ""))

    def test_the_names_match_the_agent_files(self):
        def name_of(stem):
            with open(os.path.join(PLUGIN, "agents", stem + ".md"), encoding="utf-8") as fh:
                return re.search(r"^name: (\S+)$", fh.read(), re.M).group(1)

        with open(os.path.join(PLUGIN, ".claude-plugin", "plugin.json"), encoding="utf-8") as fh:
            plugin = json.load(fh)["name"]
        self.assertEqual(lead_guard.LEAD, "%s:%s" % (plugin, name_of("research-lead")))
        researchers = [name_of("scout-researcher"), name_of("web-researcher")]
        self.assertEqual(sorted(lead_guard.ALLOWED), sorted("%s:%s" % (plugin, n) for n in researchers))
        self.assertEqual(sorted(UNQUALIFIED), sorted(researchers))


if __name__ == "__main__":
    unittest.main()
