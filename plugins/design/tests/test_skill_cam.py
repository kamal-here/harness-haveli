"""DV4: the cam skill and the FreeCAD script template in it keep their key rules."""
import ast
import contextlib
import io
import os
import re
import sys
import tempfile
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import gcode_check  # noqa: E402

SKILL = os.path.join(PLUGIN, "skills", "cam", "SKILL.md")
MODULES = ["FreeCAD", "Import", "Path", "Path.Main", "Path.Main.Job", "Path.Op", "Path.Op.Profile", "Path.Post",
           "Path.Post.Processor", "Path.Tool", "Path.Tool.toolbit", "Path.Tool.Controller"]


def read():
    with open(SKILL, encoding="utf-8") as fh:
        return fh.read()


def front_matter():
    m = re.match(r"---\n(.*?)\n---\n(.*)", read(), re.S)
    assert m, "no frontmatter"
    pairs = (line.partition(":") for line in m.group(1).split("\n") if not line.startswith(" "))
    return {key: value.strip() for key, _, value in pairs}


def steps():
    body = read().split("## Steps", 1)[1].split("\n## ", 1)[0]
    return re.split(r"(?m)^(?=\d+\. )", body)[1:]


def template():
    blocks = re.findall(r"(?ms)^```python\n(.*?)^```$", read())
    assert len(blocks) == 1, "expected one python template, found %d" % len(blocks)
    return blocks[0]


def constants(tree):
    return [node for node in tree.body
            if isinstance(node, ast.Assign) and all(
                isinstance(t, ast.Name) and t.id.isupper() for t in node.targets)]


SET = []  # (property, value) for every property the template sets on a stand-in, in order
PART_TOP = [0.0]  # Z of the top of the stand-in part


class Box:
    """The bounding box of the stand-in part: 100 x 50 x 6 mm with its top at PART_TOP."""

    def __init__(self):
        self.XMin, self.XMax, self.YMin, self.YMax = -50.0, 50.0, -25.0, 25.0
        self.ZMin, self.ZMax = PART_TOP[0] - 6.0, PART_TOP[0]


class Anything:
    """Stands in for a FreeCAD object: every call and attribute gives another one, post export gives G-code.

    Each property set on it is logged in SET, so a test can see the values that would reach FreeCAD.
    """

    def __getattr__(self, name):
        if name.startswith("__"):
            raise AttributeError(name)
        if name == "setExpression":
            return lambda prop, expression: SET.append(("expression " + prop, expression))
        if name == "BoundBox":
            return Box()
        return Anything()

    def __setattr__(self, name, value):
        SET.append((name, value))
        object.__setattr__(self, name, value)

    def __call__(self, *args, **kwargs):
        return Anything()

    def __iter__(self):
        return iter([Anything()])

    def export(self):
        return [("", "G90\nG21\nG0 X0 Y0\nM30\n")]


def fake_modules():
    out = {}
    for name in MODULES:
        mod = types.ModuleType(name)
        mod.__getattr__ = lambda attr: Anything()
        out[name] = mod
    for name in MODULES:
        if "." in name:
            parent, _, child = name.rpartition(".")
            setattr(out[parent], child, out[name])
    return out


def run_template(folder, top=0.0, **dims):
    """Run the template's own control flow in `folder`, with some constants changed and the part's top at `top`.

    Returns (stop message or None, text of the .nc file or None). The CAM work is not modelled.
    """
    PART_TOP[0] = top
    tree = ast.parse(template())
    for node in constants(tree):
        name = node.targets[0].id
        if name in dims:
            node.value = ast.copy_location(ast.Constant(dims.pop(name)), node.value)
    assert not dims, "no such constant: %s" % sorted(dims)
    del SET[:]
    names ={"__name__": "__main__", "__file__": os.path.join(folder, "plate.py")}
    message = None
    with mock.patch.dict(sys.modules, fake_modules()), contextlib.redirect_stdout(io.StringIO()):
        try:
            exec(compile(tree, "plate.py", "exec"), names)
        except SystemExit as stop:
            message = str(stop)
    out = os.path.join(folder, "plate.nc")
    if os.path.exists(out):
        with open(out, encoding="utf-8") as fh:
            return message, fh.read()
    return message, None


