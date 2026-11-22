---
type: added
bump: minor
---
After an Edit, Write or MultiEdit of a `.py` or ts-js file in a project with `.claude/checks.json`, a PostToolUse hook formats that one file with the preset's format command. It does nothing without `.claude/checks.json`, for a file outside the project or behind a link that leaves it, or when the tool is not installed, and it never blocks an edit. It runs only the formatters the project configured, so use it in projects you trust.
