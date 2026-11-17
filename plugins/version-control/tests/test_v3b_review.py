"""V3b fresh-context review (fix-mode). Each `test_REV3B_*` test fails on 6264dca; each `test_still_*` test guards
against a false ask or deny and passes before and after the fixes.
  F1 a cp, mv, ln, install, rsync, ditto, git mv or PowerShell copy or move into a directory writes
     <dir>/<basename of the source>: row 39f must check that file, as row 39b already does
  F2 curl and wget output options in a short cluster with any no-value flag (`curl -no f`, `wget -4O f`) and
     wget's abbreviated long options (`--output-doc=f`) are outputs
  F3 the fast path must not skip an awk `-i inplace` or `ruby -i` rewrite, and the engine reads every gawk
     in-place form (`-iinplace`, `--include=inplace`)
  F4 the fast path must not skip the PowerShell `clc` (Clear-Content) alias
  F5 SQ-1: NaN, Infinity and -Infinity are not strict JSON (Claude Code's JSON.parse rejects them)
  F6 row 39f: a project `.claude/hooks` dir or `.mcp.json` reached through its real path (a symlinked `.claude`)
Fixtures live in temp dirs; no real settings file is read or written."""
import json
import os
import unittest

from _helpers import rows_of, run_hook
from test_v3_settings import LOCAL, SHARED
from test_v3b_39f import R39fBase
import vc_fast


class Base(R39fBase):
    def setUp(self):
        super().setUp()
        self.hooks_settings("$CLAUDE_PROJECT_DIR/scripts/guard.py")
        self.src = os.path.join(self.tmp, "incoming")
        os.makedirs(self.src)
        for n in (".mcp.json", "guard.py", "other.py"):
            open(os.path.join(self.src, n), "w").close()

    def ask39f(self, cmd, tool="Bash"):
        d = self.bash(cmd, tool=tool)
        shown = cmd.replace(self.tmp, "$T")
        self.assertEqual(d.verdict, "ask", "%s: %s %s" % (shown, d.verdict, d.reason))
        self.assertIn("39f", rows_of(d), shown)
        self.assertTrue(vc_fast.looks_risky(cmd, tool == "PowerShell"), "fast path skips %r" % shown)

    def none(self, cmd, tool="Bash"):
        d = self.bash(cmd, tool=tool)
        self.assertEqual((d.verdict, rows_of(d)), ("none", []), cmd.replace(self.tmp, "$T"))


# ================================================================= F1
class F1IntoDir(Base):
    def test_REV3B_F1_bash_copy_or_move_into_a_dir_asks_for_the_child(self):
        s = self.src
        for cmd in ("mv %s/.mcp.json ." % s, "mv %s/.mcp.json %s/" % (s, self.root), "cp %s/.mcp.json ./" % s,
                    "mv -t . %s/.mcp.json" % s, "cp %s/guard.py scripts/" % s, "cp %s/guard.py scripts" % s,
                    "install %s/guard.py scripts/" % s, "install -t scripts %s/guard.py" % s, "cp -t scripts %s/guard.py" % s,
                    "rsync %s/.mcp.json ./" % s, "ditto %s/guard.py scripts/" % s, "gcp %s/guard.py scripts" % s,
                    "ln -s %s/.mcp.json ." % s, "ln %s/guard.py scripts/" % s):
            self.ask39f(cmd)

    def test_REV3B_F1_git_mv_into_a_dir_asks_for_the_child(self):
        os.makedirs(self.root + "/sub")
        open(self.root + "/sub/.mcp.json", "w").close()
        self.ask39f("git mv sub/.mcp.json .")
        self.ask39f("git mv sub/.mcp.json ./")

    def test_REV3B_F1_powershell_copy_or_move_into_a_dir_asks_for_the_child(self):
        s = self.src
        for cmd in ("Copy-Item %s/.mcp.json ." % s, "Copy-Item -Path %s/.mcp.json -Destination ." % s,
                    "Move-Item %s/guard.py scripts" % s, "cpi %s/guard.py scripts/" % s, "mi %s/.mcp.json ." % s):
            self.ask39f(cmd, tool="PowerShell")

    def test_still_none_for_a_copy_of_another_file_into_a_dir(self):
        s = self.src
        for cmd in ("cp %s/other.py scripts/" % s, "mv %s/other.py ." % s, "cp %s/other.py src" % s):
            self.none(cmd)
        self.none("Copy-Item %s/other.py scripts" % s, tool="PowerShell")


