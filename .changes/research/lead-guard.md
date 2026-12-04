---
type: added
bump: minor
---
Added a PreToolUse hook that denies an Agent or Task call from `research-lead` for anything but `research:scout-researcher` or `research:web-researcher` (the unqualified names are denied, since a user or project agent could carry them and have more tools); until now only its prompt said so, because Claude Code ignores a type list on a subagent's Agent tool. It also denies a launch from `research-lead` that sends any input other than `subagent_type`, `description`, `prompt` and `run_in_background` (so `model`, `effort`, `name`, `isolation` and unknown fields are refused), so a researcher cannot be run on a costlier model than its agent file gives. Other agents and the main session are not judged, and a hook that cannot run blocks nobody, so the lead is then held by its prompt alone.
