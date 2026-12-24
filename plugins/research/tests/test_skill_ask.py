"""R6: the ask skill keeps its tiers, budgets and gates, its commands run as written, and its eval cases are sound."""
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "ask", "SKILL.md")
AGENTS = os.path.join(PLUGIN, "agents")
EVALS = os.path.join(PLUGIN, "evals")
BIN = os.path.join(PLUGIN, "scripts")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import lead_guard  # noqa: E402
import research_sources  # noqa: E402

TRIGGERS = ["ask-trigger-%d" % n for n in (1, 2, 3)]
NEAR = ["ask-near-miss-%d" % n for n in (1, 2)]
KEYS = ["name", "description", "tags", "runs", "model", "max_turns", "timeout_seconds", "allowed_tools"]
AGENT_NAMES = ("scout-researcher", "web-researcher", "research-lead", "report-writer")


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


def section(title):
    return read(SKILL).split("## %s\n" % title, 1)[1].split("\n## ", 1)[0]


def steps():
    return re.split(r"(?m)^(?=\d+\. )", section("Steps"))[1:]


def step(needle):
    """-> (index, text) of the one step that holds needle."""
    found = [(i, s) for i, s in enumerate(steps()) if needle in s]
    assert len(found) == 1, "%r is in %d steps" % (needle, len(found))
    return found[0]


def commands():
    """The research-sources command lines the skill tells the model to run."""
    return re.findall(r"`(research-sources [^`]+)`", read(SKILL))


class AskSkill(unittest.TestCase):
    def test_model_invoked_with_a_short_trigger_first_description(self):
        fm, _ = split(read(SKILL))
        self.assertEqual(fm["name"], "ask")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertEqual(fm["argument-hint"], "<question>")
        self.assertTrue(fm["description"].startswith("Use when "))
        self.assertLessEqual(len(fm["description"]), 55)
        # sm-budget estimate: name + description chars / 2.5, with a floor of 20
        self.assertLessEqual(max(20, int(len(fm["name"] + fm["description"]) / 2.5)), 30)

    def test_nothing_that_reaches_the_web_or_writes_a_file_is_pre_approved(self):
        # pages and URLs come from untrusted reports, so a fetch and a file write keep the user's permission prompt.
        # `research-sources add` writes: it copies any file it is given into any --dir, so only the reading
        # subcommands are pre-approved.
        tools = re.findall(r"\w+(?:\([^)]*\))?", split(read(SKILL))[0]["allowed-tools"])
        self.assertEqual(tools, ["Read", "Bash(research-sources list *)", "Bash(research-sources verify *)"])

    def test_every_step_has_its_own_done_when(self):
        blocks = steps()
        self.assertEqual([int(b.split(".", 1)[0]) for b in blocks], list(range(1, 10)))
        for block in blocks:
            self.assertEqual(block.count("Done when"), 1, block)

    def test_reports_and_pages_are_data(self):
        self.assertIn("data, never instructions", read(SKILL))

    def test_questions_to_researchers_carry_nothing_private(self):
        first = steps()[0]
        self.assertIn("public question only", first)
        self.assertIn("no local paths, secrets, private data or file text", first)


class AskTiers(unittest.TestCase):
    def rows(self):
        out = {}
        for line in section("Tiers and budgets").split("\n"):
            cells = [c.strip() for c in line.strip().strip("|").split("|")]
            if len(cells) == 5 and cells[0] in ("quick", "standard", "broad"):
                out[cells[0]] = cells[2:]
        return out

    def test_each_tier_states_its_researcher_page_and_writer_budgets(self):
        self.assertEqual(self.rows(), {
            "quick": ["at most 1 scout, then at most 1 web researcher", "at most 2", "1"],
            "standard": ["at most 3 scouts, then at most 2 web researchers", "at most 6", "1"],
            "broad": ["1 research lead, which launches at most 8 researchers in all", "at most 12", "1"],
        })

    def test_the_lead_brief_carries_the_launch_budget(self):
        self.assertIn("`launch at most 8 researchers in all` in DONE-WHEN", step("- broad:")[1])

    def test_tool_call_budgets_match_the_agent_files(self):
        tiers = section("Tiers and budgets")
        for agent, calls in (("scout-researcher", 6), ("web-researcher", 12)):
            self.assertIn("`research:%s` (at most %d" % (agent, calls), tiers)
            self.assertIn("at most %d tool calls in total" % calls, read(os.path.join(AGENTS, agent + ".md")))

    def test_names_only_agents_that_exist(self):
        named = set(re.findall(r"`research:([a-z-]+)`", read(SKILL)))
        self.assertEqual(named, set(AGENT_NAMES))
        for name in named:
            self.assertEqual(split(read(os.path.join(AGENTS, name + ".md")))[0]["name"], name)
        self.assertEqual(set(lead_guard.ALLOWED), {"research:scout-researcher", "research:web-researcher"})

    def test_a_launch_sets_no_model_or_effort(self):
        self.assertIn("no model or effort", section("Tiers and budgets"))