# ================================================================= F2
class F2Download(Base):
    def test_REV3B_F2_curl_output_in_any_short_cluster(self):
        for flags in ("-no", "-lo", "-ao", "-po", "-Bo", "-Mo", "-Vo", "-Lno", "-fsSLno", "-:o"):
            self.ask39f("curl %s .mcp.json https://example.invalid/x" % flags)
        self.ask39f("curl -no.mcp.json https://example.invalid/x")

    def test_REV3B_F2_wget_output_in_any_short_cluster(self):
        for flags in ("-4O", "-6O", "-FO", "-KO", "-hO", "-qFO"):
            self.ask39f("wget %s .mcp.json https://example.invalid/x" % flags)
        self.ask39f("wget -4O.mcp.json https://example.invalid/x")

    def test_REV3B_F2_wget_abbreviated_output_document(self):
        for cmd in ("wget --output-doc=.mcp.json https://example.invalid/x", "wget --output-docu .mcp.json https://example.invalid/x",
                    "wget --output-d=scripts/guard.py https://example.invalid/x"):
            self.ask39f(cmd)

    def test_still_none_for_a_value_flag_that_holds_the_letter(self):
        for cmd in ("curl -H o https://example.invalid/x", "curl -do https://example.invalid/x",
                    "curl -sS -Xo https://example.invalid/x", "wget -nv https://example.invalid/x",
                    "wget -nc https://example.invalid/x", "wget -eO=1 https://example.invalid/x",
                    "curl -s https://example.invalid/x -o /dev/null", "wget -qO- https://example.invalid/x"):
            self.none(cmd)

    def test_still_the_old_clusters_ask(self):
        self.ask39f("curl -fsSLo .mcp.json https://example.invalid/x")
        self.ask39f("wget -qO .mcp.json https://example.invalid/x")
        self.ask39f("wget -nvO .mcp.json https://example.invalid/x")


# ================================================================= F3
class F3InPlace(Base):
    def test_REV3B_F3_fast_path_does_not_skip_an_in_place_rewrite(self):
        for cmd in ("gawk -i inplace '/x/' scripts/guard.py", "awk -i inplace NR==1 scripts/guard.py",
                    "gawk -iinplace NR==1 scripts/guard.py", "ruby -i -n prog.rb scripts/guard.py",
                    "ruby -i.bak -n prog.rb scripts/guard.py"):
            self.ask39f(cmd)

    def test_REV3B_F3_every_gawk_in_place_form_is_read(self):
        for cmd in ("gawk -iinplace NR==1 scripts/guard.py", "gawk --include=inplace NR==1 scripts/guard.py",
                    "gawk -i inplace.awk NR==1 scripts/guard.py", "gawk -f prog.awk -iinplace scripts/guard.py"):
            self.ask39f(cmd)

    def test_still_none_for_awk_and_ruby_that_only_read(self):
        for cmd in ("awk NR==1 scripts/guard.py", "gawk -F: NR==1 scripts/guard.py", "ruby prog.rb scripts/guard.py"):
            self.none(cmd)


# ================================================================= F4
class F4PowerShell(Base):
    def test_REV3B_F4_fast_path_does_not_skip_clc(self):
        self.ask39f("clc scripts/guard.py", tool="PowerShell")


