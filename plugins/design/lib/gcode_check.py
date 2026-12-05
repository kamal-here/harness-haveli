"""design-gcode-check: find unsafe or unknown GRBL 1.1 lines in a G-code file (stdlib only, Python 3.9).

Purpose: read a program before it reaches a machine and name every line that is unsafe, unknown or that this
checker cannot model. Reads one file. Never talks to a machine and changes nothing.

Contract:
  design-gcode-check FILE --bounds X,Y,Z
    --bounds is required, in millimetres and in the file's work coordinates. Each of X, Y, Z is `N` (from 0 to N,
    N may be negative) or `LO:HI`. There is no default.
  Output: the bounds as read, one `line N: reason  [source]` per finding, `file: reason` for something the whole
  file lacks, and a last line that starts with PASS or FAIL.
  Exit codes: 0 no finding, 1 findings, 2 bad usage or a refused file (link, not a regular file, over the size or
  line cap).

Rule of doubt: a word, character or number this module does not model is a finding. A line with such a finding is
not applied, and the position is unknown from there on, so later relative moves and arcs are findings too.
State is never assumed from the controller: units, G90 or G91, motion mode, arc plane, feed, spindle speed and
spindle start must each be set by the file before they are used.

Assumptions that no text check can test: the tool starts inside the bounds, the controller is in G94 (feed per
minute, the reset state) with no G92 offset left over, and the work zero, tool length, stored offsets and
controller settings are what the operator intends. Straight moves between two points inside the box stay inside
it, so end points are checked, plus the extremes of every arc.

The word table and the line handling (comments, real-time characters, number reading, arc rules) were checked
against the GRBL v1.1 documentation and parser (github.com/gnea/grbl); no text or code is copied from it.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import math
import os
import re
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

from _vendor import safefs  # noqa: E402

MAX_BYTES = 16 * 1024 * 1024
MAX_LINES = 500000
MAX_RAW_LINE = 256       # bytes of one line, comments included
GRBL_LINE = 79           # characters GRBL keeps after it drops spaces and comments
MAX_VALUE = 1e7          # a larger number is a mistake, and GRBL's own cap for N
TOLERANCE = 1e-6         # mm: floating point noise only, far below any machine step
ARC_TOLERANCE = 0.005    # mm: allowed difference between the start and end radius of an arc
INCH = 25.4
AXES = "XYZ"

# The words this checker models, by modal group. Two words of one group may not share a line.
WORDS = {
    "G0": "motion", "G1": "motion", "G2": "motion", "G3": "motion", "G80": "motion",
    "G4": "dwell",
    "G17": "plane", "G18": "plane", "G19": "plane",
    "G20": "units", "G21": "units",
    "G90": "distance", "G91": "distance",
    "G91.1": "arc distance",
    "G94": "feed mode",
    "G40": "cutter compensation",
    "G49": "tool length",
    "G54": "coordinate system", "G55": "coordinate system", "G56": "coordinate system",
    "G57": "coordinate system", "G58": "coordinate system", "G59": "coordinate system",
    "G61": "path control",
    "M0": "program flow", "M2": "program flow", "M30": "program flow",
    "M3": "spindle", "M4": "spindle", "M5": "spindle",
    "M8": "coolant", "M9": "coolant",
}
# Words with a specific reason. Any other G or M word is reported as unknown.
UNSUPPORTED = {
    "G10": "changes stored work offsets",
    "G28": "moves to a stored position the checker does not know",
    "G28.1": "overwrites a stored position",
    "G30": "moves to a stored position the checker does not know",
    "G30.1": "overwrites a stored position",
    "G38.2": "probing: where the move ends depends on the machine",
    "G38.3": "probing: where the move ends depends on the machine",
    "G38.4": "probing: where the move ends depends on the machine",
    "G38.5": "probing: where the move ends depends on the machine",
    "G43.1": "shifts the tool length offset",
    "G53": "moves in machine coordinates, but the bounds are work coordinates",
    "G92": "shifts the coordinate origin",
    "G92.1": "changes the coordinate origin",
    "G93": "inverse time feed",
    "M1": "GRBL ignores the optional stop, so the machine does not pause",
    "M6": "GRBL has no tool change",
    "M7": "mist coolant is off in a standard GRBL build",
}
VALUE_LETTERS = "FIJKNPRSTXYZ"
NOT_NEGATIVE = "FNPST"
CUTTING = ("G1", "G2", "G3")
MOVING = ("G0",) + CUTTING
# arc plane -> (first axis, second axis); G2 is clockwise and G3 anticlockwise in this order
PLANES = {"G17": ("X", "Y"), "G18": ("Z", "X"), "G19": ("Y", "Z")}
OFFSET_LETTER = {"X": "I", "Y": "J", "Z": "K"}

_NUMBER = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)"
_WORD = re.compile(r"([A-Z])(%s)" % _NUMBER)
_BOUND = re.compile(r"(%s)(?::(%s))?" % (_NUMBER, _NUMBER))
_NEWLINE = re.compile(rb"\r\n|\r|\n")  # GRBL ends a line at CR as well as at LF


class Refused(Exception):
    """The file is not checked: one line on stderr, exit 2."""


def shown(text, limit=60):
    """File content or a path as plain ASCII, so nothing in it can drive the terminal."""
    text = "".join(c if " " <= c <= "~" else "\\x%02x" % ord(c) if ord(c) < 256 else "?" for c in text)
    return text if len(text) <= limit else text[:limit] + "..."


# ---------------------------------------------------------------- input

def parse_bounds(text):
    """{axis: (low, high)} in mm from `X,Y,Z`; ValueError when it is not that."""
    parts = text.split(",")
    if len(parts) != 3:
        raise ValueError("--bounds needs three values X,Y,Z, got %d" % len(parts))
    bounds = {}
    for axis, part in zip(AXES, parts):
        m = _BOUND.fullmatch(part.strip())
        if not m:
            raise ValueError("--bounds %s: use N or LO:HI in millimetres, got '%s'" % (axis, shown(part)))
        first = float(m.group(1))
        low, high = (min(0.0, first), max(0.0, first)) if m.group(2) is None else (first, float(m.group(2)))
        if low > high or max(abs(low), abs(high)) > MAX_VALUE:
            raise ValueError("--bounds %s: '%s' is reversed or too large" % (axis, shown(part)))
        bounds[axis] = (low, high)
    return bounds


def read_file(path):
    """The file's lines as bytes; Refused for a link, a special file or a file over a cap."""
    full = os.path.join(os.getcwd(), path)  # not normalised: `..` after a linked folder must resolve as the OS does
    try:
        if os.lstat(full).st_nlink > 1 and os.path.isfile(full):
            raise Refused("refused %s: it is a hard link" % shown(path, 200))
        data = safefs.read_bytes(os.path.dirname(full), full, MAX_BYTES)
    except safefs.SafeFsError as exc:
        raise Refused("refused %s: %s" % (shown(path, 200), shown(exc.reason, 200)))
    except (OSError, ValueError) as exc:
        raise Refused("cannot read %s: %s" % (shown(path, 200), shown(getattr(exc, "strerror", None) or str(exc), 200)))
    lines = _NEWLINE.split(data, maxsplit=MAX_LINES + 1)
    if lines and not lines[-1]:
        lines.pop()
    if len(lines) > MAX_LINES:
        raise Refused("refused %s: more than %d lines" % (shown(path, 200), MAX_LINES))
    return lines