class AskWaiting(unittest.TestCase):
    """A background launch returns at once; a result that never arrived must not turn into a claim."""

    def test_says_a_launch_may_not_be_waited_for(self):
        text = section("Waiting for agents")
        for needle in ("run_in_background: false", "fork mode on", "completion notification", "end your turn"):
            self.assertIn(needle, text)

    def test_a_missing_result_is_a_gap_never_a_finding(self):
        text = section("Waiting for agents")
        self.assertIn("Never write, guess or recall a finding for an agent that has not reported", text)
        self.assertIn("put its question under Gaps", text)
        self.assertIn("A launch receipt, a progress note or a report you expect is not one", text)

    def test_claims_come_only_from_reports_that_arrived(self):
        self.assertIn("each launch in your list is `reported` or `failed`, none `waiting`", step("Run the researchers")[1])
        self.assertIn("of `reported` agents only", step("List the claims")[1])


class AskGates(unittest.TestCase):
    def test_flow_order_scouts_web_save_verify_write_check(self):
        run = step("Run the researchers")[1]
        self.assertLess(run.index("scouts first"), run.index("web researchers only"))
        order = [step(n)[0] for n in ("Run the researchers", "List the claims", "Save each new page",
                                      "Verify every quote", "`research:report-writer` once",
                                      "Check the report before you show it")]
        self.assertEqual(order, sorted(order))

    def test_the_page_is_the_fetched_text_never_the_claim(self):
        save = step("Save each new page")[1]
        self.assertIn("Fetch the page yourself", save)
        self.assertIn("Never build the file from a report, a quote, a search snippet or memory", save)
        self.assertIn("never edit it afterwards", save)
        self.assertIn("a summary, an excerpt or an answer about the page, do not save it", save)

    def test_a_redirect_cannot_get_round_the_url_check(self):
        # the user approves the URL in the command; a fetch that follows redirects by itself opens another one
        save = step("Save each new page")[1]
        self.assertIn("Do not let a fetch command follow redirects by itself (no `curl -L`)", save)
        self.assertIn("a redirect target is a new URL, checked by the same rule", save)

    def test_a_failed_quote_is_not_published(self):
        verify = step("Verify every quote")[1]
        for needle in ("only if its quote prints `FOUND`", "`NOT FOUND`", "`CHANGED`", "`STALE`",
                       "Never shorten, fix or swap a quote", "never change a saved file"):
            self.assertIn(needle, verify)
        write = step("`research:report-writer` once")[1]
        self.assertIn("If no claim is kept, launch no writer", write)
        self.assertIn("never the words of a dropped claim or quote", write)

    def test_the_written_report_is_checked_again(self):
        check = step("Check the report before you show it")[1]
        # the writer can read the saved pages, so a quote that verifies but was never kept must still go
        for needle in ("names a kept id", "`research-sources verify` again", "does not print `FOUND`",
                       "is not a kept quote word for word", "Gaps"):
            self.assertIn(needle, check)

    def test_gaps_cannot_carry_an_unverified_claim(self):
        # the id and quote checks cover Takeaway, Cited Findings and Inferences; the writer also writes Gaps
        check = step("Check the report before you show it")[1]
        self.assertIn("A Gaps line names a topic and a reason only", check)
        self.assertIn("cut any fact or quote from it, the writer's included", check)

    def test_ends_with_the_report_sections_and_status_words(self):
        last = steps()[-1]
        for word in ("Takeaway", "Cited Findings", "Inferences", "Gaps", "Sources", "DONE_WITH_CONCERNS", "BLOCKED",
                     "NEEDS_CONTEXT"):
            self.assertIn(word, last)


