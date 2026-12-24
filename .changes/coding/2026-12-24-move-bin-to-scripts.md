---
type: changed
bump: minor
---
Moved the helpers `code-check`, `code-redfirst` and `pyrun` from `bin/` to `scripts/`, and the skills and the format hook now call them by full path. The Claude desktop app refuses a plugin that has a `bin/` folder, so the marketplace could not be added there (issue #1). Typing `code-check` as a bare command no longer works; run it by path.
