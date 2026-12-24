import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts")


def ingest(*args):
    return subprocess.run(["sh", os.path.join(BIN, "vl-ingest")] + list(args), capture_output=True, text=True)


def line(rid):
    return json.dumps({"type": "assistant", "requestId": rid, "message": {
        "model": "model-beta", "usage": {"input_tokens": 1, "output_tokens": 2}}}) + "\n"


class IngestSummary(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        os.mkdir(self.data)
        self.projects = os.path.join(self.tmp, "projects")
        for name, n in (("proj-a", 2), ("proj-b", 1)):
            os.makedirs(os.path.join(self.projects, name))
            for i in range(n):
                with open(os.path.join(self.projects, name, "s%d.jsonl" % i), "w") as f:
                    f.write(line("%s-%d" % (name, i)))

    def test_names_folder_and_file_count(self):
        r = ingest("--data", self.data, "--project", self.projects)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(lines[0], "files=3 added=3 updated=0 bad_json=0 unknown=0 too_long=0 missing=0 refused=0")
        self.assertTrue(any(self.projects in x and x.rstrip().endswith("3") for x in lines[1:]), r.stdout)

    def test_two_folders_each_named(self):
        other = os.path.join(self.tmp, "other")
        os.makedirs(other)
        with open(os.path.join(other, "x.jsonl"), "w") as f:
            f.write(line("o-1"))
        r = ingest("--data", self.data, "--project", self.projects, "--project", other)
        extra = r.stdout.splitlines()[1:]
        self.assertTrue(any(self.projects in x and x.rstrip().endswith("3") for x in extra), r.stdout)
        self.assertTrue(any(other in x and x.rstrip().endswith("1") for x in extra), r.stdout)

    def test_odd_path_cannot_forge_a_summary_line(self):
        odd = os.path.join(self.tmp, "x\nfiles=99 added=99")
        os.makedirs(odd)
        r = ingest("--data", self.data, "--project", odd)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = r.stdout.splitlines()
        self.assertEqual(len(lines), 2, r.stdout)
        self.assertTrue(lines[1].startswith("project=") and lines[1].endswith(" files=0"), r.stdout)

    def test_unknown_counts_what_the_docs_say(self):
        path = os.path.join(self.tmp, "u.jsonl")
        with open(path, "w") as f:
            f.write("[1]\n{\"x\":1}\n{\"type\":\"weird\"}\n{\"type\":5}\n")   # 4 unknown
            f.write("not json\n")                                                       # bad_json, not unknown
            f.write(json.dumps({"type": "assistant", "requestId": "n", "message": {"model": "m"}}) + "\n")  # no usage
            f.write("{\"type\":\"user\"}\n")                                             # known type
        r = ingest("--data", self.data, path)
        self.assertEqual(r.stdout.splitlines()[0],
                         "files=1 added=0 updated=0 bad_json=1 unknown=4 too_long=0 missing=0 refused=0")

    def test_help_says_what_unknown_counts(self):
        r = ingest("--help")
        self.assertEqual(r.returncode, 0)
        text = " ".join(r.stdout.split())
        self.assertIn("unknown= counts JSON lines that are not an object or whose type is missing", text)


class SkillRule(unittest.TestCase):
    def test_each_skill_has_the_terminal_rule(self):
        for s in ("report", "log", "payoff", "html"):
            with open(os.path.join(PLUGIN, "skills", s, "SKILL.md")) as f:
                text = f.read()
            self.assertIn("Operation not permitted", text, s)
            self.assertIn("`! ` prefix", text, s)
            self.assertIn("scripts/", text, s)


if __name__ == "__main__":
    unittest.main()
