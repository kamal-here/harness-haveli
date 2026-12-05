"""SL3: the agent skill and its eval cases keep their key parts."""
from __future__ import annotations

import os
import re
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import agentfiles  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "agent", "SKILL.md")
DRAFTS = os.path.join(PLUGIN, "skills", "agent", "references", "drafts.md")
EVALS = os.path.join(PLUGIN, "evals")
TRIGGERS = ["agent-trigger-%d" % n for n in (1, 2, 3)]
NEAR = ["agent-near-miss-%d" % n for n in (1, 2)]
KEYS = ["name", "description", "tags", "runs", "model", "max_turns", "timeout_seconds", "allowed_tools"]


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def split(text):
    """-> (front matter dict, body)."""
    m = re.match(r"---\n(.*?)\n---\n(.*)", text, re.S)
    assert m, "no frontmatter"
    out = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        if k and not k.startswith(" "):
            out[k.strip()] = v.strip()
    return out, m.group(2)


def steps():
    body = read(SKILL).split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def step(needle):
    found = [s for s in steps() if needle in s]
    assert found, needle
    return found[0]


class AgentSkill(unittest.TestCase):
    def test_model_invoked_with_a_short_trigger_first_description(self):
        fm, _ = split(read(SKILL))
        self.assertEqual(fm["name"], "agent")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertTrue(fm["description"].startswith("Use when "))
        self.assertLessEqual(len(fm["description"]), 55)
        # sm-budget estimate: name + description chars / 2.5
        self.assertLessEqual(int(len(fm["name"] + fm["description"]) / 2.5), 30)

    def test_no_tool_that_writes_is_preapproved(self):
        # Claude may start this skill, so each write keeps its permission prompt.
        tools = re.findall(r"\w+(?:\([^)]*\))?", split(read(SKILL))[0]["allowed-tools"])
        self.assertEqual(tools, ["Read", "Glob", "AskUserQuestion"])

    def test_every_step_has_its_own_done_when(self):
        self.assertGreaterEqual(len(steps()), 5)
        for block in steps():
            self.assertEqual(block.count("Done when"), 1, block)

    def test_interviews_one_question_at_a_time_recommended_first(self):
        block = step("AskUserQuestion")
        for needle in ("one question per turn", "recommended option first", "money path", "model and effort",
                       "tools", "persona"):
            self.assertIn(needle, block)

    def test_nothing_is_written_before_explicit_approval(self):
        self.assertIn("Write nothing without the user's explicit approval", read(SKILL))
        order = [i for i, s in enumerate(steps()) if "Approve" in s]
        writes = [i for i, s in enumerate(steps()) if "with Write" in s or "sl-compile NAME" in s]
        self.assertTrue(order and writes)
        self.assertLess(order[0], min(writes))

    def test_writes_the_drafts_where_sl_compile_reads_them(self):
        text = read(SKILL)
        for needle in ("${CLAUDE_PLUGIN_DATA}/agents/NAME/SOUL.md", "${CLAUDE_PLUGIN_DATA}/agents/NAME/GOAL.md",
                       '--data "${CLAUDE_PLUGIN_DATA}"', '--project "ROOT"', "--model", "--effort", "--description",
                       ".claude/agents/NAME.md"):
            self.assertIn(needle, text)

    def test_the_extra_flags_need_a_yes_of_their_own(self):
        block = step("--allow-wide-tools")
        self.assertIn("--overwrite", block)
        self.assertIn("only after the user says yes to that", block)

    def test_a_money_path_is_never_lowered_to_get_past_a_refusal(self):
        self.assertIn("${CLAUDE_PLUGIN_DATA}/agents/NAME/money_path", step("what is already there"))
        block = step("already a money path")
        for needle in ("keep `money_path: true`", "another name", "the user decides",
                       "Never delete or edit a file to get past it"):
            self.assertIn(needle, block)

    def test_names_every_routing_tier(self):
        text = read(SKILL)
        for model, effort in agentfiles.TIERS:
            self.assertIn("`%s/%s`" % (model, effort), text)

    def test_ends_with_the_status_words(self):
        for word in ("DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])


class DraftShapes(unittest.TestCase):
    def blocks(self):
        found = re.findall(r"```markdown\n(.*?)```", read(DRAFTS), re.S)
        self.assertEqual(len(found), 2)
        return found

    def test_the_unfilled_goal_is_refused_and_counts_as_money_path(self):
        goal = self.blocks()[1]
        self.assertTrue(agentfiles.goal_problems(goal))
        self.assertTrue(agentfiles.money_path(goal))

    def test_the_filled_goal_passes_the_compiler_and_the_brief_lint(self):
        goal = self.blocks()[1].replace("<true or false>", "false")
        goal = re.sub(r"<[^<>\n]*>", "Run `sl-ledger show` and report it", goal)
        self.assertEqual(agentfiles.goal_problems(goal), [])
        self.assertFalse(agentfiles.money_path(goal))
        sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(PLUGIN)), "shared"))
        self.addCleanup(sys.path.pop, 0)
        import brieflint
        self.assertEqual([i for i in brieflint.lint(goal, "goal") if i.level == "error"], [])


class AgentEvals(unittest.TestCase):
    def case(self, name):
        pfm, prompt = split(read(os.path.join(EVALS, name, "prompt.md")))
        gfm, _ = split(read(os.path.join(EVALS, name, "graders", "skill-fired.md")))
        return pfm, prompt.strip(), gfm

    def test_exactly_the_five_cases(self):
        found = sorted(n for n in os.listdir(EVALS) if n.startswith("agent-"))
        self.assertEqual(found, sorted(TRIGGERS + NEAR))

    def test_front_matter_and_graders(self):
        prompts = set()
        for name in TRIGGERS + NEAR:
            pfm, prompt, gfm = self.case(name)
            self.assertEqual(list(pfm), KEYS, name)
            self.assertEqual(pfm["name"], name)
            self.assertTrue(prompt, name)
            prompts.add(prompt)
            self.assertEqual(gfm["type"], "tool_used", name)
            self.assertEqual(gfm["tool"], "Skill", name)
            pattern = gfm["input_match"].strip("'")
            self.assertTrue(re.search(pattern, '{"skill": "self-learning:agent"}'), name)
            self.assertFalse(re.search(pattern, '{"skill": "utility:delegate"}'), name)
            if name in TRIGGERS:
                self.assertEqual(pfm["tags"], "[self-learning, trigger]", name)
                self.assertEqual(gfm["min"], "1", name)
            else:
                self.assertEqual(pfm["tags"], "[self-learning, trigger, near-miss]", name)
                # max 0 is what lets a near miss fail when the skill fires
                self.assertEqual((gfm["min"], gfm["max"]), ("0", "0"), name)
        self.assertEqual(len(prompts), 5)


if __name__ == "__main__":
    unittest.main()
