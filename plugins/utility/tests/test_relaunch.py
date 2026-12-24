import json
import os
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import relaunch_argv as ra  # noqa: E402
import util_relaunch as ur  # noqa: E402
from _helpers import PLUGIN, clean_env, run_hook  # noqa: E402

FAKE_PID = 999991
FAKE_LAUNCHER = 999992


class ArgvTests(unittest.TestCase):
    def test_interactive_flags(self):
        out = ra.refresh_argv(["--model", "opus", "--dangerously-skip-permissions", "-n", "my work"], "sid1")
        self.assertEqual(out, ["--model", "opus", "--dangerously-skip-permissions", "-n", "my work",
                               "--resume", "sid1"])

    def test_print_prompt_run(self):
        out = ra.refresh_argv(["-p", "--output-format", "json", "--model", "haiku", "do the thing"], "sid1")
        self.assertEqual(out, ["--model", "haiku", "--resume", "sid1"])

    def test_existing_resume_and_continue(self):
        self.assertEqual(ra.refresh_argv(["--resume", "old", "--verbose"], "new"), ["--verbose", "--resume", "new"])
        self.assertEqual(ra.refresh_argv(["-r", "--verbose"], "new"), ["--verbose", "--resume", "new"])
        self.assertEqual(ra.refresh_argv(["--resume=old"], "new"), ["--resume", "new"])
        self.assertEqual(ra.refresh_argv(["-c", "--model", "x"], "new"), ["--model", "x", "--resume", "new"])
        self.assertEqual(ra.refresh_argv(["--session-id", "abc", "--model", "x"], "new"),
                         ["--model", "x", "--resume", "new"])
        self.assertEqual(ra.refresh_argv(["--session-id=abc"], "new"), ["--resume", "new"])

    def test_prompt_with_spaces_and_quotes(self):
        line = "/usr/local/bin/claude --model opus 'it'\"'\"'s a \"quoted\" prompt'"
        argv = ra.split_original(line)
        self.assertEqual(argv, ["--model", "opus", "it's a \"quoted\" prompt"])
        self.assertEqual(ra.refresh_argv(argv, "s"), ["--model", "opus", "--resume", "s"])

    def test_double_dash_prompt_and_variadic(self):
        self.assertEqual(ra.refresh_argv(["--allowedTools", "Bash", "Read", "--", "go now"], "s"),
                         ["--allowedTools", "Bash", "Read", "--resume", "s"])
        self.assertEqual(ra.refresh_argv(["--verbose", "go now"], "s"), ["--verbose", "--resume", "s"])

    def test_fresh_argv_never_inlines_handoff(self):
        out = ra.fresh_argv("my name", "/w/handoffs/h.md")
        self.assertEqual(out, ["-n", "my name", "--", "Read the handoff at /w/handoffs/h.md first, then continue."])

    def test_split_node_wrapper(self):
        self.assertEqual(ra.split_original("node /x/claude/cli.js --verbose"), ["--verbose"])

    def test_round_trip_every_byte(self):
        values = ["plain", "with space", "it's", 'q"uote', "$(touch /tmp/x)", "`id`", "a\nb", "tab\t", "*?[x]",
                  "-n", "", "unicode ☃ é", "back\\slash", ";&|<>", "\udcff\udcfe"]
        with tempfile.TemporaryDirectory() as d:
            f = os.path.join(d, "a.json")
            with open(f, "w", encoding="utf-8") as fh:
                json.dump(values, fh)
            helper = os.path.join(PLUGIN, "lib", "relaunch_argv.py")
            script = ('words=$(python3 -I "$1" "$2") || exit 9; eval "set -- $words"; '
                      'for a in "$@"; do printf "%s\\0" "$a"; done')
            p = subprocess.run(["sh", "-c", script, "sh", helper, f], capture_output=True)
            self.assertEqual(p.returncode, 0, p.stderr)
            got = [x.decode("utf-8", "surrogateescape") for x in p.stdout.split(b"\0")[:-1]]
            self.assertEqual(got, values)


