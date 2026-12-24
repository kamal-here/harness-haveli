"""V6: hooks/ledger_hook.py keeps the ledger current from Stop, SubagentStop and SessionStart, and never blocks or prints.

Every test runs the real hook script through scripts/pyrun as a subprocess with a temp HOME and data dir, never the real
~/.claude. HOOK and PYRUN can be pointed at a copy of the plugin (VL_PLUGIN_UNDER_TEST) for the mutation check.
"""
import ast
import importlib.util
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.environ.get("VL_PLUGIN_UNDER_TEST") or os.path.dirname(HERE)
FIX = os.path.join(HERE, "fixtures")
PYRUN = os.path.join(PLUGIN, "scripts", "pyrun")
HOOK = os.path.join(PLUGIN, "hooks", "ledger_hook.py")
HOOKS_JSON = os.path.join(PLUGIN, "hooks", "hooks.json")
LIB = os.path.join(PLUGIN, "lib")


def asst(rid, out, model="model-beta"):
    return json.dumps({"type": "assistant", "requestId": rid, "sessionId": "sess-0001", "message": {
        "model": model, "usage": {"input_tokens": 1, "output_tokens": out}}}) + "\n"


def load_hook():
    """The hook module loaded in this process (its functions are called directly by a few tests)."""
    spec = importlib.util.spec_from_file_location("ledger_hook_under_test", HOOK)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def load_ingest():
    if LIB not in sys.path:
        sys.path.insert(0, LIB)
    spec = importlib.util.spec_from_file_location("vl_ingest_under_test", os.path.join(LIB, "vl_ingest.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.base = os.path.realpath(self._tmp.name)
        self.home = os.path.join(self.base, "home")
        self.projects = os.path.join(self.home, ".claude", "projects")
        self.proj = os.path.join(self.projects, "proj-x")
        self.outside = os.path.join(self.base, "outside")
        self.data = os.path.join(self.base, "data")
        self.subdir = os.path.join(self.proj, "sess-0001", "subagents")
        for d in (self.subdir, self.outside, self.data):
            os.makedirs(d)
        self.session = os.path.join(self.proj, "sess-0001.jsonl")
        shutil.copy(os.path.join(FIX, "session.jsonl"), self.session)

    # -- fixtures
    def add_agent(self, aid="a1", meta=True, proj=None):
        sub = os.path.join(proj or self.proj, "sess-0001", "subagents")
        os.makedirs(sub, exist_ok=True)
        path = os.path.join(sub, "agent-%s.jsonl" % aid)
        shutil.copy(os.path.join(FIX, "agent.jsonl"), path)
        if meta:
            shutil.copy(os.path.join(FIX, "agent.meta.json"), os.path.join(sub, "agent-%s.meta.json" % aid))
        return path

    def add_session(self, name, proj=None, text=None):
        path = os.path.join(proj or self.proj, name + ".jsonl")
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(text if text is not None else asst("req_" + name, 5))
        return path

    # -- running the hook
    def env(self, extra=None, data=True):
        env = {k: v for k, v in os.environ.items()
               if k not in ("SL_REVIEW", "CLAUDE_CONFIG_DIR", "CLAUDE_PLUGIN_DATA", "VL_HOOK_BUDGET", "CLAUDE_PROJECT_DIR")}
        env["HOME"] = self.home
        if data:
            env["CLAUDE_PLUGIN_DATA"] = self.data
        env.update(extra or {})
        return env

    def run_hook(self, mode, event=None, stdin=None, env=None, data_arg="auto", timeout=60):
        if data_arg == "auto":
            data_arg = self.data
        args = [mode] + (["--data", data_arg] if data_arg is not None else [])
        data = stdin if stdin is not None else json.dumps(event if event is not None else {})
        if isinstance(data, str):
            data = data.encode("utf-8")
        return subprocess.run(["/bin/sh", PYRUN, HOOK] + args, input=data, capture_output=True, env=env or self.env(),
                              cwd=self.base, timeout=timeout)

    def stop(self, path=None, **kw):
        return self.run_hook("stop", {"hook_event_name": "Stop", "session_id": "sess-0001", "cwd": self.base,
                                      "transcript_path": path or self.session}, **kw)

    def subagent_stop(self, agent_path=None, agent_id=None, **kw):
        ev = {"hook_event_name": "SubagentStop", "session_id": "sess-0001", "cwd": self.base,
              "transcript_path": self.session}
        if agent_path is not None:
            ev["agent_transcript_path"] = agent_path
        if agent_id is not None:
            ev["agent_id"] = agent_id
        return self.run_hook("subagent-stop", ev, **kw)

    def sweep(self, path=None, **kw):
        return self.run_hook("sweep", {"hook_event_name": "SessionStart", "session_id": "sess-0002", "cwd": self.base,
                                       "transcript_path": path or os.path.join(self.proj, "sess-0002.jsonl"),
                                       "source": "startup"}, **kw)

    # -- reading the result
    def rows(self):
        p = os.path.join(self.data, "rows.jsonl")
        if not os.path.exists(p):
            return []
        with open(p) as f:
            return [json.loads(l) for l in f if l.strip()]

    def cursors(self):
        p = os.path.join(self.data, "cursors.json")
        if not os.path.exists(p):
            return {}
        with open(p) as f:
            return json.load(f)

    def data_files(self):
        return sorted(os.listdir(self.data))

    def assertSilent(self, r):
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(r.stdout, b"")
        self.assertEqual(r.stderr, b"")

    def assertUntouched(self):
        """Nothing was written: no rows, no cursors, no lock."""
        self.assertEqual(self.data_files(), [])

    def write_lock(self, text, age=0.0):
        p = os.path.join(self.data, "hooks.lock")
        with open(p, "w") as f:
            f.write(text)
        if age:
            t = time.time() - age
            os.utime(p, (t, t))
        return p


class StopTests(Base):
    def test_stop_ingests_the_session_transcript(self):
        r = self.stop()
        self.assertSilent(r)
        rows = self.rows()
        self.assertEqual(sorted(x["request_id"] for x in rows), ["req_A", "req_B", "req_C"])
        self.assertEqual({x["session"] for x in rows}, {"sess-0001"})
        self.assertIn(self.session, self.cursors())
        self.assertEqual(self.data_files(), ["cursors.json", "rows.jsonl"])   # the lock is gone

    def test_stop_stores_no_content(self):
        self.stop()
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            self.assertNotIn("SECRET", f.read())

    def test_second_stop_adds_nothing_and_new_lines_are_read_once(self):
        self.stop()
        self.stop()
        self.assertEqual(len(self.rows()), 3)
        with open(self.session, "a") as f:
            f.write(asst("req_D", 4))
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 4)

    def test_stop_with_a_wrong_event_name_still_follows_the_mode_only(self):
        r = self.run_hook("stop", {"hook_event_name": "Whatever", "transcript_path": self.session})
        self.assertSilent(r)
        self.assertEqual(len(self.rows()), 3)

    def test_unknown_mode_does_nothing(self):
        self.assertSilent(self.run_hook("bogus", {"transcript_path": self.session}))
        self.assertSilent(self.run_hook("", {"transcript_path": self.session}))
        self.assertUntouched()

    def test_projects_folder_that_is_a_link_is_followed(self):
        real = os.path.join(self.base, "real-projects")
        os.rename(self.projects, real)
        os.symlink(real, self.projects)
        self.assertSilent(self.stop(os.path.join(self.projects, "proj-x", "sess-0001.jsonl")))
        self.assertEqual(len(self.rows()), 3)

    def test_claude_config_dir_names_the_projects_folder(self):
        cfg = os.path.join(self.base, "cfg")
        os.makedirs(os.path.join(cfg, "projects", "p"))
        path = os.path.join(cfg, "projects", "p", "s.jsonl")
        shutil.copy(self.session, path)
        env = self.env({"CLAUDE_CONFIG_DIR": cfg})
        self.assertSilent(self.stop(path, env=env))
        self.assertEqual(len(self.rows()), 3)
        shutil.rmtree(self.data)
        os.makedirs(self.data)
        self.assertSilent(self.stop(self.session, env=env))           # HOME's projects folder no longer counts
        self.assertUntouched()

    def test_relative_claude_config_dir_does_nothing(self):
        self.assertSilent(self.stop(env=self.env({"CLAUDE_CONFIG_DIR": "relative/dir"})))
        self.assertUntouched()


class SubagentStopTests(Base):
    def test_agent_file_joins_its_session_with_the_type_from_meta(self):
        path = self.add_agent()
        r = self.subagent_stop(agent_path=path)
        self.assertSilent(r)
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["session"], rows[0]["project"], rows[0]["agent"], rows[0]["agent_type"]),
                         ("sess-0001", "proj-x", "a1", "reviewer-fake"))
        self.assertEqual(rows[0]["output"], 9)
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            self.assertNotIn("SECRET", f.read())

    def test_agent_path_derived_from_agent_id(self):
        self.add_agent("abc-1")
        self.assertSilent(self.subagent_stop(agent_id="abc-1"))
        self.assertEqual([r["agent"] for r in self.rows()], ["abc-1"])

    def test_missing_meta_gives_unknown_and_a_later_sweep_fixes_it(self):
        path = self.add_agent(meta=False)
        self.subagent_stop(agent_path=path)
        self.assertEqual(self.rows()[0]["agent_type"], "unknown")
        shutil.copy(os.path.join(FIX, "agent.meta.json"), path[:-len(".jsonl")] + ".meta.json")
        self.assertSilent(self.sweep())
        self.assertEqual({r["agent_type"] for r in self.rows() if r.get("agent")}, {"reviewer-fake"})

    def test_event_without_agent_info_ingests_the_session_transcript(self):
        self.assertSilent(self.subagent_stop())
        self.assertEqual(len(self.rows()), 3)

    def test_agent_file_outside_projects_does_nothing(self):
        sub = os.path.join(self.outside, "sess", "subagents")
        os.makedirs(sub)
        out = os.path.join(sub, "agent-x.jsonl")
        shutil.copy(os.path.join(FIX, "agent.jsonl"), out)
        self.assertSilent(self.subagent_stop(agent_path=out))
        self.assertUntouched()

    def test_agent_path_that_is_not_an_agent_file_does_nothing(self):
        self.assertSilent(self.subagent_stop(agent_path=self.session))
        self.assertUntouched()

    def test_agent_id_cannot_walk_out_of_the_session_folder(self):
        os.makedirs(os.path.join(self.outside, "subagents"))
        shutil.copy(os.path.join(FIX, "agent.jsonl"), os.path.join(self.outside, "subagents", "agent-evil.jsonl"))
        for bad in ("../../../../outside/subagents/agent-evil", "a/b", "..", "", 5, ["a"], None, "x\0y"):
            r = self.subagent_stop(agent_id=bad)
            self.assertSilent(r)
        self.assertFalse([r for r in self.rows() if r.get("agent")])

    def test_agent_id_cannot_reach_another_projects_agent_file(self):
        other = os.path.join(self.projects, "proj-y")
        self.add_agent("z", proj=other)
        aid = "x/../../../../proj-y/sess-0001/subagents/agent-z"       # lands on a real agent file inside projects
        self.assertSilent(self.subagent_stop(agent_id=aid))
        self.assertFalse([r for r in self.rows() if r.get("agent")])

    def test_linked_agent_file_is_refused(self):
        real = os.path.join(self.outside, "real.jsonl")
        shutil.copy(os.path.join(FIX, "agent.jsonl"), real)
        link = os.path.join(self.subdir, "agent-l.jsonl")
        os.symlink(real, link)
        self.assertSilent(self.subagent_stop(agent_path=link))
        self.assertUntouched()


