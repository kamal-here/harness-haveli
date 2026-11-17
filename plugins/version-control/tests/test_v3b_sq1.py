"""V3b, SQ-1 (row 39a, decided 2026-11-16): Claude Code reads settings files as strict JSON, and a comment or
trailing comma makes it skip the whole file. An Edit, Write or MultiEdit result that is not strict JSON is deny when
the old file holds a `sandbox` key; a file without one keeps its verdict (ask).
Fixtures live in temp dirs; no real settings file is read or written."""
import json
import unittest

from _helpers import rows_of
from test_v3_settings import LOCAL, SHARED, SettingsBase


# ================================================================= SQ-1
class SQ1(SettingsBase):
    def text(self, rel=LOCAL):
        with open(self.path(rel)) as fh:
            return fh.read()

    def comment_variants(self, text):
        """(name, result text): the text with a JSONC feature added."""
        body = text.rstrip()
        return [
            ("line_comment", "// note\n" + text),
            ("trailing_line_comment", text.replace('"enabled": true,', '"enabled": true, // on\n', 1)),
            ("block_comment", "/* note */\n" + text),
            ("trailing_comma", body[:-1].rstrip() + ",\n}\n"),
            ("trailing_comma_in_array", text.replace('"Read"', '"Read",', 1)),
            ("bom_and_comment", "﻿// note\n" + text),
            ("bom_only", "﻿" + text),
        ]

    # -- Write
    def test_SQ1_jsonc_features_written_to_a_file_with_a_sandbox_are_deny(self):
        self.put(LOCAL, self.base())
        for name, result in self.comment_variants(self.text()):
            d = self.write(result)
            self.assertEqual(d.verdict, "deny", "%s: %s %s" % (name, d.verdict, d.reason))
            self.assertIn("39a", rows_of(d), name)

    def test_SQ1_the_same_writes_to_a_file_without_a_sandbox_are_unchanged(self):
        self.put(SHARED, {"permissions": {"allow": ["Read"]}, "model": "sonnet"})
        for name, result in self.comment_variants(self.text(SHARED)):
            if name == "trailing_line_comment":
                continue                                    # that variant edits a sandbox key
            d = self.write(result, SHARED)
            self.assertEqual((d.verdict, d.row), ("ask", "39a"), "%s: %s %s" % (name, d.verdict, d.reason))

    def test_SQ1_a_new_file_has_no_sandbox_yet_so_a_comment_asks(self):
        self.chk(self.write('// note\n{"model": "sonnet"}', ".claude/settings.json"), "ask", "39a")
        self.chk(self.write('﻿// note\n{"model": "sonnet"}', ".claude/settings.json"), "ask", "39a")

    def test_SQ1_the_user_settings_file_is_covered_too(self):
        user = self.home + "/.claude/settings.json"
        self.put(user, self.base())
        self.chk(self.write("// note\n" + self.text(user), user), "deny", "39a")

    # -- Edit and MultiEdit
    def test_SQ1_edit_that_adds_a_comment_to_a_file_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        d = self.file("Edit", LOCAL, old_string='{\n  "permissions"', new_string='{\n  // note\n  "permissions"')
        self.chk(d, "deny", "39a")

    def test_SQ1_edit_that_adds_a_trailing_comma_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string='"Read"', new_string='"Read",'), "deny", "39a")

    def test_SQ1_edit_that_adds_a_bom_and_a_comment_is_deny(self):
        self.put(LOCAL, self.base())
        self.chk(self.file("Edit", LOCAL, old_string="{\n", new_string="﻿// c\n{\n"), "deny", "39a")

    def test_SQ1_multiedit_that_adds_a_comment_is_deny(self):
        self.put(LOCAL, self.base())
        edits = [{"old_string": '"Read"', "new_string": '"Read", "Grep"'},
                 {"old_string": '{\n  "permissions"', "new_string": '{\n  // note\n  "permissions"'}]
        self.chk(self.file("MultiEdit", LOCAL, edits=edits), "deny", "39a")

    def test_SQ1_the_same_edits_to_a_file_without_a_sandbox_are_unchanged(self):
        self.put(SHARED, {"permissions": {"allow": ["Read"]}, "model": "sonnet"})
        self.chk(self.file("Edit", SHARED, old_string='{\n  "permissions"', new_string='{\n  // note\n  "permissions"'),
                 "ask", "39a")
        self.chk(self.file("Edit", SHARED, old_string='"Read"', new_string='"Read",'), "ask", "39a")
        self.chk(self.file("Edit", SHARED, old_string="{\n", new_string="﻿// c\n{\n"), "ask", "39a")

    # -- what stays as it was
    def test_SQ1_still_none_for_a_strict_json_edit_of_a_file_with_a_sandbox(self):
        self.put(LOCAL, self.base())
        self.chk(self.write(self.base(model="opus")), "none")
        self.chk(self.file("Edit", LOCAL, old_string='"Read"', new_string='"Read", "Grep"'), "none")

    def test_SQ1_still_deny_for_a_weakening_edit_written_with_a_comment(self):
        self.put(LOCAL, self.base())
        d = self.write("// off\n" + json.dumps(dict(self.base(), sandbox={"enabled": False}), indent=2))
        self.chk(d, "deny", "39a")

    def test_SQ1_an_edit_that_makes_a_jsonc_file_strict_is_not_denied_for_strictness(self):
        self.put(LOCAL, "// note\n" + json.dumps(self.base(), indent=2) + "\n")
        self.chk(self.file("Edit", LOCAL, old_string="// note\n", new_string=""), "none")

    def test_SQ1_an_edit_that_keeps_a_comment_in_a_jsonc_file_is_deny(self):
        self.put(LOCAL, "// note\n" + json.dumps(self.base(), indent=2) + "\n")
        self.chk(self.file("Edit", LOCAL, old_string='"Read"', new_string='"Read", "Grep"'), "deny", "39a")

    def test_SQ1_the_reason_is_short_and_names_the_row(self):
        self.put(LOCAL, self.base())
        d = self.write("// note\n" + self.text())
        self.assertLessEqual(len(d.reason), 300)
        self.assertIn("R39a", d.reason)
        self.assertNotIn("denyWrite", d.reason)             # never a value from the file

    # -- Bash writes of non-JSON content stay as they were (row 39b)
    def test_SQ1_bash_write_of_non_json_to_a_file_with_a_sandbox_stays_deny(self):
        self.put(LOCAL, self.base())
        self.chk_bash("printf '// note\\n{}' > .claude/settings.local.json", "deny", "39b")
        self.chk_bash("echo '{\"a\": 1,}' > .claude/settings.local.json", "deny", "39b")

    def test_SQ1_bash_write_to_a_file_without_a_sandbox_stays_ask(self):
        self.put(SHARED, {"model": "sonnet"})
        self.chk_bash("printf '// note\\n{}' > .claude/settings.json", "ask", "39b")


if __name__ == "__main__":
    unittest.main()