def arm_env(sid="sess1", **extra):
    env = clean_env(CLAUDE_CODE_SESSION_ID=sid, **extra)
    return env


def run_cli(args, env, cwd):
    p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "util-relaunch")] + args, env=env, cwd=cwd,
                       capture_output=True, text=True)
    return p.returncode, p.stdout.strip(), p.stderr.strip()


class ArmTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        self.job = os.path.join(self.tmp.name, "jobs", "job42")
        os.makedirs(self.job)
        with open(os.path.join(self.job, "state.json"), "w") as fh:
            json.dump({"sessionId": "sess1"}, fh)
        self.cwd = self.tmp.name

    def tearDown(self):
        self.tmp.cleanup()

    def test_arm_background_and_status(self):
        env = arm_env(CLAUDE_JOB_DIR=self.job, CLAUDE_PID=str(FAKE_PID))
        rc, out, err = run_cli(["status"], env, self.cwd)
        self.assertTrue(out.startswith("background"), out)
        rc, out, err = run_cli(["arm", "--mode", "refresh", "--data", self.data], env, self.cwd)
        self.assertEqual(rc, 0, err)
        arm = json.load(open(ur.arm_path(self.cwd, "sess1")))
        self.assertEqual(arm["runner"], "background")
        self.assertEqual(arm["job_id"], "job42")
        self.assertEqual(arm["session_id"], "sess1")
        self.assertFalse(arm["force"])
        self.assertAlmostEqual(arm["expires"] - arm["created"], 600, delta=1)
        self.assertEqual(ur.load_arm(self.cwd, "sess1")["mode"], "refresh")
        rc, out, _ = run_cli(["disarm", "--data", self.data], env, self.cwd)
        self.assertIsNone(ur.load_arm(self.cwd, "sess1"))
        self.assertFalse(os.path.exists(self.data))  # nothing written to the data dir

    def test_job_dir_of_other_session_is_not_background(self):
        env = arm_env(sid="other", CLAUDE_JOB_DIR=self.job, CLAUDE_PID=str(FAKE_PID))
        rc, out, _ = run_cli(["status"], env, self.cwd)
        self.assertTrue(out.startswith("none"), out)
        rc, out, _ = run_cli(["arm", "--mode", "refresh", "--data", self.data], env, self.cwd)
        self.assertEqual(rc, 0)
        self.assertTrue(out.startswith("none"))
        self.assertFalse(os.path.exists(ur.arm_path(self.cwd, "other")))

    def test_stale_wrapper_variable_is_none(self):
        env = arm_env(CLAUDE_UTILITY_WRAPPER="1", CLAUDE_UTILITY_LAUNCHER_PID=str(FAKE_LAUNCHER),
                      CLAUDE_PID=str(FAKE_PID))
        rc, out, _ = run_cli(["status"], env, self.cwd)
        self.assertTrue(out.startswith("none"), out)
        self.assertIn("not running", out)

    def test_wrapper_detection_patched(self):
        env = {"CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_PID": str(FAKE_PID), "CLAUDE_UTILITY_WRAPPER": "1",
               "CLAUDE_UTILITY_LAUNCHER_PID": str(FAKE_LAUNCHER)}
        with mock.patch.object(ur, "_alive", return_value=True), \
                mock.patch.object(ur, "_ppid", return_value=FAKE_LAUNCHER):
            self.assertEqual(ur.detect(env)["mode"], "wrapper")
        with mock.patch.object(ur, "_alive", return_value=True), \
                mock.patch.object(ur, "_ppid", return_value=4):
            d = ur.detect(env)
            self.assertEqual(d["mode"], "none")
            self.assertIn("not the parent", d["why"])

    def test_refuses_in_review(self):
        env = arm_env(CLAUDE_JOB_DIR=self.job, SL_REVIEW="1")
        rc, out, err = run_cli(["arm", "--mode", "refresh", "--data", self.data], env, self.cwd)
        self.assertEqual(rc, 2)
        self.assertIn("SL_REVIEW", err)

    def test_fresh_requires_handoff(self):
        env = arm_env(CLAUDE_JOB_DIR=self.job)
        rc, _, err = run_cli(["arm", "--mode", "fresh", "--data", self.data], env, self.cwd)
        self.assertEqual(rc, 2)

    def test_dirty_git_is_recorded(self):
        subprocess.run(["git", "init", "-q"], cwd=self.cwd, check=True, capture_output=True)
        open(os.path.join(self.cwd, "f.txt"), "w").close()
        env = arm_env(CLAUDE_JOB_DIR=self.job, CLAUDE_PID=str(FAKE_PID))
        rc, out, _ = run_cli(["arm", "--mode", "refresh", "--data", self.data], env, self.cwd)
        self.assertIn("risk: uncommitted changes", out)
        self.assertTrue(ur.load_arm(self.cwd, "sess1")["dirty"])