class SweepTests(Base):
    def test_sweep_picks_up_new_files_of_a_known_project(self):
        self.stop()
        self.assertEqual(len(self.rows()), 3)
        self.add_session("sess-new")
        self.add_agent()
        r = self.sweep()
        self.assertSilent(r)
        ids = sorted(x["request_id"] for x in self.rows())
        self.assertEqual(ids, ["req_A", "req_B", "req_C", "req_S1", "req_sess-new"])
        self.assertSilent(self.sweep())
        self.assertEqual(len(self.rows()), 5)                          # a second sweep adds nothing

    def test_first_sweep_uses_the_folder_of_the_event_path(self):
        self.assertSilent(self.sweep())                                # no cursors yet; the file named need not exist
        self.assertEqual(len(self.rows()), 3)

    def test_sweep_reads_the_project_folders_named_by_the_cursors(self):
        other = os.path.join(self.projects, "proj-y")
        self.add_session("sy", proj=other)
        self.stop(os.path.join(other, "sy.jsonl"))
        self.assertEqual(len(self.rows()), 1)
        self.add_session("sy2", proj=other)
        self.assertSilent(self.sweep())                                # proj-y comes from the cursors, proj-x from the event
        self.assertEqual(sorted(x["request_id"] for x in self.rows()),
                         ["req_A", "req_B", "req_C", "req_sy", "req_sy2"])

    def test_sweep_leaves_a_project_not_named_by_cursor_or_event_alone(self):
        self.add_session("sz", proj=os.path.join(self.projects, "proj-z"))
        self.assertSilent(self.sweep())
        self.assertNotIn("req_sz", [x["request_id"] for x in self.rows()])

    def test_sweep_ignores_cursor_keys_outside_the_projects_folder(self):
        out = os.path.join(self.outside, "o")
        os.makedirs(out)
        shutil.copy(self.session, os.path.join(out, "evil.jsonl"))
        with open(os.path.join(self.data, "cursors.json"), "w") as f:
            json.dump({os.path.join(out, "evil.jsonl"): {"pos": 0}, "relative/x.jsonl": {"pos": 0}, "/": 1, 5: 1}, f)
        self.assertSilent(self.sweep())
        self.assertEqual(len(self.rows()), 3)                          # only the event's own project
        self.assertEqual(self.cursors()[os.path.join(out, "evil.jsonl")], {"pos": 0})  # never read, never advanced

    def test_sweep_skips_linked_files_and_linked_folders(self):
        real = os.path.join(self.outside, "real.jsonl")
        with open(real, "w") as f:
            f.write(asst("req_LINKED", 1))
        os.symlink(real, os.path.join(self.proj, "linkfile.jsonl"))
        linkdir = os.path.join(self.proj, "linkdir")
        os.symlink(self.outside, linkdir)
        evil = os.path.join(self.projects, "evil-proj")
        os.symlink(self.outside, evil)
        self.assertSilent(self.sweep())
        self.assertSilent(self.sweep(os.path.join(evil, "real.jsonl")))
        self.assertNotIn("req_LINKED", [x["request_id"] for x in self.rows()])
        self.assertEqual(len(self.rows()), 3)

    def test_sweep_does_not_hang_on_a_fifo_named_like_a_transcript(self):
        os.mkfifo(os.path.join(self.proj, "pipe.jsonl"))
        self.assertSilent(self.sweep(timeout=20))
        self.assertEqual(len(self.rows()), 3)

    def test_sweep_with_nothing_to_read_writes_nothing(self):
        shutil.rmtree(self.proj)
        self.assertSilent(self.sweep())
        self.assertUntouched()


