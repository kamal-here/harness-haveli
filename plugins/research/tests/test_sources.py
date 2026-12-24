"""R1: research-sources add, verify and list."""
import datetime
import json
import os
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
WRAPPER = os.path.join(PLUGIN, "scripts", "research-sources")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))
import research_sources  # noqa: E402

PAGE = "Fast  builds\nneed a warm cache.\n\n\tRebuilds   take 3 seconds.\nNothing else matters.\n"


def days_ago(n):
    return (datetime.datetime.now(datetime.timezone.utc).date() - datetime.timedelta(days=n)).isoformat()


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = self._td.name
        self.dir = os.path.join(self.tmp, "research")
        self.page = os.path.join(self.tmp, "page.txt")
        with open(self.page, "w", encoding="utf-8") as f:
            f.write(PAGE)

    def run_cli(self, *args, cwd=None):
        return subprocess.run(["sh", WRAPPER] + list(args), capture_output=True, text=True, cwd=cwd or self.tmp)

    def add(self, fetched=None, grade="primary", page=None, url="https://example.com/a", title="Build notes"):
        args = ["add", "--url", url, "--title", title, "--grade", grade, "--file", page or self.page,
                "--dir", self.dir]
        if fetched:
            args += ["--fetched", fetched]
        return self.run_cli(*args)

    def verify(self, sid, *quotes):
        args = ["verify", sid, "--dir", self.dir]
        for q in quotes:
            args += ["--quote", q]
        return self.run_cli(*args)

    def ledger(self):
        with open(os.path.join(self.dir, "sources.jsonl"), encoding="utf-8") as f:
            return [json.loads(line) for line in f if line.strip()]


class Cli(Base):
    def test_help_exits_zero(self):
        for args in (["--help"], ["add", "--help"], ["verify", "--help"], ["list", "--help"]):
            r = self.run_cli(*args)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertIn("research-sources", r.stdout)

    def test_no_command_is_usage_error(self):
        r = self.run_cli()
        self.assertEqual(r.returncode, 2)


class Add(Base):
    def test_add_writes_row_and_saves_text(self):
        r = self.add(fetched="2026-01-05")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added s1", r.stdout)
        (row,) = self.ledger()
        self.assertEqual(row["id"], "s1")
        self.assertEqual(row["url"], "https://example.com/a")
        self.assertEqual(row["title"], "Build notes")
        self.assertEqual(row["grade"], "primary")
        self.assertEqual(row["fetched"], "2026-01-05")
        self.assertEqual(row["path"], "sources/s1.txt")
        with open(self.page, "rb") as f:
            data = f.read()
        import hashlib
        self.assertEqual(row["sha256"], hashlib.sha256(data).hexdigest())
        with open(os.path.join(self.dir, row["path"]), "rb") as f:
            self.assertEqual(f.read(), data)

    def test_ledger_never_holds_page_text(self):
        self.add()
        with open(os.path.join(self.dir, "sources.jsonl"), encoding="utf-8") as f:
            raw = f.read()
        self.assertNotIn("warm cache", raw)
        self.assertNotIn("Nothing else matters", raw)

    def test_ids_count_up(self):
        self.add()
        r = self.add(grade="forum")
        self.assertIn("added s2", r.stdout)
        self.assertEqual([x["id"] for x in self.ledger()], ["s1", "s2"])

    def test_fetched_defaults_to_today(self):
        self.add()
        today = datetime.datetime.now(datetime.timezone.utc).date().isoformat()
        self.assertIn(self.ledger()[0]["fetched"], (today, days_ago(1)))  # a midnight race is not a failure

    def test_every_grade_is_accepted_and_others_refused(self):
        for g in ("primary", "vendor", "secondary", "forum"):
            self.assertEqual(self.add(grade=g).returncode, 0, g)
        r = self.add(grade="blog")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertEqual(len(self.ledger()), 4)

    def test_missing_page_file_exits_2_one_line(self):
        r = self.add(page=os.path.join(self.tmp, "nope.txt"))
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "sources.jsonl")))

    def test_directory_as_page_file_exits_2(self):
        r = self.add(page=self.tmp)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_oversize_page_exits_2_one_line(self):
        big = os.path.join(self.tmp, "big.txt")
        with open(big, "wb") as f:
            f.truncate(research_sources.MAX_PAGE + 1)
        r = self.add(page=big)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertIn("larger", r.stderr)
        self.assertFalse(os.path.exists(os.path.join(self.dir, "sources.jsonl")))

    def test_page_at_the_limit_is_accepted(self):
        ok = os.path.join(self.tmp, "ok.txt")
        with open(ok, "wb") as f:
            f.write(b"a" * research_sources.MAX_PAGE)
        self.assertEqual(self.add(page=ok).returncode, 0)

    def test_binary_and_non_utf8_pages_exit_2(self):
        for name, data in (("nul.bin", b"abc\0def"), ("latin.txt", b"caf\xe9 au lait"), ("empty.txt", b"  \n")):
            p = os.path.join(self.tmp, name)
            with open(p, "wb") as f:
                f.write(data)
            r = self.add(page=p)
            self.assertEqual(r.returncode, 2, name)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, name)

    def test_bad_url_title_and_date_exit_2(self):
        for kw in ({"url": "ftp://example.com/x"}, {"url": "https://exa mple.com"}, {"title": "  "},
                   {"title": "two\nlines"}, {"fetched": "2026-13-45"}, {"fetched": "yesterday"},
                   {"fetched": "2999-01-01"}):
            r = self.add(**kw)
            self.assertEqual(r.returncode, 2, kw)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, kw)

    def test_no_work_folder_and_no_dir_exits_2(self):
        r = self.run_cli("add", "--url", "https://example.com", "--title", "t", "--grade", "vendor",
                         "--file", self.page)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_default_folder_is_the_work_research_folder(self):
        proj = os.path.join(self.tmp, "proj")
        os.makedirs(os.path.join(proj, "WORKDIR", "w1", "research"))
        with open(os.path.join(proj, "WORKDIR", "CURRENT"), "w") as f:
            f.write("w1\n")
        r = self.run_cli("add", "--url", "https://example.com", "--title", "t", "--grade", "vendor",
                         "--file", self.page, cwd=proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertTrue(os.path.isfile(os.path.join(proj, "WORKDIR", "w1", "research", "sources.jsonl")))
        r = self.run_cli("list", cwd=proj)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("s1", r.stdout)

    def test_a_linked_ledger_is_refused(self):
        os.makedirs(self.dir)
        outside = os.path.join(self.tmp, "outside.jsonl")
        open(outside, "w").close()
        os.symlink(outside, os.path.join(self.dir, "sources.jsonl"))
        r = self.add()
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)
        self.assertEqual(os.path.getsize(outside), 0)