# ---------------------------------------------------------------- one line of text

def split_comments(text):
    """(code, problems) the way GRBL filters a line: `(` runs to the first `)`, `;` runs to the end."""
    code, problems, comment = [], [], ""
    for char in text:
        if comment == "(":
            if char == ")":
                comment = ""
            elif char == "(":
                problems.append("'(' inside a comment: GRBL ends the comment at the first ')'")
        elif not comment:
            if char in "(;":
                comment = char
            else:
                code.append(char)
    if comment == "(":
        problems.append("comment is not closed with ')'")
    return "".join(code), problems


def character_problems(text):
    """Characters that do something on arrival, wherever they stand, comments included."""
    problems = []
    for char in sorted(set(text)):
        number = ord(char)
        if char in "?!~" or number == 0x18:
            name = "Ctrl-X" if number == 0x18 else "'%s'" % char
            problems.append("%s is a GRBL real-time command, even in a comment" % name)
        elif number > 0x7F:
            reason = "non-ASCII byte: GRBL reads bytes above 0x7F as real-time commands, even in a comment"
            if reason not in problems:
                problems.append(reason)
        elif (number < 0x20 and char != "\t") or number == 0x7F:
            problems.append("control character 0x%02x" % number)
    return problems


def grbl_reads(number):
    """The size of the value GRBL gets: it keeps the first 8 digits of a number, leading zeros included."""
    whole, _, fraction = number.lstrip("+-").partition(".")
    kept = (whole + fraction)[:8]
    return int(kept) * 10.0 ** (len(whole) - len(kept))


