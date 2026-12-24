"""Tests for sm-validate: the valid fixture passes; each invalid fixture fails with exactly its code."""
import json
import os
import shutil
import unittest

import sm_helpers as H

import sm_validate  # noqa: E402  (sm_helpers puts lib/ on sys.path)

# Every error code sm-validate can raise. SV122 is a warning and has no failing fixture.
ERROR_CODES = (
    "SV001 SV002 SV003 SV004 SV005 SV006 SV101 SV102 SV103 SV104 SV105 SV106 SV107 SV109 SV110 SV111 SV112 "
    "SV120 SV121 SV301 SV302 SV303 SV304 SV305 SV306 SV401 SV402 SV403 SV404 SV405 SV406 SV407 SV408 SV409 "
    "SV501 SV502 SV503 SV601 SV602 SV603 SV604 SV605 SV701"
).split()


def error_codes(issues):
    return sorted({i.code for i in issues if i.level == "error"})


class ValidFixture(unittest.TestCase):
    def test_valid_fixture_has_no_errors_or_warnings(self):
        issues, _ = sm_validate._validate_dir(H.VALID)
        self.assertEqual([i for i in issues], [])

    def test_cli_exit_zero(self):
        code, out, _ = H.run_bin("sm-validate", H.VALID)
        self.assertEqual(code, 0, out)
        self.assertIn("0 errors", out)


class InvalidFixtures(unittest.TestCase):
    def test_every_error_code_has_a_fixture(self):
        have = sorted(d.split("-")[0] for d in os.listdir(H.INVALID))
        self.assertEqual(have, sorted(ERROR_CODES))

    def test_each_invalid_fixture_fails_with_exactly_its_code(self):
        for d in sorted(os.listdir(H.INVALID)):
            code = d.split("-")[0]
            with self.subTest(d):
                issues, _ = sm_validate._validate_dir(os.path.join(H.INVALID, d))
                self.assertEqual(error_codes(issues), [code])

    def test_cli_exit_one_and_code_printed(self):
        for d in ("SV103-version-key", "SV408-guard-not-fail-closed"):
            with self.subTest(d):
                code, out, _ = H.run_bin("sm-validate", os.path.join(H.INVALID, d))
                self.assertEqual(code, 1)
                self.assertIn(d.split("-")[0], out)

    def test_json_report(self):
        code, out, _ = H.run_bin("sm-validate", os.path.join(H.INVALID, "SV004-no-license"), "--json")
        self.assertEqual(code, 1)
        report = json.loads(out)
        self.assertEqual(report[0]["errors"], 1)
        self.assertEqual(report[0]["issues"][0]["code"], "SV004")

    def test_several_dirs_in_one_call(self):
        code, out, _ = H.run_bin("sm-validate", H.VALID, os.path.join(H.INVALID, "SV005-no-readme"))
        self.assertEqual(code, 1)
        self.assertEqual(out.count("sm-validate:"), 2)


