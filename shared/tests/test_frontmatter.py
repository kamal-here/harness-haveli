import unittest

from shared import frontmatter as fm


class ParseTests(unittest.TestCase):
    def test_no_frontmatter(self):
        self.assertEqual(fm.parse("hello\nworld\n"), ({}, "hello\nworld\n"))

    def test_empty_frontmatter(self):
        meta, body = fm.parse("---\n---\nbody\n")
        self.assertEqual(meta, {})
        self.assertEqual(body, "body\n")

    def test_scalars(self):
        meta, body = fm.parse("---\na: hello\nb: true\nc: false\nd: 42\ne: 'q: x'\nf: \"d\\\"q\"\n---\nB")
        self.assertEqual(meta, {"a": "hello", "b": True, "c": False, "d": 42, "e": "q: x", "f": 'd"q'})
        self.assertEqual(body, "B")

    def test_quoted_number_stays_string(self):
        meta, _ = fm.parse("---\na: '42'\nb: 'true'\n---\n")
        self.assertEqual(meta, {"a": "42", "b": "true"})

    def test_inline_list(self):
        meta, _ = fm.parse("---\na: [x, 'y, z', 3]\nb: []\n---\n")
        self.assertEqual(meta, {"a": ["x", "y, z", 3], "b": []})

    def test_block_list(self):
        meta, _ = fm.parse("---\na:\n  - x\n  - y\nb: 1\n---\n")
        self.assertEqual(meta, {"a": ["x", "y"], "b": 1})

    def test_block_list_same_indent(self):
        meta, _ = fm.parse("---\na:\n- x\n- y\n---\n")
        self.assertEqual(meta, {"a": ["x", "y"]})

    def test_list_of_maps(self):
        text = "---\nwhen:\n  - field: command\n    regex: 'rm -rf'\n  - field: x\n    regex: y\nname: n\n---\n"
        meta, _ = fm.parse(text)
        self.assertEqual(meta["when"], [{"field": "command", "regex": "rm -rf"}, {"field": "x", "regex": "y"}])
        self.assertEqual(meta["name"], "n")

    def test_nested_map(self):
        meta, _ = fm.parse("---\nmetadata:\n  k: v\n  n: 2\nz: 1\n---\n")
        self.assertEqual(meta, {"metadata": {"k": "v", "n": 2}, "z": 1})

    def test_literal_block(self):
        meta, _ = fm.parse("---\ndesc: |\n  line one\n  line two\nz: 1\n---\n")
        self.assertEqual(meta["desc"], "line one\nline two\n")
        self.assertEqual(meta["z"], 1)

    def test_folded_block(self):
        meta, _ = fm.parse("---\ndesc: >\n  line one\n  line two\n\n  para two\n---\n")
        self.assertEqual(meta["desc"], "line one line two\npara two\n")

    def test_comments_and_blank(self):
        meta, _ = fm.parse("---\n# full comment\na: 1\n\n  # indented comment\nb: x # trailing\n---\n")
        self.assertEqual(meta, {"a": 1, "b": "x"})

    def test_trailing_comment_keeps_quoted_hash(self):
        meta, _ = fm.parse("---\na: 'x # y'\n---\n")
        self.assertEqual(meta["a"], "x # y")

    def test_crlf(self):
        meta, body = fm.parse("---\r\na: 1\r\nb:\r\n  - x\r\n---\r\nbody\r\n")
        self.assertEqual(meta, {"a": 1, "b": ["x"]})
        self.assertIn("body", body)

    def test_missing_close(self):
        with self.assertRaises(fm.FrontmatterError):
            fm.parse("---\na: 1\nno close\n")

    def test_bad_line(self):
        with self.assertRaises(fm.FrontmatterError) as cm:
            fm.parse("---\na: 1\nnot a key value\n---\n")
        self.assertEqual(cm.exception.line, 3)

    def test_duplicate_key(self):
        with self.assertRaises(fm.FrontmatterError):
            fm.parse("---\na: 1\na: 2\n---\n")

    def test_tab_indent_rejected(self):
        with self.assertRaises(fm.FrontmatterError):
            fm.parse("---\na:\n\t- x\n---\n")

    def test_bad_indent(self):
        with self.assertRaises(fm.FrontmatterError):
            fm.parse("---\na: 1\n   b: 2\n---\n")

    def test_harness_rule_example(self):
        text = (
            "---\nname: env-file-write\nkind: guard\nenabled: true\n"
            "event: file            # bash | file | stop | prompt\naction: ask\n"
            "when:\n  - field: file_path\n    regex: '(^|/)\\.env(\\.[^/]*)?$'\n"
            "unless:\n  - field: file_path\n    regex: '\\.env\\.(example|sample|template)$'\n---\nMsg\n"
        )
        meta, body = fm.parse(text)
        self.assertEqual(meta["event"], "file")
        self.assertEqual(meta["when"][0]["regex"], "(^|/)\\.env(\\.[^/]*)?$")
        self.assertEqual(body, "Msg\n")


class DumpTests(unittest.TestCase):
    def roundtrip(self, meta):
        text = fm.dump(meta)
        again, _ = fm.parse(text)
        self.assertEqual(again, meta, text)

    def test_roundtrip_scalars(self):
        self.roundtrip({"a": "x", "b": True, "c": 3, "d": "42", "e": "true", "f": "", "g": "a: b", "h": "# c", "i": "- x"})

    def test_roundtrip_lists(self):
        self.roundtrip({"a": ["x", "y z", "3", 4], "b": [], "c": ["a, b"]})

    def test_roundtrip_maps(self):
        self.roundtrip({"when": [{"field": "f", "regex": "a|b"}], "metadata": {"k": "v", "n": 2}, "e": {}})

    def test_roundtrip_multiline(self):
        self.roundtrip({"a": "one\ntwo\n", "b": "one\ntwo", "c": "x\n\n", "d": " lead\nx\n"})

    def test_roundtrip_quotes(self):
        self.roundtrip({"a": "it's", "b": 'say "hi"', "c": "back\\slash", "d": "tab\there"})

    def test_dump_wraps_delimiters(self):
        out = fm.dump({"a": 1})
        self.assertTrue(out.startswith("---\n") and out.endswith("---\n"))


if __name__ == "__main__":
    unittest.main()
