---
type: fixed
bump: patch
---
A stacked build brief now tells the builder to merge the blocker's branch with `git merge --no-edit` (and to run `git merge --abort` and stop `BLOCKED` on a conflict) instead of `git merge --ff-only`, which was refused whenever main had moved after the blocker's branch was cut; `wf-frontier` offers a stacked slice only when the merge-ready blocker's branch exists and prints the reason otherwise.