class BadInput(Base):
    def assertNothing(self, r):
        self.assertSilent(r)
        self.assertUntouched()

    def test_empty_and_junk_stdin(self):
        for mode in ("stop", "subagent-stop", "sweep"):
            for junk in (b"", b"   ", b"not json", b"{", b"\xff\xfe\x00junk", b"{'a': 1}", b"null", b"[]", b"[1,2]",
                         b"5", b'"transcript_path"', b"true"):
                self.assertNothing(self.run_hook(mode, stdin=junk))

    def test_huge_stdin_does_nothing(self):
        pad = "x" * (1024 * 1024 + 10)
        ev = json.dumps({"transcript_path": self.session, "pad": pad})
        for mode in ("stop", "subagent-stop", "sweep"):
            self.assertNothing(self.run_hook(mode, stdin=ev))
        ok = json.dumps({"transcript_path": self.session, "pad": "x" * 1000})
        self.assertSilent(self.run_hook("stop", stdin=ok))                  # the same event under the cap works
        self.assertEqual(len(self.rows()), 3)

    def test_a_whole_event_followed_by_padding_over_the_cap_does_nothing(self):
        ev = json.dumps({"transcript_path": self.session})
        self.assertNothing(self.run_hook("stop", stdin=ev + " " * (1024 * 1024 + 100)))

    def test_deeply_nested_json_does_nothing(self):
        self.assertNothing(self.run_hook("stop", stdin="[" * 100000 + "]" * 100000))
        self.assertNothing(self.run_hook("stop", stdin='{"a":' * 50000 + "1" + "}" * 50000))

    def test_wrong_types(self):
        for bad in (5, 1.5, True, None, [], [self.session], {"a": 1}, "", "relative.jsonl", "s.jsonl",
                    self.session + "\0", "\0", "x" * 5000 + ".jsonl", self.session[:-6], "~/x.jsonl"):
            self.assertNothing(self.run_hook("stop", {"transcript_path": bad}))
            self.assertNothing(self.run_hook("subagent-stop", {"transcript_path": bad, "agent_id": bad,
                                                                 "agent_transcript_path": bad}))

    def test_missing_transcript_path_key(self):
        self.assertNothing(self.run_hook("stop", {"session_id": "s", "cwd": self.base}))
        self.assertNothing(self.run_hook("stop", {}))

    def test_session_start_with_junk_stdin_does_not_sweep(self):
        self.stop()
        before = self.rows()
        self.add_session("sess-new")
        self.assertSilent(self.run_hook("sweep", stdin=b"junk"))
        self.assertEqual(self.rows(), before)


