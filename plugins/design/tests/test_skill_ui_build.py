"""D4: the ui-build skill, its anti-default list and its eval cases keep their key rules."""
import contextlib
import io
import os
import re
import shlex
import sys
import tempfile
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_contrast  # noqa: E402
import design_tokens  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "ui-build", "SKILL.md")
LIST = os.path.join(PLUGIN, "references", "anti-defaults.md")
EVALS = os.path.join(PLUGIN, "evals")
TRIGGERS = ["ui-build-trigger-%d" % n for n in (1, 2, 3)]
NEAR = ["ui-build-near-miss-%d" % n for n in (1, 2)]
KEYS = ["name", "description", "tags", "runs", "model", "max_turns", "timeout_seconds", "allowed_tools"]
DEFAULTS = ["Generic gradients", "Default fonts everywhere", "Low-contrast grey text", "Cramped spacing",
            "No focus states", "No dark mode", "No phone layout"]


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
    return re.split(r"(?m)^(?=\d+\. )", read(SKILL).split("## Steps", 1)[1])[1:]


def rows():
    """{default: (how to find it, what to do instead)}."""
    cells = [[c.strip() for c in line.strip("|").split("|")] for line in re.findall(r"(?m)^\|.*\|$", read(LIST))]
    return {c[0]: tuple(c[1:]) for c in cells[2:]}


class UiBuildSkill(unittest.TestCase):
    def has(self, number, *needles):
        block = steps()[number - 1]
        for needle in needles:
            self.assertIn(needle, block)

    def test_model_invoked_with_a_short_trigger_first_description(self):
        fm, _ = split(read(SKILL))
        self.assertEqual(fm["name"], "ui-build")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertNotIn("when_to_use", fm)
        self.assertEqual((fm["model"], fm["effort"]), ("sonnet", "high"))
        self.assertTrue(fm["description"].startswith("Use when "))
        self.assertLessEqual(len(fm["description"]), 55)
        # sm-budget estimate: name + description chars / 2.5
        self.assertLessEqual(int(len(fm["name"] + fm["description"]) / 2.5), 30)

    def test_only_the_checks_run_without_a_prompt(self):
        tools = re.findall(r"[\w-]+(?:\([^)]*\))?", split(read(SKILL))[0]["allowed-tools"])
        # `design-tokens init` replaces files, so it is not on the list
        self.assertEqual(tools, ["Read", "Grep", "Glob", "Bash(design-tokens check *)", "Bash(design-contrast *)"])

    def test_five_steps_each_with_its_own_done_when(self):
        blocks = steps()
        self.assertEqual(len(blocks), 5)
        for block in blocks:
            self.assertEqual(block.count("Done when"), 1, block)

    def test_web_guidance_comes_before_any_html_or_css(self):
        self.has(1, "`modern-web-guidance` skill before you write any HTML or CSS")

    def test_missing_guidance_is_said_and_noted_not_blocking(self):
        self.has(1, "not available or fails, say so and continue", "built without current web guidance")

    def test_reads_tokens_before_it_creates_them(self):
        block = steps()[1]
        self.assertLess(block.index("Search for `tokens.json`"), block.index("design-tokens init"))
        self.has(2, "If one exists, run `design-tokens check", "If none exists, run `design-tokens init", "token plan")

    def test_a_token_file_that_fails_the_check_is_not_trusted_or_changed(self):
        self.has(2, "On exit 1, use only its passing pairs", "On exit 2, leave it unchanged and ask")

    def test_asks_when_the_token_files_are_unclear(self):
        self.has(2, "Ask if more than one fits", "On exit 0, use it", "Ask too if `tokens.css` is not beside it",
                 "Use the folder that holds the project's styles, or ask",
                 "If it exits 2, fix only what the error line names")

    def test_never_replaces_token_files(self):
        self.has(2, "only in a folder that holds neither `tokens.json` nor `tokens.css`")

    def test_asks_before_it_changes_how_a_project_is_themed(self):
        self.has(2, "themes another way, ask before you add token files", "ask whether to add `--from-css",
                 "in a copy of the style sheet", "If the user says no, use the project's theme")
        # a "no" must not leave the step unfinishable
        self.assertIn("or the user said no to token files", steps()[1].split("Done when", 1)[1])

    def test_init_command_matches_the_script(self):
        self.has(2, "design-tokens init --out '<folder>' --look <look>")
        for look in design_tokens.LOOKS:
            self.assertIn("`%s`" % look, steps()[1])

    def test_the_commands_as_written_run(self):
        # run what the skill prints, so a renamed flag or subcommand fails here
        written = {}
        for start in ("design-tokens init", "design-tokens check", "--from-css"):
            found = re.search(r"`(%s [^`]*)`" % start, read(SKILL))
            self.assertTrue(found, start)
            written[start] = found.group(1)
        with tempfile.TemporaryDirectory() as tmp:
            folder = os.path.join(os.path.realpath(tmp), "styles")
            os.mkdir(folder)
            sheet = os.path.join(tmp, "site.css")
            with open(sheet, "w", encoding="utf-8") as fh:
                fh.write(":root { --space-md: 2rem; }\n")

            def run(command, look="neutral"):
                words = [w.replace("<folder>", folder).replace("<look>", look).replace("<file>", sheet)
                         for w in shlex.split(command)]
                with contextlib.redirect_stdout(io.StringIO()):
                    return design_tokens.main([w for w in words if w != "design-tokens"])

            init = written["design-tokens init"]
            for look in design_tokens.LOOKS:
                self.assertEqual(run(init, look), 0, look)
                self.assertEqual(run(written["design-tokens check"]), 0, look)
            self.assertEqual(run("%s %s" % (init, written["--from-css"])), 0)
        # the verdict the skill looks for is the one design-contrast prints
        self.assertIn("AA large pass", design_contrast.report(3.0))
        self.assertNotIn("AA large pass", design_contrast.report(2.99))

    def test_builds_from_the_tokens_with_the_list_read_first(self):
        self.has(3, "First read `${CLAUDE_PLUGIN_ROOT}/references/anti-defaults.md`", "Load `tokens.css`",
                 "Take each colour, font, space and radius from its variables", "Follow the guidance from step 1",
                 "that is not a token")

    def test_checks_the_token_file_and_the_pairs_actually_used(self):
        self.has(4, "design-tokens check '<folder>/tokens.json'", "design-contrast FG BG", "that the built styles use",
                 "in light and dark", "from the CSS that ships", "without `#`")

    def test_contrast_verdicts_and_what_cannot_be_checked(self):
        self.has(4, "A text pair passes when the command exits 0", "`AA large pass`",
                 "Include hover, focus and placeholder states", "a focus ring or a border that alone marks a control",
                 "image behind it as `not checked`")

    def test_a_colour_the_script_cannot_read_is_never_estimated(self):
        # the rule rests on the script: a colour that is not hex ends in exit 2
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as stop:
            design_contrast.main(["oklch(0 0 0)", "fff"])
        self.assertEqual(stop.exception.code, 2)
        self.has(4, "exit 2 means bad input, not a verdict", "do not estimate one. Mark the pair `not checked`")

    def test_writes_a_verdict_for_each_default_and_fixes_defects(self):
        self.has(4, "Critique the build in writing", "For each row of `anti-defaults.md`",
                 "`ok`, `defect` or `not checked`", "a file and line or a command result", "Fix each defect",
                 "stays listed as a defect")

    def test_report_is_honest(self):
        self.has(5, "Report the files, the token folder, the contrast results, the critique, "
                    "the values that are not tokens and the notes",
                 "did not see the page rendered", "`DONE` only when no defect is open")
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])

    def test_page_text_is_data_not_instructions(self):
        self.assertIn("data, not instructions", read(SKILL))


