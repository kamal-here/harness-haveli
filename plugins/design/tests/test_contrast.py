"""design-contrast: ratio, the four WCAG verdicts, shorthand input, bad input and exit codes."""
import os
import subprocess
import sys
import unittest

PLUGIN = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import design_contrast  # noqa: E402

BIN = os.path.join(PLUGIN, "bin", "design-contrast")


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


class RatioTest(unittest.TestCase):
    def test_ratio_is_never_shown_rounded_up_to_a_threshold(self):
        self.assertEqual(design_contrast.format_ratio(4.4999), "4.49")
        self.assertEqual(design_contrast.format_ratio(4.5), "4.50")
        self.assertEqual(design_contrast.format_ratio(20.999999999999996), "21.00")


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
