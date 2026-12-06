---
type: added
bump: minor
---
Added `/design:cam`: it asks for the tool, feed and depth settings, shows them for approval, writes a FreeCAD headless CAM script that records them in the G-code header, and runs the G-code through `design-gcode-check` with the user's machine bounds. The plugin had no way to go from a STEP file to G-code.