class PathOutsideProjects(Base):
    def assertRefused(self, path, mode="stop"):
        if mode == "stop":
            r = self.stop(path)
        else:
            r = self.subagent_stop(agent_path=path)
        self.assertSilent(r)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.cursors(), {})

    def test_file_outside_projects(self):
        out = os.path.join(self.outside, "s.jsonl")
        shutil.copy(self.session, out)
        self.assertRefused(out)

    def test_dotdot_out_of_projects(self):
        out = os.path.join(self.outside, "s.jsonl")
        shutil.copy(self.session, out)
        self.assertRefused(os.path.join(self.proj, "..", "..", "..", "..", "outside", "s.jsonl"))
        self.assertRefused(os.path.join(self.projects, "proj-x", "..", "..", "..", "outside", "s.jsonl"))

    def test_sibling_folder_with_the_same_prefix(self):
        evil = self.projects + "-evil"
        os.makedirs(os.path.join(evil, "p"))
        out = os.path.join(evil, "p", "s.jsonl")
        shutil.copy(self.session, out)
        self.assertRefused(out)

    def test_the_projects_folder_itself_and_a_folder_named_jsonl(self):
        self.assertRefused(self.projects + ".jsonl")
        os.makedirs(os.path.join(self.proj, "dir.jsonl"))
        self.assertRefused(os.path.join(self.proj, "dir.jsonl"))

    def test_not_a_jsonl_file(self):
        txt = os.path.join(self.proj, "notes.txt")
        shutil.copy(self.session, txt)
        self.assertRefused(txt)

    def test_missing_file(self):
        self.assertRefused(os.path.join(self.proj, "nope.jsonl"))

    def test_fifo_is_refused_without_hanging(self):
        fifo = os.path.join(self.proj, "pipe.jsonl")
        os.mkfifo(fifo)
        r = self.stop(fifo, timeout=20)
        self.assertSilent(r)
        self.assertEqual(self.rows(), [])

    def test_device_is_refused(self):
        if not os.path.exists("/dev/null"):
            self.skipTest("no /dev/null")
        os.symlink("/dev/null", os.path.join(self.proj, "dev.jsonl"))
        self.assertRefused(os.path.join(self.proj, "dev.jsonl"))

    def test_file_link_is_refused(self):
        real = os.path.join(self.outside, "real.jsonl")
        shutil.copy(self.session, real)
        link = os.path.join(self.proj, "link.jsonl")
        os.symlink(real, link)
        self.assertRefused(link)

    def test_file_link_to_a_file_inside_projects_is_refused_too(self):
        link = os.path.join(self.proj, "link.jsonl")
        os.symlink(self.session, link)
        self.assertRefused(link)

    def test_directory_link_is_refused(self):
        shutil.copy(self.session, os.path.join(self.outside, "s.jsonl"))
        os.symlink(self.outside, os.path.join(self.proj, "linkdir"))
        self.assertRefused(os.path.join(self.proj, "linkdir", "s.jsonl"))
        os.symlink(self.outside, os.path.join(self.projects, "linkproj"))
        self.assertRefused(os.path.join(self.projects, "linkproj", "s.jsonl"))

    def test_directory_link_that_stays_inside_projects_is_refused_too(self):
        os.symlink(self.proj, os.path.join(self.projects, "alias"))
        self.assertRefused(os.path.join(self.projects, "alias", "sess-0001.jsonl"))

    def test_dangling_link_is_refused(self):
        link = os.path.join(self.proj, "dangling.jsonl")
        os.symlink(os.path.join(self.outside, "nope.jsonl"), link)
        self.assertRefused(link)

    def test_subagent_file_outside_or_linked(self):
        sub = os.path.join(self.outside, "s", "subagents")
        os.makedirs(sub)
        out = os.path.join(sub, "agent-o.jsonl")
        shutil.copy(os.path.join(FIX, "agent.jsonl"), out)
        self.assertRefused(out, mode="subagent")
        os.symlink(os.path.join(self.outside, "s"), os.path.join(self.proj, "sess-9"))
        self.assertRefused(os.path.join(self.proj, "sess-9", "subagents", "agent-o.jsonl"), mode="subagent")


class PathFunctions(Base):
    """The path checks called directly: what they hand to the ingest is a regular file below the projects folder."""

    def setUp(self):
        Base.setUp(self)
        self.hook = load_hook()
        self.real = os.path.realpath(self.projects)
        self.roots = (self.projects, self.real)

    def check(self, path):
        return self.hook._transcript(path, self.roots, self.real)

    def test_regular_transcript_is_handed_on(self):
        self.assertEqual(self.check(self.session), self.session)

    def test_link_fifo_device_and_folder_are_not(self):
        os.symlink(self.session, os.path.join(self.proj, "l.jsonl"))
        os.mkfifo(os.path.join(self.proj, "f.jsonl"))
        os.makedirs(os.path.join(self.proj, "d.jsonl"))
        os.symlink("/dev/null", os.path.join(self.proj, "n.jsonl"))
        for name in ("l", "f", "d", "n"):
            self.assertIsNone(self.check(os.path.join(self.proj, name + ".jsonl")), name)

    def test_a_link_on_the_way_is_not_walked(self):
        os.symlink(self.proj, os.path.join(self.projects, "alias"))
        os.symlink(self.outside, os.path.join(self.proj, "out"))
        self.assertIsNone(self.check(os.path.join(self.projects, "alias", "sess-0001.jsonl")))
        self.assertIsNone(self.check(os.path.join(self.proj, "out", "s.jsonl")))

    def test_regular_filter_for_the_sweep(self):
        os.symlink(self.session, os.path.join(self.proj, "l.jsonl"))
        os.mkfifo(os.path.join(self.proj, "f.jsonl"))
        os.makedirs(os.path.join(self.proj, "d.jsonl"))
        paths = [os.path.join(self.proj, n) for n in ("l.jsonl", "f.jsonl", "d.jsonl", "sess-0001.jsonl", "gone.jsonl")]
        self.assertEqual(self.hook._regular(paths), [self.session])

    def test_project_dir_needs_a_real_folder_and_a_file_below_it(self):
        self.assertEqual(self.hook._project_dir(self.session, self.roots, self.real), self.proj)
        self.assertEqual(self.hook._project_dir(os.path.join(self.proj, "x", "y.jsonl"), self.roots, self.real), self.proj)
        self.assertIsNone(self.hook._project_dir(self.proj, self.roots, self.real))      # no file below it
        os.symlink(self.outside, os.path.join(self.projects, "lnk"))
        self.assertIsNone(self.hook._project_dir(os.path.join(self.projects, "lnk", "a.jsonl"), self.roots, self.real))
        self.assertIsNone(self.hook._project_dir(os.path.join(self.outside, "a.jsonl"), self.roots, self.real))


class OpenRace(Base):
    """A folder that passes the path check and is swapped for a link before the ingest opens the file is refused."""

    SWAP = (
        "import io, json, os, shutil, sys\n"
        "import importlib.util\n"
        "spec = importlib.util.spec_from_file_location('h', %(hook)r)\n"
        "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
        "real = h._acquire\n"
        "def swap(d):\n"
        "    shutil.rmtree(%(sub)r); os.symlink(%(out)r, %(sub)r)\n"
        "    return real(d)\n"
        "h._acquire = swap\n"
        "sys.argv = ['h', 'stop', '--data', %(data)r]\n"
        "h.main()\n"
    )

    def test_folder_swapped_for_a_link_after_the_check_is_not_read(self):
        sub = os.path.join(self.proj, "sub")
        out = os.path.join(self.outside, "sub")
        os.makedirs(sub)
        os.makedirs(out)
        with open(os.path.join(sub, "s.jsonl"), "w") as f:
            f.write(asst("req_INSIDE", 1))
        with open(os.path.join(out, "s.jsonl"), "w") as f:
            f.write(asst("req_OUTSIDE", 1))
        code = self.SWAP % {"hook": HOOK, "sub": sub, "out": out, "data": self.data}
        r = subprocess.run([sys.executable, "-I", "-c", code],
                           input=json.dumps({"transcript_path": os.path.join(sub, "s.jsonl")}).encode(),
                           capture_output=True, env=self.env(), cwd=self.base, timeout=60)
        self.assertSilent(r)
        self.assertNotIn("req_OUTSIDE", [x["request_id"] for x in self.rows()])
        self.assertNotIn(os.path.join(sub, "s.jsonl"), self.cursors())

    def test_open_below_walks_without_links(self):
        hook = load_hook()
        real = os.path.realpath(self.projects)
        f, size = hook._open_below(real, self.session)
        with f:
            self.assertEqual(len(f.read()), size)
        shutil.copy(self.session, os.path.join(self.outside, "s.jsonl"))
        os.symlink(self.outside, os.path.join(self.proj, "linkdir"))
        os.symlink(self.session, os.path.join(self.proj, "l.jsonl"))
        os.mkfifo(os.path.join(self.proj, "f.jsonl"))
        for bad in (os.path.join(self.proj, "linkdir", "s.jsonl"), os.path.join(self.proj, "l.jsonl"),
                    os.path.join(self.proj, "f.jsonl"), os.path.join(self.outside, "s.jsonl"),
                    os.path.join(real, "proj-x", "..", "proj-x", "sess-0001.jsonl"), real + "-evil/x.jsonl"):
            with self.assertRaises(OSError, msg=bad):
                hook._open_below(real, bad)


