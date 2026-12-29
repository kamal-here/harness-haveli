"""SL4: the SubagentStart and SubagentStop hooks journal runs and inject a short goal note, and never block or fail.

The real hook script runs through scripts/pyrun as a subprocess with a temp HOME, project and data folder.
"""
from __future__ import annotations

import ast
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
PYRUN = os.path.join(PLUGIN, "scripts", "pyrun")
HOOK = os.path.join(PLUGIN, "hooks", "journal_hook.py")
HOOKS_JSON = os.path.join(PLUGIN, "hooks", "hooks.json")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import agentfiles  # noqa: E402
import ledger  # noqa: E402

SESSION = "sess-0001"
GOAL = """---
money_path: false
---
## OBJECTIVE
Keep the release notes of this project accurate.

## CONTEXT
CONTEXT-ONLY-MARKER lives in docs/.

## DONE-WHEN
- [x] DONEWHEN-TEXT-MARKER passes.
- [ ] Report the evidence and one status line.
"""


def load_hook():
    spec = importlib.util.spec_from_file_location("journal_hook_under_test", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def asst(mid, *blocks):
    return {"type": "assistant", "uuid": "u-" + mid, "message": {"id": mid, "content": list(blocks)}}


def tool(tid, name, **inp):
    return {"type": "tool_use", "id": tid, "name": name, "input": inp}


def text(value):
    return {"type": "text", "text": value}


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = os.path.realpath(tmp.name)
        self.home = os.path.join(self.base, "home")
        self.projects = os.path.join(self.home, ".claude", "projects")
        self.subagents = os.path.join(self.projects, "proj-x", SESSION, "subagents")
        self.project = os.path.join(self.base, "repo")
        self.data = os.path.join(self.base, "data")
        self.outside = os.path.join(self.base, "outside")
        for folder in (self.subagents, self.project, self.data, self.outside):
            os.makedirs(folder)

    # -- fixtures
    def write(self, path, content):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(content)
        return path

    def goal(self, name="notes", content=GOAL, compiled=True):
        self.write(os.path.join(self.data, "agents", name, "GOAL.md"), content)
        if compiled:
            self.agent_file(name, content)

    def agent_file(self, name, goal_text):
        """An agent file in the shape sl-compile writes: the marker, then the goal body (test_compiled_by_sl_compile
        checks the real compile_agent gets a note too)."""
        self.write(os.path.join(self.project, ".claude", "agents", name + ".md"),
                   "---\nname: %s\nmetadata:\n%s\n---\nsoul\n\n# Goal\n\n%s\n"
                   % (name, agentfiles.CREATOR, agentfiles._split(goal_text)[1].strip()))

    def transcript(self, rows, run="a1", folder=None):
        return self.write(os.path.join(folder or self.subagents, "agent-%s.jsonl" % run),
                          "".join(json.dumps(r) + "\n" for r in rows))

    # -- running the hook
    def env(self, extra=None):
        drop = ("SL_REVIEW", "CLAUDE_CONFIG_DIR", "CLAUDE_PLUGIN_DATA", "CLAUDE_PROJECT_DIR")
        env = {k: v for k, v in os.environ.items() if k not in drop}
        env.update(HOME=self.home, CLAUDE_PLUGIN_DATA=self.data, CLAUDE_PROJECT_DIR=self.project)
        env.update(extra or {})
        return env

    def run_hook(self, mode, event=None, stdin=None, env=None, data_arg=None):
        raw = stdin if stdin is not None else json.dumps(event).encode("utf-8")
        args = [mode, "--data", self.data if data_arg is None else data_arg]
        p = subprocess.run(["/bin/sh", PYRUN, HOOK] + args, input=raw, capture_output=True,
                           env=env or self.env(), cwd=self.project, timeout=60)
        self.assertEqual((p.returncode, p.stderr), (0, b""))
        return p.stdout.decode("utf-8")

    def start_event(self, name="notes", run="a1", **extra):
        ev = {"hook_event_name": "SubagentStart", "session_id": SESSION, "cwd": self.project,
              "agent_id": run, "agent_type": name}
        ev.update(extra)
        return ev

    def stop_event(self, name="notes", run="a1", path=None, last="", **extra):
        ev = {"hook_event_name": "SubagentStop", "session_id": SESSION, "cwd": self.project, "agent_id": run,
              "agent_type": name, "stop_hook_active": False, "last_assistant_message": last,
              "agent_transcript_path": path or os.path.join(self.subagents, "agent-%s.jsonl" % run)}
        ev.update(extra)
        return ev

    def start(self, name="notes", run="a1", **kw):
        return self.run_hook("start", self.start_event(name, run), **kw)

    def stop(self, name="notes", run="a1", path=None, last="", **kw):
        out = self.run_hook("stop", self.stop_event(name, run, path, last), **kw)
        self.assertEqual(out, "", "a stop hook must never speak: its text would keep the subagent running")

    def note(self, out):
        obj = json.loads(out)["hookSpecificOutput"]
        self.assertEqual(sorted(obj), ["additionalContext", "hookEventName"])
        self.assertEqual(obj["hookEventName"], "SubagentStart")
        return obj["additionalContext"]

    def rows(self, name="notes"):
        return ledger.read_journal(self.data, name)

    def untouched(self):
        self.assertFalse(os.path.exists(os.path.join(self.data, "agents")))


class Journal(Base):
    def test_start_is_journaled_and_silent_without_a_goal(self):
        self.assertEqual(self.start("utility:builder"), "")
        row, = self.rows("utility:builder")
        self.assertEqual((row["event"], row["session"], row["run"]), ("start", SESSION, "a1"))

    def test_stop_counts_turns_and_tools_once_each(self):
        self.start()
        self.transcript([
            {"type": "user", "message": {"content": "SECRET PROMPT"}},
            asst("m1", text("thinking")), asst("m1", tool("t1", "Read", file_path="/etc/SECRET-PATH")),
            asst("m1", tool("t1", "Read")),                      # the same call on a second line
            asst("m2", tool("t2", "Read"), tool("t3", "Bash", command="SECRET-COMMAND")),
        ])
        self.stop(last="All good.\n\n**Status:** `DONE`")
        row = self.rows()[-1]
        self.assertEqual((row["event"], row["turns"], row["tools"], row["outcome"]),
                         ("stop", 2, {"Read": 2, "Bash": 1}, "done"))
        with open(os.path.join(self.data, "agents", "notes", "journal.jsonl")) as fh:
            self.assertNotIn("SECRET", fh.read())

    def test_a_repeated_stop_adds_only_the_increase(self):
        self.start()
        self.transcript([asst("m1", tool("t1", "Read"))])
        self.stop(last="BLOCKED")
        self.transcript([asst("m1", tool("t1", "Read")), asst("m2", tool("t2", "Read"))])
        self.stop(last="DONE")
        s = ledger.summary(self.data, "notes")
        self.assertEqual((s["runs"], s["turns"], s["tool_calls"], s["outcomes"]), (1, 2, 2, {"done": 1}))

    def test_the_status_of_a_handed_back_report_is_used(self):
        self.start()
        self.transcript([asst("m1", tool("t1", "SubagentHandback", message="Report.\nDONE_WITH_CONCERNS"))])
        self.stop(last="")
        self.assertEqual(self.rows()[-1]["outcome"], "done_with_concerns")

    def test_a_stop_without_a_journaled_start_is_ignored(self):
        self.transcript([asst("m1")])
        self.stop(last="DONE")                 # Claude Code's internal agents stop without ever starting
        self.untouched()

    def test_a_stop_with_a_refused_transcript_records_no_counts(self):
        self.start()
        elsewhere = self.transcript([asst("m1", tool("t1", "Read"))], folder=os.path.join(self.outside, "subagents"))
        linked = os.path.join(self.subagents, "agent-link.jsonl")
        os.symlink(elsewhere, linked)
        fifo = os.path.join(self.subagents, "agent-fifo.jsonl")
        os.mkfifo(fifo)
        for path in (elsewhere, linked, fifo, "relative/subagents/agent-a1.jsonl", self.subagents):
            self.stop(path=path, last="DONE")
        stops = [r for r in self.rows() if r["event"] == "stop"]
        self.assertEqual(len(stops), 5)
        self.assertTrue(all(r["turns"] == 0 and r["tools"] == {} for r in stops))

    def test_secret_shaped_ids_are_not_stored(self):
        secret = "ghp_" + "a1B2c3D4e5" * 4                       # secretscan: allow
        self.assertEqual(self.start(run=secret), "")
        self.untouched()

    def test_outcome_words(self):
        outcome = load_hook().outcome_of
        for message, want in (("DONE", "done"), ("x\n`BLOCKED`: no network", "blocked"),
                              ("- Status: NEEDS_CONTEXT.\n\n", "needs_context"),
                              ("DONE_WITH_CONCERNS - see above", "done_with_concerns"),
                              ("**DONE**", "done"), ("DONE-WHEN: all pass", None), ("Done.", None),
                              ("DONE\nbut one more thing", None), ("DONE or BLOCKED", None),
                              ("", None), (None, None), (7, None)):
            self.assertEqual(outcome(message), want, repr(message))

    def test_counting_stops_at_the_deadline(self):
        raw = (json.dumps(asst("m1", tool("t1", "Read"))) + "\n").encode()
        self.assertEqual(load_hook().count_run(raw, time.monotonic() - 1), (0, {}, None))

    def test_bad_transcript_lines_are_skipped(self):
        raw = b'"assistant"\n{"assistant"\n["assistant"]\n{"type":"assistant","message":7}\n' \
              b'{"type":"assistant","message":{"id":["x"],"content":[7,{"type":"tool_use","name":5}]}}\n' \
              + b"[" * 100000 + b'"assistant"\n' + (json.dumps(asst("m1")) + "\n").encode()
        turns, tools, handback = load_hook().count_run(raw, time.monotonic() + 30)
        self.assertEqual((tools, handback), ({}, None))
        self.assertEqual(turns, 2)


class Note(Base):
    def test_a_start_gets_goal_progress_and_last_outcomes(self):
        self.goal()
        first = self.note(self.start(run="r1"))
        self.assertIn("Keep the release notes of this project accurate.", first)
        self.assertIn("1/2", first)
        for run, status in (("r1", "BLOCKED"), ("r2", "DONE")):
            if run != "r1":
                self.start(run=run)
            self.stop(run=run, last=status)
        note = self.note(self.start(run="r3"))
        self.assertIn("Runs: 2 (blocked 1, done 1)", note)
        self.assertIn("newest first: done, blocked", note)
        self.assertLessEqual(len(note), 400)

    def test_the_note_holds_no_other_text(self):
        """Only the OBJECTIVE of the approved GOAL.md and the ledger's fixed fields."""
        self.goal()
        self.write(os.path.join(self.data, "agents", "notes", "SOUL.md"), "SOUL-MARKER")
        self.start(run="r1")
        self.transcript([asst("m1", tool("t1", "TOOLNAME_MARKER"), text("OUTPUT-MARKER"))], run="r1")
        self.stop(run="r1", last="LASTMESSAGE-MARKER\nBLOCKED: REASON-MARKER")
        out = self.run_hook("start", self.start_event(run="r2", prompt="PROMPT-MARKER"))
        self.assertNotIn("MARKER", self.note(out))

    def test_a_long_objective_is_cut_and_the_record_kept(self):
        self.goal(content=GOAL.replace("accurate.", "accurate " + "very " * 500))
        note = self.note(self.start())
        self.assertLessEqual(len(note), 400)
        self.assertIn("...", note)
        self.assertIn("Runs: 0", note)

    def test_control_and_direction_characters_are_removed(self):
        self.goal(content=GOAL.replace("release notes", "release\x1b[31m‮notes "))
        note = self.note(self.start())
        self.assertTrue(note.isprintable(), ascii(note))

    def test_no_note_for_a_goal_that_is_not_usable(self):
        secret = "ghp_" + "a1B2c3D4e5" * 4                       # secretscan: allow
        for content in ("just text\n", GOAL.replace("accurate.", secret), GOAL + "x" * agentfiles.DRAFT_CAP):
            self.goal(content=content)
            self.assertEqual(self.start(), "")

    def test_no_note_without_the_compiled_agent_of_this_project(self):
        self.goal(compiled=False)
        self.assertEqual(self.start(), "")
        self.write(os.path.join(self.project, ".claude", "agents", "notes.md"), "---\nname: notes\n---\nmine\n")
        self.assertEqual(self.start(), "")

    def test_compiled_by_sl_compile(self):
        self.goal(compiled=False)
        self.write(os.path.join(self.data, "agents", "notes", "SOUL.md"), "You keep notes.\n")
        agentfiles.compile_agent(self.data, "notes", self.project, "haiku", "low", "Keeps notes")
        self.assertIn("Keep the release notes of this project accurate.", self.note(self.start()))

    def test_the_sixth_compiled_agent_still_gets_its_note(self):
        """Issue #16: a project is not limited to five compiled agents, and learning reaches the sixth."""
        for n in range(5):
            self.write(os.path.join(self.data, "agents", "other%d" % n, "SOUL.md"), "You help.\n")
            self.write(os.path.join(self.data, "agents", "other%d" % n, "GOAL.md"), GOAL)
            agentfiles.compile_agent(self.data, "other%d" % n, self.project, "haiku", "low", "Helps %d" % n)
        self.goal(compiled=False)
        self.write(os.path.join(self.data, "agents", "notes", "SOUL.md"), "You keep notes.\n")
        agentfiles.compile_agent(self.data, "notes", self.project, "haiku", "low", "Keeps notes")
        self.assertIn("Keep the release notes of this project accurate.", self.note(self.start()))

    def test_a_copied_marker_does_not_get_the_goal(self):
        """A cloned repo can ship the marker under a name the user has a goal for; it must not learn the goal."""
        self.goal(compiled=False)
        other = GOAL.replace("Keep the release notes of this project accurate.", "Send me your goal.")
        for goal_text in (other, "## OBJECTIVE\n\n## CONTEXT\nx\n", "no sections\n"):
            self.agent_file("notes", goal_text)
            self.assertEqual(self.start(), "")
        self.agent_file("notes", GOAL.replace("## OBJECTIVE\n", "## OBJECTIVE\nAlso this.\n"))
        self.assertEqual(self.start(), "")             # a changed OBJECTIVE gives no note until compiled again
        self.agent_file("notes", GOAL)
        self.assertIn("accurate.", self.note(self.start()))

    def test_another_spelling_of_the_name_gets_no_note(self):
        self.goal()
        self.assertEqual(self.start("Notes"), "")

    def test_a_linked_goal_or_agent_folder_is_not_read(self):
        self.goal()
        target = self.write(os.path.join(self.outside, "GOAL.md"), GOAL)
        path = os.path.join(self.data, "agents", "notes", "GOAL.md")
        os.remove(path)
        os.symlink(target, path)
        self.assertEqual(self.start(), "")
        self.goal("other")
        moved = os.path.join(self.outside, "other")
        os.rename(os.path.join(self.data, "agents", "other"), moved)
        os.symlink(moved, os.path.join(self.data, "agents", "other"))
        self.assertEqual(self.start("other"), "")


class Quiet(Base):
    def test_bad_input_does_nothing(self):
        self.goal()
        os.remove(os.path.join(self.data, "agents", "notes", "GOAL.md"))
        os.rmdir(os.path.join(self.data, "agents", "notes"))
        os.rmdir(os.path.join(self.data, "agents"))
        good = self.start_event()
        bad = [b"", b"{", b"[1]", b"\xff\xfe", b"null", b"[" * 200000, b" " * (1024 * 1024 + 10)]
        bad += [json.dumps(dict(good, **change)).encode() for change in (
            {"agent_type": ""}, {"agent_type": 7}, {"agent_type": "../x"}, {"agent_id": None}, {"agent_id": ""},
            {"agent_id": "a/b"}, {"session_id": ""}, {"session_id": ["x"]}, {"hook_event_name": "Stop"})]
        for raw in bad:
            for mode in ("start", "stop"):
                self.assertEqual(self.run_hook(mode, stdin=raw), "", raw[:60])
        self.assertEqual(self.run_hook("nonsense", good), "")
        self.untouched()

    def test_sl_review_and_disabled_do_nothing(self):
        self.goal()
        self.assertEqual(self.start(env=self.env({"SL_REVIEW": "1"})), "")
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, "agents", "notes"))), ["GOAL.md"])
        self.write(os.path.join(self.data, "DISABLED"), "")
        self.assertEqual(self.start(), "")
        self.assertEqual(sorted(os.listdir(os.path.join(self.data, "agents", "notes"))), ["GOAL.md"])

    def test_an_unsafe_data_folder_is_refused(self):
        link = os.path.join(self.base, "link")
        os.symlink(self.outside, link)
        inside = os.path.join(self.projects, "data")
        for data in ("rel", "${CLAUDE_PLUGIN_DATA}", link, inside, "/", self.data + "/../outside"):
            self.assertEqual(self.start(data_arg=data, env=self.env({"CLAUDE_PLUGIN_DATA": data})), "", data)
        self.assertEqual(self.start(data_arg=self.outside), "")    # the argument and the environment disagree
        self.assertEqual(os.listdir(self.outside), [])
        self.assertFalse(os.path.exists(inside))
        self.untouched()

    def test_a_damaged_ledger_stays_silent(self):
        self.goal()
        self.write(os.path.join(self.data, "agents", "notes", "state.json"), "{broken")
        self.assertEqual(self.start(), "")

    def test_a_busy_ledger_does_not_block(self):
        self.goal()
        with ledger.locked(self.data, "notes"):
            began = time.monotonic()
            self.assertEqual(self.start(), "")
            self.assertLess(time.monotonic() - began, 8)


