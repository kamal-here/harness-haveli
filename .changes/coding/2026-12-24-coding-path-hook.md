---
type: fixed
bump: patch
---
Added the SessionStart hook that puts `scripts/` on the PATH, which the other eight plugins got when their helpers moved out of `bin/`. Until now `code-check` and `code-redfirst` only worked by full path.
