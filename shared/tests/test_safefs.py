"""Unit tests for shared/safefs.py: file I/O that never follows a link out of a root.

Every test runs twice: once with the descriptor-based implementation (POSIX) and once with the path-based
fallback (Windows, or any platform without dir_fd support). Exploit tests use temp dirs only; the "victim" file is
a stand-in for a user file outside the project.
"""
import os
import signal
import stat
import tempfile
import unittest
from unittest import mock

from shared import safefs

VICTIM_TEXT = "ORIGINAL-OUTSIDE-CONTENT\n"


class Common:
    force_path_impl = False

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = os.path.realpath(self.tmp.name)
        self.root = os.path.join(t, "proj")
        self.out = os.path.join(t, "outside")
        os.makedirs(self.root)
        os.makedirs(self.out)
        self.victim = os.path.join(self.out, "victim.txt")
        with open(self.victim, "w") as fh:
            fh.write(VICTIM_TEXT)
        self.addCleanup(self.tmp.cleanup)
        if self.force_path_impl:
            p = mock.patch.object(safefs, "_DIRFD", False)
            p.start()
            self.addCleanup(p.stop)
        elif not safefs._DIRFD:
            self.skipTest("no dir_fd support on this platform")

    def p(self, *parts):
        return os.path.join(self.root, *parts)

    def assertVictimIntact(self):
        with open(self.victim) as fh:
            self.assertEqual(fh.read(), VICTIM_TEXT)
        self.assertEqual(sorted(os.listdir(self.out)), ["victim.txt"])

    # ---------------------------------------------------------------- write_text_atomic

    def test_write_creates_file_and_parents(self):
        got = safefs.write_text_atomic(self.root, self.p("a", "b", "f.txt"), "héllo\n")
        self.assertEqual(got, self.p("a", "b", "f.txt"))
        with open(self.p("a", "b", "f.txt"), encoding="utf-8") as fh:
            self.assertEqual(fh.read(), "héllo\n")
        self.assertEqual(sorted(os.listdir(self.p("a", "b"))), ["f.txt"])  # no temp file left behind

    def test_write_replaces_and_keeps_mode(self):
        f = self.p("f.txt")
        with open(f, "w") as fh:
            fh.write("old")
        os.chmod(f, 0o600)
        safefs.write_text_atomic(self.root, f, "new")
        with open(f) as fh:
            self.assertEqual(fh.read(), "new")
        self.assertEqual(stat.S_IMODE(os.stat(f).st_mode), 0o600)

    def test_write_new_file_mode_follows_umask(self):
        old = os.umask(0o022)
        try:
            safefs.write_text_atomic(self.root, self.p("f.txt"), "x")
        finally:
            os.umask(old)
        self.assertEqual(stat.S_IMODE(os.stat(self.p("f.txt")).st_mode), 0o644)

    def test_write_relative_path_is_under_root(self):
        safefs.write_text_atomic(self.root, "rel.txt", "x")
        self.assertTrue(os.path.isfile(self.p("rel.txt")))

    def test_write_refuses_final_symlink(self):
        os.symlink(self.victim, self.p("STATE.md"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.write_text_atomic(self.root, self.p("STATE.md"), "pwn")
        self.assertVictimIntact()
        self.assertTrue(os.path.islink(self.p("STATE.md")))

    def test_planted_tmp_symlink_is_never_used(self):
        os.symlink(self.victim, self.p("STATE.md.tmp"))
        safefs.write_text_atomic(self.root, self.p("STATE.md"), "rendered\n")
        self.assertVictimIntact()
        self.assertFalse(os.path.islink(self.p("STATE.md")))
        with open(self.p("STATE.md")) as fh:
            self.assertEqual(fh.read(), "rendered\n")

    def test_write_refuses_symlinked_parent_outside(self):
        os.symlink(self.out, self.p("link"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.write_text_atomic(self.root, self.p("link", "f.txt"), "pwn")
        self.assertVictimIntact()

    def test_write_allows_symlinked_parent_inside_root(self):
        os.makedirs(self.p("real"))
        os.symlink(self.p("real"), self.p("alias"))
        safefs.write_text_atomic(self.root, self.p("alias", "f.txt"), "ok")
        self.assertTrue(os.path.isfile(self.p("real", "f.txt")))

    def test_write_refuses_dotdot_escape(self):
        os.makedirs(self.p("a"))
        for path in (self.p("a", "..", "..", "outside", "x.txt"), os.path.join(self.root, "..", "outside", "x.txt")):
            with self.assertRaises(safefs.SafeFsError, msg=path):
                safefs.write_text_atomic(self.root, path, "pwn")
        self.assertVictimIntact()

    def test_write_refuses_absolute_path_outside(self):
        with self.assertRaises(safefs.SafeFsError):
            safefs.write_text_atomic(self.root, os.path.join(self.out, "new.txt"), "pwn")
        self.assertVictimIntact()

    def test_write_refuses_directory_and_bad_names(self):
        os.makedirs(self.p("d"))
        for path in (self.p("d"), self.p("d") + os.sep, self.p("."), self.p("d", "..")):
            with self.assertRaises(safefs.SafeFsError, msg=path):
                safefs.write_text_atomic(self.root, path, "x")

    def test_write_refuses_nul_byte(self):
        with self.assertRaises(safefs.SafeFsError):
            safefs.write_text_atomic(self.root, self.p("a\0b"), "x")

    def test_write_refuses_fifo(self):
        os.mkfifo(self.p("pipe"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.write_text_atomic(self.root, self.p("pipe"), "x")

    def test_root_may_be_a_symlink(self):
        link = os.path.join(os.path.dirname(self.root), "rootlink")
        os.symlink(self.root, link)
        safefs.write_text_atomic(link, os.path.join(link, "f.txt"), "ok")
        self.assertTrue(os.path.isfile(self.p("f.txt")))

    def test_writes_create_a_missing_root_but_reads_do_not(self):
        fresh = os.path.join(os.path.dirname(self.root), "fresh", "data")  # e.g. the plugin data dir on first run
        with self.assertRaises(FileNotFoundError):
            safefs.read_text(fresh, os.path.join(fresh, "a", "f.txt"))
        self.assertFalse(os.path.exists(fresh))
        safefs.append_text(fresh, os.path.join(fresh, "relaunch", "log"), "x\n")
        safefs.write_text_atomic(fresh, os.path.join(fresh, "sessions", "s.json"), "{}")
        self.assertTrue(os.path.isfile(os.path.join(fresh, "relaunch", "log")))
        self.assertTrue(os.path.isfile(os.path.join(fresh, "sessions", "s.json")))

    def test_failed_write_leaves_no_temp_file(self):
        with mock.patch.object(safefs.os, "fsync", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                safefs.write_text_atomic(self.root, self.p("f.txt"), "x")
        self.assertEqual(os.listdir(self.root), [])

    # ---------------------------------------------------------------- append_text

    def test_append_creates_and_appends(self):
        safefs.append_text(self.root, self.p("sub", "log"), "one\n")
        safefs.append_text(self.root, self.p("sub", "log"), "two\n")
        with open(self.p("sub", "log")) as fh:
            self.assertEqual(fh.read(), "one\ntwo\n")

    def test_append_refuses_final_symlink(self):
        os.symlink(self.victim, self.p("log"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.append_text(self.root, self.p("log"), "pwn\n")
        self.assertVictimIntact()

    def test_append_refuses_hardlink_to_outside_file(self):
        os.link(self.victim, self.p("log"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.append_text(self.root, self.p("log"), "pwn\n")
        with open(self.victim) as fh:
            self.assertEqual(fh.read(), VICTIM_TEXT)

    def test_append_refuses_symlinked_parent_outside(self):
        os.symlink(self.out, self.p("link"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.append_text(self.root, self.p("link", "log"), "pwn\n")
        self.assertVictimIntact()

    def test_append_refuses_fifo_without_blocking(self):
        os.mkfifo(self.p("pipe"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.append_text(self.root, self.p("pipe"), "x")

    def test_open_append_fd(self):
        fd = safefs.open_append_fd(self.root, self.p("sub", "log"))
        try:
            os.write(fd, b"hi\n")
        finally:
            os.close(fd)
        with open(self.p("sub", "log")) as fh:
            self.assertEqual(fh.read(), "hi\n")
        os.symlink(self.victim, self.p("evil"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.open_append_fd(self.root, self.p("evil"))
        self.assertVictimIntact()

    # ---------------------------------------------------------------- read_text

    def test_read_ok_and_replaces_bad_bytes(self):
        with open(self.p("f.txt"), "wb") as fh:
            fh.write(b"ok \xff\xfe end\n")
        self.assertEqual(safefs.read_text(self.root, self.p("f.txt")), "ok �� end\n")

    def test_read_bytes_keeps_every_byte(self):
        raw = b"a\0b\xff\r\n"
        with open(self.p("raw.bin"), "wb") as fh:
            fh.write(raw)
        self.assertEqual(safefs.read_bytes(self.root, self.p("raw.bin")), raw)
        os.symlink(self.victim, self.p("link.bin"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_bytes(self.root, self.p("link.bin"))

    def test_read_missing_file_is_file_not_found(self):
        with self.assertRaises(FileNotFoundError):
            safefs.read_text(self.root, self.p("nope.txt"))
        with self.assertRaises(FileNotFoundError):
            safefs.read_text(self.root, self.p("no", "dir", "nope.txt"))

    def test_read_refuses_final_symlink(self):
        os.symlink(self.victim, self.p("f.txt"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.p("f.txt"))

    def test_read_refuses_symlinked_parent_outside_and_absolute_outside(self):
        os.symlink(self.out, self.p("link"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.p("link", "victim.txt"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.victim)
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.p("..", "outside", "victim.txt"))

    def test_read_refuses_over_limit(self):
        with open(self.p("big.txt"), "w") as fh:
            fh.write("x" * 100)
        self.assertEqual(len(safefs.read_text(self.root, self.p("big.txt"), limit=100)), 100)
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.p("big.txt"), limit=99)

    def test_read_fifo_is_refused_without_blocking(self):
        os.mkfifo(self.p("pipe"))

        def alarm(*_a):
            raise AssertionError("read_text blocked on a FIFO")

        old = signal.signal(signal.SIGALRM, alarm)
        signal.alarm(5)
        try:
            with self.assertRaises(safefs.SafeFsError):
                safefs.read_text(self.root, self.p("pipe"))
        finally:
            signal.alarm(0)
            signal.signal(signal.SIGALRM, old)

    def test_read_refuses_directory_and_device(self):
        os.makedirs(self.p("d"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text(self.root, self.p("d"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.read_text("/dev", "/dev/null")  # a device is not a regular file

    # ---------------------------------------------------------------- remove_file / make_dirs / inside

    def test_remove_file(self):
        with open(self.p("f.txt"), "w") as fh:
            fh.write("x")
        self.assertTrue(safefs.remove_file(self.root, self.p("f.txt")))
        self.assertFalse(safefs.remove_file(self.root, self.p("f.txt")))
        self.assertFalse(safefs.remove_file(self.root, self.p("no", "dir", "f.txt")))

    def test_remove_refuses_symlink_and_outside(self):
        os.symlink(self.victim, self.p("f.txt"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.remove_file(self.root, self.p("f.txt"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.remove_file(self.root, self.victim)
        os.symlink(self.out, self.p("link"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.remove_file(self.root, self.p("link", "victim.txt"))
        self.assertVictimIntact()

    def test_make_dirs(self):
        got = safefs.make_dirs(self.root, self.p("a", "b", "c"))
        self.assertEqual(got, self.p("a", "b", "c"))
        self.assertTrue(os.path.isdir(self.p("a", "b", "c")))
        safefs.make_dirs(self.root, self.p("a", "b", "c"))  # idempotent

    def test_make_dirs_refuses_link_out_and_file_in_the_way(self):
        os.symlink(self.out, self.p("link"))
        with self.assertRaises(safefs.SafeFsError):
            safefs.make_dirs(self.root, self.p("link", "newdir"))
        self.assertVictimIntact()
        with open(self.p("file"), "w") as fh:
            fh.write("x")
        with self.assertRaises((safefs.SafeFsError, OSError)):
            safefs.make_dirs(self.root, self.p("file", "sub"))

    def test_inside(self):
        os.symlink(self.out, self.p("link"))
        os.makedirs(self.p("real"))
        self.assertTrue(safefs.inside(self.root, self.p("real")))
        self.assertTrue(safefs.inside(self.root, self.root))
        self.assertTrue(safefs.inside(self.root, self.p("not", "yet")))
        self.assertFalse(safefs.inside(self.root, self.p("link")))
        self.assertFalse(safefs.inside(self.root, self.out))
        self.assertFalse(safefs.inside(self.root, os.path.dirname(self.root)))
        self.assertFalse(safefs.inside(self.root, self.root + "-sibling"))  # prefix match is not containment

    def test_warn_prints_one_ascii_line_to_stderr(self):
        import io
        buf = io.StringIO()
        with mock.patch("sys.stderr", buf):
            safefs.warn("write STATE.md", safefs.SafeFsError("symlink", "x\nsecret-looking\x1b[31m"))
        out = buf.getvalue()
        self.assertEqual(out.count("\n"), 1)
        self.assertNotIn("\x1b", out)
        self.assertIn("refused write STATE.md", out)


class DescriptorImplTests(Common, unittest.TestCase):
    """Races that only the descriptor-based walk can close."""

    def test_parent_swapped_for_symlink_after_the_check_is_refused(self):
        os.makedirs(self.p("sub"))
        real_locate = safefs._locate

        def swap(root, path):
            res = real_locate(root, path)
            os.rmdir(self.p("sub"))
            os.symlink(self.out, self.p("sub"))
            return res

        with mock.patch.object(safefs, "_locate", swap):
            with self.assertRaises(safefs.SafeFsError):
                safefs.write_text_atomic(self.root, self.p("sub", "f.txt"), "pwn")
        self.assertVictimIntact()

    def test_leaf_swapped_for_symlink_after_the_check_is_refused_on_append(self):
        real_check = safefs._check_leaf

        def swap(parent, name, **kw):
            res = real_check(parent, name, **kw)
            os.symlink(self.victim, self.p("log"))
            return res

        with mock.patch.object(safefs, "_check_leaf", swap):
            with self.assertRaises(safefs.SafeFsError):
                safefs.append_text(self.root, self.p("log"), "pwn\n")
        self.assertVictimIntact()

    def test_leaf_swapped_for_symlink_before_replace_never_writes_through(self):
        real_check = safefs._check_leaf
        calls = []

        def swap(parent, name, **kw):
            calls.append(1)
            if len(calls) == 2:  # the re-check just before os.replace
                os.symlink(self.victim, self.p("STATE.md"))
            return real_check(parent, name, **kw)

        with mock.patch.object(safefs, "_check_leaf", swap):
            with self.assertRaises(safefs.SafeFsError):
                safefs.write_text_atomic(self.root, self.p("STATE.md"), "pwn\n")
        self.assertVictimIntact()
        self.assertEqual([n for n in os.listdir(self.root) if n != "STATE.md"], [])  # temp file cleaned up


class PathFallbackTests(Common, unittest.TestCase):
    force_path_impl = True


if __name__ == "__main__":
    unittest.main()
