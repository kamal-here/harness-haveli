"""DV6: the video-explainer skill asks before it renders, and its voice script stays offline."""
import contextlib
import importlib.util
import io
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ROOT = os.path.join(PLUGIN, "skills", "video-explainer")
SKILL = os.path.join(ROOT, "SKILL.md")
VOICE = os.path.join(ROOT, "scripts", "voice.py")
OFFLINE = ("HF_HUB_OFFLINE", "HF_HUB_DISABLE_TELEMETRY", "DO_NOT_TRACK")


def read(path):
    with open(path, encoding="utf-8") as fh:
        return fh.read()


def front():
    m = re.match(r"---\n(.*?)\n---\n", read(SKILL), re.S)
    assert m, "no frontmatter"
    return dict(line.split(": ", 1) for line in m.group(1).split("\n") if ": " in line and line[0] != " ")


def steps():
    return re.split(r"(?m)^(?=\d+\. )", read(SKILL).split("## Steps", 1)[1])[1:]


def only(needle):
    """-> (index, text) of the one step that holds needle."""
    found = [(i, b) for i, b in enumerate(steps()) if needle in b]
    assert len(found) == 1, (needle, len(found))
    return found[0]


class VideoSkill(unittest.TestCase):
    def test_user_invoked_only(self):
        self.assertEqual(front()["name"], "video-explainer")
        self.assertEqual(front()["disable-model-invocation"], "true")

    def test_nothing_that_renders_is_pre_approved(self):
        tools = re.findall(r"[\w-]+(?:\([^)]*\))?", front()["allowed-tools"])
        self.assertEqual(tools, ["Read", "Glob", "AskUserQuestion", "Bash(command -v *)"])

    def test_every_step_has_its_own_done_when(self):
        self.assertGreaterEqual(len(steps()), 5)
        for block in steps():
            self.assertEqual(block.count("Done when"), 1, block)

    def test_writes_a_manim_script_and_narration_text(self):
        _, block = only("Write two files")
        for needle in ("`scene.py`", "`narration.txt`", "Manim", "Ask before you replace"):
            self.assertIn(needle, block)

    def test_source_text_never_becomes_code_or_tex(self):
        _, block = only("Write two files")
        for needle in ("only inside quoted strings that `Text` draws", "never copy them into code, `Tex` or `MathTex`",
                       "Type each formula yourself", "`\\input`"):
            self.assertIn(needle, block)
        cost, block = only("Tell the cost")
        for needle in ("Read `scene.py` again", "rules of step 2", "runs it as Python on this machine"):
            self.assertIn(needle, block)

    def test_detects_installs_and_never_installs(self):
        _, block = only("command -v manim")
        for needle in ("command -v ffmpeg", "command -v latex", "'manim'", "'kokoro'", "'soundfile'",
                       "'en_core_web_sm'", "what is missing"):
            self.assertIn(needle, block)
        self.assertIn("Never install or download anything", read(SKILL))
        self.assertNotRegex(read(SKILL), r"(pip3?|brew|apt-get|npm|npx) (install )?[a-z]")

    def test_tells_the_cost_and_gets_a_yes_before_any_render(self):
        cost, block = only("Tell the cost")
        for needle in ("render", "voice", "estimate", "ask for a yes", "No answer or an unclear one is a no"):
            self.assertIn(needle, block)
        for command in ("manim -q", "voice.py", "ffmpeg -n"):
            run, _ = only(command)
            self.assertGreater(run, cost, command)
        self.assertIn("Only after a yes", steps()[cost + 1])
        self.assertIn("Run no `manim`, voice or `ffmpeg` render before the yes", read(SKILL))

    def test_a_second_render_does_not_stop_on_the_first_ones_files(self):
        _, run = only("ffmpeg -n")
        for needle in ("Never delete or replace an output yourself", "narration has not changed, reuse `voice.wav`",
                       "skip the voice run", "`voice-2.wav`", "`explainer-low-2.mp4`"):
            self.assertIn(needle, run)
        cost, block = only("Tell the cost")
        self.assertIn("earlier render that Manim will replace", block)

    def test_code_rendered_only(self):
        self.assertIn("no image API", read(SKILL))
        self.assertNotRegex(read(SKILL), r"hyperframes (tts|auth|render)|HEYGEN|ELEVENLABS")

    def test_credits_the_study_source(self):
        self.assertRegex(read(SKILL), r"hyperframes \(Apache-2\.0\).*nothing copied")

    def test_ends_with_the_status_words(self):
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])