class Variants(unittest.TestCase):
    def setUp(self):
        self.tmp = H.tempdir()
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.plugin = H.copy_valid(self.tmp)

    def write(self, rel, text):
        p = os.path.join(self.plugin, rel)
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w") as fh:
            fh.write(text)

    def codes(self):
        return error_codes(sm_validate.validate_plugin(self.plugin))

    def test_net_marker_exempts_only_its_line(self):
        self.write("lib/ok.py", "import urllib.request  # net: allowed fetches the release list\n")
        self.assertEqual(self.codes(), [])
        self.write("lib/bad.py", "import urllib.request  # net: allowed ok\nimport http.client\n")
        self.assertEqual(self.codes(), ["SV605"])

    def test_each_network_pattern_is_found(self):
        for line in ("import socket\nsocket.create_connection(x)", "import requests", "x = 'curl http://a'",
                     "x = 'wget http://a'", "import http.client"):
            with self.subTest(line):
                self.write("hooks/net.py", line + "\n")
                self.assertEqual(self.codes(), ["SV605"])

    def test_vendored_and_tests_dirs_are_not_scanned_for_network(self):
        self.write("lib/_vendor/__init__.py", "")
        self.write("tests/test_x.py", "import urllib.request\n")
        self.assertEqual(self.codes(), [])

    def test_hook_command_forms(self):
        R = "${CLAUDE_PLUGIN_ROOT}/"
        ok = [
            {"command": "/bin/sh " + R + "scripts/pyrun " + R + "hooks/fixture_hook.py"},
            {"command": R + "hooks/fixture_hook.py"},
        ]
        for h in ok:
            with self.subTest(h):
                h.update(type="command", timeout=10, onFailure="block")
                self.write("hooks/hooks.json", json.dumps({"hooks": {"Stop": [{"hooks": [h]}]}}))
                self.assertEqual(self.codes(), [])
        for cmd in ("bash hooks/fixture_hook.py", "sh scripts/pyrun hooks/x.py", "pyrun " + R + "hooks/x.py",
                    # audit R1: a bare sh or python3 is found on PATH and can be planted
                    "sh " + R + "scripts/pyrun " + R + "hooks/x.py", "python3 " + R + "hooks/x.py"):
            with self.subTest(cmd):
                h = {"type": "command", "command": cmd, "timeout": 10, "onFailure": "block"}
                self.write("hooks/hooks.json", json.dumps({"hooks": {"Stop": [{"hooks": [h]}]}}))
                self.assertIn("SV403", self.codes())

    def test_bang_line_rules(self):
        base = "---\nname: bang\ndescription: x\ndisable-model-invocation: true\nallowed-tools: Bash(echo *) Bash(true)\n---\n"
        self.write("skills/bang/SKILL.md", base + "A: !`echo a || true`\n")
        self.assertEqual(self.codes(), [])
        self.write("skills/bang/SKILL.md", base + "```!\necho a || true\necho b\n```\n")
        self.assertEqual(self.codes(), ["SV120"])

    def test_description_not_trigger_first_is_only_a_warning(self):
        self.write("skills/weak/SKILL.md", "---\nname: weak\ndescription: This skill helps with things.\n---\nBody\n")
        issues = sm_validate.validate_plugin(self.plugin)
        self.assertEqual(error_codes(issues), [])
        self.assertIn("SV122", [i.code for i in issues if i.level == "warn"])

    def test_tier_agent_must_match_its_tier(self):
        self.write("agents/scout.md", "---\nname: scout\ndescription: x\nmodel: sonnet\neffort: low\ntools: Read\n---\nB\n")
        # sonnet/low matches test-writer but the agent is named scout (haiku/low)
        self.assertEqual(self.codes(), ["SV303"])
        self.write("agents/scout.md", "---\nname: scout\ndescription: x\nmodel: haiku\neffort: low\ntools: Read, Grep\n---\nB\n")
        self.assertEqual(self.codes(), [])

    def test_agent_without_tools_is_not_read_only(self):
        self.write("agents/x-auditor.md", "---\nname: x-auditor\ndescription: x\nmodel: opus\neffort: max\n---\nB\n")
        self.assertEqual(self.codes(), ["SV305"])

    def test_context_rule_at_the_limit_passes(self):
        self.write("rules/edge.md", "---\nname: edge\nkind: context\n---\n" + "x" * 240 + "\n")
        self.assertEqual(self.codes(), [])

    def test_rule_with_unknown_kind_fails(self):
        self.write("rules/odd.md", "---\nname: odd\nkind: other\n---\nText\n")
        self.assertEqual(self.codes(), ["SV503"])

    def test_adapted_from_none_needs_no_credits(self):
        shutil.rmtree(os.path.join(self.plugin, "skills", "demo-user"))
        os.remove(os.path.join(self.plugin, "CREDITS.md"))
        self.write("lib/a.py", '"""x\n\nadapted-from: none (original)\n"""\n')
        self.assertEqual(self.codes(), [])

    def test_missing_guard_handler(self):
        self.write("data/guards.json", json.dumps({"guards": ["ghost_guard"]}))
        self.assertEqual(self.codes(), ["SV408"])

    def test_marketplace_mode_flags_entry_without_plugin_dir(self):
        root = os.path.join(self.tmp, "market")
        os.makedirs(os.path.join(root, ".claude-plugin"))
        os.makedirs(os.path.join(root, "plugins"))
        shutil.move(self.plugin, os.path.join(root, "plugins", "fixture-valid"))
        mk = {"name": "m", "owner": {"name": "x"}, "plugins": [
            {"name": "fixture-valid", "source": "./plugins/fixture-valid", "version": "0.1.0"}]}
        with open(os.path.join(root, ".claude-plugin", "marketplace.json"), "w") as fh:
            json.dump(mk, fh)
        self.assertEqual(error_codes(sm_validate.validate_marketplace(root)), [])
        mk["plugins"].append({"name": "ghost", "source": "./plugins/ghost"})
        with open(os.path.join(root, ".claude-plugin", "marketplace.json"), "w") as fh:
            json.dump(mk, fh)
        self.assertEqual(error_codes(sm_validate.validate_marketplace(root)), ["SV002"])


class OwnPlugin(unittest.TestCase):
    def test_vendored_modules_match_their_headers(self):
        issues = sm_validate.validate_plugin(H.PLUGIN)
        self.assertEqual([i for i in issues if i.code == "SV604"], [])

    def test_routing_json_is_valid_and_has_ten_tiers(self):
        issues = sm_validate.validate_plugin(H.PLUGIN)
        self.assertEqual([i for i in issues if i.code == "SV701"], [])
        with open(os.path.join(H.PLUGIN, "data", "routing.json")) as fh:
            self.assertEqual(len(json.load(fh)["tiers"]), 10)


if __name__ == "__main__":
    unittest.main()
