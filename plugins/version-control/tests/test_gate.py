"""Rows 24-28: secret filenames, the commit gate (D7 changed paths), --no-verify, askPaths.
Fake secrets are built at runtime; no full secret literal is written in this file."""
import os
import tempfile
import unittest

from _helpers import D, git, make_repo, rows_of
import vc_engine
from vc_state import RealState

AKIA = "AKI" + "AABCDEFGHIJKLMNOP"
ANT = "sk-" + "ant-" + "abcdefghijklmnopqrstuvwxyz0123456789"
PEM = "-----BEGIN " + "RSA PRIVATE KEY-----"


class GateCases(unittest.TestCase):
    def setUp(self):
        tmp, self.root = make_repo("feat/x")
        self.addCleanup(tmp.cleanup)

    def w(self, rel, text):
        p = os.path.join(self.root, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def real(self, cmd):
        return vc_engine.decide_command(cmd, self.root, state=RealState(), settings={"home": "/home/test", "layer2": False})

    def assertDeny(self, cmd, row):
        d = self.real(cmd)
        self.assertEqual(d.verdict, "deny", "%r -> %s %s" % (cmd, d.verdict, d.reason))
        self.assertIn(row, rows_of(d))
        for secret in (AKIA, ANT, PEM):
            self.assertNotIn(secret, d.reason)
            self.assertNotIn(secret[:10], d.reason)
        return d

    # ---------------------------------------------------------------- row 24
    def test_R24_secret_filenames_in_add(self):
        for name in (".env", ".env.local", ".env.production", "key.pem", "id_rsa", "id_ed25519", "cert.p12", "cert.pfx",
                     "server.key", "credentials.json", "credentials-prod.json", "sub/dir/.env"):
            self.assertEqual(D("git add " + name).verdict, "deny", name)
            self.assertIn("24", rows_of(D("git add " + name)))

    def test_R24_add_force_of_a_secret_file_is_deny_not_just_ask(self):
        d = D("git add -f .env")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("24", rows_of(d))

    def test_R24_templates_are_fine(self):
        for name in (".env.example", ".env.sample", ".env.template", "id_rsa.pub", "keys.md"):
            self.assertEqual(D("git add " + name).verdict, "none", name)

    def test_R24_staged_secret_filename_blocks_the_commit(self):
        for name in (".env", "a/server.key", "id_rsa"):
            d = D("git commit -m x", staged=[name])
            self.assertEqual(d.verdict, "deny")
            self.assertIn("24", rows_of(d))

    def test_R24_real_repo_staged_env_file(self):
        self.w(".env", "A=1\n")
        git(self.root, "add", "-f", ".env")
        self.assertDeny("git commit -m x", "24")

    # ---------------------------------------------------------------- row 25
    def test_R25_secret_in_the_index(self):
        self.w("a.py", "K = '%s'\n" % AKIA)
        git(self.root, "add", "a.py")
        self.assertDeny("git commit -m x", "25")

    def test_R25_secret_in_a_file_added_earlier_in_the_chain(self):
        self.w("a.py", "K = '%s'\n" % ANT)
        self.assertDeny("git add a.py && git commit -m x", "25")

    def test_R25_secret_through_add_dot_and_add_A(self):
        self.w("sub/b.py", "K = '%s'\n" % AKIA)
        self.assertDeny("git add . && git commit -m x", "25")
        self.assertDeny("git add -A && git commit -m x", "25")

    def test_R25_secret_through_commit_a(self):
        self.w("README.md", "token = '%s'\n" % ANT)
        self.assertDeny("git commit -a -m x", "25")

    def test_R25_secret_through_commit_pathspec(self):
        self.w("README.md", "key: %s\n" % PEM)
        self.assertDeny("git commit -m x README.md", "25")

    def test_R25_private_key_block_is_found(self):
        self.w("k.txt", PEM + "\nMIIE\n")
        git(self.root, "add", "k.txt")
        self.assertDeny("git commit -m x", "25")

    def test_R25_clean_content_passes(self):
        self.w("a.py", "print('hello')\n")
        self.assertEqual(self.real("git add a.py && git commit -m x").verdict, "none")
        self.assertEqual(self.real("git add -A && git commit -m x").verdict, "none")
        git(self.root, "add", "a.py")
        self.assertEqual(self.real("git commit -m x").verdict, "none")

    def test_R25_allow_marker_is_honoured(self):
        self.w("a.py", "K = '%s'  # secretscan: allow\n" % AKIA)
        self.assertEqual(self.real("git add a.py && git commit -m x").verdict, "none")

    def test_R25_file_written_earlier_in_the_chain_is_unknowable(self):
        d = self.real("echo hello > new.txt && git add new.txt && git commit -m x")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("25", rows_of(d))
        self.assertIn("separate calls", d.reason)

    def test_R25_tee_and_sed_in_the_chain_are_unknowable(self):
        self.w("a.py", "x = 1\n")
        for pre in ("echo x | tee a.py", "sed -i '' s/1/2/ a.py", "cp README.md a.py"):
            d = self.real("%s && git add a.py && git commit -m x" % pre)
            self.assertEqual(d.verdict, "deny", pre)
            self.assertIn("25", rows_of(d))

    def test_R25_unresolved_add_path_is_unknowable(self):
        d = self.real("git add $F && git commit -m x")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("25", rows_of(d))

    def test_R25_unresolved_commit_path_is_unknowable(self):
        d = self.real("git commit -m x $F")
        self.assertEqual(d.verdict, "deny")
        self.assertIn("25", rows_of(d))

    def test_R25_add_alone_is_none_even_when_unresolved(self):
        self.assertEqual(self.real("git add $F").verdict, "none")

    def test_R25_blob_over_the_size_limit(self):
        with open(os.path.join(self.root, "big.bin"), "wb") as fh:
            fh.write(b"\0" * (6 * 1024 * 1024))
        git(self.root, "add", "big.bin")
        self.assertDeny("git commit -m x", "25")
        git(self.root, "config", "vc.maxFileMb", "20")
        self.assertEqual(self.real("git commit -m x").verdict, "none")

    def test_R25_reason_never_carries_the_secret(self):
        self.w("a.py", "K = '%s'\n" % ANT)
        git(self.root, "add", "a.py")
        d = self.real("git commit -m x")
        self.assertNotIn(ANT, d.reason)
        self.assertNotIn("abcdefghijklmnop", d.reason)
        self.assertIn("anthropic-key", d.reason)

    def test_R25_command_text_with_a_secret_is_not_echoed(self):
        d = D("git push https://user:%s@host/x.git HEAD:main" % ("pw" + "x" * 12))
        self.assertEqual(d.verdict, "deny")
        self.assertNotIn("x" * 12, d.reason)
        d2 = D("git push origin HEAD:main --push-option=token=%s" % ANT)
        self.assertNotIn(ANT, d2.reason)

    # ---------------------------------------------------------------- row 27
    def test_R27_no_verify_forms(self):
        for cmd in ("git commit --no-verify -m x", "git commit -n -m x", "git commit -nm x", "git merge --no-verify x",
                    "git am --no-verify p"):
            self.assertEqual(D(cmd).verdict, "ask", cmd)

    # ---------------------------------------------------------------- row 28
    def test_R28_ask_paths_match_the_commit(self):
        git(self.root, "config", "vc.askPaths", "broker/*")
        self.w("broker/keys.py", "x = 1\n")
        git(self.root, "add", "broker/keys.py")
        d = self.real("git commit -m x")
        self.assertEqual(d.verdict, "ask")
        self.assertIn("28", rows_of(d))

    def test_R28_empty_by_default(self):
        self.w("broker/keys.py", "x = 1\n")
        git(self.root, "add", "broker/keys.py")
        self.assertEqual(self.real("git commit -m x").verdict, "none")

    def test_R28_pattern_list(self):
        git(self.root, "config", "vc.askPaths", "orders/* broker/*")
        self.w("orders/a.py", "x = 1\n")
        git(self.root, "add", "orders/a.py")
        self.assertEqual(self.real("git commit -m x").verdict, "ask")


if __name__ == "__main__":
    unittest.main()
