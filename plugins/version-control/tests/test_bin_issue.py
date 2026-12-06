"""vc-issue draft: refuses secrets, home paths and emails; builds the new-issue URL; never overwrites."""
import os
import subprocess
import tempfile
import unittest
import urllib.parse

from _helpers import GIT, PLUGIN

BIN = os.path.join(PLUGIN, "bin", "vc-issue")
REPO = "kamal-here/claude_plugin_marketplace"
CLEAN = "Plugin: coding 0.3.0\n\nThe hook exits 2 on an empty file.\n"
# built from parts so the test file itself does not hold a scannable key
KEY = "ghp_" + "a1B2c3D4e5F6g7H8i9J0k1L2m3N4o5P6q7R8"


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = os.path.realpath(self.tmp.name)
        self.out = os.path.join(self.dir, "issue.md")

    def body(self, text):
        p = os.path.join(self.dir, "body.txt")
        with open(p, "w", encoding="utf-8") as fh:
            fh.write(text)
        return p

    def run_draft(self, text=CLEAN, kind="bug", extra=("--repo", REPO), cwd=None, out=None, title="Hook fails"):
        args = ["sh", BIN, "draft", "--kind", kind, "--title", title, "--body-file", self.body(text),
                "--out", out or self.out] + list(extra)
        return subprocess.run(args, capture_output=True, text=True, cwd=cwd or self.dir)

    def git_repo(self, url):
        d = os.path.join(self.dir, "repo")
        os.mkdir(d)
        subprocess.run([GIT, "init", "-q", d], check=True)
        subprocess.run([GIT, "-C", d, "remote", "add", "origin", url], check=True)
        return d


class Refusals(Case):
    def test_secret_refused(self):
        p = self.run_draft("token: %s\n" % KEY)
        self.assertEqual(p.returncode, 2, p.stderr)
        self.assertIn("line 1", p.stdout + p.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_home_path_refused(self):
        p = self.run_draft("ok\nat /home/jo/x\n")
        self.assertEqual(p.returncode, 2)
        self.assertIn("home path", p.stdout + p.stderr)
        self.assertIn("line 2", p.stdout + p.stderr)
        p = self.run_draft("see /Users/jo/proj/x.py\n")
        self.assertEqual(p.returncode, 2)
        self.assertIn("home path", p.stdout + p.stderr)

    def test_email_refused(self):
        p = self.run_draft("mail me at jo@example.com\n")
        self.assertEqual(p.returncode, 2)
        self.assertIn("email", p.stdout + p.stderr)

    def test_title_is_scanned_too(self):
        self.assertEqual(self.run_draft(title="crash in /Users/jo/x").returncode, 2)

    def test_bad_kind_refused(self):
        p = self.run_draft(kind="question")
        self.assertEqual(p.returncode, 2)
        self.assertFalse(os.path.exists(self.out))

    def test_existing_out_refused_and_kept(self):
        with open(self.out, "w") as fh:
            fh.write("keep")
        p = self.run_draft()
        self.assertEqual(p.returncode, 2)
        with open(self.out) as fh:
            self.assertEqual(fh.read(), "keep")

    def test_symlink_out_refused(self):
        target = os.path.join(self.dir, "t.txt")
        os.symlink(target, self.out)
        self.assertEqual(self.run_draft().returncode, 2)
        self.assertFalse(os.path.exists(target))

    def test_no_repo_and_no_remote_refused(self):
        d = os.path.join(self.dir, "plain")
        os.mkdir(d)
        subprocess.run([GIT, "init", "-q", d], check=True)
        p = self.run_draft(extra=(), cwd=d)
        self.assertEqual(p.returncode, 2)
        self.assertIn("repo", p.stderr)

    def test_bad_repo_value_refused(self):
        self.assertEqual(self.run_draft(extra=("--repo", "a/b/c")).returncode, 2)


class Accepts(Case):
    def test_clean_text_accepted(self):
        p = self.run_draft()
        self.assertEqual(p.returncode, 0, p.stderr)
        url = p.stdout.strip().splitlines()[-1]
        self.assertTrue(url.startswith("https://github.com/%s/issues/new?labels=bug&title=" % REPO), url)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(url).query)
        self.assertEqual(q["title"], ["Hook fails"])
        self.assertEqual(q["body"], [CLEAN])
        with open(self.out, encoding="utf-8") as fh:
            text = fh.read()
        self.assertTrue(text.startswith("# Hook fails\n"))
        self.assertIn("The hook exits 2", text)

    def test_feature_label_and_plugin_prefix(self):
        p = self.run_draft(kind="feature", extra=("--repo", REPO, "--plugin", "coding"))
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("labels=enhancement", p.stdout)
        q = urllib.parse.parse_qs(urllib.parse.urlparse(p.stdout.strip().splitlines()[-1]).query)
        self.assertEqual(q["title"], ["[coding] Hook fails"])

    def test_repo_from_https_remote(self):
        d = self.git_repo("https://github.com/o/r.git")
        p = self.run_draft(extra=(), cwd=d)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("https://github.com/o/r/issues/new?", p.stdout)

    def test_repo_from_ssh_remote(self):
        d = self.git_repo("git@github.com:o/r2.git")
        p = self.run_draft(extra=(), cwd=d)
        self.assertEqual(p.returncode, 0, p.stderr)
        self.assertIn("https://github.com/o/r2/issues/new?", p.stdout)

    def test_ssh_url_form(self):
        d = self.git_repo("ssh://git@github.com/o/r3")
        self.assertIn("o/r3/issues/new", self.run_draft(extra=(), cwd=d).stdout)

    def test_non_github_remote_refused(self):
        d = self.git_repo("https://example.org/o/r.git")
        self.assertEqual(self.run_draft(extra=(), cwd=d).returncode, 2)

    def test_long_url_falls_back_to_file(self):
        p = self.run_draft("word " * 3000 + "\n")
        self.assertEqual(p.returncode, 0, p.stderr)
        url = p.stdout.strip().splitlines()[-1]
        self.assertNotIn("body=", url)
        self.assertLessEqual(len(url), 6000)
        self.assertIn("paste", p.stdout)
        self.assertIn(self.out, p.stdout)
        self.assertTrue(os.path.exists(self.out))


if __name__ == "__main__":
    unittest.main()