class DataDir(Base):
    def test_data_from_the_environment_only(self):
        r = self.stop(data_arg=None)
        self.assertSilent(r)
        self.assertEqual(len(self.rows()), 3)

    def test_data_from_the_argument_only(self):
        r = self.stop(env=self.env(data=False))
        self.assertSilent(r)
        self.assertEqual(len(self.rows()), 3)

    def test_unset_is_refused(self):
        self.assertSilent(self.stop(env=self.env(data=False), data_arg=None))
        self.assertUntouched()
        written = [n for _, _, files in os.walk(self.base) for n in files if n in ("rows.jsonl", "cursors.json")]
        self.assertEqual(written, [])                                    # no fallback folder (cwd, HOME) either

    def test_empty_is_refused(self):
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": ""}), data_arg=""))
        self.assertUntouched()

    def test_relative_and_unexpanded_are_refused(self):
        for bad in ("data", "./data", "${CLAUDE_PLUGIN_DATA}", "~/data", "/"):
            os.makedirs(os.path.join(self.base, "data"), exist_ok=True)
            self.assertSilent(self.stop(env=self.env(data=False), data_arg=bad))
            self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": bad}), data_arg=None))
        self.assertUntouched()

    def test_relative_argument_is_refused_even_with_a_good_environment(self):
        for bad in ("data", "${CLAUDE_PLUGIN_DATA}"):
            self.assertSilent(self.stop(data_arg=bad))
        self.assertUntouched()

    def test_argument_and_environment_must_agree(self):
        other = os.path.join(self.base, "other")
        os.makedirs(other)
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": other})))
        self.assertUntouched()
        self.assertEqual(os.listdir(other), [])

    def test_data_dir_that_is_a_link_is_refused(self):
        real = os.path.join(self.base, "real-data")
        os.makedirs(real)
        link = os.path.join(self.base, "data-link")
        os.symlink(real, link)
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": link}), data_arg=link))
        self.assertEqual(os.listdir(real), [])

    def test_data_dir_inside_the_projects_folder_is_refused(self):
        inside = os.path.join(self.proj, "data")
        os.makedirs(inside)
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": inside}), data_arg=inside))
        self.assertEqual(os.listdir(inside), [])
        also = os.path.join(self.projects, "never-made")
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": also}), data_arg=also))
        self.assertFalse(os.path.exists(also))
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": self.projects}), data_arg=self.projects))
        self.assertFalse(os.path.exists(os.path.join(self.projects, "rows.jsonl")))

    def test_data_dir_that_is_a_file_is_refused(self):
        f = os.path.join(self.base, "afile")
        with open(f, "w") as h:
            h.write("x")
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": f}), data_arg=f))
        with open(f) as h:
            self.assertEqual(h.read(), "x")

    def test_missing_data_dir_is_created_private(self):
        fresh = os.path.join(self.base, "fresh", "deeper")
        self.assertSilent(self.stop(env=self.env({"CLAUDE_PLUGIN_DATA": fresh}), data_arg=fresh))
        self.assertTrue(os.path.exists(os.path.join(fresh, "rows.jsonl")))


class SafetySwitches(Base):
    def test_sl_review_exits_at_once(self):
        for mode in ("stop", "subagent-stop", "sweep"):
            self.assertSilent(self.run_hook(mode, {"transcript_path": self.session}, env=self.env({"SL_REVIEW": "1"})))
        self.assertUntouched()

    def test_sl_review_0_or_other_values_do_not_stop_it(self):
        self.assertSilent(self.stop(env=self.env({"SL_REVIEW": "0"})))
        self.assertEqual(len(self.rows()), 3)

    def test_sl_review_does_not_even_read_stdin(self):
        # stdin stays open and empty: a hook that read it would wait until the timeout
        p = subprocess.Popen(["/bin/sh", PYRUN, HOOK, "stop", "--data", self.data], stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=self.env({"SL_REVIEW": "1"}),
                             cwd=self.base)
        try:
            p.wait(timeout=20)
            out, err = p.stdout.read(), p.stderr.read()
        finally:
            if p.poll() is None:
                p.kill()
                p.wait()
            p.stdin.close()
            p.stdout.close()
            p.stderr.close()
        self.assertEqual((p.returncode, out, err), (0, b"", b""))

    def test_source_starts_no_program_and_opens_no_network(self):
        with open(HOOK) as f:
            tree = ast.parse(f.read())
        imported = set()
        calls = set()
        bare = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                imported.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom):
                imported.add((node.module or "").split(".")[0])
            elif isinstance(node, ast.Call):
                fn = node.func
                if isinstance(fn, ast.Name):
                    calls.add(fn.id)
                    bare.add(fn.id)
                elif isinstance(fn, ast.Attribute):
                    calls.add(fn.attr)
        for banned in ("subprocess", "socket", "urllib", "http", "ftplib", "smtplib", "ctypes", "pickle", "shelve"):
            self.assertNotIn(banned, imported)
        for banned in ("eval", "exec", "compile", "__import__"):
            self.assertNotIn(banned, bare)
        for banned in ("system", "popen", "spawnl", "execv", "fork", "Popen", "urlopen", "connect"):
            self.assertNotIn(banned, calls)
        self.assertLessEqual(imported, {"json", "os", "re", "stat", "sys", "time", "vl_ingest"})


