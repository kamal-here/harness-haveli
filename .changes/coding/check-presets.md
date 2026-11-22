---
type: added
bump: minor
---
`code-check` runs format, lint and test steps from Python and TS/JS presets (`"preset": "python"` in `.claude/checks.json`), picks the language from a file extension, skips steps whose tool is not installed, and stops any step after a timeout (default 120 s, `--timeout`).
