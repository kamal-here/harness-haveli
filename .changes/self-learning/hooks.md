---
type: added
bump: minor
---
Added SubagentStart and SubagentStop hooks that journal each subagent run and give a compiled agent a note of at most 400 characters on its goal and last outcomes, only when its agent file holds the same OBJECTIVE as its goal. Runs were recorded only when someone called `sl-ledger` by hand.