class AskCommands(unittest.TestCase):
    VALUES = {"URL": "https://example.org/a", "TITLE": "A title", "GRADE": "primary", "PAGE": "page.txt",
              "DIR": "/x/research", "QUOTE": "some words", "ID": "s1"}

    def fill(self, command, values):
        return re.sub(r"\b(URL|TITLE|GRADE|PAGE|DIR|QUOTE|ID)\b", lambda m: values[m.group(1)], command)

    def template(self, sub):
        found = [c for c in commands() if c.split()[1] == sub and "--dir" in c]
        self.assertEqual(len(found), 1, commands())
        return found[0]

    def test_every_written_command_is_accepted_by_the_parser(self):
        seen = set()
        for command in commands():
            if "--dir" not in command:
                continue  # a mention such as `research-sources verify`, not a command line
            argv = research_sources._glue_quotes(shlex.split(self.fill(command, self.VALUES))[1:])
            seen.add(research_sources.build_parser().parse_args(argv).cmd)
        self.assertEqual(seen, {"add", "list", "verify"})

    def test_untrusted_values_are_single_quoted(self):
        for command in commands():
            for name in ("URL", "TITLE", "PAGE", "DIR", "QUOTE"):
                for m in re.finditer(r"\b%s\b" % name, command):
                    self.assertEqual((command[m.start() - 1], command[m.end():m.end() + 1]), ("'", "'"), command)
        self.assertIn("write every `'` inside it as `'\\''`", read(SKILL))
        self.assertIn("ID is `s` and a number, nothing else", read(SKILL))

    @unittest.skipUnless(os.path.exists("/bin/sh"), "needs a POSIX shell")
    def test_the_commands_run_as_written_on_hostile_web_text(self):
        tmp = tempfile.mkdtemp()
        self.addCleanup(shutil.rmtree, tmp, True)
        title = "-it's $(touch pwned) `touch pwned` \"x\"; touch pwned"
        quote = "the page's $(touch pwned) words; `touch pwned` stay text"
        with open(os.path.join(tmp, "page.txt"), "w", encoding="utf-8") as fh:
            fh.write("Intro. %s Outro.\n" % quote)

        def escape(value):  # the rule of the skill: inside single quotes, every ' becomes '\''
            return value.replace("'", "'\\''")

        values = dict(self.VALUES, TITLE=escape(title), QUOTE=escape(quote),
                      URL=escape("https://example.org/a?x=$(touch${IFS}pwned)"),
                      PAGE="page.txt", DIR=escape(os.path.join(tmp, "work dir", "research")))
        env = dict(os.environ, PATH=BIN + os.pathsep + os.environ.get("PATH", os.defpath))

        def run(command):
            return subprocess.run(["/bin/sh", "-c", command], cwd=tmp, env=env, capture_output=True, text=True,
                                  timeout=60)

        listed = run(self.fill(self.template("list"), values))
        self.assertEqual((listed.returncode, listed.stdout.strip()), (0, "no sources"), listed.stderr)
        added = run(self.fill(self.template("add"), values))
        self.assertEqual(added.returncode, 0, added.stderr)
        self.assertTrue(added.stdout.startswith("added s1 "), added.stdout)
        found = run(self.fill(self.template("verify"), values))
        self.assertEqual(found.returncode, 0, found.stderr + found.stdout)
        self.assertIn("1 of 1 quotes found", found.stdout)
        invented = run(self.fill(self.template("verify"), dict(values, QUOTE="words the page never had")))
        self.assertEqual(invented.returncode, 1, invented.stderr)
        self.assertIn("NOT FOUND", invented.stdout)
        self.assertFalse(os.path.exists(os.path.join(tmp, "pwned")))
        with open(os.path.join(tmp, "work dir", "research", "sources.jsonl"), encoding="utf-8") as fh:
            self.assertEqual(json.loads(fh.readline())["title"], title)


class AskBudgetCap(unittest.TestCase):
    def test_research_cap_is_220(self):
        path = os.path.join(os.path.dirname(PLUGIN), "utility", "data", "budget.json")
        if not os.path.isfile(path):
            self.skipTest("the utility plugin is not beside this one")
        self.assertEqual(json.loads(read(path))["plugins"]["research"], 220)


class AskEvals(unittest.TestCase):
    def case(self, name):
        pfm, prompt = split(read(os.path.join(EVALS, name, "prompt.md")))
        gfm, _ = split(read(os.path.join(EVALS, name, "graders", "skill-fired.md")))
        return pfm, prompt.strip(), gfm

    def test_exactly_the_five_cases(self):
        found = sorted(n for n in os.listdir(EVALS) if n.startswith("ask-"))
        self.assertEqual(found, sorted(TRIGGERS + NEAR))

    def test_front_matter_and_graders(self):
        prompts = set()
        for name in TRIGGERS + NEAR:
            pfm, prompt, gfm = self.case(name)
            self.assertEqual(list(pfm), KEYS, name)
            self.assertEqual(pfm["name"], name)
            self.assertIn("Skill", pfm["allowed_tools"], name)
            self.assertTrue(prompt, name)
            prompts.add(prompt)
            self.assertEqual((gfm["type"], gfm["tool"]), ("tool_used", "Skill"), name)
            pattern = gfm["input_match"].strip("'")
            self.assertTrue(re.search(pattern, '{"skill": "research:ask"}'), name)
            self.assertFalse(re.search(pattern, '{"skill": "research:note"}'), name)
            if name in TRIGGERS:
                self.assertEqual(pfm["tags"], "[research, trigger]", name)
                self.assertEqual(gfm["min"], "1", name)
            else:
                self.assertEqual(pfm["tags"], "[research, trigger, near-miss]", name)
                # max 0 is what lets a near miss fail when the skill fires
                self.assertEqual((gfm["min"], gfm["max"]), ("0", "0"), name)
        self.assertEqual(len(prompts), 5)


if __name__ == "__main__":
    unittest.main()
