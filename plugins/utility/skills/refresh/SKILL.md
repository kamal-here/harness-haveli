---
name: refresh
description: Restart this session and resume the same conversation, so new plugins, skills and settings load.
disable-model-invocation: true
argument-hint: "[--force]"
allowed-tools: Bash(util-relaunch *) Bash(util-state *)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# refresh

Restart Claude and resume this same session. Use it after `/reload-plugins` is not enough, or after installing a plugin. `--force` in `$ARGUMENTS` skips the risk pause.

## Steps
1. Record where you are: `util-state add --kind next "<the next action, one sentence>"`.
   Done when it prints an id.
2. Arm the restart: `util-relaunch arm --mode refresh --data ${CLAUDE_PLUGIN_DATA}`, adding `--force` if the user passed it.
   - The output says `risk: uncommitted changes`: ask the user (multiple choice: restart anyway, commit first, cancel). On "restart anyway" run the command again with `--force`. On "cancel" run `util-relaunch disarm --data ${CLAUDE_PLUGIN_DATA}`.
   - The Stop hook also pauses when background tasks or crons are running; the user answers with `/utility:refresh --force` or waits.
3. Run `util-relaunch status` and tell the user what happens next, in two lines:
   - `wrapper`: this session restarts when this turn ends and resumes with the same session id.
   - `background`: this background session respawns when this turn ends.
   - `none`: type `/restart`. The `claude-session` wrapper makes this automatic; see the README of the utility plugin.
4. End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
