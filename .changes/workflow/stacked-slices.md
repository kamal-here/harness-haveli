---
type: fixed
bump: patch
---
A stacked build brief now tells the builder to merge the blocker's branch with `git merge --no-edit` (and to run `git merge --abort` and stop `BLOCKED` on a conflict, or stop `BLOCKED` when it fails any other way) instead of `git merge --ff-only`, which was refused whenever main had moved after the blocker's branch was cut; `wf-frontier` offers a stacked slice only when the merge-ready blocker's branch exists and prints the reason otherwise; it looks the branch up in the repository above WORKDIR, never in one placed inside it. `wf-run brief` refuses a run record whose branch or base is not a plain branch name.
