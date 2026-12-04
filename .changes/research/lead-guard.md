---
type: added
bump: minor
---
Added a PreToolUse hook that denies an Agent or Task call from `research-lead` for anything but `scout-researcher` or `web-researcher`; until now only its prompt said so, because Claude Code ignores a type list on a subagent's Agent tool. Other agents and the main session are not judged, and a hook that cannot run blocks nobody, so the lead is then held by its prompt alone.
