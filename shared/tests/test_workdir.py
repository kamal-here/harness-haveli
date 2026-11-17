import json
import os
import subprocess
import tempfile
import unittest

from shared import workdir


class WorkdirTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_find_root(self):
        sub = os.path.join(self.root, "a", "b")
        os.makedirs(sub)
        os.makedirs(os.path.join(self.root, "a", "WORKDIR"))
        self.assertEqual(workdir.find_root(sub), os.path.join(self.root, "a"))
        os.makedirs(os.path.join(self.root, "g", "x", ".git"))
        self.assertEqual(workdir.find_root(os.path.join(self.root, "g", "x")), os.path.join(self.root, "g", "x"))

    def test_find_root_linked_worktree(self):
        main = os.path.join(self.root, "main")
        os.makedirs(main)
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.x",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@e.x")

        def git(*a):
            subprocess.run(["git", "-C", main] + list(a), check=True, capture_output=True, env=env)

        git("init", "-q")
        git("commit", "-q", "--allow-empty", "-m", "init")
        wt = os.path.join(self.root, "wt")
        git("worktree", "add", "-q", wt, "-b", "side")
        sub = os.path.join(wt, "x", "y")
        os.makedirs(sub)
        self.assertEqual(workdir.find_root(wt), os.path.realpath(main))
        self.assertEqual(workdir.find_root(sub), os.path.realpath(main))

    def test_find_root_submodule_shape_keeps_own_root(self):
        gd = os.path.join(self.root, "super", ".git", "modules", "m")
        os.makedirs(gd)
        mod = os.path.join(self.root, "super", "m")
        os.makedirs(mod)
        with open(os.path.join(mod, ".git"), "w") as fh:
            fh.write("gitdir: ../.git/modules/m\n")
        self.assertEqual(workdir.find_root(mod), mod)

    def test_find_root_fallback_cwd(self):
        sub = os.path.join(self.root, "plain")
        os.makedirs(sub)
        got = workdir.find_root(sub)
        # fallback is cwd unless an ancestor outside the temp dir has WORKDIR/.git
        self.assertTrue(got == sub or not got.startswith(self.root))

    def test_create_work(self):
        w = workdir.create_work(self.root, "my-job", "My job", date="2026-01-02")
        self.assertEqual(w, "2026-01-02-my-job")
        base = os.path.join(self.root, "WORKDIR", w)
        for sub in ("WORK-PLAN", "handoffs", "research", "reports", "inputs"):
            self.assertTrue(os.path.isdir(os.path.join(base, sub)), sub)
        meta = json.load(open(os.path.join(base, "meta.json")))
        self.assertEqual(set(meta), {"title", "status", "created", "last_session"})
        state = open(os.path.join(base, "STATE.md")).read()
        for h in ("## OBJECTIVE", "## CONTEXT", "## DONE-WHEN"):
            self.assertIn(h, state)

    def test_create_work_idempotent_keeps_state(self):
        w = workdir.create_work(self.root, "x", "T", date="2026-01-02")
        p = workdir.path(self.root, w, "state")
        open(p, "w").write("edited")
        workdir.create_work(self.root, "x", "T", date="2026-01-02")
        self.assertEqual(open(p).read(), "edited")

    def test_slug_validation(self):
        for bad in ("", "Bad", "-x", "a_b", "x" * 50, "a b", "../x"):
            with self.assertRaises(ValueError, msg=bad):
                workdir.create_work(self.root, bad, "T")
        workdir.create_work(self.root, "x" * 49, "T", date="2026-01-02")

    def test_path_kinds(self):
        w = "2026-01-02-x"
        expect = {"state": "STATE.md", "state_log": "state-log.jsonl", "work_plan": "WORK-PLAN",
                  "handoffs": "handoffs", "research": "research", "reports": "reports", "inputs": "inputs"}
        for kind, leaf in expect.items():
            self.assertEqual(workdir.path(self.root, w, kind), os.path.join(self.root, "WORKDIR", w, leaf))
        with self.assertRaises(ValueError):
            workdir.path(self.root, w, "nope")

    def test_current_work_and_bind(self):
        a = workdir.create_work(self.root, "a", "A", date="2026-01-02")
        b = workdir.create_work(self.root, "b", "B", date="2026-01-03")
        self.assertIsNone(workdir.current_work(self.root))
        open(os.path.join(self.root, "WORKDIR", "CURRENT"), "w").write(a + "\n")
        self.assertEqual(workdir.current_work(self.root), a)
        self.assertEqual(workdir.current_work(self.root, "sess1"), a)
        workdir.bind(self.root, "sess1", b)
        self.assertEqual(workdir.current_work(self.root, "sess1"), b)
        self.assertEqual(workdir.current_work(self.root, "sess2"), a)

    def test_stale_binding_ignored(self):
        os.makedirs(os.path.join(self.root, "WORKDIR", ".sessions"))
        open(os.path.join(self.root, "WORKDIR", ".sessions", "s"), "w").write("gone\n")
        self.assertIsNone(workdir.current_work(self.root, "s"))

    def test_bind_rejects_bad_input(self):
        with self.assertRaises(ValueError):
            workdir.bind(self.root, "../evil", "x")
        with self.assertRaises(ValueError):
            workdir.bind(self.root, "ok", "missing-work")

    def test_render_index(self):
        a = workdir.create_work(self.root, "a", "Alpha | pipe", date="2026-01-02")
        os.makedirs(os.path.join(self.root, "WORKDIR", "2026-01-01-nometa"))
        meta_p = os.path.join(self.root, "WORKDIR", a, "meta.json")
        m = json.load(open(meta_p))
        m["last_session"] = "2026-01-05"
        json.dump(m, open(meta_p, "w"))
        text = workdir.render_index(self.root)
        self.assertEqual(open(os.path.join(self.root, "WORKDIR", "INDEX.md")).read(), text)
        self.assertIn("| id | title | status | last session |", text)
        self.assertIn("| 2026-01-02-a | Alpha \\| pipe | active | 2026-01-05 |", text)
        self.assertIn("| 2026-01-01-nometa | 2026-01-01-nometa | unknown |", text)


if __name__ == "__main__":
    unittest.main()
