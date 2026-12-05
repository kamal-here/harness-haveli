---
type: added
bump: minor
---
Added a PostToolUse hook that runs the G-code checker after Claude writes a `.nc`, `.gcode`, `.ngc` or `.tap` file and reports the findings without blocking. It reads machine travel bounds only from `~/.config/value-harness/cnc-machine.json` (`{"bounds_mm": {"x": [lo, hi], "y": [lo, hi], "z": [lo, hi]}}`) and says when they were not checked, or when a file is over 2 MiB or 100000 lines and was not checked at all.
