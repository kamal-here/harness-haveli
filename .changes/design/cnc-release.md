---
type: added
bump: minor
---
Added `/design:cnc-release` and `design-cnc-approve`: the skill shows the checker report, the file hash and the user's machine bounds, and the user approves in their own terminal by typing the file's SHA-256, which writes a plain JSON record that fails to match once the file changes. A G-code file had no human gate between the checker and a machine.
