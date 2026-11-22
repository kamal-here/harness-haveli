import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin")
FIX = os.path.join(HERE, "fixtures")


def run(*args):
    return subprocess.run(["sh", os.path.join(BIN, "vl-ingest")] + list(args), capture_output=True, text=True)


class Subagents(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.projects = os.path.join(self.tmp, "projects")
        self.proj = os.path.join(self.projects, "proj-x")
        self.subdir = os.path.join(self.proj, "sess-0001", "subagents")
        os.makedirs(self.subdir)
        shutil.copy(os.path.join(FIX, "session.jsonl"), os.path.join(self.proj, "sess-0001.jsonl"))

    def add_agent(self, aid="a1", meta=True):
        shutil.copy(os.path.join(FIX, "agent.jsonl"), os.path.join(self.subdir, "agent-%s.jsonl" % aid))
        if meta:
            shutil.copy(os.path.join(FIX, "agent.meta.json"), os.path.join(self.subdir, "agent-%s.meta.json" % aid))

    def rows(self):
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            return [json.loads(l) for l in f if l.strip()]

    def ingest(self):
        r = run("--data", self.data, "--project", self.projects)
        self.assertEqual(r.returncode, 0, r.stderr)
        return r

    def subs(self):
        return [r for r in self.rows() if r.get("agent")]

    def test_join(self):
        self.add_agent()
        self.ingest()
        s = self.subs()
        self.assertEqual(len(s), 1)
        self.assertEqual((s[0]["session"], s[0]["project"], s[0]["agent"], s[0]["agent_type"], s[0]["model"]),
                         ("sess-0001", "proj-x", "a1", "reviewer-fake", "model-beta"))
        self.assertEqual((s[0]["input"], s[0]["output"], s[0]["cache_read"], s[0]["cache_creation"]), (7, 9, 40, 2))
        self.assertEqual(len(self.rows()), 4)             # 3 main requests + 1 subagent request
        self.assertIn("added=0", self.ingest().stdout)    # a second run adds nothing

    def test_late_subagent_joins(self):
        self.ingest()
        self.assertEqual(self.subs(), [])
        self.add_agent()
        r = self.ingest()
        self.assertIn("added=1", r.stdout)
        self.assertEqual(self.subs()[0]["session"], "sess-0001")

    def test_late_meta_fixes_type(self):
        self.add_agent(meta=False)
        self.ingest()
        self.assertEqual(self.subs()[0]["agent_type"], "unknown")
        shutil.copy(os.path.join(FIX, "agent.meta.json"), os.path.join(self.subdir, "agent-a1.meta.json"))
        self.assertIn("updated=1", self.ingest().stdout)
        self.assertEqual(self.subs()[0]["agent_type"], "reviewer-fake")

    def test_growing_subagent_file_uses_own_cursor(self):
        self.add_agent()
        self.ingest()
        with open(os.path.join(self.subdir, "agent-a1.jsonl"), "a") as f:
            f.write(json.dumps({"type": "assistant", "requestId": "req_S2", "message": {
                "model": "model-beta", "usage": {"input_tokens": 1, "output_tokens": 1}}}) + "\n")
        self.assertIn("added=1", self.ingest().stdout)
        self.assertEqual(len(self.subs()), 2)

    def test_broken_meta(self):
        bad = {"truncated": b'{"agentType": "x', "list": b"[1]", "number-type": b'{"agentType": 5}',
               "empty": b"", "binary": b"\xff\xfe\x00"}
        for i, (name, data) in enumerate(sorted(bad.items())):
            aid = "b%d" % i
            self.add_agent(aid, meta=False)
            with open(os.path.join(self.subdir, "agent-%s.meta.json" % aid), "wb") as f:
                f.write(data)
        self.add_agent("nometa", meta=False)
        self.ingest()
        types = {r["agent"]: r["agent_type"] for r in self.subs()}
        self.assertEqual(len(types), len(bad) + 1)
        self.assertEqual(set(types.values()), {"unknown"})

    def test_long_type_is_cut_and_cleaned(self):
        self.add_agent(meta=False)
        with open(os.path.join(self.subdir, "agent-a1.meta.json"), "w") as f:
            json.dump({"agentType": "x y" * 100}, f)
        self.ingest()
        t = self.subs()[0]["agent_type"]
        self.assertEqual(len(t), 100)
        self.assertNotIn(" ", t)

    def test_no_description_or_content_stored(self):
        self.add_agent()
        self.ingest()
        for name in ("rows.jsonl", "cursors.json"):
            with open(os.path.join(self.data, name)) as f:
                text = f.read()
            self.assertNotIn("SECRET", text)
            self.assertNotIn("description", text)

    def test_symlinked_meta_gives_unknown(self):
        self.add_agent(meta=False)
        target = os.path.join(self.tmp, "elsewhere.json")
        shutil.copy(os.path.join(FIX, "agent.meta.json"), target)
        os.symlink(target, os.path.join(self.subdir, "agent-a1.meta.json"))
        self.ingest()
        self.assertEqual(self.subs()[0]["agent_type"], "unknown")

    def test_something_is_required(self):
        self.assertEqual(run("--data", self.data).returncode, 2)


if __name__ == "__main__":
    unittest.main()
