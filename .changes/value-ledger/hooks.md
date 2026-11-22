---
type: added
bump: minor
---
The ledger now updates by itself. Async hooks on Stop and SubagentStop ingest the transcript that just changed, and SessionStart catches up every file in the project folders the ledger already knows (and the new session's own folder), so `vl-report` shows new rows without a manual `vl-ingest`. The hooks only read transcripts under `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`): a path outside it, behind a link, a FIFO or a device is ignored. They write only into `${CLAUDE_PLUGIN_DATA}` (refused when unset, relative, a link or inside the projects folder), take a lock file there so two ingests never write at once (a held lock makes a hook skip, never wait; a lock older than 120 s is taken over), stop reading after about 8 seconds and leave the rest for the next event, never print, and always exit 0. `SL_REVIEW=1` turns them off. A manual `vl-ingest` run does not take the lock yet.
