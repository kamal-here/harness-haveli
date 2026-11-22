---
type: added
bump: minor
---
After an Edit, Write or MultiEdit of a `.py` or ts-js file in a project with `.claude/checks.json`, a PostToolUse hook formats that one file with `ruff format` or `prettier`. It uses only tools found on your own PATH: never `npx`, never a binary inside the project (`node_modules/.bin`, `.venv/bin`), prettier runs with `--no-config --no-plugin-search`, and ruff with `--no-cache`. The formatter gets a cleaned environment: its PATH holds only your entries outside the project, so a `node` planted in the project is never used, and variables such as `NODE_OPTIONS`, `NODE_PATH` and `PYTHONPATH` are dropped. It does nothing without `.claude/checks.json`, for a file outside the project or behind a link that leaves it, or when the tool is not installed, and it never blocks an edit. Use it in projects you trust.