def canonical(number):
    whole, _, fraction = number.partition(".")
    whole = whole.lstrip("0") or "0"
    fraction = fraction.rstrip("0")
    return whole + "." + fraction if fraction else whole


def parse_words(code):
    """({group: word}, {letter: value}, problems) for the code part of a line, spaces removed, upper case."""
    groups, values, problems = {}, {}, []
    position = 0
    while position < len(code):
        m = _WORD.match(code, position)
        if not m:
            problems.append("cannot read '%s' as a letter and a number" % shown(code[position:], 20))
            break
        position = m.end()
        letter, number = m.groups()
        word = shown(letter + number, 20)
        value = float(number)
        if abs(value) > MAX_VALUE:
            problems.append("%s: the number is too large" % word)
        elif abs(abs(value) - grbl_reads(number)) > 1e-4:
            problems.append("%s: GRBL keeps only 8 digits and would read a different number" % word)
        elif letter in "GM":
            if number[0] in "+-":
                problems.append("%s: a G or M word takes no sign" % word)
                continue
            name = letter + canonical(number)
            group = WORDS.get(name)
            if group is None:
                reason = UNSUPPORTED.get(name)
                problems.append("%s is not supported: %s" % (name, reason) if reason
                                else "%s is unknown or unsupported by GRBL" % shown(name, 20))
            elif group in groups:
                problems.append("%s and %s are both %s words" % (groups[group], name, group))
            else:
                groups[group] = name
        elif letter not in VALUE_LETTERS:
            problems.append("word %s is not supported" % letter)
        elif letter in values:
            problems.append("word %s is repeated" % letter)
        else:
            values[letter] = value
            if letter in NOT_NEGATIVE and value < 0:
                problems.append("%s: %s cannot be negative" % (word, letter))
            if letter in "NT" and (value != int(value) or (letter == "T" and value > 255)):
                problems.append("%s: not a valid %s number" % (word, letter))
    return groups, values, problems


# ---------------------------------------------------------------- the machine model

