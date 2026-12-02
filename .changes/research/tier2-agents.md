---
type: added
bump: minor
---
Added the `research-lead` (opus, 3 to 6 questions, one follow-up round through the scout and web researchers) and `report-writer` (sonnet, synthesis only, every claim carries a cited id) agents. Their limits are instructions to the agent, not an enforced limit: Claude Code ignores a type list on a subagent's Agent tool, so only the prompt keeps `research-lead` to the two researchers.
