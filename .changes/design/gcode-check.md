---
type: added
bump: minor
---
Added `design-gcode-check FILE --bounds X,Y,Z`: it names every GRBL line that is unsafe, unknown or not modelled, and exits non-zero on a move out of bounds or a missing safety line. No command in the marketplace could check a G-code file before it reaches a machine.
