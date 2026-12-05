---
type: changed
bump: minor
---
Up to 4 slices may now run at once instead of 2: `wf-frontier` defaults to 4, `--max` takes 1 to 4, and `/workflow:run` launches up to 4 builders. The cap of 2 left ready slices with separate paths waiting.
