---
type: changed
bump: minor
---
Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.
