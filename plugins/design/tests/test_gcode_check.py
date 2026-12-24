"""design-gcode-check: one fixture per rule, arc geometry, refused files, output and exit codes."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import gcode_check  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-gcode-check")
BOUNDS = "300,200,-20:10"

GOOD = """(a small part)
G21 ; millimetres
G90 G17 G94 G40 G49 G54
T1
M3 S10000
M8
G4 P2
G0 Z5
G0 X10 Y10
G1 Z-1 F100
X20 F300
G2 X30 Y20 I10 J0
G3 X20 Y10 R10
G0 Z5
M9
M5
M30
"""

# The first body line of program() is line 4.
HEAD = "G21 G90 G17\nM3 S1000 F100\nG0 X50 Y50 Z0\n"
TAIL = "M5\nM30\n"


def program(*body):
    return HEAD + "".join(line + "\n" for line in body) + TAIL


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = tmp.name

    def write(self, content, name="part.nc"):
        path = os.path.join(self.dir, name)
        with open(path, "wb") as fh:
            fh.write(content if isinstance(content, bytes) else content.encode("utf-8"))
        return path

    def findings(self, content, bounds=BOUNDS):
        return gcode_check.check(gcode_check.read_file(self.write(content)), gcode_check.parse_bounds(bounds))

    def assertClean(self, content, bounds=BOUNDS):
        self.assertEqual(self.findings(content, bounds), [])

    def assertFlag(self, content, line, part, bounds=BOUNDS):
        """A finding on `line` (0: the whole file) whose reason holds `part`."""
        found = self.findings(content, bounds)
        self.assertTrue(any(n == line and part in reason for n, reason in found),
                        "no '%s' on line %d in %r" % (part, line, found))

    def assertOnly(self, content, expected, bounds=BOUNDS):
        """Exactly these (line, part of the reason) findings."""
        found = self.findings(content, bounds)
        self.assertEqual([n for n, _ in found], [n for n, _ in expected], found)
        for (_, reason), (_, part) in zip(found, expected):
            self.assertIn(part, reason)

    def run_bin(self, *args):
        p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True, cwd=self.dir)
        return p.returncode, p.stdout, p.stderr


class CleanTest(Base):
    def test_a_complete_program_passes(self):
        self.assertClean(GOOD)

    def test_the_base_program_passes(self):
        self.assertClean(program())

    def test_lower_case_spaces_leading_zeros_and_crlf(self):
        self.assertClean("g 2 1 g90\r\nm03 s1000\r\ng01 x 1 0 . 5 f100\r\nm05\r\nm30\r\n")

    def test_inch_program(self):
        self.assertClean("G20 G90\nM3 S1000\nG1 X11 Y7 Z-0.7 F10\nM5\nM2\n")

    def test_line_numbers_and_coolant_are_optional(self):
        self.assertClean("N10 G21 G90\nN20 M3 S500\nN30 G1 X1 F10\nN40 M5\nN50 M2\n")

    def test_rapids_need_no_spindle_or_feed(self):
        self.assertClean("G21 G90\nG0 X1 Y1 Z1\nM30\n")

    def test_comments_and_blank_lines_after_the_end(self):
        self.assertClean(program() + "\n(done)\n; really\n\n")

    def test_control_modes_that_change_nothing(self):
        self.assertClean(program("G61 G91.1 G94 G40", "G80", "G0 X1"))


class RequiredLinesTest(Base):
    def test_units_never_set(self):
        text = "G90\nM3 S100\nG1 X1 F10\nM5\nM30\n"
        self.assertFlag(text, 0, "units are never set")
        self.assertFlag(text, 3, "before the file sets units")

    def test_a_value_before_the_units(self):
        self.assertOnly("G90\nF100\nG21\nM30\n", [(2, "before the file sets units")])

    def test_distance_mode_never_set(self):
        text = "G21\nG0 X1\nM30\n"
        self.assertFlag(text, 2, "G90 or G91")
        self.assertFlag(text, 0, "never set (G90 or G91)")

    def test_distance_mode_set_too_late(self):
        self.assertOnly("G21\nG0 X1\nG90\nM30\n", [(2, "G90 or G91")])

    def test_an_empty_file(self):
        self.assertOnly("", [(0, "units"), (0, "G90 or G91"), (0, "program end")])

    def test_motion_mode_never_set(self):
        self.assertFlag("G21 G90\nX10\nM30\n", 2, "no motion mode")

    def test_no_program_end(self):
        self.assertOnly("G21 G90\nG0 X1\n", [(0, "no program end")])

    def test_no_end_with_spindle_and_coolant_running(self):
        self.assertOnly("G21 G90\nM3 S10\nM8\n",
                        [(0, "no program end"), (0, "spindle is never stopped"), (0, "coolant is never stopped")])

    def test_code_after_the_end(self):
        self.assertOnly(program() + "G0 X1\n", [(6, "after the program end")])
        self.assertOnly(program() + "M30\n", [(6, "after the program end")])


class FeedAndSpindleTest(Base):
    def test_no_feed(self):
        self.assertOnly("G21 G90\nM3 S10\nG1 X1\nM5\nM30\n", [(3, "feed rate")])

    def test_feed_zero(self):
        self.assertFlag(program("F0", "G1 X1"), 5, "feed rate")

    def test_bare_g1_needs_a_feed_as_in_grbl(self):
        self.assertOnly("G21 G90\nG1\nM30\n", [(2, "feed rate")])

    def test_feed_on_the_same_line_counts(self):
        self.assertClean("G21 G90\nM3 S10\nG1 X1 F10\nM5\nM30\n")

    def test_spindle_never_started(self):
        self.assertOnly("G21 G90\nG1 X1 S10 F10\nM30\n", [(2, "spindle off")])

    def test_spindle_stopped_before_the_cut_on_the_same_line(self):
        self.assertFlag(program("M5 G1 X1"), 4, "spindle off")

    def test_spindle_speed_never_set(self):
        self.assertOnly("G21 G90\nM3\nG1 X1 F10\nM5\nM30\n", [(3, "spindle speed")])

    def test_spindle_speed_zero(self):
        self.assertOnly(program("S0", "G1 X1"), [(5, "spindle speed")])

    def test_spindle_not_stopped(self):
        self.assertOnly("G21 G90\nM3 S10\nM30\n", [(3, "without a spindle stop")])
        self.assertOnly("G21 G90\nM4 S10\nM2\n", [(3, "without a spindle stop")])

    def test_spindle_stop_on_the_end_line_counts(self):
        self.assertClean("G21 G90\nM3 S10\nM5 M30\n")

    def test_coolant_not_stopped(self):
        self.assertOnly("G21 G90\nM8\nM30\n", [(3, "without a coolant stop")])

    def test_pause_with_the_spindle_running(self):
        self.assertOnly(program("M0"), [(4, "pause (M0)")])
        self.assertClean(program("M5", "M0"))

    def test_spindle_reversal_without_a_stop(self):
        self.assertOnly(program("M4"), [(4, "reverses")])
        self.assertClean(program("M3", "M5", "M4"))


class BoundsTest(Base):
    def test_each_axis_on_both_sides(self):
        for word, axis in (("X300.001", "X"), ("X-0.001", "X"), ("Y200.001", "Y"), ("Y-0.001", "Y"),
                           ("Z10.001", "Z"), ("Z-20.001", "Z")):
            with self.subTest(word=word):
                self.assertOnly(program("G0 " + word), [(4, "%s reaches" % axis)])

    def test_the_limits_themselves_are_inside(self):
        self.assertClean(program("G0 X300 Y200 Z10", "G0 X0 Y0 Z-20"))

    def test_cutting_and_modal_moves_are_checked(self):
        self.assertFlag(program("G1 X301"), 4, "X reaches 301")
        self.assertFlag(program("G1 X1", "X302"), 5, "X reaches 302")

    def test_the_message_names_the_range(self):
        self.assertFlag(program("G0 Z-25"), 4, "Z reaches -25 mm, allowed -20 to 10")

    def test_a_later_move_while_still_outside_is_flagged(self):
        self.assertOnly(program("G0 X301", "G0 Y1"), [(4, "X reaches"), (5, "X reaches")])

    def test_inches_are_converted(self):
        self.assertClean("G20 G90\nG0 X11.8\nM30\n")
        self.assertOnly("G20 G90\nG0 X11.82\nM30\n", [(2, "X reaches 300.228")])

    def test_units_on_the_move_line_apply_to_it(self):
        self.assertOnly(program("G20 G0 X12"), [(4, "X reaches 304.8")])

    def test_a_unit_change_keeps_the_position(self):
        self.assertOnly(program("G20", "G91 G0 X10"), [(5, "X reaches 304")])

    def test_relative_moves_add_up(self):
        self.assertOnly(program("G91", "G0 X100", "X100", "X51"), [(7, "X reaches 301")])

    def test_relative_move_from_an_unknown_position(self):
        self.assertOnly("G21 G91\nG0 X1\nM30\n", [(2, "relative move on X")])
        self.assertOnly("G21 G90\nG0 X1\nG91 Y1\nM30\n", [(3, "relative move on Y")])

    def test_negative_bound_is_from_that_value_to_zero(self):
        self.assertClean("G21 G90\nG0 X-100 Y-5\nM30\n", "-300,-200,-50")
        self.assertFlag("G21 G90\nG0 X1\nM30\n", 2, "X reaches 1", "-300,-200,-50")

    def test_ranges(self):
        self.assertEqual(gcode_check.parse_bounds("-5:5,0.5,-3"),
                         {"X": (-5.0, 5.0), "Y": (0.0, 0.5), "Z": (-3.0, 0.0)})

    def test_bad_bounds(self):
        for text in ("", "1,2", "1,2,3,4", "a,2,3", "1,2,nan", "inf,2,3", "1e3,2,3", "5:1,2,3", "1,2,3:", "1_0,2,3",
                     "99999999,2,3"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                gcode_check.parse_bounds(text)


class ArcTest(Base):
    """From (50, 50) a half turn to (50, 70) about (50, 60) goes through X 40 one way and X 60 the other."""

    NARROW_RIGHT = "55,200,-20:10"  # X 0..55: only an arc through X 60 leaves it
    NARROW_LEFT = "45:300,200,-20:10"  # X 45..300: only an arc through X 40 leaves it

    def test_direction_in_the_xy_plane(self):
        self.assertClean(program("G2 X50 Y70 J10"), self.NARROW_RIGHT)
        self.assertOnly(program("G3 X50 Y70 J10"), [(4, "X reaches 60")], self.NARROW_RIGHT)
        self.assertOnly(program("G2 X50 Y70 J10"), [(4, "X reaches 40")], self.NARROW_LEFT)
        self.assertClean(program("G3 X50 Y70 J10"), self.NARROW_LEFT)

    def test_direction_in_the_zx_plane(self):
        # G18 turns from Z to X: from X50 Z0 to X70 about X60, G2 dips to Z -10 and G3 rises to Z 10
        self.assertOnly(program("G18", "G2 X70 Z0 I10"), [(5, "Z reaches -10")], "300,200,-5:15")
        self.assertClean(program("G18", "G3 X70 Z0 I10"), "300,200,-5:15")
        self.assertOnly(program("G18", "G3 X70 Z0 I10"), [(5, "Z reaches 10")], "300,200,-15:5")
        self.assertClean(program("G18", "G2 X70 Z0 I10"), "300,200,-15:5")

    def test_direction_in_the_yz_plane(self):
        # G19 turns from Y to Z: from Y50 Z0 to Y70 about Y60, G2 rises to Z 10 and G3 dips to Z -10
        self.assertOnly(program("G19", "G2 Y70 Z0 J10"), [(5, "Z reaches 10")], "300,200,-15:5")
        self.assertClean(program("G19", "G3 Y70 Z0 J10"), "300,200,-15:5")
        self.assertOnly(program("G19", "G3 Y70 Z0 J10"), [(5, "Z reaches -10")], "300,200,-5:15")

    def test_every_quarter_of_a_full_circle(self):
        text = program("G2 X50 Y50 I10")  # centre (60, 50), radius 10
        self.assertClean(text, "50:70,40:60,-20:10")
        for bounds, part in (("50:69,40:60,-1:1", "X reaches 70"), ("51:70,40:60,-1:1", "X reaches 50"),
                             ("50:70,40:59,-1:1", "Y reaches 60"), ("50:70,41:60,-1:1", "Y reaches 40")):
            with self.subTest(bounds=bounds):
                self.assertFlag(text, 4, part, bounds)

    def test_an_arc_to_nearly_the_start_is_a_full_circle(self):
        self.assertFlag(program("G3 X50.0001 Y50 I0.00005 J100"), 4, "Y reaches 250")

    def test_a_short_arc_is_not_a_full_circle(self):
        self.assertClean(program("G3 X51 Y50.005 I0 J100"))

    def test_positive_and_negative_r(self):
        # from (50, 50) to (60, 60) with R10: G2 R+ is the short way (centre 60, 50), R- the long way
        self.assertClean(program("G2 X60 Y60 R10"), "45:65,45:65,-1:1")
        self.assertFlag(program("G2 X60 Y60 R-10"), 4, "Y reaches 70", "40:65,45:65,-1:1")
        self.assertFlag(program("G2 X60 Y60 R-10"), 4, "X reaches 40", "45:65,45:75,-1:1")
        self.assertClean(program("G3 X60 Y60 R10"), "45:65,45:65,-1:1")
        self.assertFlag(program("G3 X60 Y60 R-10"), 4, "X reaches 70", "45:65,40:65,-1:1")

    def test_r_in_inches(self):
        self.assertOnly("G20 G90 G17\nM3 S10 F5\nG0 X5 Y5\nG3 X5 Y7 R1\nM5\nM30\n",
                        [(4, "X reaches 152.4")], "140,200,10")

    def test_r_too_small(self):
        self.assertOnly(program("G2 X70 Y50 R9"), [(4, "too small")])
        self.assertOnly(program("G2 X70 Y50 R0"), [(4, "too small")])

    def test_exact_half_circle_by_r(self):
        self.assertClean(program("G2 X70 Y50 R10"))

    def test_r_arc_that_ends_where_it_starts(self):
        self.assertOnly(program("G2 X50 Y50 R10"), [(4, "ends where it starts")])

    def test_end_point_off_the_circle(self):
        self.assertOnly(program("G2 X70 Y50 I10.01"), [(4, "not on the circle")])
        self.assertClean(program("G2 X70 Y50 I10.001"))

    def test_the_larger_radius_is_bounded(self):
        self.assertFlag(program("G3 X50 Y72 J10"), 4, "X reaches 62", "61,200,-1:1")

    def test_no_radius(self):
        self.assertFlag(program("G2 X50 Y50 I0 J0"), 4, "no radius")

    def test_no_offset_in_the_plane(self):
        self.assertOnly(program("G2 X70 K10"), [(4, "K is not used"), (4, "arc without I or J")])

    def test_offset_outside_the_plane(self):
        self.assertOnly(program("G2 X70 Y50 I10 K1"), [(4, "K is not used")])

    def test_no_axis_word_in_the_plane(self):
        self.assertOnly(program("G2 Z1 I10"), [(4, "X or Y word")])

    def test_plane_never_set(self):
        self.assertOnly("G21 G90\nM3 S10 F10\nG0 X1 Y1\nG2 X3 Y1 I1\nM5\nM30\n", [(4, "sets a plane")])

    def test_arc_from_an_unknown_position(self):
        self.assertOnly("G21 G90 G17\nM3 S10 F10\nG0 X1\nG2 X3 Y1 I1\nM5\nM30\n", [(4, "unknown position")])

    def test_helix_end_is_checked(self):
        self.assertOnly(program("G2 X70 Y50 Z-25 I10"), [(4, "Z reaches -25")])

    def test_incremental_arc(self):
        self.assertOnly(program("G91", "G3 X0 Y20 J10"), [(5, "X reaches 60")], self.NARROW_RIGHT)

    def test_modal_arc_without_a_command_word(self):
        self.assertFlag(program("G3 X50 Y70 J10", "X50 Y50 J-10"), 5, "X reaches 40", self.NARROW_LEFT)

    def test_arc_words_that_grbl_rejects(self):
        for line, part in (("G2 I10", "needs an X, Y or Z"), ("G2 X70 R10 I10", "both R and"),
                           ("G2 X70", "without R or I"), ("G1 X70 I10", "only used by G2"),
                           ("G0 X70 R5", "only used by G2"), ("J1", "only used by G2")):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, part)


class UnsupportedTest(Base):
    def test_every_named_word_is_flagged_with_its_reason(self):
        for word, reason in sorted(gcode_check.UNSUPPORTED.items()):
            with self.subTest(word=word):
                self.assertFlag(program(word), 4, "%s is not supported: %s" % (word, reason))

    def test_unsafe_words_are_not_in_the_modelled_table(self):
        for word in ("G10", "G28", "G28.1", "G30", "G30.1", "G38.2", "G38.3", "G38.4", "G38.5", "G43.1", "G53",
                     "G92", "G92.1", "G93", "M1", "M6", "M7"):
            with self.subTest(word=word):
                self.assertOnly(program(word), [(4, word + " is not supported")])

    def test_unknown_g_and_m_words(self):
        for word in ("G5", "G41", "G42", "G43", "G59.1", "G61.1", "G64", "G81", "G90.1", "G92.2", "G98", "G1.001",
                     "G257", "M48", "M56", "M60", "M106"):
            with self.subTest(word=word):
                self.assertFlag(program(word), 4, "unknown or unsupported")

    def test_unknown_letters(self):
        for letter in "ABCDEHLOQUVW":
            with self.subTest(letter=letter):
                self.assertOnly(program("G0 X1 %s1" % letter), [(4, "word %s is not supported" % letter)])

    def test_syntax_that_grbl_does_not_take(self):
        for line, part in (("%", "'%' is not supported"), ("/G0 X1", "block delete"), ("G0 X1 /", "block delete"), ("$H", "'$'"),
                           ("$J=G91 X1 F10", "'$'"), ("G0 X#1", "cannot read"), ("G0 X[1+2]", "cannot read"),
                           ("G0 X1.2.3", "cannot read"), ("G0 X", "cannot read"), ("10", "cannot read"),
                           ("G0 X1=2", "cannot read"), ("G0 X1)", "cannot read"), ("G0 X$", "cannot read"),
                           ("#1=5", "cannot read"), ("O100 SUB", "cannot read"), ("G0 X--1", "cannot read")):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, part)

    def test_exponent_is_not_a_number(self):
        self.assertFlag(program("G0 X1E3"), 4, "word E is not supported")

    def test_two_words_of_one_group(self):
        for line in ("G0 G1 X1", "G20 G21", "G90 G91", "G17 G18", "M3 M5", "M8 M9", "M0 M30", "G54 G55", "G80 G0"):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, "are both")

    def test_repeated_and_negative_words(self):
        self.assertOnly(program("G0 X1 X2"), [(4, "X is repeated")])
        for line, letter in (("F-1", "F"), ("S-1", "S"), ("T-1", "T"), ("N-1", "N"), ("G4 P-1", "P")):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, "%s cannot be negative" % letter)

    def test_tool_and_line_numbers(self):
        for line in ("T256", "T1.5", "N1.5"):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, "not a valid")

    def test_numbers_grbl_would_not_read_as_written(self):
        self.assertFlag(program("G0 X0000000010"), 4, "8 digits")
        self.assertFlag(program("G000000001 X1"), 4, "8 digits")
        self.assertClean(program("G0 X123.456789"))
        self.assertFlag(program("G0 X100000000"), 4, "too large")
        self.assertFlag(program("G0 X" + "9" * 70), 4, "too large")

    def test_signed_command_words(self):
        for line in ("G+1 X1", "G-0 X1", "M-5"):
            with self.subTest(line=line):
                self.assertFlag(program(line), 4, "takes no sign")

    def test_dwell_and_p(self):
        self.assertOnly(program("G4"), [(4, "G4 needs a P")])
        self.assertOnly(program("G0 X1 P1"), [(4, "P is only used")])

    def test_axis_words_after_g80(self):
        self.assertOnly(program("G80", "X1"), [(5, "G80")])

    def test_g49_with_a_move(self):
        self.assertFlag(program("G49 G0 Z1"), 4, "G49 cannot share")
        self.assertFlag(program("G49 Z1"), 4, "G49 cannot share")

    def test_g49_after_the_first_move(self):
        self.assertOnly(program("G49"), [(4, "G49 after the first move")])

    def test_work_coordinate_change_after_the_first_move(self):
        self.assertOnly(program("G54"), [(4, "G54 after the first move")])
        self.assertOnly("G21 G90 G55\nG0 X1\nG54\nM30\n", [(3, "G54 after the first move")])
        self.assertClean("G21 G90 G55\nG0 X1\nG55\nM30\n")
        self.assertClean("G21 G90\nG55 G0 X1\nM30\n")
        self.assertFlag("G21 G90 G54\nG0 X1\nG55\nG91 X1\nM30\n", 4, "relative move on X")


class RejectedLineTest(Base):
    def test_nothing_on_a_flagged_line_is_applied(self):
        self.assertFlag("G21 G90\nM3 S10 Q1\nG1 X1 F10\nM5\nM30\n", 3, "spindle off")
        self.assertFlag("G21 G90\nM3 S10\nM5 Q1\nM30\n", 4, "without a spindle stop")
        self.assertFlag("G21 G90\nM30 Q1\n", 0, "no program end")

    def test_the_position_is_unknown_afterwards(self):
        self.assertOnly(program("G92 X0", "G91 X1"), [(4, "G92"), (5, "relative move on X")])
        self.assertOnly(program("G28", "G2 X1 Y1 I1"), [(4, "G28"), (5, "unknown position")])


class LineTextTest(Base):
    def test_comments_hide_their_text(self):
        self.assertClean(program("(G0 X999)", "; G0 X999", "G0 X1 (Z-99) Y1 ; X999", "(a ; b) G0 X2"))

    def test_code_after_a_comment_is_checked(self):
        self.assertFlag(program("(ok) G0 X999"), 4, "X reaches 999")
        self.assertFlag(program("G0 (ok) X999"), 4, "X reaches 999")

    def test_a_semicolon_comment_does_not_end_at_a_bracket(self):
        self.assertClean(program("; ) G0 X999"))

    def test_nested_and_unclosed_comments(self):
        self.assertFlag(program("(a (b) G0 X999)"), 4, "inside a comment")
        self.assertFlag(program("G0 X1 (open"), 4, "not closed")

    def test_a_carriage_return_ends_a_line(self):
        self.assertFlag(program("(note\rG0 X999"), 5, "X reaches 999")

    def test_other_control_codes_do_not_end_a_line(self):
        self.assertEqual(len(gcode_check.read_file(self.write(b"a\x0bb\x0cc\x1cd\x85e\n"))), 1)

    def test_real_time_characters_even_in_comments(self):
        for char in ("?", "!", "~", "\x18"):
            for line in ("(stop%s)" % char, "G0 X1 ; %s" % char, "G0 X1%s" % char):
                with self.subTest(line=line):
                    self.assertFlag(program(line), 4, "real-time")

    def test_non_ascii_even_in_comments(self):
        self.assertOnly(program("(45° chamfer)"), [(4, "non-ASCII")])
        self.assertFlag(program(b"G0 X1\xa0".decode("latin-1")), 4, "non-ASCII")
        self.assertFlag("﻿" + program(), 1, "non-ASCII")

    def test_control_characters(self):
        for char in ("\x00", "\x08", "\x0c", "\x7f"):
            with self.subTest(char=char):
                self.assertFlag(program("G0 X1" + char), 4, "control character")

    def test_the_limit_is_79_characters_without_spaces_and_comments(self):
        fits = "G0 X1." + "0" * 74  # "G0X1." and 74 zeros
        self.assertClean(program(fits + " " * 40 + "(" + "c" * 60 + ")"))
        self.assertOnly(program(fits + "0"), [(4, "more than 79")])

    def test_a_raw_line_over_the_cap(self):
        self.assertFlag(program("(" + "c" * 300 + ")"), 4, "longer than 256 bytes")


class FileTest(Base):
    def test_exit_codes_and_output(self):
        self.write(GOOD)
        code, out, err = self.run_bin("part.nc", "--bounds", BOUNDS)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out.splitlines()[0], "bounds (mm): X 0 to 300  Y 0 to 200  Z -20 to 10")
        self.assertTrue(out.splitlines()[-1].startswith("PASS: no findings in 17 lines."), out)

    def test_findings_name_the_line_and_exit_1(self):
        self.write(program("G0 X999", "G28"))
        code, out, _ = self.run_bin("part.nc", "--bounds", BOUNDS)
        self.assertEqual(code, 1)
        self.assertIn("line 4: move leaves the bounds: X reaches 999 mm, allowed 0 to 300  [G0 X999]\n", out)
        self.assertIn("line 5: G28 is not supported", out)
        self.assertIn("FAIL: 2 findings, 2 of 7 lines flagged.", out)

    def test_a_file_finding_alone_exits_1(self):
        self.write("G21 G90\n")
        code, out, _ = self.run_bin("part.nc", "--bounds", BOUNDS)
        self.assertEqual(code, 1)
        self.assertIn("file: no program end", out)

    def test_bounds_are_required(self):
        self.write(GOOD)
        code, out, err = self.run_bin("part.nc")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("--bounds", err)

    def test_negative_bounds_as_a_separate_argument(self):
        self.write("G21 G90\nG0 X-1\nM30\n")
        self.assertEqual(self.run_bin("part.nc", "--bounds", "-300,-200,-50")[0], 0)

    def test_bad_bounds_exit_2(self):
        self.write(GOOD)
        code, out, err = self.run_bin("part.nc", "--bounds", "300,200")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1)

    def test_help(self):
        code, out, _ = self.run_bin("--help")
        self.assertEqual(code, 0)
        self.assertIn("--bounds", out)

    def test_file_content_cannot_drive_the_terminal(self):
        self.write(program("G0 X1 (\x1b[2J)", "\x1b]0;x\x07"))
        code, out, _ = self.run_bin("part.nc", "--bounds", BOUNDS)
        self.assertEqual(code, 1)
        self.assertNotIn("\x1b", out)
        self.assertNotIn("\x07", out)

    def refused(self, path, part):
        code, out, err = self.run_bin(path, "--bounds", BOUNDS)
        self.assertEqual((code, out), (2, ""), err)
        self.assertIn(part, err)

    def test_a_symlink_is_refused(self):
        os.symlink(self.write(GOOD), os.path.join(self.dir, "link.nc"))
        self.refused("link.nc", "symlink")

    def test_a_hard_link_is_refused(self):
        os.link(self.write(GOOD), os.path.join(self.dir, "hard.nc"))
        self.refused("hard.nc", "hard link")

    def test_special_and_missing_files_are_refused(self):
        os.mkfifo(os.path.join(self.dir, "pipe.nc"))
        self.refused("pipe.nc", "not a regular file")
        self.refused(".", "design-gcode-check:")
        self.refused("none.nc", "cannot read")

    def test_dot_dot_after_a_linked_folder_reads_the_file_the_system_reads(self):
        os.makedirs(os.path.join(self.dir, "far", "deep"))
        os.symlink(os.path.join(self.dir, "far", "deep"), os.path.join(self.dir, "jump"))
        self.write(GOOD, "part.nc")
        self.write("G28\n", os.path.join("far", "part.nc"))
        code, out, _ = self.run_bin("jump/../part.nc", "--bounds", BOUNDS)
        self.assertEqual(code, 1)
        self.assertIn("G28", out)

    def test_a_huge_file_is_refused(self):
        path = self.write("")
        os.truncate(path, gcode_check.MAX_BYTES + 1)
        self.refused("part.nc", "larger than")

    def test_too_many_lines_are_refused(self):
        with mock.patch.object(gcode_check, "MAX_LINES", 3):
            self.assertEqual(len(gcode_check.read_file(self.write("a\nb\nc\n"))), 3)
            for text in ("a\nb\nc\nd\n", "a\n" * 50):
                with self.assertRaises(gcode_check.Refused):
                    gcode_check.read_file(self.write(text))

    def test_main_returns_the_verdict(self):
        with contextlib.redirect_stdout(io.StringIO()):
            self.assertEqual(gcode_check.main([self.write(GOOD), "--bounds", BOUNDS]), 0)
            self.assertEqual(gcode_check.main([self.write("G28\n"), "--bounds", BOUNDS]), 1)


if __name__ == "__main__":
    unittest.main()
