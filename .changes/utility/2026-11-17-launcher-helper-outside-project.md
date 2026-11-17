---
type: fixed
bump: patch
---
`claude-session` ran `relaunch_argv.py` from the plugin root, which sits inside the project in a development checkout, so a sandboxed edit to it ran in the user's terminal at the next restart. `install-wrapper` now copies the helper and `pyrun` to `~/.local/share/claude-utility/`, the launcher prefers that copy and refuses any helper inside the current project, and it calls its own tools from `/usr/bin` and `/bin` first.
