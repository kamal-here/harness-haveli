"""sl-ledger through its command line and its library interface."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import ledger  # noqa: E402

SCRIPT = os.path.join(PLUGIN, "lib", "ledger.py")
LAUNCHER = os.path.join(PLUGIN, "scripts", "sl-ledger")
START_KEYS = {"v", "n", "ts", "event", "session", "run"}
STOP_KEYS = START_KEYS | {"outcome", "turns", "tools"}


def clean_env(extra=None):
    env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PLUGIN_DATA"}
    env.update(extra or {})
    return env


def cli(*args, env=None, cwd=None):
    return subprocess.run([sys.executable, "-I", SCRIPT] + list(args), stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, universal_newlines=True, env=clean_env(env), cwd=cwd, timeout=60)


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")

    def agent_file(self, name, ident="scout"):
        return os.path.join(self.data, "agents", ident, name)

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def stop(self, agent="scout", **kw):
        return ledger.record(self.data, agent, "stop", **kw)


class CommandLine(Base):
    def test_launcher_help_exits_0_without_a_data_folder(self):
        p = subprocess.run(["sh", LAUNCHER, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                           universal_newlines=True, env=clean_env(), timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("record", p.stdout)
        self.assertIn("show", p.stdout)

    def test_record_then_show_prints_counters_and_last_outcomes(self):
        self.assertEqual(cli("--data", self.data, "record", "start", "--agent", "utility:builder",
                             "--session", "s1", "--run", "r1").returncode, 0)
        p = cli("record", "stop", "--agent", "utility:builder", "--session", "s1", "--run", "r1", "--outcome", "done",
                "--turns", "7", "--tool", "Read=3", "--tool", "Bash=2", "--tool", "Read=1", "--data", self.data)
        self.assertEqual(p.returncode, 0, p.stderr)
        out = cli("--data", self.data)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("agent utility:builder\n", out.stdout)
        self.assertIn("starts 1  runs 1  turns 7  tool calls 6", out.stdout)
        self.assertIn("tools: Read 4, Bash 2", out.stdout)
        self.assertIn("outcomes: done 1", out.stdout)
        self.assertRegex(out.stdout, r"#2 +\S+Z +done +turns 7 +tool calls 6 +run r1")
        self.assertTrue(os.path.isfile(self.agent_file("journal.jsonl", "utility+builder")))

    def test_data_folder_from_the_environment(self):
        env = {"CLAUDE_PLUGIN_DATA": self.data}
        self.assertEqual(cli("record", "start", "--agent", "scout", env=env).returncode, 0)
        self.assertIn("starts 1", cli(env=env).stdout)

    def test_show_one_agent_json_and_last(self):
        for i in range(4):
            self.stop(run="r%d" % i, outcome="done", turns=i)
        self.stop("other", outcome="error")
        p = cli("show", "scout", "--last", "2", "--json", "--data", self.data)
        self.assertEqual(p.returncode, 0, p.stderr)
        (got,) = json.loads(p.stdout)
        self.assertEqual(got["agent"], "scout")
        self.assertEqual([r["run"] for r in got["last"]], ["r3", "r2"])
        self.assertEqual(got["runs"], 4)
        none = cli("show", "scout", "--last", "0", "--data", self.data)
        self.assertIn("last outcomes: none", none.stdout)

    def test_show_with_nothing_recorded_creates_nothing(self):
        for args in (["show"], ["show", "scout"]):
            p = cli("--data", self.data, *args)
            self.assertEqual(p.returncode, 0, p.stderr)
            self.assertIn("no runs recorded", p.stdout)
        self.assertFalse(os.path.exists(self.data))

    def test_no_option_takes_free_text(self):
        for extra in (["--prompt", "secret plan"], ["--message", "x"], ["--outcome", "I fixed the bug"],
                      ["--tool", "Read"], ["--tool", "Read=many"]):
            p = cli("--data", self.data, "record", "stop", "--agent", "scout", *extra)
            self.assertEqual(p.returncode, 2, extra)
        self.assertFalse(os.path.exists(self.data))


class DataFolder(Base):
    def refused(self, *args, env=None, cwd=None):
        for command in (["show"], ["record", "start", "--agent", "scout"]):
            p = cli(*(command + list(args)), env=env, cwd=cwd)
            self.assertEqual(p.returncode, 2, (command, args, env, p.stdout))
            self.assertIn("sl-ledger:", p.stderr)

    def test_unset_and_empty(self):
        self.refused()
        self.refused("--data", "")
        self.refused(env={"CLAUDE_PLUGIN_DATA": ""})
        self.refused("--data", "", env={"CLAUDE_PLUGIN_DATA": self.data})
        self.assertFalse(os.path.exists(self.data))

    def test_relative_and_dotdot(self):
        self.refused("--data", "data", cwd=self.tmp)
        self.refused("--data", "${CLAUDE_PLUGIN_DATA}", cwd=self.tmp)
        self.refused(env={"CLAUDE_PLUGIN_DATA": "data"}, cwd=self.tmp)
        self.refused("--data", self.tmp + "/x/../data")
        self.assertEqual(os.listdir(self.tmp), [])

    def test_root_and_file(self):
        with self.assertRaises(ledger.LedgerError):
            ledger.data_dir("/")
        path = os.path.join(self.tmp, "file")
        self.write(path, "keep")
        self.refused("--data", path)
        self.assertEqual(self.read(path), "keep")

    def test_linked_data_folder_in_every_spelling(self):
        target = os.path.join(self.tmp, "target")
        os.mkdir(target)
        os.symlink(target, self.data)
        for spelled in (self.data, self.data + "/", self.data + "/."):
            self.refused("--data", spelled)
        self.assertEqual(os.listdir(target), [])

    def test_linked_agents_or_agent_folder(self):
        target = os.path.join(self.tmp, "target")
        os.mkdir(target)
        for part in (("agents",), ("agents", "scout")):
            shutil.rmtree(self.data, True)
            link = os.path.join(self.data, *part)
            os.makedirs(os.path.dirname(link))
            os.symlink(target, link)
            self.assertEqual(cli("--data", self.data, "record", "start", "--agent", "scout").returncode, 2, part)
            with self.assertRaises(ValueError):
                ledger.read_journal(self.data, "scout")
            self.assertEqual(os.listdir(target), [])

    def test_a_link_to_another_agent_inside_the_data_folder_is_refused(self):
        self.stop("other", outcome="done")
        os.symlink(os.path.join(self.data, "agents", "other"), os.path.join(self.data, "agents", "scout"))
        before = self.read(self.agent_file("journal.jsonl", "other"))
        with self.assertRaises(ledger.LedgerError):
            self.stop(outcome="done")
        self.assertEqual(self.read(self.agent_file("journal.jsonl", "other")), before)

    def test_an_agents_folder_linked_inside_the_data_folder_is_refused(self):
        elsewhere = os.path.join(self.data, "elsewhere")
        os.makedirs(elsewhere)
        os.symlink(elsewhere, os.path.join(self.data, "agents"))
        with self.assertRaises(ledger.LedgerError):
            self.stop()
        with self.assertRaises(ledger.LedgerError):
            ledger.read_journal(self.data, "scout")
        self.assertEqual(os.listdir(elsewhere), [])

    def test_linked_files_are_not_written_through(self):
        outside = os.path.join(self.tmp, "outside")
        for name in ("journal.jsonl", "state.json", "usage.json", ".lock"):
            for make in (os.symlink, os.link):
                if make is os.link and name != "journal.jsonl":
                    continue                      # a hard link matters only where the ledger appends in place
                shutil.rmtree(self.data, True)
                self.write(outside, "keep\n")
                os.makedirs(os.path.dirname(self.agent_file(name)))
                make(outside, self.agent_file(name))
                p = cli("--data", self.data, "record", "stop", "--agent", "scout")
                self.assertEqual(p.returncode, 2, (name, make.__name__, p.stdout))
                self.assertEqual(self.read(outside), "keep\n", (name, make.__name__))

    def test_agent_names_cannot_leave_the_folder(self):
        for bad in ("../x", "a/b", ".hidden", "", "a b", "scout\n", "a:", "x" * 101):
            with self.assertRaises(ledger.LedgerError, msg=repr(bad)):
                ledger.record(self.data, bad, "start")
        self.assertFalse(os.path.exists(self.data))
        self.assertEqual(ledger.agent_id("Utility:Builder"), "utility+builder")


class Privacy(Base):
    def test_rows_hold_only_the_fixed_fields(self):
        ledger.record(self.data, "scout", "start", session="s1", run="r1")
        self.stop(session="s1", run="r1", turns=2, tools={"Read": 1})
        start, stop = [json.loads(x) for x in self.read(self.agent_file("journal.jsonl")).splitlines()]
        self.assertEqual(set(start), START_KEYS)
        self.assertEqual(set(stop), STOP_KEYS)
        self.assertEqual(stop["outcome"], "unknown")

    def test_a_tool_name_that_is_text_is_counted_as_other(self):
        self.stop(tools={"cat /etc/passwd": 2, "please summarise the file": 1, "mcp__srv__tool": 4})
        everything = "".join(self.read(self.agent_file(f)) for f in ("journal.jsonl", "state.json", "usage.json"))
        self.assertNotIn("passwd", everything)
        self.assertNotIn("summarise", everything)
        self.assertEqual(ledger.summary(self.data, "scout")["tools"], {"other": 3, "mcp__srv__tool": 4})

    def test_ids_and_outcomes_that_are_text_are_refused(self):
        bad = ({"session": "fix the login bug"}, {"run": "a/b"}, {"session": "s" * 101}, {"outcome": "it worked"},
               {"turns": -1}, {"turns": "3"}, {"turns": True}, {"tools": {"Read": -1}}, {"tools": {"Read": "x"}})
        for kw in bad:
            with self.assertRaises(ledger.LedgerError, msg=kw):
                self.stop(**kw)
        for kw in ({"turns": 1}, {"tools": {"Read": 1}}, {"outcome": "done"}):
            with self.assertRaises(ledger.LedgerError, msg=kw):
                ledger.record(self.data, "scout", "start", **kw)
        with self.assertRaises(ledger.LedgerError):
            ledger.record(self.data, "scout", "pause")
        self.assertFalse(os.path.exists(self.data))

    def test_a_secret_shaped_id_name_or_tool_never_reaches_a_file(self):
        github = "ghp_" + "a1B2" * 9                    # built here so no scanner sees a token in this file
        anthropic = "sk-ant-" + "Ab1" * 12
        jwt = ".".join(("eyJ" + "a1B2" * 3, "eyJ" + "c3D4" * 3, "e5F6" * 3))
        for secret in (github, anthropic, jwt):
            for name, kw in (("scout", {"session": secret}), ("scout", {"run": secret}), (secret, {}),
                             ("utility:" + secret, {})):
                with self.assertRaises(ledger.LedgerError, msg=(secret[:4], sorted(kw))) as caught:
                    ledger.record(self.data, name, "stop", **kw)
                self.assertNotIn(secret, str(caught.exception))
        self.assertFalse(os.path.exists(self.data))
        row = self.stop(tools={github: 2, "mcp__srv__" + anthropic: 1, "Read": 1})
        self.assertEqual(row["tools"], {"other": 3, "Read": 1})
        everything = "".join(self.read(self.agent_file(f)) for f in ("journal.jsonl", "state.json", "usage.json"))
        self.assertNotIn(github, everything)
        self.assertNotIn(anthropic, everything)

    def test_the_ids_claude_code_uses_are_not_taken_for_secrets(self):
        row = self.stop(session="0f8fad5b-d9cb-469f-a165-70867728950e", run="a92ad79b956147277" * 3)
        self.assertEqual(row["n"], 1)

    def test_fields_added_by_hand_are_never_returned_or_printed(self):
        row = {"v": 1, "n": 1, "ts": "2026-12-04T10:00:00Z", "event": "stop", "session": "", "run": "",
               "outcome": "done", "turns": 1, "tools": {}}
        lines = [dict(row, prompt="LEAK1"), dict(row, n=2, run="\x1b]0;LEAK2\x07"), dict(row, n=3, outcome="LEAK3"),
                 dict(row, n=4, tools={"LEAK4 text": 1})]
        self.write(self.agent_file("journal.jsonl"), "".join(json.dumps(x) + "\n" for x in lines) + "LEAK5\n[]\n")
        self.write(self.agent_file("state.json"), json.dumps({"v": 1, "agent": "LEAK6 \x1b[2J",
                                                              "outcomes": {"LEAK7": 1}}))
        self.write(self.agent_file("usage.json"), json.dumps({"v": 1, "tools": {"LEAK8 \x1b": 1}}))
        out = cli("--data", self.data).stdout + cli("--data", self.data, "show", "--json").stdout
        self.assertNotIn("LEAK", out)
        self.assertNotIn("\x1b", out)
        (only,) = ledger.read_journal(self.data, "scout")
        self.assertEqual(set(only), STOP_KEYS)


class Counting(Base):
    def test_n_grows_and_counters_add_up(self):
        ns = [ledger.record(self.data, "scout", "start", run="a")["n"],
              self.stop(run="a", outcome="done", turns=3, tools={"Read": 2})["n"],
              self.stop(run="b", outcome="blocked", turns=5, tools={"Read": 1, "Grep": 4})["n"]]
        self.assertEqual(ns, [1, 2, 3])
        self.assertEqual([r["n"] for r in ledger.read_journal(self.data, "scout")], ns)
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["starts"], s["runs"], s["turns"], s["tool_calls"]), (1, 2, 8, 7))
        self.assertEqual(s["tools"], {"Read": 3, "Grep": 4})
        self.assertEqual(s["outcomes"], {"done": 1, "blocked": 1})
        self.assertEqual([r["run"] for r in ledger.last_outcomes(self.data, "scout")], ["b", "a"])

    def test_a_run_that_stops_again_is_counted_once_with_the_increase(self):
        self.stop(session="s", run="a", outcome="blocked", turns=3, tools={"Read": 2})
        self.stop(session="s", run="a", outcome="done", turns=5, tools={"Read": 2, "Edit": 1})
        self.stop(session="s", run="a", outcome="done", turns=5, tools={"Read": 2, "Edit": 1})
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["runs"], s["turns"], s["tool_calls"]), (1, 5, 3))
        self.assertEqual(s["tools"], {"Read": 2, "Edit": 1})
        self.assertEqual(s["outcomes"], {"done": 1})
        self.assertEqual([r["n"] for r in s["last"]], [3])

    def test_a_stop_that_reports_less_does_not_make_the_next_one_count_twice(self):
        for turns in (5, 0, 5, 3, 6):                     # 0: a repeated stop that could not read its counts
            self.stop(session="s", run="a", outcome="done", turns=turns, tools={"Read": turns} if turns else None)
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["runs"], s["turns"], s["tool_calls"]), (1, 6, 6))
        self.assertEqual(s["tools"], {"Read": 6})
        self.assertEqual(s["outcomes"], {"done": 1})

    def test_a_tool_that_leaves_other_between_stops_is_not_counted_twice(self):
        first = {"T%02d" % i: 10 for i in range(ledger.ENTRY_TOOLS - 1)}
        first.update(X=1, Y=1)                            # both are past the row cap, so both are in "other"
        later = dict(first, X=20)                         # X now has its own name in the row
        self.stop(session="s", run="a", tools=first)
        self.stop(session="s", run="a", tools=later)
        s = ledger.summary(self.data, "scout")
        self.assertEqual(s["tool_calls"], sum(later.values()))
        self.assertEqual(sum(s["tools"].values()), sum(later.values()))

    def test_same_run_id_in_another_session_or_no_run_id_is_a_new_run(self):
        self.stop(session="s1", run="a", turns=1)
        self.stop(session="s2", run="a", turns=1)
        self.stop(turns=1)
        self.stop(turns=1)
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["runs"], s["turns"]), (4, 4))
        self.assertEqual(len(s["last"]), 4)

    def test_n_is_not_reused_when_state_is_lost(self):
        self.stop()
        self.stop()
        os.remove(self.agent_file("state.json"))
        self.assertEqual(self.stop()["n"], 3)

    def test_n_is_not_reused_when_the_journal_is_lost(self):
        self.stop()
        self.stop()
        os.remove(self.agent_file("journal.jsonl"))
        self.assertEqual(self.stop()["n"], 3)

    def test_a_row_cut_short_does_not_swallow_the_next_one(self):
        self.stop(turns=1)
        with open(self.agent_file("journal.jsonl"), "a", encoding="utf-8") as fh:
            fh.write('{"v":1,"n":')
        self.stop(turns=2)
        self.assertEqual([r["turns"] for r in ledger.read_journal(self.data, "scout")], [1, 2])

    def test_unknown_keys_in_state_and_usage_survive(self):
        self.stop()
        for name in ("state.json", "usage.json"):
            obj = json.loads(self.read(self.agent_file(name)))
            obj["later"] = {"kept": 1}
            self.write(self.agent_file(name), json.dumps(obj))
        self.stop()
        for name in ("state.json", "usage.json"):
            self.assertEqual(json.loads(self.read(self.agent_file(name)))["later"], {"kept": 1}, name)

    def test_a_broken_state_or_usage_file_is_never_overwritten(self):
        broken = ("not json", "[]", '{"v": 2}', '{"v": 1, "runs": "many", "tools": []}', "[" * 100000)
        for name in ("state.json", "usage.json"):
            for text in broken:
                shutil.rmtree(self.data, True)
                self.write(self.agent_file(name), text)
                with self.assertRaises(ValueError, msg=(name, text[:20])):
                    self.stop()
                self.assertEqual(self.read(self.agent_file(name)), text)
                self.assertFalse(os.path.exists(self.agent_file("journal.jsonl")))

    def test_one_broken_agent_does_not_hide_the_others(self):
        self.stop("good", outcome="done")
        self.write(self.agent_file("state.json", "bad"), "not json")
        p = cli("--data", self.data)
        self.assertEqual(p.returncode, 2)
        self.assertIn("agent good", p.stdout)
        self.assertIn("bad", p.stderr)


class Caps(Base):
    def test_the_journal_stays_under_the_cap_and_keeps_the_newest_rows(self):
        with mock.patch.object(ledger, "JOURNAL_CAP", 2000):
            for i in range(60):
                self.stop(run="r%d" % i, turns=1)
                self.assertLessEqual(os.path.getsize(self.agent_file("journal.jsonl")), 2000)
            rows = ledger.read_journal(self.data, "scout")
        self.assertGreater(len(rows), 3)
        self.assertEqual([r["n"] for r in rows], list(range(61 - len(rows), 61)))
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["runs"], s["turns"]), (60, 60))

    def test_an_oversized_file_is_refused_not_replaced(self):
        for name, size in (("journal.jsonl", 4 * ledger.JOURNAL_CAP + 1), ("state.json", ledger.STATE_CAP + 1)):
            shutil.rmtree(self.data, True)
            self.write(self.agent_file(name), " " * size)
            with self.assertRaises(ValueError, msg=name):
                self.stop()
            self.assertEqual(os.path.getsize(self.agent_file(name)), size)

    def test_tool_names_are_capped_per_row_and_per_agent(self):
        many = {"T%03d" % i: 1 for i in range(80)}
        many["Busy"] = 9
        row = self.stop(tools=many)
        self.assertEqual(len(row["tools"]), ledger.ENTRY_TOOLS)
        self.assertEqual(row["tools"]["Busy"], 9)
        self.assertEqual(sum(row["tools"].values()), 89)
        with mock.patch.object(ledger, "USAGE_TOOLS", 60):
            self.stop(tools={"N%03d" % i: 1 for i in range(40)})
        tools = ledger.summary(self.data, "scout")["tools"]
        self.assertEqual(len(tools), 61)                 # 60 names and "other"
        self.assertEqual(sum(tools.values()), 129)


class Locking(Base):
    def test_parallel_writers_lose_nothing(self):
        argv = [sys.executable, "-I", "-c",
                "import sys; sys.path.insert(0, sys.argv[1]); import ledger\n"
                "for i in range(15):\n"
                "    ledger.record(sys.argv[2], 'scout', 'stop', run=sys.argv[3] + str(i), turns=1,\n"
                "                  tools={'Read': 1}, wait=60)\n",
                os.path.join(PLUGIN, "lib"), self.data]
        procs = [subprocess.Popen(argv + ["w%d-" % w], stderr=subprocess.PIPE) for w in range(6)]
        results = [(p.communicate(timeout=120)[1], p.returncode) for p in procs]    # wait for all before judging
        for err, code in results:
            self.assertEqual(code, 0, err)
        s = ledger.summary(self.data, "scout")
        self.assertEqual((s["runs"], s["turns"], s["tool_calls"]), (90, 90, 90))
        self.assertEqual(sorted(r["n"] for r in ledger.read_journal(self.data, "scout")), list(range(1, 91)))

    def test_creating_the_lock_file_is_tried_again_after_enoent(self):
        real, calls = ledger.safefs.open_append_fd, []

        def flaky(root, path):
            calls.append(path)
            if len(calls) < 3:
                raise FileNotFoundError(2, "No such file or directory", ".lock")
            return real(root, path)

        with mock.patch.object(ledger.safefs, "open_append_fd", flaky):
            self.stop()
        self.assertEqual(len(calls), 3)
        self.assertEqual(ledger.summary(self.data, "scout")["runs"], 1)

    def test_a_held_lock_gives_up_after_the_wait(self):
        with ledger.locked(self.data, "scout"):
            with self.assertRaises(ledger.LedgerError):
                self.stop(wait=0.1)
            self.assertFalse(os.path.exists(self.agent_file("journal.jsonl")))
        self.stop(wait=0.1)
        self.assertEqual(ledger.summary(self.data, "scout")["runs"], 1)


if __name__ == "__main__":
    unittest.main()