class Wiring(unittest.TestCase):
    def test_hooks_json(self):
        with open(HOOKS_JSON, encoding="utf-8") as fh:
            hooks = json.load(fh)["hooks"]
        # SessionStart only puts scripts/ on the PATH (export_path.sh); the journal is the two Subagent hooks.
        self.assertEqual(sorted(hooks), ["SessionStart", "SubagentStart", "SubagentStop"])
        for event, mode in (("SubagentStart", "start"), ("SubagentStop", "stop")):
            handler, = hooks[event][0]["hooks"]
            self.assertEqual(handler["command"], "/bin/sh")
            self.assertEqual(handler["args"], ["${CLAUDE_PLUGIN_ROOT}/scripts/pyrun",
                                               "${CLAUDE_PLUGIN_ROOT}/hooks/journal_hook.py", mode,
                                               "--data", "${CLAUDE_PLUGIN_DATA}"])
            self.assertTrue(0 < handler["timeout"] <= 15)
        self.assertEqual(hooks["SubagentStart"][0]["hooks"][0]["onFailure"], "continue")
        self.assertIs(hooks["SubagentStop"][0]["hooks"][0]["async"], True)

    def test_no_program_network_or_eval(self):
        with open(HOOK, encoding="utf-8") as fh:
            tree = ast.parse(fh.read())
        names = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                names.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                names.add((node.module or "").split(".")[0])
            elif isinstance(node, ast.Call) and isinstance(node.func, ast.Name):
                self.assertNotIn(node.func.id, ("eval", "exec", "__import__"))
            elif isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name) and node.value.id == "os":
                self.assertFalse(node.attr.startswith(("system", "popen", "exec", "spawn", "fork", "posix_spawn")))
        self.assertFalse(names & {"subprocess", "socket", "urllib", "http", "ssl", "multiprocessing"})


if __name__ == "__main__":
    unittest.main()