class Checker(object):
    """Feed it the lines in order, then call finish(). findings is [(line number or 0, reason)]."""

    def __init__(self, bounds):
        self.bounds = bounds
        self.findings = []
        self.number = 0
        self.position = dict.fromkeys(AXES)  # mm; None is unknown
        self.units = self.distance = self.motion = self.plane = self.system = None
        self.feed = None
        self.speed = None
        self.spindle = None  # "M3", "M4" or None when off
        self.coolant = False
        self.moved = False
        self.ended = False

    def flag(self, reason):
        self.findings.append((self.number, reason))

    def forget(self):
        self.position = dict.fromkeys(AXES)

    def line(self, number, raw):
        self.number = number
        if len(raw) > MAX_RAW_LINE:
            self.flag("line is longer than %d bytes and was not read" % MAX_RAW_LINE)
            self.forget()
            return
        text = raw.decode("latin-1")  # one character per byte
        for reason in character_problems(text):
            self.flag(reason)
        code, problems = split_comments(text)
        for reason in problems:
            self.flag(reason)
        unreadable = bool(problems) or bool(character_problems(code))
        code = code.replace(" ", "").replace("\t", "")
        if not code:
            return  # nothing for GRBL to run; the findings above still fail the file
        if self.ended:
            self.flag("code after the program end (M2 or M30)")
            return
        if code.startswith("$"):
            self.flag("'$' system commands do not belong in a program")
            unreadable = True
        elif "%" in code:
            self.flag("'%' is not supported by GRBL")
            unreadable = True
        elif "/" in code:
            self.flag("block delete '/' is not supported: GRBL drops the '/' and runs the line")
            unreadable = True
        elif len(code) > GRBL_LINE:
            self.flag("more than %d characters without spaces and comments: GRBL rejects the line" % GRBL_LINE)
            unreadable = True
        if unreadable:
            self.forget()
            return
        groups, values, problems = parse_words(code.upper())
        problems = problems or self.word_use(groups, values)
        for reason in problems:
            self.flag(reason)
        if problems:
            self.forget()
        else:
            self.apply(groups, values)

    def word_use(self, groups, values):
        """Reasons GRBL would reject this combination of words, or the checker cannot tell what it does."""
        problems = []
        explicit = groups.get("motion")
        motion = explicit or self.motion
        axes = [a for a in AXES if a in values]
        if axes and motion is None:
            problems.append("move with no motion mode: the file has not set G0, G1, G2 or G3")
        if axes and motion == "G80":
            problems.append("axis words while motion is cancelled (G80)")
        if "tool length" in groups and (explicit in MOVING or axes):
            problems.append("G49 cannot share a line with a move")
        if "dwell" in groups and "P" not in values:
            problems.append("G4 needs a P time in seconds")
        if "dwell" not in groups and "P" in values:
            problems.append("P is only used with G4")
        offsets = [c for c in "IJK" if c in values]
        if motion in ("G2", "G3") and (explicit or axes):
            if not axes:
                problems.append("an arc needs an X, Y or Z word")
            if "R" in values and offsets:
                problems.append("arc with both R and I, J or K")
            if "R" not in values and not offsets:
                problems.append("arc without R or I, J, K")
        elif offsets or "R" in values:
            problems.append("R, I, J and K are only used by G2 and G3 arcs")
        return problems

    def apply(self, groups, values):
        """Apply one accepted line in the order GRBL executes it."""
        self.units = groups.get("units", self.units)
        scale = INCH if self.units == "G20" else 1.0  # positions are kept in mm
        if self.units is None and any(c in values for c in "FXYZIJKR"):
            self.flag("value given before the file sets units (G20 or G21)")
        if "F" in values:
            self.feed = values["F"] if self.units else None
        self.speed = values.get("S", self.speed)
        self.start_stop(groups)
        self.plane = groups.get("plane", self.plane)
        if "tool length" in groups and self.moved:
            self.flag("G49 after the first move changes what Z means")
            self.position["Z"] = None
        system = groups.get("coordinate system")
        if system:
            if self.moved and system != self.system:
                self.flag("%s after the first move: the bounds hold for one work coordinate system" % system)
                self.forget()
            self.system = system
        self.distance = groups.get("distance", self.distance)
        explicit = groups.get("motion")
        self.motion = explicit or self.motion
        axes = {a: values[a] for a in AXES if a in values}
        if self.motion in CUTTING and (explicit or axes) and not self.feed:
            self.flag("cutting move before a feed rate (F above 0) is set")
        if axes and self.motion in MOVING:
            if self.motion in CUTTING:
                if self.spindle is None:
                    self.flag("cutting move with the spindle off (start it with M3 or M4)")
                if not self.speed:
                    self.flag("cutting move without a spindle speed (S above 0)")
            self.move(axes, values, scale)
        self.flow(groups.get("program flow"))

    def start_stop(self, groups):
        spindle = groups.get("spindle")
        if spindle == "M5":
            self.spindle = None
        elif spindle:
            if self.spindle not in (None, spindle):
                self.flag("spindle reverses without a stop (M5) first")
            self.spindle = spindle
        coolant = groups.get("coolant")
        if coolant:
            self.coolant = coolant == "M8"

    def flow(self, word):
        if word == "M0" and self.spindle:
            self.flag("pause (M0) with the spindle still running")
        elif word in ("M2", "M30"):
            self.ended = True
            if self.spindle:
                self.flag("program ends without a spindle stop (M5)")
            if self.coolant:
                self.flag("program ends without a coolant stop (M9)")

    def move(self, axes, values, scale):
        self.moved = True
        if self.distance is None:
            self.flag("move before the file sets absolute or relative mode (G90 or G91)")
        if self.units is None or self.distance is None:  # missing units were flagged with the value
            self.forget()
            return
        target = dict(self.position)
        for axis, value in axes.items():
            if self.distance == "G90":
                target[axis] = value * scale
            elif target[axis] is None:
                self.flag("relative move on %s before an absolute (G90) move set %s" % (axis, axis))
            else:
                target[axis] += value * scale
        reach = {a: [target[a]] if target[a] is not None else [] for a in AXES}
        if self.motion in ("G2", "G3") and not self.arc(axes, values, scale, target, reach):
            self.forget()
            return
        for axis in AXES:
            if not reach[axis]:
                continue
            low, high = self.bounds[axis]
            for value in (min(reach[axis]), max(reach[axis])):
                if value < low - TOLERANCE or value > high + TOLERANCE:
                    self.flag("move leaves the bounds: %s reaches %.10g mm, allowed %.10g to %.10g"
                              % (axis, value, low, high))
                    break
        self.position = target

    def arc(self, axes, values, scale, target, reach):
        """Add the arc's extreme points to `reach`. False (and a finding) when the arc cannot be modelled."""
        if self.plane is None:
            self.flag("arc before the file sets a plane (G17, G18 or G19)")
            return False
        first, second = PLANES[self.plane]
        if first not in axes and second not in axes:
            self.flag("arc without a %s or %s word in the %s plane" % (first, second, self.plane))
            return False
        start = (self.position[first], self.position[second])
        end = (target[first], target[second])
        if None in start or None in end:
            self.flag("arc from an unknown position: set %s and %s with an absolute move first" % (first, second))
            return False
        dx, dy = end[0] - start[0], end[1] - start[1]
        anticlockwise = self.motion == "G3"
        if "R" in values:
            radius = values["R"] * scale
            chord = math.hypot(dx, dy)
            if chord < TOLERANCE:
                self.flag("R arc that ends where it starts")
                return False
            square = 4.0 * radius * radius - dx * dx - dy * dy
            if square < -4e-9 * radius * radius or radius == 0:
                self.flag("arc radius R is too small to reach the end point")
                return False
            if square < 4e-12 * radius * radius:  # a half circle: float noise would move the centre
                square = 0.0
            height = -math.sqrt(square) / chord
            if anticlockwise:
                height = -height
            if radius < 0:  # a negative R asks for the arc over 180 degrees
                height = -height
            offset = (0.5 * (dx - dy * height), 0.5 * (dy + dx * height))
        else:
            letters = (OFFSET_LETTER[first], OFFSET_LETTER[second])
            for letter in "IJK":
                if letter in values and letter not in letters:
                    self.flag("%s is not used in the %s plane" % (letter, self.plane))
            if letters[0] not in values and letters[1] not in values:
                self.flag("arc without %s or %s in the %s plane" % (letters[0], letters[1], self.plane))
                return False
            offset = (values.get(letters[0], 0.0) * scale, values.get(letters[1], 0.0) * scale)
        centre = (start[0] + offset[0], start[1] + offset[1])
        radius_start = math.hypot(offset[0], offset[1])
        radius_end = math.hypot(end[0] - centre[0], end[1] - centre[1])
        if radius_start < TOLERANCE:
            self.flag("arc with no radius")
            return False
        if abs(radius_start - radius_end) > ARC_TOLERANCE:
            self.flag("arc end point is not on the circle: the radius differs by %.4g mm"
                      % abs(radius_start - radius_end))
        radius = max(radius_start, radius_end)
        angle_start = math.atan2(start[1] - centre[1], start[0] - centre[0])
        angle_end = math.atan2(end[1] - centre[1], end[0] - centre[0])
        turn = 2.0 * math.pi
        # the arc as an anticlockwise sweep from `begin`
        begin = angle_start if anticlockwise else angle_end
        sweep = ((angle_end - angle_start) if anticlockwise else (angle_start - angle_end)) % turn
        # GRBL runs a full circle when the end is (to float precision) the start; assume so for any tiny sweep
        if sweep < 1e-5 or sweep * radius < 0.002:
            sweep = turn
        quarters = ((first, 0, 1), (second, 1, 1), (first, 0, -1), (second, 1, -1))
        for quarter, (axis, index, sign) in enumerate(quarters):
            past = (quarter * math.pi / 2.0 - begin) % turn
            if past <= sweep + 1e-6 or past >= turn - 1e-6:
                reach[axis].append(centre[index] + sign * radius)
        return True

    def finish(self):
        """Findings for what the whole file lacks."""
        self.number = 0
        if self.units is None:
            self.flag("units are never set (G20 or G21)")
        if self.distance is None:
            self.flag("absolute or relative mode is never set (G90 or G91)")
        if not self.ended:
            self.flag("no program end (M2 or M30)")
            if self.spindle:
                self.flag("the spindle is never stopped (M5)")
            if self.coolant:
                self.flag("the coolant is never stopped (M9)")