class Crash(Base):
    def test_unwritable_data_dir_exits_zero_and_silent(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores directory modes")
        os.chmod(self.data, 0o500)
        self.addCleanup(os.chmod, self.data, 0o700)
        self.assertSilent(self.stop())
        self.assertEqual(os.listdir(self.data), [])

    def test_ledger_that_cannot_be_written_exits_zero_and_releases_the_lock(self):
        os.makedirs(os.path.join(self.data, "rows.jsonl"))           # the ingest raises when it writes the ledger
        self.assertSilent(self.stop())
        self.assertEqual(self.data_files(), ["rows.jsonl"])             # no lock left behind

    def test_corrupt_cursors_file_exits_zero(self):
        with open(os.path.join(self.data, "cursors.json"), "w") as f:
            f.write("{broken")
        self.assertSilent(self.stop())
        self.assertSilent(self.sweep())

    def test_ledger_that_is_a_link_is_not_written_through(self):
        target = os.path.join(self.outside, "ledger")
        with open(target, "w") as f:
            f.write("keep\n")
        os.symlink(target, os.path.join(self.data, "rows.jsonl"))
        self.assertSilent(self.stop())
        with open(target) as f:
            self.assertEqual(f.read(), "keep\n")
        self.assertNotIn("hooks.lock", self.data_files())

    def test_python_error_inside_the_hook_is_silent(self):
        env = self.env({"HOME": "relative-home"})
        self.assertSilent(self.stop(env=env))

    def test_ledger_that_cannot_be_read_exits_zero_and_releases_the_lock(self):
        if os.geteuid() == 0:
            self.skipTest("root ignores file modes")
        self.stop()
        rows = os.path.join(self.data, "rows.jsonl")
        os.chmod(rows, 0)
        self.addCleanup(os.chmod, rows, 0o600)
        with open(self.session, "a") as f:
            f.write(asst("req_D", 4))
        self.assertSilent(self.stop())
        self.assertNotIn("hooks.lock", self.data_files())

    NOISY = (
        "import os, sys\n"
        "sys.path.insert(0, %(lib)r)\n"
        "import importlib.util\n"
        "spec = importlib.util.spec_from_file_location('h', %(hook)r)\n"
        "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
        "import vl_ingest\n"
        "def noisy(paths, data):\n"
        "    print('LEAK stdout', paths)\n"
        "    sys.stderr.write('LEAK stderr %%s\\n' %% (paths,))\n"
        "    os.write(1, b'LEAK fd1\\n'); os.write(2, b'LEAK fd2\\n')\n"
        "    if %(boom)r:\n"
        "        raise %(boom)s('boom ' + str(paths))\n"
        "vl_ingest.ingest = noisy\n"
        "sys.argv = ['h', 'stop', '--data', %(data)r]\n"
        "h.main()\n"
    )

    def run_noisy(self, boom):
        code = self.NOISY % {"lib": LIB, "hook": HOOK, "boom": boom, "data": self.data}
        r = subprocess.run([sys.executable, "-I", "-c", code], input=json.dumps({"transcript_path": self.session}).encode(),
                           capture_output=True, env=self.env(), cwd=self.base, timeout=60)
        return r

    def test_anything_the_ingest_writes_to_stdout_or_stderr_never_leaves_the_hook(self):
        self.assertSilent(self.run_noisy(""))

    def test_any_exception_from_the_ingest_ends_in_exit_zero_and_silence(self):
        for exc in ("RuntimeError", "OSError", "MemoryError", "KeyboardInterrupt", "SystemExit", "RecursionError"):
            self.assertSilent(self.run_noisy(exc))
        self.assertNotIn("hooks.lock", self.data_files())


class LockTests(Base):
    def now(self):
        return "%d %.3f\n" % (os.getpid(), time.time())

    def test_lock_held_skips_without_writing(self):
        text = self.now()
        lock = self.write_lock(text)
        for r in (self.stop(), self.sweep(), self.subagent_stop(agent_path=self.add_agent())):
            self.assertSilent(r)
        self.assertEqual(self.data_files(), ["hooks.lock"])
        with open(lock) as f:
            self.assertEqual(f.read(), text)                            # not taken over, not removed

    def test_lock_held_with_a_new_empty_file_skips(self):
        self.write_lock("")
        self.assertSilent(self.stop())
        self.assertEqual(self.data_files(), ["hooks.lock"])

    def test_lock_with_garbage_text_and_a_new_mtime_skips(self):
        self.write_lock("garbage\n\xff")
        self.assertSilent(self.stop())
        self.assertEqual(self.data_files(), ["hooks.lock"])

    def test_the_run_is_not_delayed_by_a_held_lock(self):
        self.write_lock(self.now())
        t = time.monotonic()
        self.assertSilent(self.stop())
        self.assertLess(time.monotonic() - t, 10)

    def test_stale_lock_is_taken_over_and_released(self):
        self.write_lock("99999 %.3f\n" % (time.time() - 3600))
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 3)
        self.assertEqual(self.data_files(), ["cursors.json", "rows.jsonl"])

    def test_stale_by_age_of_an_empty_file(self):
        self.write_lock("", age=3600)
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 3)

    def test_a_lock_just_inside_the_limit_is_still_held_and_just_outside_is_stale(self):
        self.write_lock("1 %.3f\n" % (time.time() - 60))
        self.assertSilent(self.stop())
        self.assertEqual(self.rows(), [])
        self.write_lock("1 %.3f\n" % (time.time() - 200))
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 3)

    def test_a_lock_dated_far_in_the_future_is_not_trusted(self):
        self.write_lock("1 %.3f\n" % (time.time() + 86400))
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 3)

    def test_lock_that_is_a_link_is_refused(self):
        target = os.path.join(self.outside, "victim")
        with open(target, "w") as f:
            f.write("do not touch\n")
        lock = os.path.join(self.data, "hooks.lock")
        os.symlink(target, lock)
        self.assertSilent(self.stop())
        self.assertTrue(os.path.islink(lock))
        with open(target) as f:
            self.assertEqual(f.read(), "do not touch\n")
        self.assertEqual(self.rows(), [])

    def test_stale_looking_link_as_lock_is_refused_not_replaced(self):
        target = os.path.join(self.outside, "victim")
        with open(target, "w") as f:
            f.write("1 1.0\n")
        os.utime(target, (1, 1))
        lock = os.path.join(self.data, "hooks.lock")
        os.symlink(target, lock)
        self.assertSilent(self.stop())
        self.assertTrue(os.path.islink(lock))
        self.assertTrue(os.path.exists(target))
        self.assertEqual(self.rows(), [])

    def test_dangling_link_as_lock_is_refused(self):
        lock = os.path.join(self.data, "hooks.lock")
        os.symlink(os.path.join(self.outside, "not-there"), lock)
        self.assertSilent(self.stop())
        self.assertFalse(os.path.exists(os.path.join(self.outside, "not-there")))
        self.assertEqual(self.rows(), [])

    def test_lock_that_is_a_folder_or_fifo_is_refused(self):
        lock = os.path.join(self.data, "hooks.lock")
        os.makedirs(lock)
        self.assertSilent(self.stop())
        self.assertTrue(os.path.isdir(lock))
        os.rmdir(lock)
        os.mkfifo(lock)
        self.assertSilent(self.stop(timeout=20))
        self.assertTrue(stat.S_ISFIFO(os.lstat(lock).st_mode))
        self.assertEqual(self.rows(), [])

    def test_hard_linked_lock_is_not_a_reason_to_write_elsewhere(self):
        target = os.path.join(self.outside, "t")
        with open(target, "w") as f:
            f.write("1 1.0\n")
        os.utime(target, (1, 1))
        os.link(target, os.path.join(self.data, "hooks.lock"))
        self.assertSilent(self.stop())
        self.assertTrue(os.path.exists(target))                          # a stale lock is only moved and removed

    def test_no_stray_files_after_a_takeover(self):
        self.write_lock("", age=3600)
        self.stop()
        self.assertEqual(self.data_files(), ["cursors.json", "rows.jsonl"])

    def test_parallel_hooks_lose_nothing_and_a_sweep_catches_up(self):
        names = ["p%d" % i for i in range(8)]
        for n in names:
            self.add_session(n, text=asst("req_" + n, 5))
        results = []

        def go(n):
            results.append(self.stop(os.path.join(self.proj, n + ".jsonl")))

        threads = [threading.Thread(target=go, args=(n,)) for n in names]
        for t in threads:
            t.start()
        for t in threads:
            t.join()
        for r in results:
            self.assertSilent(r)
        rows = self.rows()                                              # every line is whole JSON, nothing doubled
        ids = [x["request_id"] for x in rows]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(self.data_files() and [f for f in self.data_files() if f.startswith("hooks.lock")], [])
        self.assertSilent(self.sweep())
        self.assertEqual(sorted(x["request_id"] for x in self.rows() if x["request_id"].startswith("req_p")),
                         sorted("req_" + n for n in names))

    # -- the lock functions called directly
    def test_create_is_exclusive_private_and_records_pid_and_time(self):
        hook = load_hook()
        lock = os.path.join(self.data, "hooks.lock")
        ident = hook._create(lock)
        self.assertIsNotNone(ident)
        self.assertEqual(stat.S_IMODE(os.lstat(lock).st_mode), 0o600)
        with open(lock) as f:
            pid, ts = f.read().split()
        self.assertEqual(int(pid), os.getpid())
        self.assertLess(abs(time.time() - float(ts)), 30)
        self.assertIsNone(hook._create(lock))                            # a second taker does not get it
        self.assertIsNone(hook._acquire(self.data))                      # nor through the full path
        hook._release(lock, ident)
        self.assertFalse(os.path.exists(lock))

    def test_release_does_not_remove_a_lock_it_does_not_own(self):
        hook = load_hook()
        lock = os.path.join(self.data, "hooks.lock")
        ident = hook._create(lock)
        os.unlink(lock)
        other = hook._create(lock)                                       # somebody else holds a new lock
        hook._release(lock, ident)
        self.assertTrue(os.path.exists(lock))
        hook._release(lock, other)
        self.assertFalse(os.path.exists(lock))

    def _late_taker(self, same_inode):
        """B judges the stale lock stale; before B gets the takeover guard, A takes the lock over in full. -> (A, B)."""
        a, b = load_hook(), load_hook()
        if same_inode:                       # a file system that gives the freed inode number to the next file
            a._identity = b._identity = lambda st: (st.st_dev, 0)
        self.write_lock("1 1.0\n", age=3600)
        won = {}
        real_create = b._create

        def create(path):
            if path.endswith(b.GUARD) and "a" not in won:
                won["a"] = a._acquire(self.data)
            return real_create(path)

        b._create = create
        won["b"] = b._acquire(self.data)
        return won["a"], won["b"]

    def test_a_late_taker_leaves_the_lock_another_taker_just_won(self):
        for same_inode in (False, True):
            for f in os.listdir(self.data):
                os.unlink(os.path.join(self.data, f))
            a, b = self._late_taker(same_inode)
            self.assertIsNotNone(a, same_inode)
            self.assertIsNone(b, same_inode)                              # never two holders
            with open(os.path.join(self.data, "hooks.lock")) as f:
                self.assertEqual(int(f.read().split()[0]), os.getpid())
            self.assertEqual(self.data_files(), ["hooks.lock"])           # the guard is gone, A's lock stays

    def test_a_takeover_in_progress_makes_another_taker_skip(self):
        hook = load_hook()
        self.write_lock("1 1.0\n", age=3600)
        guard = os.path.join(self.data, "hooks.lock" + hook.GUARD)
        with open(guard, "w") as f:
            f.write("%d %.3f\n" % (os.getpid(), time.time()))
        self.assertIsNone(hook._acquire(self.data))
        self.assertEqual(self.data_files(), ["hooks.lock", "hooks.lock" + hook.GUARD])

    def test_a_guard_left_by_a_crash_expires(self):
        hook = load_hook()
        self.write_lock("1 1.0\n", age=3600)
        guard = os.path.join(self.data, "hooks.lock" + hook.GUARD)
        with open(guard, "w") as f:
            f.write("1 1.0\n")
        self.assertIsNone(hook._acquire(self.data))                      # this run removes the old guard and skips
        self.assertEqual(self.data_files(), ["hooks.lock"])
        self.assertSilent(self.stop())                                   # the next one takes the lock over
        self.assertEqual(len(self.rows()), 3)

    # -- run_locked: the helper a manual vl-ingest would call to take the same lock
    def test_run_locked_holds_the_lock_while_it_runs_and_releases_it(self):
        hook = load_hook()
        lock = os.path.join(self.data, "hooks.lock")
        seen = []
        self.assertEqual(hook.run_locked(self.data, lambda: seen.append(os.path.exists(lock)) or "done"), "done")
        self.assertEqual(seen, [True])
        self.assertFalse(os.path.exists(lock))
        with self.assertRaises(ValueError):
            hook.run_locked(self.data, lambda: int("x"))
        self.assertFalse(os.path.exists(lock))                           # released when fn raises

    def test_run_locked_waits_then_gives_up_on_a_held_lock(self):
        hook = load_hook()
        self.write_lock(self.now())
        ran = []
        t = time.monotonic()
        with self.assertRaises(OSError):
            hook.run_locked(self.data, lambda: ran.append(1), wait=0.5)
        self.assertGreaterEqual(time.monotonic() - t, 0.5)
        self.assertEqual(ran, [])
        self.assertEqual(self.data_files(), ["hooks.lock"])

    def test_run_locked_without_a_data_dir_lets_the_ingest_report(self):
        hook = load_hook()
        self.assertEqual(hook.run_locked(os.path.join(self.base, "missing"), lambda: "ran"), "ran")

    RACER = (
        "import importlib.util, os, sys, time\n"
        "spec = importlib.util.spec_from_file_location('h', %(hook)r)\n"
        "h = importlib.util.module_from_spec(spec); spec.loader.exec_module(h)\n"
        "while time.time() < %(start)r:\n"
        "    pass\n"
        "ident = h._acquire(%(data)r)\n"
        "if ident is not None:\n"
        "    fd = os.open(%(log)r, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)\n"
        "    os.write(fd, ('W %%.6f\\n' %% time.time()).encode())\n"
        "    time.sleep(0.2)\n"
        "    os.write(fd, ('E %%.6f\\n' %% time.time()).encode())\n"
        "    os.close(fd)\n"
        "    h._release(os.path.join(%(data)r, h.LOCK), ident)\n"
    )

    def test_processes_racing_for_a_stale_lock_never_both_hold_it(self):
        log = os.path.join(self.base, "holders.log")
        for _ in range(3):
            if os.path.exists(log):
                os.unlink(log)
            self.write_lock("1 1.0\n", age=3600)
            code = self.RACER % {"hook": HOOK, "data": self.data, "log": log, "start": time.time() + 1.0}
            procs = [subprocess.Popen([sys.executable, "-I", "-c", code]) for _ in range(6)]
            for p in procs:
                self.assertEqual(p.wait(timeout=60), 0)
            with open(log) as f:
                events = sorted((float(t), k == "W") for k, t in (line.split() for line in f))
            held = most = 0
            for _, took in events:
                held += 1 if took else -1
                most = max(most, held)
            self.assertEqual(most, 1, events)                              # a winner, never two at once
            self.assertEqual(self.data_files(), [])


