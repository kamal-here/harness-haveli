"""design-contrast: ratio, the four WCAG verdicts, shorthand input, bad input and exit codes."""
import os
import subprocess
import sys
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_contrast  # noqa: E402

BIN = os.path.join(PLUGIN, "scripts", "design-contrast")


def run(*args):
    p = subprocess.run(["sh", BIN] + list(args), capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def line(ratio, aa_normal, aa_large, aaa_normal, aaa_large):
    return "%s:1  AA normal %s  AA large %s  AAA normal %s  AAA large %s\n" % (
        ratio, aa_normal, aa_large, aaa_normal, aaa_large)


class OutputTest(unittest.TestCase):
    def check(self, fg, bg, code, expected):
        self.assertEqual(run(fg, bg), (code, expected, ""))

    def test_black_on_white(self):
        self.check("000000", "ffffff", 0, line("21.00", "pass", "pass", "pass", "pass"))

    def test_order_does_not_matter(self):
        self.check("ffffff", "000000", 0, line("21.00", "pass", "pass", "pass", "pass"))

    def test_identical_colours(self):
        self.check("336699", "336699", 1, line("1.00", "fail", "fail", "fail", "fail"))

    def test_mid_pair_passes_aa(self):
        self.check("767676", "ffffff", 0, line("4.54", "pass", "pass", "fail", "pass"))

    def test_mid_pair_just_below_aa_normal(self):
        self.check("777777", "ffffff", 1, line("4.47", "fail", "pass", "fail", "fail"))

    def test_hash_shorthand_and_upper_case(self):
        full = line("21.00", "pass", "pass", "pass", "pass")
        self.check("#000000", "#FFFFFF", 0, full)
        self.check("000", "fff", 0, full)
        self.check("#000", "#FfF", 0, full)

    def test_shorthand_doubles_each_digit(self):
        self.assertEqual(design_contrast.parse_colour("#1a9"), (0x11, 0xAA, 0x99))


class PrimariesTest(unittest.TestCase):
    """Each channel has its own luminance weight, so each primary pins one."""

    def test_red_on_white_passes_large_text_at_aa_only(self):
        self.assertEqual(run("ff0000", "ffffff"), (1, line("3.99", "fail", "pass", "fail", "fail"), ""))

    def test_green_on_white_fails_everything(self):
        self.assertEqual(run("00ff00", "ffffff"), (1, line("1.37", "fail", "fail", "fail", "fail"), ""))

    def test_blue_on_white_passes_everything(self):
        self.assertEqual(run("0000ff", "ffffff"), (0, line("8.59", "pass", "pass", "pass", "pass"), ""))


class ThresholdTest(unittest.TestCase):
    """Pairs within 0.000003 of a threshold, on both sides of it."""

    def check(self, fg, bg, code, expected):
        self.assertEqual(run(fg, bg), (code, expected, ""))

    def test_just_below_3(self):
        self.check("190102", "1c5f98", 1, line("2.99", "fail", "fail", "fail", "fail"))

    def test_just_above_3(self):
        self.check("0f555d", "fe45f9", 1, line("3.00", "fail", "pass", "fail", "fail"))

    def test_just_below_4_5(self):
        self.check("060201", "2671e5", 1, line("4.49", "fail", "pass", "fail", "fail"))

    def test_just_above_4_5(self):
        self.check("773078", "a0cc20", 0, line("4.50", "pass", "pass", "fail", "pass"))

    def test_just_below_7(self):
        self.check("05102b", "6aae58", 0, line("6.99", "pass", "pass", "fail", "pass"))

    def test_just_above_7(self):
        self.check("454202", "44e8ff", 0, line("7.00", "pass", "pass", "pass", "pass"))


class RatioTest(unittest.TestCase):
    def test_ratio_is_cut_not_rounded(self):
        self.assertEqual(design_contrast.format_ratio(4.4999), "4.49")
        self.assertEqual(design_contrast.format_ratio(4.5), "4.50")


class BadInputTest(unittest.TestCase):
    def check_bad(self, *args):
        code, out, err = run(*args)
        self.assertEqual((code, out), (2, ""), args)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("design-contrast: "), err)

    def test_bad_hex(self):
        for bad in ("zzzzzz", "ffff", "fffffff", "", "#", "##fff", "0x0000", "ffffff\n", "ff\nff", "-fff"):
            self.check_bad(bad, "ffffff")
            self.check_bad("ffffff", bad)

    def test_wrong_argument_count(self):
        self.check_bad()
        self.check_bad("000000")
        self.check_bad("000000", "ffffff", "ffffff")

    def test_unknown_argument_with_a_newline_stays_one_line(self):
        self.check_bad("000000", "ffffff", "a\nb")

    def test_help_exits_zero(self):
        code, out, err = run("--help")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("design-contrast", out)


if __name__ == "__main__":
    unittest.main()
