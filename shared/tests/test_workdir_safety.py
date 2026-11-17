"""U9 / audit S1: workdir.py never follows a project file out of the project.

Temp dirs only. The "victim" stands in for a user file outside the project (an rc file, a git hook, ...).
"""
import json
import os
import tempfile
import unittest

from shared import workdir

WORK = "2026-01-01-demo"
OTHER = "2026-01-02-other"
VICTIM_TEXT = "ORIGINAL-OUTSIDE-CONTENT\n"


def snapshot(top):
    snap = {}
    for base, dirs, files in os.walk(top):
        for d in dirs:
            snap[os.path.join(base, d)] = "<dir>"
        for f in files:
            p = os.path.join(base, f)
            with open(p, "rb") as fh:
                snap[p] = fh.read()
    return snap


class WorkdirSafetyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.root = os.path.join(t, "proj")
        self.out = os.path.join(t, "outside")
        os.makedirs(os.path.join(self.root, "WORKDIR", WORK))
        os.makedirs(os.path.join(self.root, "WORKDIR", OTHER))
        os.makedirs(self.out)
        self.victim = os.path.join(self.out, "victim.txt")
        with open(self.victim, "w") as fh:
            fh.write(VICTIM_TEXT)
        self.before = snapshot(self.out)
        self.addCleanup(self.tmp.cleanup)

    def wd(self, *parts):
        return os.path.join(self.root, "WORKDIR", *parts)

    def assertOutsideIntact(self):
        self.assertEqual(snapshot(self.out), self.before)

    # ---------------------------------------------------------------- INDEX.md

    def test_render_index_never_writes_through_an_index_symlink(self):
        os.symlink(self.victim, self.wd("INDEX.md"))
        text = workdir.render_index(self.root)  # fails safe: skips the write, still returns the text
        self.assertIn("# WORKDIR index", text)
        self.assertOutsideIntact()

    def test_render_index_leaves_a_workdir_linked_outside_alone(self):
        os.rename(self.wd(), os.path.join(self.out, "wd"))
        self.before = snapshot(self.out)
        os.symlink(os.path.join(self.out, "wd"), self.wd())
        workdir.render_index(self.root)
        self.assertOutsideIntact()

    def test_render_index_skips_work_dirs_that_link_outside(self):
        ext = os.path.join(self.out, "ext")
        os.makedirs(ext)
        with open(os.path.join(ext, "meta.json"), "w") as fh:
            json.dump({"title": "EXTERNAL-TITLE", "status": "active"}, fh)
        os.symlink(ext, self.wd("2026-01-03-evil"))
        self.before = snapshot(self.out)
        text = workdir.render_index(self.root)
        self.assertNotIn("EXTERNAL-TITLE", text)
        self.assertNotIn("2026-01-03-evil", text)
        self.assertOutsideIntact()

    def test_render_index_ignores_a_meta_json_symlink(self):
        with open(os.path.join(self.out, "m.json"), "w") as fh:
            json.dump({"title": "EXTERNAL-TITLE"}, fh)
        self.before = snapshot(self.out)
        os.symlink(os.path.join(self.out, "m.json"), self.wd(WORK, "meta.json"))
        self.assertNotIn("EXTERNAL-TITLE", workdir.render_index(self.root))

    # ---------------------------------------------------------------- .sessions bindings

    def test_bind_refuses_a_symlinked_binding(self):
        os.makedirs(self.wd(".sessions"))
        os.symlink(self.victim, self.wd(".sessions", "s1"))
        with self.assertRaises(ValueError):
            workdir.bind(self.root, "s1", WORK)
        self.assertOutsideIntact()

    def test_bind_refuses_a_symlinked_sessions_dir(self):
        os.symlink(self.out, self.wd(".sessions"))
        with self.assertRaises(ValueError):
            workdir.bind(self.root, "s1", WORK)
        self.assertOutsideIntact()

    def test_current_work_ignores_a_symlinked_binding(self):
        with open(self.wd("CURRENT"), "w") as fh:
            fh.write(WORK + "\n")
        with open(self.victim, "w") as fh:
            fh.write(OTHER + "\n")  # a valid work id, but it lives outside the project
        self.before = snapshot(self.out)
        os.makedirs(self.wd(".sessions"))
        os.symlink(self.victim, self.wd(".sessions", "s1"))
        self.assertEqual(workdir.current_work(self.root, "s1"), WORK)

    def test_current_work_ignores_a_symlinked_current_file(self):
        with open(self.victim, "w") as fh:
            fh.write(OTHER + "\n")
        os.symlink(self.victim, self.wd("CURRENT"))
        self.assertIsNone(workdir.current_work(self.root))

    def test_current_work_refuses_a_work_dir_that_links_outside(self):
        ext = os.path.join(self.out, "ext")
        os.makedirs(ext)
        os.symlink(ext, self.wd("2026-01-03-evil"))
        with open(self.wd("CURRENT"), "w") as fh:
            fh.write("2026-01-03-evil\n")
        self.assertIsNone(workdir.current_work(self.root))

    def test_current_work_refuses_a_workdir_that_links_outside(self):
        os.rename(self.wd(), os.path.join(self.out, "wd"))
        with open(os.path.join(self.out, "wd", "CURRENT"), "w") as fh:
            fh.write(WORK + "\n")
        os.symlink(os.path.join(self.out, "wd"), self.wd())
        self.assertIsNone(workdir.current_work(self.root))

    # ---------------------------------------------------------------- create_work

    def test_create_work_refuses_a_workdir_that_links_outside(self):
        os.rename(self.wd(), os.path.join(self.out, "wd"))
        os.symlink(os.path.join(self.out, "wd"), self.wd())
        self.before = snapshot(self.out)
        with self.assertRaises(ValueError):
            workdir.create_work(self.root, "new-job", "New job", date="2026-01-05")
        self.assertOutsideIntact()

    def test_create_work_never_writes_through_a_state_or_meta_symlink(self):
        base = self.wd("2026-01-05-new-job")
        os.makedirs(base)
        os.symlink(self.victim, os.path.join(base, "STATE.md"))
        os.symlink(os.path.join(self.out, "meta-target.json"), os.path.join(base, "meta.json"))  # dangling
        workdir.create_work(self.root, "new-job", "New job", date="2026-01-05")
        self.assertOutsideIntact()

    # ---------------------------------------------------------------- find_root

    def test_find_root_ignores_a_gitdir_file_that_points_at_another_repo(self):
        main = os.path.join(self.out, "victim-main")
        os.makedirs(os.path.join(main, ".git", "worktrees", "x"))
        os.makedirs(os.path.join(main, "WORKDIR"))
        with open(os.path.join(main, ".git", "worktrees", "x", "commondir"), "w") as fh:
            fh.write("../..\n")
        hostile = os.path.join(self.root, "hostile")
        os.makedirs(hostile)
        with open(os.path.join(hostile, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % os.path.join(main, ".git", "worktrees", "x"))
        self.assertEqual(workdir.find_root(hostile), hostile)  # no back-link in the target: not a real worktree

    def test_find_root_accepts_a_worktree_with_its_back_link(self):
        main = os.path.join(self.root, "main")
        wt = os.path.join(self.root, "wt")
        gd = os.path.join(main, ".git", "worktrees", "wt")
        os.makedirs(gd)
        os.makedirs(wt)
        with open(os.path.join(gd, "commondir"), "w") as fh:
            fh.write("../..\n")
        with open(os.path.join(gd, "gitdir"), "w") as fh:
            fh.write(os.path.join(wt, ".git") + "\n")
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % gd)
        self.assertEqual(workdir.find_root(wt), main)

    def test_find_root_rejects_a_back_link_that_names_another_worktree(self):
        main = os.path.join(self.root, "main")
        wt = os.path.join(self.root, "wt")
        gd = os.path.join(main, ".git", "worktrees", "wt")
        os.makedirs(gd)
        os.makedirs(wt)
        with open(os.path.join(gd, "commondir"), "w") as fh:
            fh.write("../..\n")
        with open(os.path.join(gd, "gitdir"), "w") as fh:
            fh.write(os.path.join(self.root, "someone-else", ".git") + "\n")
        with open(os.path.join(wt, ".git"), "w") as fh:
            fh.write("gitdir: %s\n" % gd)
        self.assertEqual(workdir.find_root(wt), wt)

    def test_find_root_does_not_read_a_symlinked_git_file(self):
        main = os.path.join(self.out, "victim-main")
        os.makedirs(os.path.join(main, ".git", "worktrees", "x"))
        os.makedirs(os.path.join(main, "WORKDIR"))
        with open(os.path.join(main, ".git", "worktrees", "x", "commondir"), "w") as fh:
            fh.write("../..\n")
        with open(self.victim, "w") as fh:
            fh.write("gitdir: %s\n" % os.path.join(main, ".git", "worktrees", "x"))
        hostile = os.path.join(self.root, "hostile")
        os.makedirs(hostile)
        os.symlink(self.victim, os.path.join(hostile, ".git"))
        self.assertEqual(workdir.find_root(hostile), hostile)


if __name__ == "__main__":
    unittest.main()
