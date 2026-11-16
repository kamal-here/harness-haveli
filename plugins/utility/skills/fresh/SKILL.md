---
name: fresh
description: Start a new session that picks up a handoff written from this one.
disable-model-invocation: true
argument-hint: "[--force] [what the next session should do]"
allowed-tools: Bash(util-handoff *) Bash(util-relaunch *) Bash(util-state *) Bash(util-work *)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# fresh

Hand this work to a clean session. Read the mode from `$ARGUMENTS`: `--force` skips the risk pause; any other words say what the next session should do.

Read `${CLAUDE_PLUGIN_ROOT}/references/writing.md` once if you have not this session.

## Steps
1. Write the handoff as a brief, from the template at `${CLAUDE_PLUGIN_ROOT}/templates/handoff.md`:
   - `## OBJECTIVE`: the next session's goal in one sentence.
   - `## CONTEXT`: pointers (STATE path from `util-work path state`, plan, files in play), the decisions made and why. Point to files; paste nothing.
   - `## DONE-WHEN`: a first state the next session can check with a command, then a report item.
   - `## SUGGESTED SKILLS`: one per line.
   Never put a secret value in it.
   Save it: `util-handoff write --title "<short title>" --from - <<'EOF'` with the brief on the next lines and `EOF` to close. It prints the path. Done when it exits 0. A refusal names the line to fix; fix it and run again.
2. Point the next session at it: `util-handoff pending set <path>`.
   Done when it prints the path.
3. Arm the restart: `util-relaunch arm --mode fresh --data ${CLAUDE_PLUGIN_DATA} --handoff <path> --name "<short title>"`, adding `--force` if the user passed it.
   - The output says `risk: uncommitted changes`: ask the user (multiple choice: restart anyway, commit first, cancel). On "restart anyway" run the command again with `--force`. On "cancel" run `util-relaunch disarm --data ${CLAUDE_PLUGIN_DATA}`.
   - The Stop hook also pauses when background tasks or crons are running; the user answers with `/utility:fresh --force` or waits.
4. Run `util-relaunch status` and tell the user what happens next, in two lines:
   - `wrapper`: this session restarts when this turn ends, and the new one reads the handoff.
   - `background`: a new background session starts and this one stops.
   - `none`: type `/clear`. The new context starts with the line "Handoff waiting: read <path> first". The `claude-session` wrapper makes this automatic; see the README of the utility plugin.
5. End with the handoff path and one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