class VoiceScript(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name
        self.src = os.path.join(self.dir, "narration.txt")
        self.out = os.path.join(self.dir, "voice.wav")
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write("# scene 1\nA stack is a pile.\n\n# scene 2\nThe last item leaves first.\n")
        self.calls = {}

    def run_voice(self, argv, missing=(), during=lambda: None):
        calls = self.calls

        class Pipeline:
            def __init__(self, lang_code):
                calls["lang"] = lang_code

            def __call__(self, text, voice):
                calls["text"], calls["voice"] = text, voice
                during()  # whatever happens on disk while Kokoro is speaking
                return [("g", "p", [1]), ("g", "p", [2])]

        def write(target, audio, rate, format):
            calls["wrote"] = (audio, rate, format)
            target.write(b"WAVDATA")

        def import_from_kokoro(name):
            # runs on `from kokoro import`: huggingface_hub reads its offline switch at import, not later
            if name != "KPipeline":
                raise AttributeError(name)
            calls["env"] = {k: os.environ.get(k) for k in OFFLINE}
            return Pipeline

        kokoro = types.ModuleType("kokoro")
        kokoro.__getattr__ = import_from_kokoro
        fakes = {"kokoro": kokoro,
                 "soundfile": types.SimpleNamespace(write=write),
                 "numpy": types.SimpleNamespace(concatenate=lambda parts: sum(parts, []))}
        spec = importlib.util.spec_from_file_location("video_voice", VOICE)
        module = importlib.util.module_from_spec(spec)
        err = io.StringIO()
        with mock.patch.object(sys, "dont_write_bytecode", True):
            spec.loader.exec_module(module)
        find = lambda name: None if name in missing else object()
        env = {k: "0" for k in OFFLINE}
        with mock.patch.dict(sys.modules, fakes), mock.patch.dict(os.environ, env), \
                mock.patch("importlib.util.find_spec", find), \
                contextlib.redirect_stderr(err), contextlib.redirect_stdout(io.StringIO()):
            try:
                code = module.main(argv)
            except SystemExit as exc:
                code = exc.code
        return code, err.getvalue()

    def test_speaks_the_narration_offline_without_scene_labels(self):
        code, err = self.run_voice([self.src, self.out])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls["env"], {k: "1" for k in OFFLINE})
        self.assertEqual(self.calls["text"], "A stack is a pile.\nThe last item leaves first.")
        self.assertEqual((self.calls["lang"], self.calls["voice"]), ("a", "af_heart"))
        self.assertEqual(self.calls["wrote"], ([1, 2], 24000, "WAV"))
        with open(self.out, "rb") as fh:
            self.assertEqual(fh.read(), b"WAVDATA")

    def test_british_voice_picks_its_language(self):
        code, err = self.run_voice([self.src, self.out, "--voice", "bf_emma"])
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls["lang"], "b")

    def test_missing_package_stops_before_anything_loads(self):
        for name in ("kokoro", "soundfile", "en_core_web_sm"):
            code, err = self.run_voice([self.src, self.out], missing=(name,))
            self.assertEqual(code, 2, name)
            self.assertIn(name, err)
        self.assertEqual(self.calls, {})

    def test_never_replaces_an_existing_file(self):
        with open(self.out, "w", encoding="utf-8") as fh:
            fh.write("keep")
        code, err = self.run_voice([self.src, self.out])
        self.assertEqual(code, 2)
        self.assertIn("exists", err)
        self.assertEqual(read(self.out), "keep")
        self.assertEqual(self.calls, {})

    def test_never_follows_a_link_that_is_already_there(self):
        target = os.path.join(self.dir, "elsewhere")
        os.symlink(target, self.out)  # dangling: os.path.exists says nothing is there
        code, err = self.run_voice([self.src, self.out])
        self.assertEqual(code, 2)
        self.assertIn("exists", err)
        self.assertFalse(os.path.lexists(target))
        self.assertEqual(self.calls, {})

    def test_never_writes_through_a_link_or_file_made_while_speaking(self):
        victim = os.path.join(self.dir, "victim")
        with open(victim, "w", encoding="utf-8") as fh:
            fh.write("keep")

        def plant_file():
            with open(self.out, "w", encoding="utf-8") as fh:
                fh.write("keep")

        for plant in (lambda: os.symlink(victim, self.out), plant_file):
            code, err = self.run_voice([self.src, self.out], during=plant)
            self.assertEqual(code, 2)
            self.assertIn("exists", err)
            self.assertEqual(read(self.out), "keep")
            self.assertEqual(read(victim), "keep")
            os.remove(self.out)

    def test_a_failed_write_leaves_no_partial_file(self):
        real = open

        def full_disk(path, mode="r", *args, **kwargs):
            fh = real(path, mode, *args, **kwargs)
            if path == self.out and "r" not in mode:
                fh.write = mock.Mock(side_effect=OSError("disk full"))
            return fh

        with mock.patch("builtins.open", full_disk):
            code, err = self.run_voice([self.src, self.out])
        self.assertEqual(code, 2)
        self.assertIn("disk full", err)
        self.assertFalse(os.path.lexists(self.out))

    def test_refuses_empty_narration_and_non_english_voices(self):
        code, _ = self.run_voice([self.src, self.out, "--voice", "jf_alpha"])
        self.assertEqual(code, 2)
        with open(self.src, "w", encoding="utf-8") as fh:
            fh.write("# only a label\n")
        code, err = self.run_voice([self.src, self.out])
        self.assertEqual(code, 2)
        self.assertIn("no narration", err)
        self.assertEqual(self.calls, {})


if __name__ == "__main__":
    unittest.main()
