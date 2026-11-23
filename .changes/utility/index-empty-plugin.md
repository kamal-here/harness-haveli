---
type: fixed
bump: patch
---
`sm-index` writes no empty `## <plugin>` heading for a plugin with no skills or agents, so the `which` index is not stale right after a plugin is added.