class Verify(Base):
    def setUp(self):
        Base.setUp(self)
        self.assertEqual(self.add(fetched=days_ago(10)).returncode, 0)

    def test_found_quote_exits_0(self):
        r = self.verify("s1", "Rebuilds take 3 seconds.")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("FOUND", r.stdout)
        self.assertNotIn("NOT FOUND", r.stdout)
        self.assertIn("1 of 1", r.stdout)

    def test_whitespace_is_normalised_on_both_sides(self):
        r = self.verify("s1", "Fast builds need\n a   warm\tcache.", "builds need a warm cache. Rebuilds take")
        self.assertEqual(r.returncode, 0, r.stdout)
        self.assertIn("2 of 2", r.stdout)

    def test_missing_quote_is_rejected(self):
        r = self.verify("s1", "Rebuilds take 3 seconds.", "Rebuilds take 5 seconds.")
        self.assertEqual(r.returncode, 1)
        lines = r.stdout.splitlines()
        self.assertTrue(lines[0].startswith("FOUND"))
        self.assertTrue(lines[1].startswith("NOT FOUND"))
        self.assertIn("1 of 2", r.stdout)

    def test_match_is_verbatim_case_and_punctuation_count(self):
        for q in ("rebuilds take 3 seconds.", "Rebuilds take 3 seconds!", "Rebuilds take three seconds"):
            r = self.verify("s1", q)
            self.assertEqual(r.returncode, 1, q)
            self.assertIn("NOT FOUND", r.stdout)

    def test_quote_that_starts_with_a_dash_is_checked(self):
        with open(self.page, "w", encoding="utf-8") as f:
            f.write("Use -O2 or --fast here.\n")
        self.assertEqual(self.add().returncode, 0)
        r = self.verify("s2", "-O2", "--fast")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertIn("2 of 2", r.stdout)
        r = self.verify("s2", "-O3")
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("NOT FOUND", r.stdout)

    def test_empty_quote_is_a_usage_error(self):
        r = self.verify("s1", "  \n ")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_unknown_id_is_refused(self):
        for sid in ("s9", "s0", "x", "../s1"):
            r = self.verify(sid, "Rebuilds")
            self.assertEqual(r.returncode, 2, sid)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, sid)
            self.assertEqual(r.stdout, "", sid)

    def test_verify_without_a_ledger_refuses_the_id(self):
        self.dir = os.path.join(self.tmp, "empty")
        r = self.verify("s1", "x")
        self.assertEqual(r.returncode, 2)
        self.assertIn("no source s1", r.stderr)

    def test_fresh_source_has_no_stale_flag(self):
        r = self.verify("s1", "Rebuilds take 3 seconds.")
        self.assertNotIn("STALE", r.stdout)

    def test_old_source_is_flagged_stale_but_quotes_still_checked(self):
        self.assertEqual(self.add(fetched=days_ago(400)).returncode, 0)
        r = self.verify("s2", "Rebuilds take 3 seconds.")
        self.assertEqual(r.returncode, 0)
        self.assertIn("STALE", r.stdout)
        self.assertIn("FOUND", r.stdout)
        r = self.verify("s2", "not on the page")
        self.assertEqual(r.returncode, 1)
        self.assertIn("STALE", r.stdout)

    def test_changed_saved_text_is_refused(self):
        with open(os.path.join(self.dir, "sources", "s1.txt"), "a", encoding="utf-8") as f:
            f.write("An extra line added later.\n")
        r = self.verify("s1", "An extra line added later.")
        self.assertEqual(r.returncode, 1)
        self.assertIn("CHANGED", r.stdout)
        self.assertNotIn("FOUND", r.stdout.replace("NOT FOUND", ""))

    def test_missing_saved_text_exits_2(self):
        os.remove(os.path.join(self.dir, "sources", "s1.txt"))
        r = self.verify("s1", "Rebuilds")
        self.assertEqual(r.returncode, 2)
        self.assertEqual(len(r.stderr.strip().splitlines()), 1)

    def test_ledger_path_cannot_leave_the_folder(self):
        outside = os.path.join(self.tmp, "secret.txt")
        with open(outside, "w") as f:
            f.write("outside text")
        row = self.ledger()[0]
        row["path"] = "../secret.txt"
        import hashlib
        row["sha256"] = hashlib.sha256(b"outside text").hexdigest()
        with open(os.path.join(self.dir, "sources.jsonl"), "w") as f:
            f.write(json.dumps(row) + "\n")
        r = self.verify("s1", "outside text")
        self.assertEqual(r.returncode, 2)
        self.assertNotIn("FOUND", r.stdout)

    def test_corrupt_ledger_line_exits_2(self):
        with open(os.path.join(self.dir, "sources.jsonl"), "a") as f:
            f.write("{not json\n")
        r = self.verify("s1", "Rebuilds")
        self.assertEqual(r.returncode, 2)
        self.assertIn("line 2", r.stderr)


