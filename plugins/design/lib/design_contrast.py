"""design-contrast: WCAG 2.x contrast ratio of two colours (stdlib only, Python 3.9).

Purpose: check a text and background colour pair against the WCAG AA and AAA thresholds without a browser
or a web service. Changes nothing.

Contract:
  design-contrast FG BG
    FG and BG are `rrggbb`, `#rrggbb`, `rgb` or `#rgb` (any letter case). Prints one line:
      21.00:1  AA normal pass  AA large pass  AAA normal pass  AAA large pass
    Thresholds: AA normal 4.5, AA large 3, AAA normal 7, AAA large 4.5. A verdict uses the unrounded ratio;
    the printed ratio is cut to two decimals, not rounded, so a failing ratio never reads as the threshold.
Exit codes: 0 AA normal passes, 1 AA normal fails, 2 bad input or usage (one line on stderr).

adapted-from: none (original implementation of the WCAG 2.x relative luminance formula)
"""
from __future__ import annotations

import argparse
import re
import sys
from decimal import ROUND_DOWN, Decimal

LEVELS = (("AA normal", 4.5), ("AA large", 3.0), ("AAA normal", 7.0), ("AAA large", 4.5))
_HEX = re.compile(r"#?([0-9a-fA-F]{3}|[0-9a-fA-F]{6})")


def parse_colour(text):
    """(r, g, b) in 0..255; ValueError when `text` is not a hex colour."""
    m = _HEX.fullmatch(text)
    if not m:
        raise ValueError("not a hex colour: %r (use rrggbb, #rrggbb or rgb)" % text)
    digits = m.group(1)
    if len(digits) == 3:
        digits = "".join(c * 2 for c in digits)
    return tuple(int(digits[i:i + 2], 16) for i in (0, 2, 4))


def _linear(channel):
    c = channel / 255.0
    return c / 12.92 if c <= 0.04045 else ((c + 0.055) / 1.055) ** 2.4


def luminance(rgb):
    r, g, b = (_linear(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def contrast_ratio(first, second):
    low, high = sorted((luminance(first), luminance(second)))
    return (high + 0.05) / (low + 0.05)


def format_ratio(ratio):
    # Decimal(float) is exact, so the cut agrees with the `ratio >= threshold` verdicts.
    return str(Decimal(ratio).quantize(Decimal("0.01"), rounding=ROUND_DOWN))


def report(ratio):
    verdicts = ["%s %s" % (name, "pass" if ratio >= need else "fail") for name, need in LEVELS]
    return "  ".join(["%s:1" % format_ratio(ratio)] + verdicts)


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "%s: %s\n" % (self.prog, " ".join(message.split())))


def main(argv=None):
    ap = _Parser(prog="design-contrast", description="WCAG 2.x contrast ratio of two colours.",
                 epilog="Exit codes: 0 AA normal passes, 1 it fails, 2 bad input.")
    ap.add_argument("fg", metavar="FG", help="text colour: rrggbb, #rrggbb or rgb")
    ap.add_argument("bg", metavar="BG", help="background colour, same forms")
    a = ap.parse_args(argv)
    try:
        ratio = contrast_ratio(parse_colour(a.fg), parse_colour(a.bg))
    except ValueError as exc:
        ap.error(str(exc))
    print(report(ratio))
    return 0 if ratio >= LEVELS[0][1] else 1


if __name__ == "__main__":
    sys.exit(main())
