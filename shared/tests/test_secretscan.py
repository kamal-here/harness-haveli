import unittest

from shared import secretscan as ss

ALNUM = "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"


def body(n, alphabet=ALNUM):
    return (alphabet * 3)[:n]


# Fake keys are assembled at runtime so no file holds a complete literal key.
FAKES = {
    "aws-access-key": "AK" + "IA" + body(16),
    "github-token": "gh" + "p_" + body(36),
    "github-fine-grained": "github" + "_pat_" + body(40),
    "slack-token": "xo" + "xb-" + "1234567890-" + body(12),
    "stripe-live-key": "sk" + "_live_" + body(24),
    "stripe-restricted-key": "rk" + "_live_" + body(24),
    "anthropic-key": "sk" + "-ant-" + body(40),
    "openai-key": "sk" + "-" + body(40),
    "openai-project-key": "sk" + "-proj-" + body(40),
    "google-api-key": "AI" + "za" + body(35),
    "private-key": "-----BEGIN " + "RSA PRIVATE" + " KEY-----",
}


class ScanTextTests(unittest.TestCase):
    def test_every_high_rule_hits(self):
        for rule_id, fake in FAKES.items():
            with self.subTest(rule=rule_id):
                found = ss.scan_text("line one\nvalue = " + fake + "\n")
                ids = [f.rule_id for f in found]
                self.assertIn(rule_id, ids, found)
                f = [x for x in found if x.rule_id == rule_id][0]
                self.assertEqual(f.line, 2)
                self.assertEqual(f.confidence, "high")

    def test_ec_openssh_dsa_and_plain_headers(self):
        for kind in ("EC ", "OPENSSH ", "DSA ", ""):
            text = "-----BEGIN " + kind + "PRIVATE" + " KEY-----"
            self.assertEqual([f.rule_id for f in ss.scan_text(text)], ["private-key"], kind)

    def test_anthropic_not_also_openai(self):
        ids = [f.rule_id for f in ss.scan_text(FAKES["anthropic-key"])]
        self.assertEqual(ids, ["anthropic-key"])

    def test_preview_redacted(self):
        for rule_id, fake in FAKES.items():
            for f in ss.scan_text(fake):
                self.assertNotIn(fake, f.preview)
                self.assertLessEqual(len(f.preview), 5)
                self.assertTrue(f.preview.endswith("…"))
                self.assertTrue(len(f.preview) < len(fake))

    def test_allow_marker(self):
        text = "x = " + FAKES["aws-access-key"] + "  # secretscan: allow\ny = " + FAKES["github-token"]
        found = ss.scan_text(text)
        self.assertEqual([f.line for f in found], [2])

    def test_generic_low_confidence(self):
        text = "api_key = '" + "q" * 16 + "'"
        found = ss.scan_text(text)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].confidence, "low")
        self.assertEqual(found[0].rule_id, "generic-secret")

    def test_generic_needs_quotes_and_length(self):
        self.assertEqual(ss.scan_text("password = 'short'"), [])
        self.assertEqual(ss.scan_text("token: " + "z" * 20), [])

    def test_clean_text(self):
        self.assertEqual(ss.scan_text("just some prose\nwith AKIA short\n"), [])

    def test_path_recorded(self):
        found = ss.scan_text(FAKES["aws-access-key"], path="a/b.py")
        self.assertEqual(found[0].path, "a/b.py")


class DiffTests(unittest.TestCase):
    def test_only_added_lines(self):
        secret = FAKES["github-token"]
        diff = (
            "diff --git a/x.py b/x.py\n--- a/x.py\n+++ b/x.py\n@@ -1,3 +10,4 @@\n"
            " context\n-removed = " + FAKES["aws-access-key"] + "\n+added = " + secret + "\n more\n"
        )
        found = ss.scan_added_lines(diff)
        self.assertEqual(len(found), 1)
        self.assertEqual(found[0].path, "x.py")
        self.assertEqual(found[0].line, 11)
        self.assertEqual(found[0].rule_id, "github-token")

    def test_multiple_files_and_hunks(self):
        d = (
            "--- a/a.txt\n+++ b/a.txt\n@@ -0,0 +1,2 @@\n+one\n+k = " + FAKES["google-api-key"] + "\n"
            "--- a/b.txt\n+++ b/b.txt\n@@ -5 +5 @@\n-old\n+k = " + FAKES["slack-token"] + "\n"
        )
        found = ss.scan_added_lines(d)
        self.assertEqual([(f.path, f.line) for f in found], [("a.txt", 2), ("b.txt", 5)])

    def test_plus_plus_plus_header_not_scanned(self):
        self.assertEqual(ss.scan_added_lines("+++ b/x\n"), [])

    def test_allow_marker_in_diff(self):
        d = "+++ b/x\n@@ -0,0 +1 @@\n+" + FAKES["aws-access-key"] + " secretscan: allow\n"
        self.assertEqual(ss.scan_added_lines(d), [])


class FilenameTests(unittest.TestCase):
    def test_risky(self):
        for p in [".env", "a/.env.local", ".env.production", "k.pem", "x/id_rsa", "id_ed25519", "c.p12", "c.pfx",
                  "server.key", "credentials.json", "credentials-prod.json"]:
            with self.subTest(p=p):
                self.assertIsNotNone(ss.risky_filename(p))

    def test_safe(self):
        for p in [".env.example", "a/.env.sample", ".env.template", "readme.md", "env.py", "id_rsa.pub", "keys.txt"]:
            with self.subTest(p=p):
                self.assertIsNone(ss.risky_filename(p))


if __name__ == "__main__":
    unittest.main()
