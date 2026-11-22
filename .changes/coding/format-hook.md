---
type: added
bump: minor
---
After an Edit, Write or MultiEdit of a `.py` or ts-js file in a project with `.claude/checks.json`, a PostToolUse hook formats that one file with `ruff format` or `prettier`. It uses only tools found on your own PATH: never `npx`, never a binary inside the project (`node_modules/.bin`, `.venv/bin`), and prettier runs with `--no-config --no-plugin-search`. It does nothing without `.claude/checks.json`, for a file outside the project or behind a link that leaves it, or when the tool is not installed, and it never blocks an edit. Use it in projects you trust.