class List(Base):
    def test_empty_and_filled(self):
        r = self.run_cli("list", "--dir", self.dir)
        self.assertEqual(r.returncode, 0)
        self.assertIn("no sources", r.stdout)
        self.add(fetched=days_ago(5), grade="vendor")
        self.add(fetched=days_ago(500), grade="forum")
        lines = self.run_cli("list", "--dir", self.dir).stdout.splitlines()
        self.assertEqual(len(lines), 2)
        f1, f2 = lines[0].split("\t"), lines[1].split("\t")
        self.assertEqual((f1[0], f1[1], f1[3]), ("s1", "vendor", "-"))
        self.assertEqual((f2[0], f2[1], f2[3]), ("s2", "forum", "stale"))


class Staleness(unittest.TestCase):
    D = datetime.date

    def test_cutoff_is_twelve_calendar_months_back(self):
        self.assertEqual(research_sources.stale_cutoff(self.D(2026, 11, 30)), self.D(2025, 11, 30))
        self.assertEqual(research_sources.stale_cutoff(self.D(2028, 2, 29)), self.D(2027, 2, 28))
        self.assertEqual(research_sources.stale_cutoff(self.D(2026, 1, 15)), self.D(2025, 1, 15))

    def test_boundary(self):
        now = self.D(2026, 11, 30)
        self.assertFalse(research_sources.is_stale(self.D(2025, 11, 30), now))
        self.assertFalse(research_sources.is_stale(self.D(2026, 6, 1), now))
        self.assertTrue(research_sources.is_stale(self.D(2025, 11, 29), now))

    def test_normalise(self):
        self.assertEqual(research_sources.normalise("  a \n\t b\r\n c  "), "a b c")


if __name__ == "__main__":
    unittest.main()
