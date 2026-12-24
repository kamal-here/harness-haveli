import atexit
import json
import os
import shutil
import subprocess
import tempfile
import unittest

from _helpers import PLUGIN, clean_env

BIN = os.path.join(PLUGIN, "scripts")
# vc-sandbox reads ~/.claude/settings.json (audit P2-4): the tools run with an empty home, never the developer's own
EMPTY_HOME = tempfile.mkdtemp(prefix="vc-test-home-")
atexit.register(shutil.rmtree, EMPTY_HOME, True)


def git(cwd, *args):
    env = clean_env(GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@e.x", GIT_COMMITTER_NAME="t",
                    GIT_COMMITTER_EMAIL="t@e.x")
    p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, env=env)
    assert p.returncode == 0, p.stderr
    return p.stdout


def tool(name, args, cwd=None):
    p = subprocess.run(["sh", os.path.join(BIN, name)] + list(args), capture_output=True, text=True,
                       cwd=cwd, env=clean_env(HOME=EMPTY_HOME))
    return p.returncode, p.stdout, p.stderr


class RepoCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = os.path.realpath(self.tmp.name)
        self.repo = os.path.join(self.root, "repo")
        os.mkdir(self.repo)
        git(self.repo, "init", "-q", "-b", "main")
        with open(os.path.join(self.repo, "a.txt"), "w") as fh:
            fh.write("a\n")
        git(self.repo, "add", "a.txt")
        git(self.repo, "commit", "-q", "-m", "chore: seed")

    def tearDown(self):
        self.tmp.cleanup()

    def feature(self, name="feat/t/x/y"):
        git(self.repo, "switch", "-q", "-c", name)
        with open(os.path.join(self.repo, "b.txt"), "w") as fh:
            fh.write("b\n")
        git(self.repo, "add", "b.txt")
        git(self.repo, "commit", "-q", "-m", "feat(x): add b")
        git(self.repo, "switch", "-q", "main")
        return name


class PrBodyTests(RepoCase):
    def test_sections_and_two_way(self):
        br = self.feature()
        rc, out, _ = tool("vc-prbody", ["--branch", br, "--door", "two-way", "--blast", "one file",
                                        "--what", "adds b.txt", "--evidence", "tests: 3 passed"], self.repo)
        self.assertEqual(rc, 0)
        for h in ("What changed", "Commits", "Files", "Evidence", "Merge Danger"):
            self.assertIn("\n" + h + "\n", out)
        self.assertIn("feat(x): add b", out)
        self.assertIn("b.txt", out)
        self.assertIn("Two-way door", out)
        self.assertNotIn("Opus", out)
        self.assertFalse(any(l.startswith("#") for l in out.splitlines()))

    def test_one_way_recommends_reviewers_and_writes_file(self):
        br = self.feature()
        dest = os.path.join(self.root, "msg.txt")
        rc, out, _ = tool("vc-prbody", ["--branch", br, "--door", "one-way", "--blast", "orders",
                                        "--out", dest], self.repo)
        self.assertEqual(rc, 0)
        with open(dest) as fh:
            text = fh.read()
        self.assertIn("Opus reviewer", text)
        self.assertIn("security-auditor", text)
        self.assertIn("Blast radius: orders", text)

    def _wide_feature(self, count, name="feat/t/x/wide"):
        git(self.repo, "switch", "-q", "-c", name)
        for i in range(count):
            with open(os.path.join(self.repo, "f%03d.txt" % i), "w") as fh:
                fh.write("x\n")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "feat(x): add many files")
        git(self.repo, "switch", "-q", "main")
        return name

    def _files_section(self, text):
        lines = text.split("\n")
        start = lines.index("Files") + 2
        end = lines.index("Evidence")
        return [l for l in lines[start:end] if l]

    def test_files_section_is_capped_on_a_wide_branch(self):
        br = self._wide_feature(45)
        rc, out, _ = tool("vc-prbody", ["--branch", br, "--door", "two-way", "--blast", "x"], self.repo)
        self.assertEqual(rc, 0)
        files = self._files_section(out)
        self.assertLessEqual(len(files), 33)
        self.assertTrue(any("45 files changed" in l for l in files))
        self.assertTrue(any("15 more files" in l and "git diff --stat main...%s" % br in l for l in files))

    def test_files_section_is_complete_on_a_small_branch(self):
        br = self._wide_feature(5, "feat/t/x/small")
        rc, out, _ = tool("vc-prbody", ["--branch", br, "--door", "two-way", "--blast", "x"], self.repo)
        files = self._files_section(out)
        self.assertEqual(len([l for l in files if "f00" in l]), 5)
        self.assertFalse(any("more files" in l for l in files))

    def test_errors(self):
        self.assertEqual(tool("vc-prbody", ["--branch", "nope", "--door", "one-way", "--blast", "x"], self.repo)[0], 2)
        self.assertEqual(tool("vc-prbody", ["--branch", "main"], self.repo)[0], 2)