def write_arm(root, sid="s1", legacy_data=None, **over):
    rec = {"mode": "refresh", "session_id": sid, "runner": "wrapper", "claude_pid": FAKE_PID,
           "pid_start": "Sun Nov 15 10:00:00 2026", "launcher_pid": FAKE_LAUNCHER, "job_id": None,
           "argv": ["--model", "opus", "old prompt"], "handoff": None, "name": "nm", "force": False,
           "dirty": False, "cwd": "/tmp", "created": time.time(), "expires": time.time() + 600}
    rec.update(over)
    path = ur.legacy_arm_path(legacy_data, sid) if legacy_data else ur.arm_path(root, sid)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w") as fh:
        json.dump(rec, fh)
    return rec


START = "Sun Nov 15 10:00:00 2026"


def trusted_environ(state, **extra):
    """The Stop hook's environment under the claude-session wrapper: CLAUDE_* from the test run removed."""
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE")}
    env.update(CLAUDE_UTILITY_WRAPPER="1", CLAUDE_UTILITY_LAUNCHER_PID=str(FAKE_LAUNCHER), XDG_STATE_HOME=state)
    env.update(extra)
    return env


def patch_trusted_process(test, alive=None):
    """Probes that describe a real tree: claude (FAKE_PID) is the hook's ancestor, its parent is the launcher."""
    alive = alive if alive is not None else {FAKE_PID: True, FAKE_LAUNCHER: True}
    for p in (mock.patch.object(ur, "_find_claude_ancestor", return_value=FAKE_PID),
              mock.patch.object(ur, "_alive", side_effect=lambda p: alive.get(int(p), False)),
              mock.patch.object(ur, "_comm", return_value="claude"),
              mock.patch.object(ur, "_start_time", return_value=START),
              mock.patch.object(ur, "_ppid", return_value=FAKE_LAUNCHER)):
        p.start()
        test.addCleanup(p.stop)
    return alive


class StopHandlerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.join(self.tmp.name, "proj")
        os.makedirs(os.path.join(self.root, "WORKDIR"))
        self.data = os.path.join(self.tmp.name, "data")
        self.spawned = []
        env = mock.patch.dict(os.environ, trusted_environ(os.path.join(self.tmp.name, "state")), clear=True)
        env.start()
        self.addCleanup(env.stop)
        patch_trusted_process(self)

    def tearDown(self):
        self.tmp.cleanup()

    def spawn(self, argv, log):
        self.spawned.append((argv, log))

    def handle(self, **ev):
        e = {"session_id": "s1", "stop_hook_active": False, "background_tasks": [], "session_crons": [],
             "cwd": self.root}
        e.update(ev)
        return ur.handle_stop(e, self.data, spawn=self.spawn)

    def test_no_arm_does_nothing(self):
        self.assertIsNone(self.handle())
        self.assertEqual(self.spawned, [])

    def test_spawns_executor(self):
        write_arm(self.root)
        self.assertIsNone(self.handle(transcript_path="/t/x.jsonl"))
        argv, log = self.spawned[0]
        self.assertIn("exec", argv)
        self.assertEqual(argv[argv.index("--session") + 1], "s1")
        self.assertEqual(argv[argv.index("--transcript") + 1], "/t/x.jsonl")
        self.assertEqual(argv[argv.index("--claude-pid") + 1], str(FAKE_PID))
        self.assertTrue(log.endswith(os.path.join("relaunch", "log")))

    def test_risk_blocks_and_keeps_arm(self):
        write_arm(self.root)
        r = self.handle(background_tasks=[{"id": "t"}])
        self.assertEqual(r, "Restart paused: 1 background task running. Confirm with /utility:refresh --force, or wait.")
        self.assertEqual(self.spawned, [])
        self.assertIsNotNone(ur.load_arm(self.root, "s1", self.data))
        self.assertIn("cron", self.handle(session_crons=[1, 2]))
        write_arm(self.root, dirty=True, mode="fresh")
        self.assertIn("uncommitted changes. Confirm with /utility:fresh --force", self.handle())

    def test_force_skips_risk(self):
        write_arm(self.root, force=True, dirty=True)
        self.assertIsNone(self.handle(background_tasks=[1]))
        self.assertEqual(len(self.spawned), 1)

    def test_stop_hook_active_and_other_session(self):
        write_arm(self.root)
        self.assertIsNone(self.handle(stop_hook_active=True))
        self.assertIsNone(self.handle(session_id="other"))
        self.assertEqual(self.spawned, [])

    def test_expiry(self):
        write_arm(self.root, expires=time.time() - 1)
        self.assertIsNone(self.handle())
        self.assertEqual(self.spawned, [])
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))

    def test_hook_script_block_and_spawn_record(self):
        write_arm(self.root)
        ev = {"hook_event_name": "Stop", "session_id": "s1", "stop_hook_active": False,
              "background_tasks": [{"id": 1}], "session_crons": [], "cwd": self.root}
        rc, out, _ = run_hook("relaunch_stop.py", ev, self.data)
        self.assertEqual(rc, 0)
        o = json.loads(out)
        self.assertEqual(o["decision"], "block")
        self.assertTrue(o["reason"].startswith("Restart paused:"))
        rec = os.path.join(self.tmp.name, "spawned.txt")
        ev["background_tasks"] = []
        # a real subprocess under the test runner is not started by a claude-session launcher: nothing is spawned,
        # and the log says why (the verified-spawn path is covered in-process by test_spawns_executor)
        rc, out, _ = run_hook("relaunch_stop.py", ev, self.data, env_extra={"UTIL_RELAUNCH_NOSPAWN": rec})
        self.assertEqual(out, "")
        self.assertFalse(os.path.exists(rec))
        self.assertIn("noop", open(ur.log_path(self.data)).read())

    def test_real_spawn_is_detached(self):
        for k in ("CLAUDE_UTILITY_WRAPPER", "CLAUDE_UTILITY_LAUNCHER_PID"):
            os.environ.pop(k, None)  # the child inherits this: no wrapper, so the executor logs a noop and exits
        write_arm(self.root, claude_pid=None, runner="none")
        ur.spawn_detached([sys.executable, "-I", os.path.join(PLUGIN, "lib", "util_relaunch.py"), "exec",
                           "--data", self.data, "--session", "s1", "--root", self.root], ur.log_path(self.data))
        for _ in range(60):
            if ur.load_arm(self.root, "s1", self.data) is None:
                break
            time.sleep(0.2)
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))
        self.assertIn("noop", open(ur.log_path(self.data)).read())


    def test_old_data_dir_arm_file_is_still_read(self):
        write_arm(self.root, legacy_data=self.data)
        self.assertIsNone(self.handle())
        self.assertEqual(len(self.spawned), 1)
        self.assertEqual(ur.load_arm(self.root, "s1", self.data)["mode"], "refresh")

    def test_executor_reads_and_removes_old_arm_file(self):
        write_arm(self.root, legacy_data=self.data, claude_pid=None, runner="none")
        for k in ("CLAUDE_UTILITY_WRAPPER", "CLAUDE_UTILITY_LAUNCHER_PID"):
            os.environ.pop(k, None)  # no wrapper and no background job: nothing to restart
        out = ur.run_exec(self.data, "s1", sleep=lambda s: None, root=self.root)
        self.assertTrue(out.startswith("noop"), out)
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))

    def test_hook_finds_arm_file_from_linked_worktree(self):
        main = os.path.join(self.tmp.name, "main")
        wt = os.path.join(self.tmp.name, "wt")
        gd = os.path.join(main, ".git", "worktrees", "wt")
        os.makedirs(os.path.join(main, "WORKDIR"))
        os.makedirs(os.path.join(wt, "sub"))
        os.makedirs(gd)
        with open(os.path.join(gd, "commondir"), "w") as fh:
            fh.write("../..\n")
        with open(os.path.join(gd, "gitdir"), "w") as fh:  # the back-link git writes; find_root requires it
            fh.write(os.path.join(wt, ".git") + "\n")
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % gd)
        write_arm(os.path.realpath(main))
        ev = {"hook_event_name": "Stop", "session_id": "s1", "stop_hook_active": False,
              "background_tasks": [], "session_crons": [], "cwd": os.path.join(wt, "sub")}
        self.assertIsNone(ur.handle_stop(ev, self.data, spawn=self.spawn))
        argv = self.spawned[0][0]
        self.assertEqual(argv[argv.index("--root") + 1], os.path.realpath(main))
        self.assertEqual(argv[argv.index("--cwd") + 1], os.path.join(wt, "sub"))


