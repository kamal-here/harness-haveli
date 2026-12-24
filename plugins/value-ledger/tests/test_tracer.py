import json
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
BIN = os.path.join(PLUGIN, "scripts")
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
        # every byte the tools store or print is scanned for the fixture's fake secrets
        outs = [run("vl-ingest", "--data", self.data, self.sess)]
        outs.append(run("vl-ingest", "--data", self.data, self.sess))
        outs.append(run("vl-report", "--data", self.data))
        outs.append(run("vl-report", "--data", self.data, "--session", "sess-0001"))
        blobs = [o.stdout + o.stderr for o in outs]
        names = sorted(os.listdir(self.data))
        self.assertIn("rows.jsonl", names)
        for name in names:
            with open(os.path.join(self.data, name), "rb") as f:
                blobs.append(f.read().decode("utf-8", "replace"))
        for blob in blobs:
            self.assertNotIn("SECRET", blob)
            self.assertNotIn("/SECRET", blob)
        # the fixture really holds the secrets, so the scan above can fail
        with open(FIX) as f:
            fixture = f.read()
        for needle in ("SECRET PROMPT TEXT", "SECRET TOOL INPUT", "SECRET DESCRIPTION", "/SECRET/file/path.py",
                       "SECRET ASSISTANT TEXT", "SECRET BAD LINE", "SECRET UNKNOWN TYPE", "/SECRET/cwd/path"):
            self.assertIn(needle, fixture)

    def test_row_keys_are_numbers_and_ids_only(self):
        run("vl-ingest", "--data", self.data, self.sess)
        allowed = {"ts", "session", "project", "request_id", "model", "effort",
                   "input", "output", "cache_read", "cache_creation"}
        for r in rows(self.data):
            self.assertEqual(set(r), allowed)

    def test_no_cost_or_price_is_stored_or_printed(self):
        r = run("vl-ingest", "--data", self.data, self.sess)
        rep = run("vl-report", "--data", self.data)
        with open(os.path.join(self.data, "rows.jsonl")) as f:
            stored = f.read()
        for blob in (r.stdout, rep.stdout, stored):
            self.assertNotIn("cost", blob.lower())
            self.assertNotIn("price", blob.lower())
            self.assertNotIn("$", blob)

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
        self.assertEqual(list(cur.values())[0]["pos"], os.path.getsize(self.sess))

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

    # ---- cursor: shrunk, replaced, unterminated last line

    def _outputs(self):
        return sorted((x["request_id"], x["output"]) for x in rows(self.data))

    def test_truncated_file_is_reread_without_double_count_or_loss(self):
        run("vl-ingest", "--data", self.data, self.sess)
        before = self._outputs()
        with open(self.sess, "rb") as f:
            head = f.readlines()[:3]
        with open(self.sess, "wb") as f:
            f.writelines(head)
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("added=0", r.stdout)
        self.assertEqual(self._outputs(), before)

    def test_replaced_larger_file_is_read_from_the_start(self):
        run("vl-ingest", "--data", self.data, self.sess)
        with open(self.sess, "w") as f:
            for i in range(60):
                f.write(asst("new_%d" % i, i + 1, model="model-new"))
        self.assertGreater(os.path.getsize(self.sess), 0)
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=60", r.stdout)
        self.assertEqual(len([x for x in rows(self.data) if x["model"] == "model-new"]), 60)

    def test_rows_without_request_id_are_not_doubled_after_a_rewind(self):
        with open(self.sess, "w") as f:
            f.write(asst("", 7) + asst("", 8))
        run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(len(rows(self.data)), 2)
        with open(self.sess, "w") as f:   # replaced by an identical, shorter-than-cursor rewrite
            f.write(asst("", 7))
        run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(len(rows(self.data)), 2)

    def test_unterminated_last_line_that_is_whole_json_counts_once(self):
        run("vl-ingest", "--data", self.data, self.sess)
        with open(self.sess, "a") as f:
            f.write(asst("req_T", 11).rstrip("\n"))
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=1", r.stdout)
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=0", r.stdout)
        with open(self.sess, "a") as f:
            f.write("\n" + asst("req_U", 12))
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertIn("added=1", r.stdout)
        self.assertIn("bad_json=0", r.stdout)
        self.assertEqual(len(rows(self.data)), 5)

    def test_forged_cursors_cannot_crash_or_skip(self):
        os.makedirs(self.data)
        key = os.path.abspath(self.sess)
        for forged in ({key: 10 ** 12}, {key: -5}, {key: True}, {key: "7"}, {key: {"pos": "x"}},
                       {key: {"pos": 10 ** 12, "tail": 3}}, {key: [1]}, ["not", "a", "dict"], "x", None):
            with open(os.path.join(self.data, "cursors.json"), "w") as f:
                json.dump(forged, f)
            r = run("vl-ingest", "--data", self.data, self.sess)
            self.assertEqual(r.returncode, 0, (forged, r.stderr))
            self.assertEqual(sorted(x["request_id"] for x in rows(self.data)), ["req_A", "req_B", "req_C"], forged)

    def test_odd_json_lines_do_not_crash(self):
        with open(self.sess, "a") as f:
            f.write('{"type": []}\n{"type": {"a": 1}}\n[1,2]\n"str"\n123\nnull\n')
            f.write("[" * 200000 + "\n")
            f.write('{"type":"assistant","requestId":[1],"sessionId":{"a":1},"message":{"model":5,"usage":'
                    '{"input_tokens":"9","output_tokens":-3,"cache_read_input_tokens":1.5,'
                    '"cache_creation_input_tokens":true}}}\n')
            f.write(b"\xff\xfe not utf8\n".decode("latin-1"))
        r = run("vl-ingest", "--data", self.data, self.sess)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertNotIn("Traceback", r.stderr)
        odd = [x for x in rows(self.data) if x["request_id"] == ""][0]
        self.assertEqual((odd["input"], odd["output"], odd["cache_read"], odd["cache_creation"]), (0, 0, 0, 0))

    def test_stored_strings_are_short_and_printable(self):
        with open(self.sess, "w") as f:
            f.write(asst("req_X", 1, model="m" * 5000, sessionId="s\x1b[31m red\nline"))
        run("vl-ingest", "--data", self.data, self.sess)
        (r,) = rows(self.data)
        self.assertLessEqual(len(r["model"]), 100)
        self.assertNotIn("\x1b", r["session"])
        self.assertNotIn(" ", r["session"])

    # ---- paths and links

    def test_nothing_is_written_outside_data(self):
        before = sorted(os.listdir(self.tmp))
        run("vl-ingest", "--data", self.data, self.sess)
        run("vl-report", "--data", self.data)
        self.assertEqual(sorted(os.listdir(self.tmp)), sorted(before + ["data"]))
        self.assertEqual(sorted(os.listdir(self.data)), ["cursors.json", "rows.jsonl"])
        self.assertEqual(os.listdir(os.path.dirname(self.sess)), ["sess-0001.jsonl"])

    def test_linked_ledger_files_are_refused_and_target_untouched(self):
        for name in ("rows.jsonl", "cursors.json"):
            with self.subTest(name=name):
                shutil.rmtree(self.data, True)
                os.makedirs(self.data)
                victim = os.path.join(self.tmp, "victim-" + name)
                with open(victim, "w") as f:
                    f.write("KEEP\n")
                os.symlink(victim, os.path.join(self.data, name))
                r = run("vl-ingest", "--data", self.data, self.sess)
                self.assertEqual(r.returncode, 2, r.stdout)
                with open(victim) as f:
                    self.assertEqual(f.read(), "KEEP\n")
                if name == "rows.jsonl":   # a report over a linked ledger is an error, not an empty table
                    rep = run("vl-report", "--data", self.data)
                    self.assertEqual(rep.returncode, 2, rep.stdout)
                    self.assertNotIn("KEEP", rep.stdout)

    def test_data_folder_that_is_a_file_exits_2(self):
        with open(self.data, "w") as f:
            f.write("x")
        self.assertEqual(run("vl-ingest", "--data", self.data, self.sess).returncode, 2)

    def test_linked_or_special_transcripts_are_refused_not_followed(self):
        link = os.path.join(self.tmp, "proj-x", "linked.jsonl")
        os.symlink(self.sess, link)
        fifo = os.path.join(self.tmp, "proj-x", "pipe.jsonl")
        os.mkfifo(fifo)
        r = subprocess.run(["sh", os.path.join(BIN, "vl-ingest"), "--data", self.data, link, fifo, self.tmp],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("refused=3", r.stdout)
        self.assertIn("added=0", r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.data, "rows.jsonl")))

    # ---- memory

    def test_big_file_and_huge_line_stay_within_a_small_memory_bound(self):
        import sys
        import tracemalloc
        sys.path.insert(0, os.path.join(PLUGIN, "lib"))
        try:
            import vl_ingest
        finally:
            sys.path.pop(0)
        big = os.path.join(self.tmp, "proj-x", "big.jsonl")
        pad = "x" * 4000
        with open(big, "w") as f:
            for i in range(6000):                      # about 24 MB
                f.write(asst("big_%d" % i, i, **{"pad": pad}))
            f.write("y" * (3 * 1024 * 1024) + "\n")   # a line over the cap
            f.write(asst("after_huge", 5))
        self.assertGreater(os.path.getsize(big), 20 * 1024 * 1024)
        old = vl_ingest.MAX_LINE
        vl_ingest.MAX_LINE = 1024 * 1024
        try:
            tracemalloc.start()
            stats = vl_ingest.ingest([big], self.data)
            peak = tracemalloc.get_traced_memory()[1]
            tracemalloc.stop()
        finally:
            vl_ingest.MAX_LINE = old
        self.assertEqual(stats["added"], 6001)
        self.assertEqual(stats["too_long"], 1)
        self.assertLess(peak, 12 * 1024 * 1024, peak)   # the rows list itself is about 2 MB


if __name__ == "__main__":
    unittest.main()