class GoneTests(RepoCase):
    def test_gone_upstream(self):
        remote = os.path.join(self.root, "remote.git")
        subprocess.run(["git", "init", "-q", "--bare", remote], check=True)
        git(self.repo, "remote", "add", "origin", remote)
        br = self.feature()
        git(self.repo, "push", "-q", "-u", "origin", br)
        self.assertEqual(tool("vc-gone", [], self.repo)[1].strip(), "vc-gone: 0 gone")
        git(remote, "branch", "-q", "-D", br)
        git(self.repo, "fetch", "-q", "--prune")
        rc, out, _ = tool("vc-gone", [], self.repo)
        self.assertEqual(rc, 0)
        self.assertIn(br, out.splitlines())
        self.assertIn("1 gone", out)

    def test_no_remote_and_not_a_repo(self):
        self.assertIn("0 gone", tool("vc-gone", [], self.repo)[1])
        self.assertEqual(tool("vc-gone", ["--repo", self.root], self.root)[0], 2)


class SandboxTests(RepoCase):
    def test_paths_resolve_to_common_dir_from_linked_worktree(self):
        wt = os.path.join(self.root, "linked")
        git(self.repo, "worktree", "add", "-q", "-b", "feat/t/x/z", wt)
        rc, out, err = tool("vc-sandbox", ["show"], wt)
        self.assertEqual(rc, 0, err)
        cfg = json.loads(out)["sandbox"]
        common = os.path.join(self.repo, ".git")
        self.assertEqual(cfg["filesystem"]["denyWrite"],
                         [common + "/refs/heads/main", common + "/logs/refs/heads/main", common + "/refs/heads/master",
                          common + "/logs/refs/heads/master", common + "/packed-refs"])
        self.assertTrue(all(os.path.isabs(p) for p in cfg["filesystem"]["denyWrite"]))
        self.assertIs(cfg["enabled"], True)
        self.assertIs(cfg["allowUnsandboxedCommands"], False)
        self.assertIs(cfg["failIfUnavailable"], True)
        self.assertFalse(os.path.exists(os.path.join(wt, ".git", "refs")))  # .git is a file there

    def test_apply_merges_and_is_idempotent(self):
        dest = os.path.join(self.repo, ".claude", "settings.local.json")
        os.makedirs(os.path.dirname(dest))
        with open(dest, "w") as fh:
            json.dump({"permissions": {"allow": ["Read"]},
                       "sandbox": {"filesystem": {"denyWrite": ["/x"], "allowWrite": ["/y"]}}}, fh)
        for _ in range(2):
            self.assertEqual(tool("vc-sandbox", ["apply", dest], self.repo)[0], 0)
        with open(dest) as fh:
            data = json.load(fh)
        self.assertEqual(data["permissions"], {"allow": ["Read"]})
        self.assertEqual(data["sandbox"]["filesystem"]["allowWrite"], ["/y"])
        deny = data["sandbox"]["filesystem"]["denyWrite"]
        self.assertEqual(len(deny), 6)
        self.assertEqual(deny[0], "/x")

    def test_bad_json_and_not_a_repo(self):
        bad = os.path.join(self.root, "bad.json")
        with open(bad, "w") as fh:
            fh.write("[1]")
        self.assertEqual(tool("vc-sandbox", ["apply", bad], self.repo)[0], 2)
        self.assertEqual(tool("vc-sandbox", ["show", "--repo", self.root], self.root)[0], 2)


if __name__ == "__main__":
    unittest.main()