class F3F4Hooks(Base):
    """Through the real vc_guard.py: the fast path used to drop these before the engine saw them."""

    def verdict(self, script, tool, ti):
        rc, out, err = run_hook(script, {"tool_name": tool, "tool_input": ti, "cwd": self.root}, data=self.data,
                                cwd=self.root, env_extra={"HOME": self.home})
        self.assertEqual(rc, 0, err)
        if not out:
            return "none", ""
        o = json.loads(out)["hookSpecificOutput"]
        return o["permissionDecision"], o["permissionDecisionReason"]

    def test_REV3B_F3_F4_vc_guard_asks(self):
        for tool, cmd in (("Bash", "gawk -i inplace NR==1 scripts/guard.py"), ("Bash", "ruby -i -n prog.rb scripts/guard.py"),
                          ("PowerShell", "clc scripts/guard.py")):
            v, reason = self.verdict("vc_guard.py", tool, {"command": cmd})
            self.assertEqual(v, "ask", cmd)
            self.assertIn("R39f", reason)


# ================================================================= F5
class F5StrictJson(Base):
    def variants(self, text):
        return [(c, text.replace('"permissions": {', '"x": %s, "permissions": {' % c, 1)) for c in ("NaN", "Infinity", "-Infinity")]

    def test_REV3B_F5_nan_or_infinity_in_a_file_with_a_sandbox_is_deny(self):
        self.put(LOCAL, self.base())
        with open(self.path(LOCAL)) as fh:
            text = fh.read()
        for name, res in self.variants(text):
            self.chk(self.write(res), "deny", "39a")
        self.chk(self.file("Edit", LOCAL, old_string='"Read"', new_string='"Read"], "n": [NaN'), "deny", "39a")

    def test_REV3B_F5_nan_in_a_file_without_a_sandbox_asks(self):
        self.put(SHARED, {"permissions": {"allow": ["Read"]}, "model": "sonnet"})
        with open(self.path(SHARED)) as fh:
            text = fh.read()
        for name, res in self.variants(text):
            self.chk(self.write(res, SHARED), "ask", "39a")

    def test_still_none_for_numbers_and_strings_that_name_nan(self):
        self.put(LOCAL, self.base())
        self.chk(self.write(json.dumps(dict(self.base(), x=1e300, y="NaN Infinity"), indent=2)), "none")


# ================================================================= F6
class F6RealPath(Base):
    def test_REV3B_F6_hooks_dir_through_the_target_of_a_symlinked_claude_dir(self):
        ext = os.path.join(self.tmp, "dotclaude")
        os.makedirs(ext + "/hooks")
        proj = os.path.join(self.tmp, "proj2")
        os.makedirs(proj)
        os.symlink(ext, proj + "/.claude")
        for tool in ("Edit", "Write", "NotebookEdit"):
            d = self.edit(ext + "/hooks/a.py", tool, cwd=proj)
            self.assertEqual(d.verdict, "ask", tool)
            self.assertIn("39f", rows_of(d))
        self.assertIn("39f", rows_of(self.bash("echo x > %s/hooks/a.py" % ext, cwd=proj)))

    def test_REV3B_F6_mcp_json_through_its_symlink_target(self):
        real = os.path.join(self.tmp, "mcp-servers.json")
        open(real, "w").close()
        os.symlink(real, self.root + "/.mcp.json")
        for tool in ("Edit", "Write"):
            d = self.edit(real, tool)
            self.assertEqual(d.verdict, "ask", tool)
            self.assertIn("39f", rows_of(d))

    def test_still_none_for_other_files_in_the_target_of_a_symlinked_claude_dir(self):
        ext = os.path.join(self.tmp, "dotclaude")
        os.makedirs(ext + "/commands")
        proj = os.path.join(self.tmp, "proj2")
        os.makedirs(proj)
        os.symlink(ext, proj + "/.claude")
        d = self.edit(ext + "/commands/a.md", "Write", cwd=proj)
        self.assertEqual((d.verdict, rows_of(d)), ("none", []))


if __name__ == "__main__":
    unittest.main()
