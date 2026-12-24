import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts")
FIX = os.path.join(HERE, "fixtures")


def run(*args, tool="vl-ingest"):
    return subprocess.run(["sh", os.path.join(BIN, tool)] + list(args), capture_output=True, text=True)


def asst(rid, out, model="model-beta"):
    return json.dumps({"type": "assistant", "requestId": rid, "message": {
        "model": model, "usage": {"input_tokens": 1, "output_tokens": out}}}) + "\n"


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

    # --- review additions -------------------------------------------------------------------------------------

    def meta_path(self, aid="a1"):
        return os.path.join(self.subdir, "agent-%s.meta.json" % aid)

    def test_bad_project_exits_2_with_one_line(self):
        afile = os.path.join(self.tmp, "afile")
        open(afile, "w").close()
        for bad in (os.path.join(self.tmp, "nope"), afile):
            r = run("--data", self.data, "--project", bad)
            self.assertEqual(r.returncode, 2, bad)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
            self.assertEqual(r.stdout, "")
            self.assertFalse(os.path.exists(os.path.join(self.data, "rows.jsonl")))

    @unittest.skipIf(not hasattr(os, "geteuid") or os.geteuid() == 0, "needs a non-root user")
    def test_unreadable_project_exits_2(self):
        os.chmod(self.projects, 0)
        self.addCleanup(os.chmod, self.projects, 0o700)
        self.assertEqual(run("--data", self.data, "--project", self.projects).returncode, 2)

    def test_hostile_meta_stores_only_a_short_clean_type(self):
        self.add_agent(meta=False)
        nested = "[" * 100000 + "]" * 100000
        hostile = [
            json.dumps({"agentType": "a\x1b[31m\nb\x00c" + "z" * 5000, "description": "SECRET AGENT DESCRIPTION"}),
            json.dumps({"agentType": {"agentType": "x", "description": "SECRET"}, "description": ["SECRET"]}),
            '{"agentType": %s}' % nested,
            '{"agentType": "ok", "description": "' + "SECRET" * 400000 + '"}',     # over META_LIMIT
            "9" * 10000,
            '{"agentType": "' + "\\u0000" * 50 + '"}',
        ]
        for text in hostile:
            with open(self.meta_path(), "w") as f:
                f.write(text)
            r = self.ingest()
            t = self.subs()[0]["agent_type"]
            self.assertLessEqual(len(t), 100)
            self.assertRegex(t, r"^[\w.:/@+<>-]+$")
            for name in ("rows.jsonl", "cursors.json"):
                with open(os.path.join(self.data, name)) as f:
                    self.assertNotIn("SECRET", f.read())
            self.assertNotIn("SECRET", r.stdout + r.stderr)
        with open(self.meta_path(), "w") as f:      # nothing usable in it at all
            f.write('{"description": "SECRET"}')
        os.remove(os.path.join(self.data, "rows.jsonl"))
        os.remove(os.path.join(self.data, "cursors.json"))
        self.ingest()
        self.assertEqual(self.subs()[0]["agent_type"], "unknown")

    def test_odd_names_are_cleaned(self):
        odd = os.path.join(self.projects, "pro j\x1b[2J\nx" + "p" * 200, "se s\ty", "subagents")
        os.makedirs(odd)
        shutil.copy(os.path.join(FIX, "agent.jsonl"), os.path.join(odd, "agent-a b\n\x1bc.jsonl"))
        self.ingest()
        r = [x for x in self.subs() if " " not in x["agent"] and x["session"].startswith("se_s")][0]
        for k in ("project", "session", "agent"):
            self.assertRegex(r[k], r"^[\w.:/@+<>-]+$")
        self.assertLessEqual(len(r["project"]), 255)
        # only rows.jsonl and cursors.json are written, and only in the data folder
        self.assertEqual(sorted(os.listdir(self.data)), ["cursors.json", "rows.jsonl"])

    def test_links_are_not_followed(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(os.path.join(outside, "sess-9", "subagents"))
        shutil.copy(os.path.join(FIX, "session.jsonl"), os.path.join(outside, "s.jsonl"))
        shutil.copy(os.path.join(FIX, "agent.jsonl"), os.path.join(outside, "sess-9", "subagents", "agent-z.jsonl"))
        os.symlink(outside, os.path.join(self.projects, "linked-dir"))                 # a folder link
        os.symlink(os.path.join(outside, "s.jsonl"), os.path.join(self.proj, "sess-link.jsonl"))   # a file link
        os.symlink(os.path.join(outside, "sess-9", "subagents", "agent-z.jsonl"),
                   os.path.join(self.subdir, "agent-zz.jsonl"))
        self.add_agent()
        r = self.ingest()
        self.assertIn("refused=2", r.stdout)
        self.assertEqual({x["agent"] for x in self.subs()}, {"a1"})
        self.assertEqual(len(self.rows()), 4)

    def test_file_deleted_or_replaced_by_a_fifo_between_listing_and_open(self):
        sys_path = os.path.join(os.path.dirname(PLUGIN), "value-ledger", "lib")
        import sys
        sys.path.insert(0, sys_path)
        import vl_ingest
        self.add_agent()
        paths = vl_ingest.find_transcripts(self.projects)
        os.remove(os.path.join(self.subdir, "agent-a1.jsonl"))
        os.remove(os.path.join(self.proj, "sess-0001.jsonl"))
        os.mkfifo(os.path.join(self.proj, "sess-0001.jsonl"))
        s = vl_ingest.ingest(paths, self.data)
        self.assertEqual((s["missing"], s["refused"], s["added"]), (1, 1, 0))

    def test_rotated_subagent_file_resets_only_its_own_cursor(self):
        self.add_agent("a1")
        self.add_agent("a2")
        self.ingest()
        self.assertEqual(len(self.rows()), 5)
        with open(os.path.join(self.subdir, "agent-a1.jsonl"), "w") as f:     # shorter, different content
            f.write(asst("req_NEW", 4))
        r = self.ingest()
        self.assertIn("added=1", r.stdout)
        got = sorted((x["agent"], x["request_id"]) for x in self.subs())
        self.assertEqual(got, [("a1", "req_NEW"), ("a1", "req_S1"), ("a2", "req_S1")])
        self.assertEqual(len(self.rows()), 6)
        self.assertIn("added=0", self.ingest().stdout)

    def test_partial_last_line_of_a_subagent_waits(self):
        self.add_agent()
        self.ingest()
        part = asst("req_P", 5)
        path = os.path.join(self.subdir, "agent-a1.jsonl")
        with open(path, "a") as f:
            f.write(part[:30])
        self.assertIn("added=0", self.ingest().stdout)
        with open(path, "a") as f:
            f.write(part[30:])
        self.assertIn("added=1", self.ingest().stdout)
        self.assertEqual(len(self.subs()), 2)

    def test_rows_from_v1_without_agent_key_still_load_and_dedupe(self):
        os.makedirs(self.data)
        old = {"cache_creation": 5, "cache_read": 100, "effort": "medium", "input": 10, "model": "model-alpha",
               "output": 1, "project": "proj-x", "request_id": "req_A", "session": "sess-0001",
               "ts": "2026-11-20T12:00:00.000Z"}
        with open(os.path.join(self.data, "rows.jsonl"), "w") as f:
            f.write(json.dumps(old) + "\n")
        self.ingest()
        rs = self.rows()
        self.assertEqual(sorted(x["request_id"] for x in rs), ["req_A", "req_B", "req_C"])    # no second req_A
        a = [x for x in rs if x["request_id"] == "req_A"][0]
        self.assertEqual(a["output"], 20)                         # the larger count replaced the V1 row's
        self.assertNotIn("agent", a)
        self.add_agent()
        self.ingest()
        self.assertEqual(len(self.rows()), 4)

    def test_same_request_id_in_two_agents_is_kept_per_agent_with_largest_output(self):
        self.add_agent("a1")
        self.add_agent("a2")
        with open(os.path.join(self.subdir, "agent-a2.jsonl"), "a") as f:
            f.write(asst("req_S1", 50))
        self.ingest()
        by = {(x["agent"], x["request_id"]): x["output"] for x in self.subs()}
        self.assertEqual(by, {("a1", "req_S1"): 9, ("a2", "req_S1"): 50})

    def test_late_meta_changes_only_its_agent_and_adds_no_rows(self):
        self.add_agent("a1", meta=False)
        self.add_agent("a2", meta=False)
        self.ingest()
        before = len(self.rows())
        shutil.copy(os.path.join(FIX, "agent.meta.json"), self.meta_path("a1"))
        r = self.ingest()
        self.assertIn("updated=1", r.stdout)
        self.assertIn("added=0", r.stdout)
        self.assertEqual(len(self.rows()), before)
        types = {x["agent"]: x["agent_type"] for x in self.subs()}
        self.assertEqual(types, {"a1": "reviewer-fake", "a2": "unknown"})
        main_rows = [x for x in self.rows() if not x.get("agent")]
        self.assertTrue(all("agent_type" not in x for x in main_rows))

    def test_a_meta_that_goes_bad_later_keeps_the_known_type(self):
        self.add_agent()
        self.ingest()
        for bad in (b'{"agentType": "x', None):
            if bad is None:
                os.remove(self.meta_path())
            else:
                with open(self.meta_path(), "wb") as f:
                    f.write(bad)
            self.assertIn("updated=0", self.ingest().stdout)
            self.assertEqual(self.subs()[0]["agent_type"], "reviewer-fake")
        # a streamed repeat read while the meta is bad does not erase it either
        with open(os.path.join(self.subdir, "agent-a1.jsonl"), "a") as f:
            f.write(asst("req_S1", 99))
        self.ingest()
        self.assertEqual((self.subs()[0]["output"], self.subs()[0]["agent_type"]), (99, "reviewer-fake"))

    def test_report_includes_subagent_tokens(self):
        def beta():
            out = run("--data", self.data, tool="vl-report").stdout
            return [int(x) for x in [l for l in out.splitlines() if l.startswith("model-beta")][0].split()[1:]]
        self.ingest()
        base = beta()
        self.add_agent()
        self.ingest()
        self.assertEqual([a - b for a, b in zip(beta(), base)], [7, 9, 40, 2])
        self.ingest()
        self.assertEqual([a - b for a, b in zip(beta(), base)], [7, 9, 40, 2])   # a re-run counts nothing twice


if __name__ == "__main__":
    unittest.main()
