"""DW6: the explain skill picks the lowest rung of the output ladder."""
import os
import re
import subprocess
import sys
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
SKILL = os.path.join(PLUGIN, "skills", "explain", "SKILL.md")
LADDER = os.path.join(PLUGIN, "references", "output-ladder.md")
LINT = os.path.join(PLUGIN, "lib", "docs_lint.py")
MAX_WORDS = 200
RUNGS = ("text", "diagram", "html", "video")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def frontmatter(text):
    m = re.match(r"---\n(.*?)\n---\n", text, re.S)
    assert m, "no frontmatter"
    out = {}
    for line in m.group(1).split("\n"):
        k, _, v = line.partition(":")
        if k and not k.startswith(" "):
            out[k.strip()] = v.strip()
    return out


def steps(text):
    body = text.split("## Steps", 1)[1]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def body_of(text):
    return text.split("---\n", 2)[2]


def check_tools(text):
    tools = re.findall(r"\w+(?:\([^)]*\))?", frontmatter(text)["allowed-tools"])
    assert tools == ["Read"], tools


def check_rungs(text):
    body = body_of(text).lower()
    pos = [body.find(r) for r in RUNGS]
    assert all(p >= 0 for p in pos), pos
    assert pos == sorted(pos), pos


def check_ask_first(text):
    words = ("ask first", "state the cost", "make nothing", "not available yet")
    ok = [b for b in steps(text) if "video" in b.lower() and all(w in b.lower() for w in words)]
    assert ok, "no single video step holds the ask-first rule"


def check_video_before_make(text):
    blocks = [b.lower() for b in steps(text)]
    ask = [i for i, b in enumerate(blocks) if "ask first" in b]
    make = [i for i, b in enumerate(blocks) if b.lstrip("0123456789. ").startswith("make it")]
    assert ask and make and ask[0] < make[0], (ask, make)


def check_ste_note(text):
    assert "flavoured, not certified" in text
    assert "${CLAUDE_PLUGIN_ROOT}/references/ste-rules.md" in text


def check_done_when(text):
    blocks = steps(text)
    assert len(blocks) >= 4, len(blocks)
    for block in blocks:
        assert block.count("Done when:") == 1, block


def check_no_net(text):
    low = text.lower()
    for word in ("http://", "https://", "curl", "wget", "telemetry", "analytics"):
        assert word not in low, word


def check_no_save_promise(text):
    # allowed-tools is Read only: the skill cannot save, so it must not offer to.
    assert not re.search(r"(?i)ask for a path|write (a|the) file|save (it|the page) (to|at)", text)
    assert "the user saves it" in text


class ExplainSkill(unittest.TestCase):
    def test_frontmatter(self):
        text = read(SKILL)
        fm = frontmatter(text)
        self.assertEqual(fm["name"], "explain")
        self.assertNotIn("disable-model-invocation", fm)
        self.assertEqual(fm["argument-hint"], "<topic>")
        self.assertFalse(fm["description"].startswith("User-invoked"))
        self.assertTrue(fm["description"].startswith("Explain"))
        self.assertLessEqual(len(fm["description"]), 250)
        self.assertIn("created_by: skill-manager", text)
        self.assertIn("created: 2026-11-25", text)

    def test_asks_for_missing_topic(self):
        self.assertIn("If the topic is missing, ask for it", steps(read(SKILL))[0])

    def test_allowed_tools_exact(self):
        check_tools(read(SKILL))

    def test_every_step_has_its_own_done_when(self):
        check_done_when(read(SKILL))

    def test_four_rungs_in_order(self):
        check_rungs(read(SKILL))

    def test_video_asks_first_with_cost(self):
        check_ask_first(read(SKILL))

    def test_video_rule_comes_before_making(self):
        check_video_before_make(read(SKILL))

    def test_one_line_reason_and_lowest_rung(self):
        low = read(SKILL).lower()
        self.assertIn("lowest rung", low)
        self.assertIn("one line", low)

    def test_ste_note_and_reference(self):
        check_ste_note(read(SKILL))

    def test_design_plugin_when_installed(self):
        self.assertIn("when installed", read(SKILL))

    def test_no_network_or_telemetry(self):
        check_no_net(read(SKILL) + read(LADDER))

    def test_no_save_promise(self):
        check_no_save_promise(read(SKILL))

    def test_word_limit(self):
        self.assertLessEqual(len(body_of(read(SKILL)).split()), MAX_WORDS)

    def test_prose_lints_clean(self):
        for path in (SKILL, LADDER):
            r = subprocess.run([sys.executable, "-I", LINT, path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stdout)
            self.assertIn("0 errors, 0 warnings", r.stdout, path)

    def test_ladder_reference(self):
        low = read(LADDER).lower()
        for r in ("rung 1", "rung 2", "rung 3", "rung 4"):
            self.assertIn(r, low)
        for word in ("cost", "ask the user first", "not certified", "not built yet", "ste-rules.md"):
            self.assertIn(word, low, word)
        self.assertNotIn("/docs-writing:", low)
        self.assertNotIn("design:", low)


class Mutants(unittest.TestCase):
    """Each mutant is a scratch string; the matching check must reject it."""

    def rejects(self, check, text):
        with self.assertRaises(AssertionError):
            check(text)

    def test_drop_each_rung(self):
        text = read(SKILL)
        head, body = text.split("## Steps", 1)
        for old, new in (("text", "prose"), ("diagram", "chart"), ("HTML", "page"), ("video", "film")):
            self.rejects(check_rungs, head + "## Steps" + body.replace(old, new).replace(old.title(), new))

    def test_swap_rung_order(self):
        text = read(SKILL)
        self.rejects(check_rungs, text.replace("diagram, HTML page or video", "video, HTML page or diagram"))

    def test_drop_ask_first(self):
        self.rejects(check_ask_first, re.sub(r"(?i)ask first", "go", read(SKILL)))

    def test_drop_cost_word(self):
        self.rejects(check_ask_first, re.sub(r"(?i)cost", "price", read(SKILL)))

    def test_drop_make_nothing(self):
        self.rejects(check_ask_first, read(SKILL).replace("Make nothing.", ""))

    def test_drop_not_available(self):
        self.rejects(check_ask_first, read(SKILL).replace("not available yet", "coming"))

    def test_video_after_make(self):
        text = read(SKILL)
        three = text.index("3. If the rung is video")
        four = text.index("4. Make it")
        swapped = text[:three] + text[four:] + "\n" + text[three:four]
        self.rejects(check_video_before_make, swapped)

    def test_drop_ste_note(self):
        self.rejects(check_ste_note, read(SKILL).replace("flavoured, not certified", "plain"))

    def test_drop_ste_reference(self):
        self.rejects(check_ste_note, read(SKILL).replace("ste-rules.md", "rules.md"))

    def test_add_write_or_bash_tool(self):
        text = read(SKILL)
        for extra in ("Write", "Bash", "Bash(curl *)", "Edit"):
            self.rejects(check_tools, text.replace("allowed-tools: Read", "allowed-tools: Read " + extra))

    def test_drop_done_when(self):
        text = read(SKILL)
        self.rejects(check_done_when, text.replace("Done when:", "Check:", 1))
        self.rejects(check_done_when, text.replace("Done when: you hold the four rungs.", ""))

    def test_add_url(self):
        text = read(SKILL) + "See https://example.com\n"
        self.rejects(check_no_net, text)

    def test_ask_for_a_path_again(self):
        self.rejects(check_no_save_promise, read(SKILL).replace("Show a page in the reply; the user saves it.", "To save a page, ask for a path."))


if __name__ == "__main__":
    unittest.main()
