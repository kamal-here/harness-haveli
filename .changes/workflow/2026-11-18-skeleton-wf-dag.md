---
type: added
bump: minor
---
Added the workflow plugin skeleton and `wf-dag`: it checks a WORK-PLAN folder (frontmatter, brief contract, unknown ids, cycles), writes a byte-stable `dag.json`, prints the slice board with batches, sets one slice status and gives the next free id.
