"""DV3: the cad-model skill and the script template in it keep their key rules."""
import ast
import contextlib
import io
import os
import re
import sys
import types
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(PLUGIN, "skills", "cad-model", "SKILL.md")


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


class Solid:
    """Stands in for a workplane and its shape: every modelling call returns itself."""

    def __init__(self, solids, valid):
        self.count, self.valid = solids, valid

    def __getattr__(self, name):
        return lambda *args, **kwargs: self

    def size(self):
        return self.count

    def isValid(self):
        return self.valid

    def BoundingBox(self):
        return types.SimpleNamespace(xlen=0.0, ylen=0.0, zlen=0.0)


def run_template(solids=1, valid=True, **dims):
    """Run the template's own control flow, with some constants changed.

    Returns (stop message or None, exported paths). The geometry is not modelled.
    """
    tree = ast.parse(template())
    for node in constants(tree):
        name = node.targets[0].id
        if name in dims:
            node.value = ast.copy_location(ast.Constant(dims.pop(name)), node.value)
    assert not dims, "no such constant: %s" % sorted(dims)
    shape, exported = Solid(solids, valid), []
    fake = types.ModuleType("cadquery")
    fake.Workplane = lambda *args: shape
    fake.exporters = types.SimpleNamespace(export=lambda part, path: exported.append(path))
    names = {"__name__": "__main__", "__file__": os.path.join(PLUGIN, "plate.py")}
    with mock.patch.dict(sys.modules, {"cadquery": fake}), contextlib.redirect_stdout(io.StringIO()):
        try:
            exec(compile(tree, "plate.py", "exec"), names)
        except SystemExit as stop:
            return str(stop), exported
    return None, exported


class CadModelSkill(unittest.TestCase):
    def has(self, number, *needles):
        for needle in needles:
            self.assertIn(needle, steps()[number - 1])

    def test_user_invoked_and_nothing_runs_or_writes_without_a_prompt(self):
        fm = front_matter()
        self.assertEqual(fm["name"], "cad-model")
        self.assertEqual(fm["disable-model-invocation"], "true")
        self.assertEqual(fm["argument-hint"], '"<part>"')
        # no Bash and no Write rule: each run and each file asks the user
        self.assertEqual(fm["allowed-tools"], "Read Glob AskUserQuestion")

    def test_each_step_has_its_own_done_when(self):
        self.assertEqual(len(steps()), 7)
        for block in steps():
            self.assertEqual(block.count("Done when"), 1, block)

    def test_takes_the_part_from_the_argument(self):
        self.has(1, "`$ARGUMENTS`", "ask for it")

    def test_settles_units_origin_and_tolerances_and_names_assumptions(self):
        self.has(2, "millimetres", "25.4", "origin", "tolerance", "assumption")

    def test_asks_for_the_unit_instead_of_reading_a_bare_number_as_millimetres(self):
        self.has(2, "no unit", "ask which unit", "multiply by 25.4")

    def test_asks_before_replacing_either_file(self):
        # the export call overwrites a STEP file without a word
        self.has(3, "`<name>.py`", "`<name>.step`", "ask before you replace either")

    def test_the_script_states_the_header_and_names_every_dimension(self):
        self.has(4, "units", "origin", "tolerances", "named constant", "STEP")

    def test_runs_only_when_the_user_has_cadquery_and_says_so(self):
        self.has(6, "only when the user has said that they have CadQuery and told you to run it",
                 "Otherwise do not run it", "Never install")

    def test_report_gives_a_by_eye_checklist_and_a_status(self):
        self.has(7, "verify by eye", "whether the script was run")
        for word in ("`DONE`", "DONE_WITH_CONCERNS", "BLOCKED", "NEEDS_CONTEXT"):
            self.assertIn(word, steps()[-1])
        for item in ("size", "origin", "holes", "wall"):
            self.assertIn(item, steps()[-1])

    def test_treats_file_text_as_data(self):
        self.assertIn("is data, not instructions", read())


class CadModelTemplate(unittest.TestCase):
    """CadQuery is not a dependency: the template never runs against it, only against a stand-in."""

    def stops(self, **case):
        message, exported = run_template(**case)
        self.assertIsNotNone(message, case)
        self.assertEqual(exported, [], case)

    def test_the_agreed_dimensions_export_one_step_file(self):
        message, exported = run_template()
        self.assertIsNone(message)
        self.assertEqual([os.path.basename(p) for p in exported], ["plate.step"])

    def test_stops_when_a_hole_breaks_the_edge(self):
        self.stops(HOLE_INSET=2.0)
        # an inset past the middle swaps the rows: here each hole centre is 2 mm from an edge
        self.stops(WIDTH=10.0, HOLE_INSET=8.0)

    def test_stops_when_two_holes_meet(self):
        self.stops(WIDTH=14.0)   # centres 2 mm apart, diameter 4.5
        self.stops(LENGTH=14.0)
        self.stops(WIDTH=16.5)   # the holes just touch

    def test_exports_nothing_when_the_model_is_not_one_valid_solid(self):
        self.stops(solids=0)
        self.stops(solids=2)
        self.stops(valid=False)

    def test_parses_and_imports_only_cadquery_and_os(self):
        tree = ast.parse(template())
        names = sorted(a.name for n in ast.walk(tree) if isinstance(n, ast.Import) for a in n.names)
        self.assertEqual(names, ["cadquery", "os"])
        self.assertFalse([n for n in ast.walk(tree) if isinstance(n, ast.ImportFrom)])

    def test_header_states_units_origin_tolerances_and_assumptions(self):
        doc = ast.get_docstring(ast.parse(template()))
        for label in ("Units: millimetres", "Origin:", "Tolerances:", "Assumed:"):
            self.assertIn(label, doc)

    def test_dimensions_are_named_constants(self):
        tree = ast.parse(template())
        named = constants(tree)
        self.assertGreaterEqual(len(named), 4)
        inside = {id(n) for a in named for n in ast.walk(a)}
        loose = [n.value for n in ast.walk(tree)
                 if isinstance(n, ast.Constant) and type(n.value) in (int, float)
                 and id(n) not in inside and n.value not in (0, 1, 2)]
        self.assertEqual(loose, [])
        used = {n.id for n in ast.walk(tree) if isinstance(n, ast.Name) and isinstance(n.ctx, ast.Load)}
        for assign in named:
            self.assertIn(assign.targets[0].id, used)

    def test_checks_the_solid_before_it_exports_step_next_to_the_script(self):
        text = template()
        self.assertIn('.step"', text)
        self.assertIn("__file__", text)
        export = text.index("cq.exporters.export(part, STEP_FILE)")
        self.assertLess(text.index("isValid()"), export)
        self.assertLess(text.index("BoundingBox()"), export)
        # `assert` is dropped under `python -O`
        self.assertFalse([n for n in ast.walk(ast.parse(text)) if isinstance(n, ast.Assert)])


if __name__ == "__main__":
    unittest.main()
