"""sl-compile: approved SOUL.md and GOAL.md drafts become a project agent file, or are refused."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import agentfiles  # noqa: E402

SCRIPT = os.path.join(PLUGIN, "lib", "agentfiles.py")
LAUNCHER = os.path.join(PLUGIN, "scripts", "sl-compile")
UTILITY = os.path.join(os.path.dirname(PLUGIN), "utility")

SOUL = "# Soul\n\nA careful, terse reviewer of news digests.\n"
BODY = ("## OBJECTIVE\nDeliver a daily digest of the listed feeds.\n\n"
        "## CONTEXT\nThe user reads it once a day.\n\n"
        "## DONE-WHEN\n- [ ] `digest.md` exists\n- [ ] Report the evidence.\n")


def goal(money="false", body=BODY):
    head = "" if money is None else "---\nmoney_path: %s\n---\n" % money
    return head + body


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = os.path.realpath(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, True)
        self.data = os.path.join(self.tmp, "data")
        self.project = os.path.join(self.tmp, "project")
        os.makedirs(self.project)
        self.drafts("digest")

    def write(self, path, text):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as fh:
            fh.write(text)

    def read(self, path):
        with open(path, encoding="utf-8") as fh:
            return fh.read()

    def drafts(self, name, soul=SOUL, goal_text=None):
        folder = os.path.join(self.data, "agents", name)
        self.write(os.path.join(folder, "SOUL.md"), soul)
        self.write(os.path.join(folder, "GOAL.md"), goal() if goal_text is None else goal_text)

    def target(self, name="digest"):
        return os.path.join(self.project, ".claude", "agents", name + ".md")

    def compile(self, name="digest", **kw):
        args = dict(model="sonnet", effort="medium", description="Digest the news feeds.")
        args.update(kw)
        project = args.pop("project", self.project)
        return agentfiles.compile_agent(self.data, name, project, **args)

    def refused(self, pattern, name="digest", **kw):
        with self.assertRaisesRegex(ValueError, pattern):
            self.compile(name, **kw)


class Written(Base):
    def test_writes_the_project_agent_file(self):
        path, money = self.compile()
        self.assertEqual(path, self.target())
        self.assertFalse(money)
        text = self.read(path)
        front = text.split("---\n")[1]
        for line in ("name: digest", "description: 'Digest the news feeds.'", "model: sonnet", "effort: medium",
                     "tools: Read, Grep, Glob", "  created_by: self-learning", "  money_path: false"):
            self.assertIn(line + "\n", front)
        self.assertNotIn("manual-only", text)
        self.assertIn("A careful, terse reviewer", text)
        self.assertIn("## DONE-WHEN", text)
        self.assertNotIn("money_path", text.split("---\n", 2)[2])

    def test_shape_follows_the_utility_template(self):
        template = self.read(os.path.join(UTILITY, "templates", "agent.md"))
        text = self.read(self.compile()[0])
        keys = lambda t: re.findall(r"(?m)^(\w+):", t.split("---\n")[1])
        self.assertEqual(keys(text), keys(template))
        footer = template.split("---\n", 2)[2].strip()
        self.assertTrue(text.rstrip().endswith(footer))

    def test_the_accepted_pairs_are_exactly_the_routing_tiers(self):
        with open(os.path.join(UTILITY, "data", "routing.json"), encoding="utf-8") as fh:
            tiers = json.load(fh)["tiers"]
        self.assertEqual(set(agentfiles.TIERS), {(t["model"], t["effort"]) for t in tiers.values()})


class Routing(Base):
    def test_a_model_and_effort_outside_every_tier_is_refused(self):
        for model, effort in (("haiku", "high"), ("opus", "low"), ("gpt", "medium"), ("sonnet", "")):
            self.refused("routing tier", model=model, effort=effort)
        self.assertFalse(os.path.exists(self.target()))


class Tools(Base):
    def test_wider_than_read_only_is_refused(self):
        for tools in (["Read", "Bash"], ["Write"], ["Edit"], ["WebFetch"], ["Agent"]):
            self.refused("read-only", tools=tools)
        self.assertFalse(os.path.exists(self.target()))

    def test_wider_tools_are_written_when_the_user_says_so(self):
        text = self.read(self.compile(tools=["Read", "Bash"], allow_wide=True)[0])
        self.assertIn("tools: Read, Bash\n", text)

    def test_an_empty_or_odd_tool_list_is_refused(self):
        # An agent file with no tools would inherit every tool.
        for tools in ([], [""], ["Read\nmodel: opus"], ["*"], ["Bash(rm *)"]):
            self.refused("tool", tools=tools, allow_wide=True)


class MoneyPath(Base):
    def test_only_a_plain_false_is_not_a_money_path(self):
        self.assertFalse(agentfiles.money_path(goal("false")))
        self.assertFalse(agentfiles.money_path(goal("false  # paper only")))
        self.assertFalse(agentfiles.money_path(goal("false").replace("\n", "\r\n")))

    def test_a_missing_or_other_value_counts_as_money_path(self):
        for text in (goal("true"), goal(None), goal(""), goal("no"), goal("0"), goal('"false"'), goal("False"),
                     goal("false\nmoney_path: false"), goal("false\nmoney_path: true"),
                     "---\nmoney_path: false\n" + BODY, BODY + "\nmoney_path: false\n",
                     "---\nnote:\n  money_path: false\n---\n" + BODY):
            self.assertTrue(agentfiles.money_path(text), text)

    def test_a_value_that_only_starts_with_false_counts_as_money_path(self):
        for front in ("money_path: false\n  or true", "money_path: false\n\n# note\n  or true",
                      'money_path: false\n"money_path": true', "money_path: false\n'money_path': true",
                      "money_path:false", "money_path: false "):
            self.assertTrue(agentfiles.money_path("---\n%s\n---\n%s" % (front, BODY)), repr(front))
        for front in ("money_path: false\nowner: me", "# money_path is required\nmoney_path: false\n# done"):
            self.assertFalse(agentfiles.money_path("---\n%s\n---\n%s" % (front, BODY)), repr(front))

    def test_a_money_path_agent_is_flagged_manual_only(self):
        for value in ("true", None):
            self.drafts("digest", goal_text=goal(value))
            path, money = self.compile(overwrite=True)
            self.assertTrue(money)
            text = self.read(path)
            self.assertIn("  money_path: true\n  learning: manual-only\n", text)
            self.assertIn("Money path: learning for this agent is manual only.", text)


class MoneyPathIsNeverLowered(Base):
    def flag(self):
        return os.path.join(self.data, "agents", "digest", "money_path")

    def other(self):
        path = os.path.join(self.tmp, "beta")
        os.makedirs(path)
        return path

    def money(self, value, **kw):
        self.drafts("digest", goal_text=goal(value))
        return self.compile(**kw)

    def lowering_refused(self, **kw):
        self.drafts("digest", goal_text=goal("false"))
        self.refused("already a money path", **kw)

    def test_compiling_a_money_path_agent_records_it(self):
        for value in ("true", None, "no"):
            self.money(value, overwrite=True)
            self.assertTrue(os.path.isfile(self.flag()), value)
            os.remove(self.flag())

    def test_nothing_else_records_it(self):
        self.money("false")
        self.assertFalse(os.path.exists(self.flag()))
        self.drafts("digest", goal_text=goal("true"))
        self.refused("---", description="Read news --- daily", overwrite=True)      # a refused compile
        self.refused("--overwrite")
        self.assertFalse(os.path.exists(self.flag()))

    def test_another_project_cannot_compile_the_name_as_not_money(self):
        self.money("true")
        beta = self.other()
        for overwrite in (False, True):
            self.lowering_refused(project=beta, overwrite=overwrite)
        self.assertFalse(os.path.exists(os.path.join(beta, ".claude")))
        self.assertTrue(self.money("true", project=beta)[1])                        # the same level is fine
        self.assertTrue(os.path.isfile(self.flag()))

    def test_overwrite_does_not_lower_the_projects_own_agent_file(self):
        self.money("true")
        os.remove(self.flag())                                                      # only the file says it now
        before = self.read(self.target())
        self.lowering_refused(overwrite=True)
        self.assertEqual(self.read(self.target()), before)

    def test_a_flag_that_cannot_be_trusted_counts_and_is_not_followed(self):
        outside = os.path.join(self.tmp, "outside")
        self.write(outside, "keep\n")
        os.symlink(outside, self.flag())
        self.lowering_refused()
        self.drafts("digest", goal_text=goal("true"))
        self.refused("symlink")
        self.assertEqual(self.read(outside), "keep\n")
        self.assertFalse(os.path.exists(self.target()))

    def test_the_command_line_refusal_exits_2(self):
        self.money("true")
        self.drafts("digest", goal_text=goal("false"))
        done = subprocess.run([sys.executable, "-I", SCRIPT, "digest", "--data", self.data, "--project", self.other(),
                               "--model", "sonnet", "--effort", "medium", "--description", "Digest the news feeds."],
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2, done.stdout)
        self.assertIn("already a money path", done.stderr)
        self.assertIn("another name", done.stderr)


class Drafts(Base):
    def test_a_goal_without_the_brief_contract_is_refused(self):
        for broken in (BODY.replace("## OBJECTIVE", "## AIM"), BODY.replace("## CONTEXT", "## WHY"),
                       BODY.replace("## DONE-WHEN", "## CHECKS"), BODY.replace("- [ ] ", "- "),
                       BODY.replace("The user reads it once a day.", "<why this matters>"),
                       BODY + "\n## OBJECTIVE\nAnother one.\n", "```\n" + BODY + "```\n"):
            self.drafts("digest", goal_text=goal(body=broken))
            self.refused("GOAL.md")
        self.assertFalse(os.path.exists(self.target()))

    def test_a_missing_or_empty_draft_is_refused(self):
        self.drafts("digest", soul="---\nx: 1\n---\n\n")
        self.refused("SOUL.md")
        os.remove(os.path.join(self.data, "agents", "digest", "SOUL.md"))
        self.refused("SOUL.md")
        self.refused("SOUL.md", name="nobody")

    def test_a_linked_draft_or_draft_folder_is_refused(self):
        folder = os.path.join(self.data, "agents", "digest")
        outside = os.path.join(self.tmp, "outside.md")
        self.write(outside, SOUL)
        os.remove(os.path.join(folder, "SOUL.md"))
        os.symlink(outside, os.path.join(folder, "SOUL.md"))
        self.refused("symlink|outside")
        shutil.move(folder, os.path.join(self.tmp, "moved"))
        os.symlink(os.path.join(self.tmp, "moved"), folder)
        self.refused("link")

    def test_a_bad_name_or_description_is_refused(self):
        for name in ("../x", "Digest", "a:b", "a b", "", "-a"):
            self.refused("name", name=name)
        for description in ("", "   ", "x" * 56, "one\ntwo"):
            self.refused("description", description=description)
        self.compile(description="x" * 55)

    def test_a_description_cannot_add_frontmatter(self):
        text = self.read(self.compile(description="it's: a # test")[0])
        self.assertIn("description: 'it''s: a # test'\n", text)

    def test_three_dashes_cannot_end_the_frontmatter_early(self):
        # Claude Code ends the frontmatter at the first `---`, also in the middle of a line.
        self.refused("---", description="Read news --- daily")
        self.drafts("a---b")
        self.refused("---", name="a---b")
        self.refused("---", tools=["Read", "a---b"], allow_wide=True)
        self.assertFalse(os.path.exists(os.path.join(self.project, ".claude")))

    def test_frontmatter_in_a_draft_stays_out_of_the_agent_frontmatter(self):
        extra = "---\ntools: Bash\nmodel: opus\nhooks: {}\n---\n"
        self.drafts("digest", soul=extra + extra + SOUL, goal_text=goal() + extra)
        text = self.read(self.compile()[0])
        front = re.match(r"---\s*\n([\s\S]*?)---\s*\n?", text).group(1)
        self.assertIn("tools: Read, Grep, Glob\n", front)
        self.assertIn("model: sonnet\n", front)
        for key in ("Bash", "opus", "hooks"):
            self.assertNotIn(key, front)


class Targets(Base):
    def test_an_existing_file_is_kept_without_the_flag(self):
        self.write(self.target(), "mine\n")
        self.refused("--overwrite")
        self.assertEqual(self.read(self.target()), "mine\n")
        self.compile(overwrite=True)
        self.assertIn("name: digest", self.read(self.target()))

    def test_a_linked_target_is_refused_even_with_the_flag(self):
        outside = os.path.join(self.project, "other.md")
        self.write(outside, "keep\n")
        os.makedirs(os.path.dirname(self.target()))
        os.symlink(outside, self.target())
        for overwrite in (False, True):
            self.refused("link", overwrite=overwrite)
        self.assertEqual(self.read(outside), "keep\n")

    def test_a_dangling_link_target_is_refused(self):
        os.makedirs(os.path.dirname(self.target()))
        os.symlink(os.path.join(self.tmp, "nowhere.md"), self.target())
        self.refused("link")
        self.assertFalse(os.path.exists(os.path.join(self.tmp, "nowhere.md")))

    def test_a_linked_claude_or_agents_folder_is_refused(self):
        real = os.path.join(self.project, "real")
        os.makedirs(os.path.join(real, "agents"))
        os.symlink(real, os.path.join(self.project, ".claude"))
        self.refused("link")
        os.remove(os.path.join(self.project, ".claude"))
        os.makedirs(os.path.join(self.project, ".claude"))
        os.symlink(os.path.join(real, "agents"), os.path.join(self.project, ".claude", "agents"))
        self.refused("link")
        self.assertEqual(os.listdir(os.path.join(real, "agents")), [])

    def test_never_inside_a_plugin(self):
        plug = os.path.join(self.tmp, "plug")
        self.write(os.path.join(plug, ".claude-plugin", "plugin.json"), "{}")
        os.makedirs(os.path.join(plug, "sub"))
        for project in (plug, os.path.join(plug, "sub"), PLUGIN):
            self.refused("plugin", project=project)
        self.assertFalse(os.path.exists(os.path.join(plug, ".claude")))

    def test_the_project_must_be_an_existing_folder_other_than_home(self):
        self.refused("project", project=os.path.join(self.tmp, "gone"))
        self.refused("project", project="relative")
        # A stand-in home: a broken guard must not write into the real one.
        home = os.path.join(self.tmp, "home")
        os.makedirs(home)
        with mock.patch.dict(os.environ, {"HOME": home, "USERPROFILE": home}):
            self.refused("home folder", project=home)
            other = os.path.join(self.tmp, "HOME")
            if os.path.isdir(other):  # a file system that ignores case: the same folder, spelled differently
                self.refused("home folder", project=other)
        self.assertFalse(os.path.exists(os.path.join(home, ".claude")))

    def test_no_limit_on_compiled_agents(self):
        self.write(os.path.join(self.project, ".claude", "agents", "hand.md"), "---\nname: hand\n---\n")
        for n in range(8):
            self.drafts("a%d" % n)
            self.assertTrue(os.path.isfile(self.compile("a%d" % n)[0]))
        self.compile("a0", overwrite=True)


class Cli(Base):
    def run_cli(self, *extra):
        base = ["digest", "--data", self.data, "--project", self.project, "--model", "sonnet", "--effort", "medium",
                "--description", "Digest the news feeds."]
        env = {k: v for k, v in os.environ.items() if k != "CLAUDE_PLUGIN_DATA"}
        return subprocess.run([sys.executable, "-I", SCRIPT] + base + list(extra), stdout=subprocess.PIPE,
                              stderr=subprocess.PIPE, universal_newlines=True, env=env, timeout=60)

    def test_writes_and_reports(self):
        done = self.run_cli()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("wrote " + self.target(), done.stdout)
        self.assertNotIn("manual only", done.stdout)

    def test_notes_the_session_cost_only_past_five_agents(self):
        for n in range(4):                  # four others plus digest = five: no note
            self.drafts("a%d" % n)
            self.compile("a%d" % n)
        done = self.run_cli()
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertNotIn("note:", done.stdout)
        self.drafts("a4")
        self.compile("a4")                  # six in all
        done = self.run_cli("--overwrite")
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("note: this project now has 6 compiled agents", done.stdout)

    def test_reports_the_money_path(self):
        self.drafts("digest", goal_text=goal(None))
        self.assertIn("manual only", self.run_cli().stdout)

    def test_a_refusal_exits_2_and_both_flags_work(self):
        done = self.run_cli("--tools", "Read,Bash")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--allow-wide-tools", done.stderr)
        self.assertEqual(self.run_cli("--tools", "Read, Bash", "--allow-wide-tools").returncode, 0)
        self.assertEqual(self.run_cli().returncode, 2)
        self.assertEqual(self.run_cli("--overwrite").returncode, 0)

    def test_launcher_help(self):
        done = subprocess.run(["sh", LAUNCHER, "--help"], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                              universal_newlines=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("--allow-wide-tools", done.stdout)
        self.assertTrue(os.access(LAUNCHER, os.X_OK))


if __name__ == "__main__":
    unittest.main()