class TimeBudget(Base):
    def test_budget_can_only_be_shortened(self):
        hook = load_hook()
        saved = os.environ.get("VL_HOOK_BUDGET")
        self.addCleanup(lambda: os.environ.pop("VL_HOOK_BUDGET", None) if saved is None
                        else os.environ.__setitem__("VL_HOOK_BUDGET", saved))
        os.environ.pop("VL_HOOK_BUDGET", None)
        self.assertEqual(hook._budget(), 8.0)
        for v, want in (("1000", 8.0), ("abc", 8.0), ("-1", 8.0), ("0", 8.0), ("", 8.0), ("2.5", 2.5), ("nan", 8.0)):
            os.environ["VL_HOOK_BUDGET"] = v
            self.assertEqual(hook._budget(), want, v)
        self.assertLess(hook.BUDGET, 15)                                # under the hooks.json timeout

    def test_an_expired_budget_reads_nothing_and_the_next_event_catches_up(self):
        r = self.stop(env=self.env({"VL_HOOK_BUDGET": "0.000001"}))
        self.assertSilent(r)
        self.assertEqual(self.rows(), [])
        self.assertEqual(self.cursors(), {})                             # not even opened after the deadline
        self.assertSilent(self.stop())
        self.assertEqual(len(self.rows()), 3)

    def test_an_expired_budget_leaves_the_sweep_for_later(self):
        self.add_agent()
        self.assertSilent(self.sweep(env=self.env({"VL_HOOK_BUDGET": "0.000001"})))
        self.assertEqual(self.rows(), [])
        self.assertSilent(self.sweep())
        self.assertEqual(len(self.rows()), 4)

    def test_reading_stops_at_the_deadline_and_the_cursor_keeps_the_position(self):
        hook, vl = load_hook(), load_ingest()
        ticks = [0.0]

        class Clock:
            @staticmethod
            def monotonic():
                ticks[0] += 1.0
                return ticks[0]

            @staticmethod
            def time():
                return time.time()

        hook.time = Clock
        self.assertTrue(hook._limit_time(vl, 3.5))
        with open(self.session, "w") as f:
            f.write("".join(asst("req_%d" % i, 1) for i in range(6)))
        vl.ingest([self.session], self.data)
        first = self.rows()
        self.assertTrue(0 < len(first) < 6, len(first))
        vl2 = load_ingest()
        vl2.ingest([self.session], self.data)                           # the next event, with no limit
        ids = [x["request_id"] for x in self.rows()]
        self.assertEqual(sorted(ids), ["req_%d" % i for i in range(6)])

    def test_a_vl_ingest_without_the_hooked_names_is_not_run_unbounded(self):
        hook = load_hook()
        fake = type(sys)("fake_vl")
        self.assertFalse(hook._limit_time(fake, 1.0))


