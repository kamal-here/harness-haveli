"""D3: the diagram skill, its guide and its eval cases keep their key rules."""
import os
import re
import sys
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_contrast  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "diagram", "SKILL.md")
GUIDE = os.path.join(PLUGIN, "references", "diagram-guide.md")
EVALS = os.path.join(PLUGIN, "evals")
TRIGGERS = ["diagram-trigger-%d" % n for n in (1, 2, 3)]
NEAR = ["diagram-near-miss-%d" % n for n in (1, 2)]
KEYS = ["name", "description", "tags", "runs", "model", "max_turns", "timeout_seconds", "allowed_tools"]
# | theme | role | foreground | background | minimum ratio |
PAIR = re.compile(r"(?m)^\| (light|dark) \| ([a-z ]+?) \| `([0-9a-f]{6})` \| `([0-9a-f]{6})` \| ([0-9.]+) \|$")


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


def section(title):
    parts = read(GUIDE).split("\n## %s\n" % title, 1)
    assert len(parts) == 2, "no section %r" % title
    return parts[1].split("\n## ", 1)[0]


class DiagramSkill(unittest.TestCase):
    def test_model_invoked_with_a_short_trigger_first_description(self):
        fm, _ = split(read(SKILL))
        self.assertEqual(fm["name"], "diagram")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertNotIn("when_to_use", fm)
        self.assertTrue(fm["description"].startswith("Use when "))
        self.assertLessEqual(len(fm["description"]), 55)
        # sm-budget estimate: name + description chars / 2.5
        self.assertLessEqual(int(len(fm["name"] + fm["description"]) / 2.5), 30)

    def test_allowed_tools_are_minimal(self):
        tools = re.findall(r"[\w-]+(?:\([^)]*\))?", split(read(SKILL))[0]["allowed-tools"])
        self.assertEqual(tools, ["Read", "Grep", "Glob", "Bash(design-contrast *)"])

    def test_every_step_has_its_own_done_when(self):
        blocks = steps()
        self.assertGreaterEqual(len(blocks), 4)
        for block in blocks:
            self.assertEqual(block.count("Done when"), 1, block)

    def test_decides_first_whether_a_picture_earns_its_place(self):
        first = steps()[0]
        self.assertIn("Decide whether a picture earns its place", first)
        self.assertIn("before you draw", first)
        self.assertIn("answer in words and stop", first)

    def test_picks_the_smallest_form_that_shows_the_mechanism(self):
        pick = [b for b in steps() if "smallest form" in b]
        self.assertEqual(len(pick), 1)
        self.assertIn("shows the mechanism", pick[0])
        self.assertIn("take the first that works", pick[0])
        order = [pick[0].index(form) for form in ("pseudocode", "tree", "Mermaid", "inline SVG")]
        self.assertEqual(order, sorted(order))
        # pseudocode has no form before it, so the done line must not ask for one
        self.assertIn("unless it is pseudocode", pick[0].split("Done when", 1)[1])

    def test_no_decoration(self):
        self.assertIn("Add no decoration", read(SKILL))

    def test_colours_pass_aa_by_command(self):
        block = [b for b in steps() if "design-contrast FG BG" in b]
        self.assertEqual(len(block), 1)
        self.assertIn("AA", block[0])
        self.assertIn("light and dark", block[0])
        self.assertIn("exits 0", block[0])
        # exit 0 means 4.5, so a line at 3:1 needs the large verdict instead
        self.assertIn("AA large pass", block[0])

    def test_renders_as_text_or_one_svg_file(self):
        self.assertIn("as text in the reply or as one SVG file", read(SKILL))

    def test_points_to_the_guide(self):
        self.assertIn("${CLAUDE_PLUGIN_ROOT}/references/diagram-guide.md", read(SKILL))

    def test_ends_with_the_status_words(self):
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])


class DiagramGuide(unittest.TestCase):
    def test_says_when_a_picture_helps_and_when_it_does_not(self):
        text = section("When a picture helps")
        self.assertIn("Draw when", text)
        self.assertIn("Use words when", text)

    def test_gives_a_form_for_each_kind_of_question(self):
        text = section("Which form for which question")
        self.assertIn("Start with the smallest form that shows the mechanism", text)
        for kind in ("Flow", "Structure", "Timeline", "Data"):
            self.assertRegex(text, r"(?m)^\| %s \|" % kind)

    def test_has_label_and_size_rules(self):
        self.assertIn("Name every arrow", section("Labels"))
        self.assertRegex(section("Size limits"), r"\d+ nodes")
        self.assertIn("leave out gradients, shadows, icons, emoji", section("No decoration"))

    def test_every_listed_colour_pair_passes_its_minimum(self):
        pairs = PAIR.findall(section("Colours"))
        # a row PAIR cannot read would go unchecked; two table lines are the header and rule
        rows = re.findall(r"(?m)^\|.*$", section("Colours"))[2:]
        self.assertEqual(len(pairs), len(rows), rows)
        found = set()
        for theme, role, fg, bg, need in pairs:
            ratio = design_contrast.contrast_ratio(design_contrast.parse_colour(fg),
                                                   design_contrast.parse_colour(bg))
            self.assertGreaterEqual(ratio, float(need), (theme, role, fg, bg))
            # AA: 4.5 for text, 3 for lines and borders
            self.assertEqual(float(need), 4.5 if "text" in role else 3.0, (theme, role))
            found.add((theme, role))
        self.assertEqual(found, {(t, r) for t in ("light", "dark")
                                 for r in ("text", "box text", "line")})

    def test_colour_section_names_the_check(self):
        self.assertIn("design-contrast", section("Colours"))


class DiagramEvals(unittest.TestCase):
    def case(self, name):
        pfm, prompt = split(read(os.path.join(EVALS, name, "prompt.md")))
        gfm, _ = split(read(os.path.join(EVALS, name, "graders", "skill-fired.md")))
        return pfm, prompt.strip(), gfm

    def test_exactly_the_five_cases(self):
        found = sorted(n for n in os.listdir(EVALS) if n.startswith("diagram-"))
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
            self.assertTrue(re.search(pattern, '{"skill": "design:diagram"}'), name)
            # the bare name must count too, or a near miss passes while the skill fired
            self.assertTrue(re.search(pattern, '{"skill": "diagram"}'), name)
            self.assertFalse(re.search(pattern, '{"skill": "design:design-critic"}'), name)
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
