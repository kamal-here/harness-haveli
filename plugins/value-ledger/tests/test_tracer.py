import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "bin")
FIX = os.path.join(HERE, "fixtures", "session.jsonl")


def run(tool, *args):
    return subprocess.run(["sh", os.path.join(BIN, tool)] + list(args), capture_output=True, text=True)


def asst(rid, out, model="model-alpha", inp=10, **extra):
    d = {"type": "assistant", "requestId": rid, "sessionId": "sess-0001", "timestamp": "2026-11-20T12:00:00.000Z",
         "effort": "medium", "message": {"model": model, "content": [], "usage": {
             "input_tokens": inp, "output_tokens": out, "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}
    d.update(extra)
    return json.dumps(d) + "\n"


def rows(data):
    with open(os.path.join(data, "rows.jsonl")) as f:
        return [json.loads(l) for l in f if l.strip()]


class Tracer(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        proj = os.path.join(self.tmp, "proj-x")
        os.makedirs(proj)
        self.sess = os.path.join(proj, "sess-0001.jsonl")
        shutil.copy(FIX, self.sess)

    def test_help_exits_zero(self):
        for t in ("vl-ingest", "vl-report"):
            self.assertEqual(run(t, "--help").returncode, 0)

    def test_ingest_dedupes_and_counts_skips(self):
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(r.returncode, 0, r.stderr)
        rs = rows(self.data)
        self.assertEqual(sorted(x["request_id"] for x in rs), ["req_A", "req_B", "req_C"])
        a = [x for x in rs if x["request_id"] == "req_A"][0]
        self.assertEqual((a["model"], a["input"], a["output"], a["cache_read"], a["cache_creation"]),
                         ("model-alpha", 10, 20, 100, 5))
        self.assertEqual(a["session"], "sess-0001")
        self.assertEqual(a["project"], "proj-x")
        self.assertEqual(a["effort"], "medium")
        self.assertIn("bad_json=1", r.stdout)
        self.assertIn("unknown=1", r.stdout)

    def test_no_content_stored(self):
        run("vl-ingest", "--data", self.data, self.sess)
        for name in os.listdir(self.data):
            with open(os.path.join(self.data, name)) as f:
                self.assertNotIn("SECRET", f.read())

    def test_second_ingest_adds_nothing(self):
        run("vl-ingest", "--data", self.data, self.sess)
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            before = f.read()
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(r.returncode, 0)
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            self.assertEqual(f.read(), before)
        self.assertIn("added=0", r.stdout)
        with open(os.path.join(self.data, "cursors.json")) as f:
            cur = json.load(f)
        self.assertEqual(list(cur.values())[0], os.path.getsize(self.sess))

    def test_appended_lines_are_read_from_cursor(self):
        run("vl-ingest", "--data", self.data, self.sess)
        line = {"type": "assistant", "requestId": "req_D", "sessionId": "sess-0001",
                "timestamp": "2026-11-20T11:00:00.000Z", "effort": "low",
                "message": {"model": "model-beta", "usage": {"input_tokens": 1, "output_tokens": 1,
                            "cache_read_input_tokens": 0, "cache_creation_input_tokens": 0}}}
        with open(self.sess, "a") as f:
            f.write(json.dumps(line) + "\n")
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=1", r.stdout)
        self.assertEqual(len(rows(self.data)), 4)

    def test_partial_last_line_waits(self):
        with open(self.sess, "a") as f:
            f.write('{"type":"assistant","requestId":"req_E"')
        run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(len(rows(self.data)), 3)
        with open(self.sess, "a") as f:
            f.write(',"sessionId":"sess-0001","message":{"model":"model-beta","usage":{"input_tokens":1,'
                    '"output_tokens":1,"cache_read_input_tokens":0,"cache_creation_input_tokens":0}}}\n')
        run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(len(rows(self.data)), 4)

    def test_report_tokens_per_model(self):
        run("vl-ingest", "--data", self.data, self.sess)
        r = run("vl-report", "--data", self.data)
        self.assertEqual(r.returncode, 0, r.stderr)
        lines = {l.split()[0]: l.split() for l in r.stdout.splitlines() if l.startswith("model-")}
        # model, input, output, cache_read, cache_creation
        self.assertEqual(lines["model-alpha"][1:5], ["15", "26", "107", "13"])
        self.assertEqual(lines["model-beta"][1:5], ["1", "2", "3", "4"])

    def test_report_empty_data(self):
        r = run("vl-report", "--data", self.data)
        self.assertEqual(r.returncode, 0)
        self.assertIn("no rows", r.stdout)

    def test_missing_file_is_reported_not_fatal(self):
        r = run("vl-ingest", "--data", self.data, os.path.join(self.tmp, "nope.jsonl"))
        self.assertEqual(r.returncode, 0)
        self.assertIn("missing=1", r.stdout)

    def _seed_big_ledger(self, n=6000):
        os.makedirs(self.data)
        with open(os.path.join(self.data, "rows.jsonl"), "w") as f:
            for i in range(n):
                f.write(json.dumps({"ts": "2026-11-01T00:00:00.000Z", "session": "old", "project": "p",
                                    "request_id": "old_%d" % i, "model": "model-old", "effort": "",
                                    "input": 1, "output": 1, "cache_read": 1, "cache_creation": 1}) + "\n")
        self.assertGreater(os.path.getsize(os.path.join(self.data, "rows.jsonl")), 1048576)

    def test_ledger_over_1mib_is_kept_not_replaced(self):
        self._seed_big_ledger()
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertEqual(len(rows(self.data)), 6003)

    def test_report_reads_ledger_over_1mib(self):
        self._seed_big_ledger()
        r = run("vl-report", "--data", self.data)
        self.assertEqual(r.returncode, 0, r.stderr)
        line = [l.split() for l in r.stdout.splitlines() if l.startswith("model-old")][0]
        self.assertEqual(line[1:5], ["6000"] * 4)

    def test_streamed_request_keeps_the_largest_output_in_one_run(self):
        with open(self.sess, "a") as f:
            f.write(asst("req_S", 3) + asst("req_S", 90) + asst("req_S", 40))
        run("vl-ingest", "--data", self.data, self.sess)
        s = [x for x in rows(self.data) if x["request_id"] == "req_S"]
        self.assertEqual([x["output"] for x in s], [90])

    def test_streamed_request_updated_by_a_later_run(self):
        with open(self.sess, "a") as f:
            f.write(asst("req_S", 3))
        run("vl-ingest", "--data", self.data, self.sess)
        with open(self.sess, "a") as f:
            f.write(asst("req_S", 90))
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=0", r.stdout)
        self.assertIn("updated=1", r.stdout)
        s = [x for x in rows(self.data) if x["request_id"] == "req_S"]
        self.assertEqual([x["output"] for x in s], [90])
        # a smaller repeat later changes nothing
        with open(self.sess, "a") as f:
            f.write(asst("req_S", 5))
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("updated=0", r.stdout)
        self.assertEqual([x["output"] for x in rows(self.data) if x["request_id"] == "req_S"], [90])


if __name__ == "__main__":
    unittest.main()