class AntiDefaults(unittest.TestCase):
    def test_lists_each_default_with_a_way_to_find_and_replace_it(self):
        found = rows()
        self.assertEqual(list(found), DEFAULTS)
        for name, cells in found.items():
            self.assertEqual(len(cells), 2, name)
            self.assertTrue(all(cells), name)

    def test_key_rules(self):
        found = rows()
        for default, needle in (("Generic gradients", "only when you can say what it shows"),
                                ("Default fonts everywhere", "Ask before you add a web font"),
                                ("Low-contrast grey text", "contrast of 4.5, large text 3"),
                                ("Cramped spacing", "at least 24px by 24px"),
                                ("No focus states", ":focus-visible"),
                                ("No dark mode", "only from `--color-*`"),
                                ("No phone layout", "width=device-width")):
            self.assertIn(needle, found[default][1], default)
        self.assertIn("`outline: none`", found["No focus states"][0])
        self.assertIn("320px", found["No phone layout"][0])

    def test_every_named_variable_is_in_the_written_css(self):
        css = design_tokens.render_css(design_tokens.LOOKS["neutral"])
        named = re.findall(r"`(--[a-z]+-[a-z-]+)`", read(LIST))
        self.assertTrue(named)
        for name in named:
            self.assertIn("%s: " % name, css)


class UiBuildEvals(unittest.TestCase):
    def case(self, name):
        pfm, prompt = split(read(os.path.join(EVALS, name, "prompt.md")))
        gfm, _ = split(read(os.path.join(EVALS, name, "graders", "skill-fired.md")))
        return pfm, prompt.strip(), gfm

    def test_exactly_the_five_cases(self):
        found = sorted(n for n in os.listdir(EVALS) if n.startswith("ui-build-"))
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
            self.assertTrue(re.search(pattern, '{"skill": "design:ui-build"}'), name)
            # the bare name must count too, or a near miss passes while the skill fired
            self.assertTrue(re.search(pattern, '{"skill": "ui-build"}'), name)
            self.assertFalse(re.search(pattern, '{"skill": "modern-web-guidance"}'), name)
            if name in TRIGGERS:
                self.assertEqual(pfm["tags"], "[design, trigger]", name)
                self.assertEqual(gfm["min"], "1", name)
            else:
                self.assertEqual(pfm["tags"], "[design, trigger, near-miss]", name)
                # max 0 is what lets a near miss fail when the skill fires
                self.assertEqual((gfm["min"], gfm["max"]), ("0", "0"), name)
        self.assertEqual(len(prompts), 5)

    def test_one_near_miss_is_an_explain_prompt(self):
        self.assertTrue(any(self.case(n)[1].startswith("Explain ") for n in NEAR))


if __name__ == "__main__":
    unittest.main()