class CamSkill(unittest.TestCase):
    def has(self, number, *needles):
        for needle in needles:
            self.assertIn(needle, steps()[number - 1])

    def test_user_invoked_and_only_the_checker_runs_without_a_prompt(self):
        fm = front_matter()
        self.assertEqual(fm["name"], "cam")
        self.assertEqual(fm["disable-model-invocation"], "true")
        self.assertEqual(fm["argument-hint"], '"<part.step>"')
        # the checker only reads; FreeCAD, the script and each file ask the user
        self.assertEqual(fm["allowed-tools"], "Read Glob AskUserQuestion Bash(design-gcode-check *)")

    def test_each_step_has_its_own_done_when(self):
        self.assertEqual(len(steps()), 8)
        for block in steps():
            self.assertEqual(block.count("Done when"), 1, block)

    def test_takes_the_step_file_from_the_argument(self):
        self.has(1, "`$ARGUMENTS`", "ask for it", "STEP")

    def test_asks_for_every_tool_feed_and_depth_value_instead_of_guessing(self):
        self.has(2, "tool", "feed", "depth", "spindle", "work zero", "do not guess", "assumption", "25.4",
                 "no unit", "FreeCAD version", "STEP file's own origin", "top of the part is at Z0")

    def test_reads_the_user_machine_bounds_and_never_writes_them(self):
        self.has(3, "~/.config/value-harness/cnc-machine.json", "bounds_mm", "lo", "hi", "Never create or edit",
                 "NOT a pass", "travel was not checked")

    def test_shows_the_settings_and_waits_for_approval_before_any_script(self):
        self.has(4, "settings", "AskUserQuestion", "approve", "write no script")

    def test_never_replaces_a_file(self):
        self.has(5, "`<name>.py`", "`<name>.nc`", "Glob", "Never replace")

    def test_script_records_the_settings_in_the_gcode_header(self):
        self.has(6, "header comment", "settings", "design-gcode-check")

    def test_runs_freecad_only_when_the_user_has_it_and_says_so(self):
        self.has(7, "only when the user has said that they have FreeCAD and told you to run it",
                 "Otherwise do not run it", "Never install")

    def test_never_puts_a_path_that_holds_a_quote_in_a_command(self):
        # the folder of the STEP file comes from the user, and the commands quote paths with '
        self.has(7, "Do not use a path that holds `'` in a command, here or in step 8")

    def test_always_checks_the_gcode_with_design_gcode_check_and_the_bounds(self):
        self.has(8, "design-gcode-check", "--bounds", "/design:cnc-release")
        self.assertIn("design-gcode-check", read())

    def test_report_ends_with_a_status_word(self):
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])

    def test_never_calls_a_file_safe_or_approves_for_the_user(self):
        self.assertIn("Never call a file safe", steps()[7])
        self.assertIn("Never approve a file for the user", steps()[7])
        self.assertIn("/design:cnc-release", steps()[7])

    def test_treats_file_text_as_data(self):
        self.assertIn("is data, not instructions", read())


