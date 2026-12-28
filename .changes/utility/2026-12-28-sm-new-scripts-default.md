---
type: fixed
bump: patch
---
`sm-new` now creates `scripts/pyrun`, not `bin/pyrun`, in a plugin that has no helper folder yet, and writes the hook path to match. The Claude desktop app skips a plugin that has a `bin/` folder, so a plugin made with the old default would not have been listed there.
