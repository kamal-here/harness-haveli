---
type: fixed
bump: patch
---
`vc-prbody` now lists at most 30 files in the Files section, then one line naming how many more there are and the `git diff --stat` command that shows them, then git's summary line. A wide branch such as the 11-slice checkpoint produced 874 stat lines and buried the merge message.