class SandboxArmTests(unittest.TestCase):
    """arm/disarm/status write only under <root>/WORKDIR/.sessions/relaunch/."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.root = os.path.join(t, "proj")
        os.makedirs(os.path.join(self.root, "WORKDIR"))
        self.ro = os.path.join(t, "ro")  # stands in for HOME and the plugin data dir
        os.makedirs(self.ro)
        self.job = os.path.join(t, "job42")
        os.makedirs(self.job)
        with open(os.path.join(self.job, "state.json"), "w") as fh:
            json.dump({"sessionId": "sess1"}, fh)
        os.chmod(self.ro, 0o555)
        self.env = arm_env(CLAUDE_JOB_DIR=self.job, CLAUDE_PID=str(FAKE_PID), HOME=self.ro,
                           CLAUDE_PLUGIN_DATA=os.path.join(self.ro, "data"),
                           XDG_STATE_HOME=os.path.join(self.ro, "state"))

    def tearDown(self):
        os.chmod(self.ro, 0o755)
        self.tmp.cleanup()

    def test_arm_disarm_status_write_only_in_project(self):
        if os.access(self.ro, os.W_OK):
            self.skipTest("cannot make a directory read-only (running as root?)")
        rc, out, err = run_cli(["arm", "--mode", "refresh", "--data", os.path.join(self.ro, "data")],
                               self.env, self.root)
        self.assertEqual(rc, 0, err)
        self.assertTrue(out.startswith("armed refresh via background"), out)
        self.assertTrue(os.path.isfile(ur.arm_path(self.root, "sess1")))
        self.assertTrue(ur.arm_path(self.root, "sess1").startswith(
            os.path.join(self.root, "WORKDIR", ".sessions", "relaunch") + os.sep))
        self.assertEqual(os.listdir(self.ro), [])  # no write to HOME, data dir or launcher state dir
        rc, out, _ = run_cli(["status"], self.env, self.root)
        self.assertTrue(out.startswith("background"), out)
        rc, out, err = run_cli(["disarm"], self.env, self.root)  # --data omitted: env default
        self.assertEqual((rc, out), (0, "disarmed"), err)
        self.assertFalse(os.path.exists(ur.arm_path(self.root, "sess1")))
        self.assertEqual(os.listdir(self.ro), [])

    def test_arm_from_subdir_of_linked_worktree_uses_main_root(self):
        main = os.path.join(os.path.dirname(self.root), "main")
        wt = os.path.join(os.path.dirname(self.root), "wt")
        gd = os.path.join(main, ".git", "worktrees", "wt")
        os.makedirs(os.path.join(main, "WORKDIR"))
        os.makedirs(os.path.join(wt, "sub"))
        os.makedirs(gd)
        with open(os.path.join(gd, "commondir"), "w") as fh:
            fh.write("../..\n")
        with open(os.path.join(gd, "gitdir"), "w") as fh:  # the back-link git writes; find_root requires it
            fh.write(os.path.join(wt, ".git") + "\n")
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % gd)
        rc, out, err = run_cli(["arm", "--mode", "refresh"], self.env, os.path.join(wt, "sub"))
        self.assertEqual(rc, 0, err)
        self.assertTrue(os.path.isfile(ur.arm_path(main, "sess1")))

    def test_no_bash_path_command_writes_launcher_state_dir(self):
        src = open(os.path.join(PLUGIN, "lib", "util_relaunch.py")).read()
        body = lambda name: src.split("def %s(" % name)[1].split("\ndef ")[0]  # noqa: E731
        for fn in ("cmd_arm", "cmd_disarm", "cmd_status", "remove_arm", "load_arm", "detect"):
            self.assertNotIn("state_dir", body(fn), fn)
            self.assertNotIn(".local", body(fn), fn)


    def test_arm_defers_launcher_check_when_ps_cannot_run(self):
        if os.access(self.ro, os.W_OK):
            self.skipTest("cannot make a directory read-only (running as root?)")
        fake = os.path.join(os.path.dirname(self.root), "fakebin")
        os.makedirs(fake)
        with open(os.path.join(fake, "ps"), "w") as fh:
            fh.write("#!/bin/sh\necho 'ps: Operation not permitted' >&2\nexit 126\n")
        os.chmod(os.path.join(fake, "ps"), 0o755)
        env = arm_env(CLAUDE_PID=str(FAKE_PID), CLAUDE_UTILITY_WRAPPER="1",
                      CLAUDE_UTILITY_LAUNCHER_PID=str(os.getpid()), HOME=self.ro,
                      PATH=fake + os.pathsep + os.environ["PATH"])
        rc, out, err = run_cli(["arm", "--mode", "refresh"], env, self.root)
        self.assertEqual(rc, 0, err)
        self.assertIn("armed (launcher check deferred to the restart hook)", out)
        rec = ur.load_arm(self.root, "sess1")
        self.assertEqual((rec["launcher_pid"], rec["claude_pid"], rec["runner"]),
                         (os.getpid(), FAKE_PID, "wrapper"))

    def test_real_mismatch_keeps_stale_wrapper_message(self):
        env = {"CLAUDE_CODE_SESSION_ID": "s", "CLAUDE_PID": str(FAKE_PID), "CLAUDE_UTILITY_WRAPPER": "1",
               "CLAUDE_UTILITY_LAUNCHER_PID": str(FAKE_LAUNCHER)}
        with mock.patch.object(ur, "_alive", return_value=True), \
                mock.patch.object(ur, "_ppid", return_value=4):
            d = ur.detect(env)
        self.assertEqual(d["mode"], "none")
        self.assertIn("stale wrapper", d["why"])


class ExecutorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.data = os.path.join(self.tmp.name, "data")
        self.root = os.path.join(self.tmp.name, "proj")
        os.makedirs(os.path.join(self.root, "WORKDIR"))
        self.state = os.path.join(self.tmp.name, "state")
        self.env = mock.patch.dict(os.environ, trusted_environ(self.state), clear=True)
        self.env.start()
        # what the claude-session launcher recorded (outside the project): the only source of the refresh argv
        sd = os.path.join(self.state, "claude-utility", "relaunch")
        os.makedirs(sd)
        with open(os.path.join(sd, "%d.orig" % FAKE_LAUNCHER), "wb") as fh:
            fh.write(b"--model\0opus\0old prompt\0")
        os.makedirs(os.path.join(self.root, "WORKDIR", "2026-01-01-w", "handoffs"))
        self.handoff = os.path.join(os.path.realpath(self.root), "WORKDIR", "2026-01-01-w", "handoffs", "h.md")
        with open(self.handoff, "w") as fh:  # the seed names the canonical (symlink-resolved) path
            fh.write("handoff\n")
        self.killed = []

        def kill(pid):
            self.killed.append(pid)
            self.alive[pid] = False

        self.alive = patch_trusted_process(self)
        for p in (mock.patch.object(ur, "_kill_term", side_effect=kill),):
            p.start()

    def tearDown(self):
        mock.patch.stopall()
        self.tmp.cleanup()

    def no_wrapper(self, **extra):
        env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_UTILITY_WRAPPER", "CLAUDE_UTILITY_LAUNCHER_PID")}
        env.update(extra)
        return mock.patch.dict(os.environ, env, clear=True)

    def job_env(self):
        job = os.path.join(self.tmp.name, "jobs", "job42")
        os.makedirs(job, exist_ok=True)
        with open(os.path.join(job, "state.json"), "w") as fh:
            json.dump({"sessionId": "s1"}, fh)
        return self.no_wrapper(CLAUDE_JOB_DIR=job)

    def run_exec(self, **kw):
        kw.setdefault("claude_pid", FAKE_PID)  # what the Stop hook found: the arm file's pids are ignored
        kw.setdefault("pid_start", START)
        return ur.run_exec(self.data, "s1", sleep=lambda s: None, root=self.root, **kw)

    def req_file(self):
        return os.path.join(self.state, "claude-utility", "relaunch", "%d.argv" % FAKE_LAUNCHER)

    def test_no_arm(self):
        self.assertIn("no arm", self.run_exec())

    def test_dead_pid_aborts(self):
        write_arm(self.root)
        self.alive[FAKE_PID] = False
        self.assertIn("not alive", self.run_exec())
        self.assertEqual(self.killed, [])
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))
        self.assertIn("abort", open(ur.log_path(self.data)).read())

    def test_not_claude_aborts(self):
        write_arm(self.root)
        with mock.patch.object(ur, "_comm", return_value="zsh"):
            self.assertIn("not a claude", self.run_exec())
        self.assertEqual(self.killed, [])

    def test_start_time_mismatch_aborts(self):
        write_arm(self.root)
        with mock.patch.object(ur, "_start_time", return_value="Mon Nov 16 11:00:00 2026"):
            self.assertIn("reused", self.run_exec())
        self.assertEqual(self.killed, [])

    def test_launcher_not_parent_aborts(self):
        write_arm(self.root)
        with mock.patch.object(ur, "_ppid", return_value=1234):
            self.assertIn("not the parent", self.run_exec())
        self.assertEqual(self.killed, [])
        self.assertFalse(os.path.exists(self.req_file()))  # no argv request written
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))  # disarmed
        self.assertIn("not the parent", open(ur.log_path(self.data)).read())  # and logged

    def test_launcher_is_parent_proceeds(self):
        write_arm(self.root)
        self.assertTrue(self.run_exec().startswith("ok"))
        self.assertEqual(self.killed, [FAKE_PID])
        self.assertTrue(os.path.exists(self.req_file()))

    def test_expired_arm_aborts(self):
        write_arm(self.root, expires=time.time() - 5)
        self.assertIn("expired", self.run_exec())
        self.assertEqual(self.killed, [])

    def test_busy_transcript_aborts(self):
        write_arm(self.root)
        tr = os.path.join(self.tmp.name, "t.jsonl")
        open(tr, "w").close()
        self.assertIn("still changing", self.run_exec(transcript=tr, max_wait=1.0))
        self.assertEqual(self.killed, [])

    def test_wrapper_refresh(self):
        write_arm(self.root)
        tr = os.path.join(self.tmp.name, "t.jsonl")
        open(tr, "w").close()
        os.utime(tr, (time.time() - 10, time.time() - 10))
        self.assertTrue(self.run_exec(transcript=tr).startswith("ok"))
        self.assertEqual(self.killed, [FAKE_PID])
        self.assertEqual(json.load(open(self.req_file())), ["--model", "opus", "--resume", "s1"])
        self.assertIsNone(ur.load_arm(self.root, "s1", self.data))
        self.assertEqual(len(open(ur.log_path(self.data)).read().strip().splitlines()), 1)
        self.assertTrue(os.path.isfile(os.path.join(self.state, "claude-utility", "relaunch", "plugin-root")))

    def test_wrapper_fresh(self):
        write_arm(self.root, mode="fresh", handoff=self.handoff)
        self.assertTrue(self.run_exec().startswith("ok"))
        self.assertEqual(json.load(open(self.req_file())),
                         ["-n", "nm", "--", "Read the handoff at %s first, then continue." % self.handoff])

    def test_sigterm_ignored_removes_request(self):
        write_arm(self.root)
        with mock.patch.object(ur, "_kill_term", side_effect=lambda p: self.killed.append(p)):
            self.assertIn("still alive", self.run_exec())
        self.assertFalse(os.path.exists(self.req_file()))

    def test_no_wrapper_is_noop(self):
        write_arm(self.root, runner="none", launcher_pid=None)
        with self.no_wrapper():
            self.assertTrue(self.run_exec().startswith("noop"))
        self.assertEqual(self.killed, [])

    def test_never_uses_sigkill(self):
        src = open(os.path.join(PLUGIN, "lib", "util_relaunch.py")).read()
        self.assertNotIn("SIGKILL", src)
        self.assertNotIn("kill -9", src)

    def test_background_refresh(self):
        write_arm(self.root, runner="background", launcher_pid=None, job_id="job42")
        calls = []
        with self.job_env(), \
                mock.patch.object(ur, "_run", side_effect=lambda cmd, env=None, cwd=None: calls.append((cmd, env)) or (0, "")), \
                mock.patch.object(ur, "_claude_bin", return_value="claude"):
            self.assertTrue(self.run_exec().startswith("ok"))
        self.assertEqual(calls[0][0], ["claude", "respawn", "job42"])
        self.assertEqual(self.killed, [])

    def test_background_fresh_stops_old_only_on_success(self):
        for rc, expect_stop in ((0, True), (1, False)):
            write_arm(self.root, mode="fresh", runner="background", launcher_pid=None, job_id="job42",
                      handoff=self.handoff)
            calls = []

            def fake(cmd, env=None, cwd=None, _rc=rc):
                calls.append((cmd, env))
                return (_rc if cmd[1] == "--bg" else 0), ""

            with self.job_env(), \
                    mock.patch.object(ur, "_run", side_effect=fake), \
                    mock.patch.object(ur, "_claude_bin", return_value="claude"), \
                    mock.patch.dict(os.environ, {"CLAUDE_PID": "1", "CLAUDE_CODE_SESSION_ID": "s", "CLAUDECODE": "1"}):
                self.run_exec()
            bg = calls[0]
            self.assertEqual(bg[0][:4], ["claude", "--bg", "--name", "nm ↻"])
            self.assertEqual(bg[0][4], "--")
            self.assertTrue(bg[0][5].startswith("Read the handoff at %s" % self.handoff))
            for v in ("CLAUDE_JOB_DIR", "CLAUDE_PID", "CLAUDE_CODE_SESSION_ID", "CLAUDECODE"):
                self.assertNotIn(v, bg[1])
            self.assertEqual(any(c[0][1] == "stop" for c in calls), expect_stop)


if __name__ == "__main__":
    unittest.main()
