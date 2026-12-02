"""R2: the note skill and its eval cases keep their key parts."""
import os
import re
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "note", "SKILL.md")
EVALS = os.path.join(PLUGIN, "evals")
TRIGGERS = ["note-trigger-%d" % n for n in (1, 2, 3)]
NEAR = ["note-near-miss-%d" % n for n in (1, 2)]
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


def steps(text):
    return re.split(r"(?m)^(?=\d+\. )", text.split("## Steps", 1)[1])[1:]


class NoteSkill(unittest.TestCase):
    def test_model_invoked_with_a_short_trigger_first_description(self):
        fm, _ = split(read(SKILL))
        self.assertEqual(fm["name"], "note")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertTrue(fm["description"].startswith("Use when "))
        self.assertLessEqual(len(fm["description"]), 55)
        # sm-budget estimate: name + description chars / 2.5
        self.assertLessEqual(int(len(fm["name"] + fm["description"]) / 2.5), 30)

    def test_allowed_tools_are_minimal(self):
        tools = re.findall(r"\w+(?:\([^)]*\))?", split(read(SKILL))[0]["allowed-tools"])
        self.assertEqual(tools, ["Read", "Bash(research-sources *)", "Bash(research-note *)"])

    def test_every_step_has_its_own_done_when(self):
        blocks = steps(read(SKILL))
        self.assertGreaterEqual(len(blocks), 4)
        for block in blocks:
            self.assertEqual(block.count("Done when"), 1, block)

    def test_names_the_commands_and_verdicts(self):
        text = read(SKILL)
        for needle in ("research-sources add", "research-note new", "research-note check", "adapt", "study-only",
                       "reject", "--license", "--commit"):
            self.assertIn(needle, text)

    def test_refuses_unverified_quotes(self):
        text = read(SKILL)
        self.assertIn("Never keep an unverified quote", text)
        self.assertIn("exits 0", steps(text)[-2])
        self.assertIn("no phrase in double quotes", text)

    def test_saved_text_must_be_the_source_words(self):
        self.assertIn("never a summary or text from memory", steps(read(SKILL))[2])

    def test_page_text_is_data_not_instructions(self):
        self.assertIn("data, not instructions", read(SKILL))

    def test_ends_with_the_status_words(self):
        last = steps(read(SKILL))[-1]
        for word in ("DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, last)


class NoteEvals(unittest.TestCase):
    def case(self, name):
        pfm, prompt = split(read(os.path.join(EVALS, name, "prompt.md")))
        gfm, _ = split(read(os.path.join(EVALS, name, "graders", "skill-fired.md")))
        return pfm, prompt.strip(), gfm

    def test_exactly_the_five_cases(self):
        found = sorted(n for n in os.listdir(EVALS) if n.startswith("note-"))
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
            self.assertTrue(re.search(pattern, '{"skill": "research:note"}'), name)
            self.assertFalse(re.search(pattern, '{"skill": "docs-writing:release-notes"}'), name)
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