def check(lines, bounds):
    """[(line number or 0 for the whole file, reason)] for the lines of one program."""
    checker = Checker(bounds)
    for number, raw in enumerate(lines, 1):
        checker.line(number, raw)
    checker.finish()
    return checker.findings


# ---------------------------------------------------------------- command line

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "design-gcode-check: %s\n" % shown(" ".join(message.split()), 300))


def main(argv=None):
    ap = _Parser(
        prog="design-gcode-check", allow_abbrev=False,
        description="Find unsafe or unknown GRBL 1.1 lines in a G-code file. Reads the file only.",
        epilog="Example: design-gcode-check part.nc --bounds 300,200,-20:10   (X 0 to 300, Y 0 to 200, Z -20 to 10). "
               "The tool is assumed to start inside the bounds. Exit codes: 0 no finding, 1 findings, "
               "2 bad usage or a refused file. A PASS is a text check, not proof that the job is safe.")
    ap.add_argument("file", metavar="FILE", help="G-code file (not a link; at most %d MiB and %d lines)"
                    % (MAX_BYTES // (1024 * 1024), MAX_LINES))
    ap.add_argument("--bounds", required=True, metavar="X,Y,Z",
                    help="required: allowed travel in mm, work coordinates; each value is N (0 to N) or LO:HI")
    args = list(sys.argv[1:] if argv is None else argv)
    for i in range(len(args) - 1):  # argparse reads `--bounds -300,...` as two options
        if args[i] == "--bounds" and re.match(r"-[0-9.]", args[i + 1]):
            args[i:i + 2] = ["--bounds=" + args[i + 1]]
            break
    a = ap.parse_args(args)
    try:
        bounds = parse_bounds(a.bounds)
        lines = read_file(a.file)
    except (ValueError, Refused) as exc:
        ap.exit(2, "design-gcode-check: %s\n" % exc)
    print("bounds (mm): " + "  ".join("%s %.10g to %.10g" % ((axis,) + bounds[axis]) for axis in AXES))
    findings = check(lines, bounds)
    for number, reason in findings:
        if number:
            source = lines[number - 1][:MAX_RAW_LINE].decode("latin-1").strip()
            print("line %d: %s  [%s]" % (number, reason, shown(source)))
        else:
            print("file: %s" % reason)
    if findings:
        flagged = len({number for number, _ in findings if number})
        print("FAIL: %d findings, %d of %d lines flagged. Do not run this file." % (len(findings), flagged, len(lines)))
        return 1
    print("PASS: no findings in %d lines. A text check only: it does not know the work zero, tool, stock, clamps "
          "or controller settings." % len(lines))
    return 0


if __name__ == "__main__":
    sys.exit(main())