class HooksJson(unittest.TestCase):
    def setUp(self):
        with open(HOOKS_JSON) as f:
            self.cfg = json.load(f)

    def test_top_level_wrapper_and_the_three_events(self):
        self.assertEqual(list(self.cfg), ["hooks"])
        self.assertEqual(sorted(self.cfg["hooks"]), ["SessionStart", "Stop", "SubagentStop"])

    def test_each_event_runs_the_hook_in_exec_form_through_pyrun(self):
        modes = {"Stop": "stop", "SubagentStop": "subagent-stop", "SessionStart": "sweep"}
        for event, groups in self.cfg["hooks"].items():
            # SessionStart also runs export_path.sh (puts scripts/ on the PATH); this test is about the ledger hook.
            groups = [g for g in groups if "export_path.sh" not in json.dumps(g)]
            self.assertEqual(len(groups), 1)
            self.assertEqual(len(groups[0]["hooks"]), 1)
            h = groups[0]["hooks"][0]
            self.assertEqual(h["type"], "command")
            self.assertEqual(h["command"], "/bin/sh")
            self.assertEqual(h["args"], ["${CLAUDE_PLUGIN_ROOT}/scripts/pyrun", "${CLAUDE_PLUGIN_ROOT}/hooks/ledger_hook.py",
                                         modes[event], "--data", "${CLAUDE_PLUGIN_DATA}"])
            self.assertNotIn("onFailure", h)                              # a failing hook never blocks anything
            self.assertTrue(os.path.isfile(os.path.join(PLUGIN, "hooks", "ledger_hook.py")))

    def test_async_and_a_timeout_longer_than_the_read_budget(self):
        hook = load_hook()
        for event, groups in self.cfg["hooks"].items():
            h = groups[0]["hooks"][0]
            self.assertIs(h["async"], True, event)
            self.assertIsInstance(h["timeout"], int)
            self.assertGreater(h["timeout"], hook.BUDGET + 2, event)
            self.assertLessEqual(h["timeout"], 30, event)


if __name__ == "__main__":
    unittest.main()