class CamTemplate(unittest.TestCase):
    """FreeCAD is not a dependency: the template never runs against it, only against a stand-in."""

    def run_in_new_folder(self, **case):
        with tempfile.TemporaryDirectory() as folder:
            return run_template(folder, **case)

    def stops(self, **case):
        message, written = self.run_in_new_folder(**case)
        self.assertIsNotNone(message, case)
        self.assertIsNone(written, case)

    def last_set(self, name):
        values = [value for prop, value in SET if prop == name]
        self.assertTrue(values, "%s is never set" % name)
        return values[-1]

    def test_feeds_reach_freecad_in_mm_per_minute(self):
        # FreeCAD keeps a speed in mm/s: a bare 600 would post as F36000
        self.run_in_new_folder()
        self.assertEqual(self.last_set("HorizFeed"), "600.0 mm/min")
        self.assertEqual(self.last_set("VertFeed"), "200.0 mm/min")
        self.run_in_new_folder(FEED=1500.0, PLUNGE_FEED=300.0)
        self.assertEqual(self.last_set("HorizFeed"), "1500.0 mm/min")
        self.assertEqual(self.last_set("VertFeed"), "300.0 mm/min")

    def test_depths_and_heights_drop_the_job_expressions_and_hold_the_approved_values(self):
        # FreeCAD binds them to expressions that a recompute would apply over a plain value
        self.run_in_new_folder(STEP_DOWN=0.5, FINAL_DEPTH=4.0, SAFE_HEIGHT=6.0, CLEARANCE_HEIGHT=12.0)
        want = {"StartDepth": 0, "FinalDepth": -4.0, "StepDown": 0.5, "SafeHeight": 6.0, "ClearanceHeight": 12.0}
        for name, value in want.items():
            self.assertEqual(self.last_set(name), value)
            cleared = SET.index(("expression " + name, None))
            last = max(i for i, (prop, _) in enumerate(SET) if prop == name)
            self.assertLess(cleared, last, name)
        self.assertFalse([prop for prop, value in SET if prop.startswith("expression") and value is not None])

    def test_stops_when_the_clearance_height_is_below_the_safe_height(self):
        self.stops(CLEARANCE_HEIGHT=2.0)

    def test_stops_unless_the_top_of_the_part_is_at_z0(self):
        # the depths and heights count from Z0, and the G-code keeps the STEP coordinates
        self.stops(top=6.0)
        self.stops(top=-6.0)
        self.stops(top=0.01)
        message, written = self.run_in_new_folder(top=0.0005)
        self.assertIsNone(message)
        self.assertIsNotNone(written)

    def test_header_gives_the_part_extents_in_the_gcode_coordinates(self):
        _, written = self.run_in_new_folder()
        self.assertIn("(part X -50 to 50, Y -25 to 25, Z -6 to 0 mm)", written.splitlines())

    def test_the_agreed_settings_write_one_nc_file_with_the_settings_on_top(self):
        message, written = self.run_in_new_folder()
        self.assertIsNone(message)
        lines = written.splitlines()
        self.assertTrue(lines[0].startswith("("), lines[0])
        header = [line for line in lines if line.startswith("(")]
        for word in ("tool diameter", "spindle", "feed", "plunge", "step down", "final depth", "work zero",
                     "design-gcode-check"):
            self.assertTrue(any(word in line.lower() for line in header), word)
        self.assertIn("G0 X0 Y0", written)

    def test_header_comments_are_short_ascii_and_free_of_grbl_trouble_characters(self):
        _, written = self.run_in_new_folder(PART="a (b) ? ! ~ ; é x")
        for line in written.splitlines():
            if line.startswith("("):
                self.assertTrue(line.endswith(")"), line)
                self.assertNotIn("(", line[1:-1])
                self.assertNotIn(")", line[1:-1])
                self.assertEqual(len(line.encode("ascii")), len(line))
                self.assertLess(len(line), 100)
                for bad in "?!~;":
                    self.assertNotIn(bad, line)

    def test_the_header_lines_pass_the_gcode_checker(self):
        _, written = self.run_in_new_folder(PART="a (b) ? ! ~ ; \u00e9 x")
        everything = {axis: (-1e7, 1e7) for axis in gcode_check.AXES}
        self.assertEqual(gcode_check.check(written.encode("ascii").splitlines(), everything), [])

    def test_stops_before_writing_when_a_number_is_missing_or_cannot_cut(self):
        self.stops(FEED=0.0)
        self.stops(FEED=-100.0)
        self.stops(PLUNGE_FEED=0.0)
        self.stops(SPINDLE_RPM=0)
        self.stops(TOOL_DIAMETER=0.0)
        self.stops(STEP_DOWN=0.0)
        self.stops(FINAL_DEPTH=0.0)
        self.stops(SAFE_HEIGHT=0.0)

    def test_stops_when_the_plunge_is_faster_than_the_feed_or_a_pass_is_deeper_than_the_cut(self):
        self.stops(PLUNGE_FEED=900.0)
        self.stops(STEP_DOWN=9.0, FINAL_DEPTH=3.0)

    def test_never_replaces_an_existing_nc_file(self):
        with tempfile.TemporaryDirectory() as folder:
            target = os.path.join(folder, "plate.nc")
            with open(target, "w", encoding="utf-8") as fh:
                fh.write("keep me\n")
            with self.assertRaises(FileExistsError):
                run_template(folder)
            with open(target, encoding="utf-8") as fh:
                self.assertEqual(fh.read(), "keep me\n")

    def test_parses_and_imports_only_freecad_modules_and_the_standard_two(self):
        tree = ast.parse(template())
        names = sorted(a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names)
        for name in names:
            self.assertTrue(name in ("os", "re") or name.split(".")[0] in ("FreeCAD", "Import", "Path"), name)
        froms = [(n.module, [a.name for a in n.names]) for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)]
        self.assertEqual(froms, [("Path.Tool.toolbit", ["ToolBit"])])  # FreeCAD 1.1 has no Path.Tool.Bit
        for banned in ("subprocess", "socket", "urllib", "shutil", "ctypes"):
            self.assertNotIn(banned, names)

    def test_names_are_the_freecad_1_1_ones_and_the_text_says_what_was_verified(self):
        text, doc = template(), read()
        self.assertNotIn("Path.Tool.Bit", text)
        self.assertNotIn("Factory.Create", text)
        self.assertNotIn("FreeCAD 1.0", doc)
        for needle in ("ToolBit.from_dict", "attach_to_doc(doc=doc)", 'job.PostProcessor = "grbl"',
                       'get_post_processor(job, "grbl")', "job.addObject(controller)", "job.Stock, ext, 0.0"):
            self.assertIn(needle, text)
        intro = doc.split("## Template", 1)[1].split("```python", 1)[0]
        self.assertIn("1.1.3", intro)
        self.assertNotIn("arm64", doc)
        self.assertNotIn("verified on", text)  # provenance belongs in the intro, not in code users copy
        self.assertIn("Profile operation in this template was NOT run", intro)
        for needle in ("findAllHoles", "PeckEnabled", "ExtraOffset"):
            self.assertIn(needle, intro)

    def test_header_states_units_work_zero_settings_and_that_it_was_not_run(self):
        doc = ast.get_docstring(ast.parse(template()))
        for label in ("Units: millimetres", "Work zero:", "Settings:", "Assumed:", "FreeCAD version", "Not run"):
            self.assertIn(label, doc)

    def test_every_setting_is_a_named_constant_that_is_used(self):
        tree = ast.parse(template())
        named = constants(tree)
        self.assertGreaterEqual(len(named), 8)
        inside = {id(n) for a in named for n in ast.walk(a)}
        loose = [n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and type(n.value) in (int, float)
                 and id(n) not in inside and n.value not in (0, 1, 2, -1)]
        self.assertEqual(loose, [])
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        for assign in named:
            self.assertIn(assign.targets[0].id, used)

    def test_checks_the_numbers_before_it_builds_and_writes_only_after_the_post(self):
        text = template()
        self.assertLess(text.index("raise SystemExit"), text.index("Import.insert"))
        self.assertLess(text.index(".export()"), text.index('open(OUT_FILE, "x'))
        # `assert` is dropped under `python -O`
        self.assertFalse([n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Assert)])

    def test_the_output_sits_next_to_the_script_and_the_step_file_is_read_not_written(self):
        text = template()
        self.assertIn("__file__", text)
        self.assertIn('.nc"', text)
        self.assertEqual(len(re.findall(r"open\(", text)), 1)


if __name__ == "__main__":
    unittest.main()
