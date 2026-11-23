---
type: fixed
bump: patch
---
`wf-gate` run in a linked worktree now runs that worktree's own copy of each bare repo tool (`sm-validate`, `doc-lint`, `brief-lint` and the other `bare` entries of the allow-list) instead of main's; a slice that changes a tool was being gated by the old one. The gate links only those names into a private folder (mode 0700, removed when the run ends) and puts only that folder first on the child PATH, so a worktree file named `python3`, `sh` or `git` can never shadow a system tool. The run is refused (exit 2, nothing ran) when a worktree bin folder or tool resolves outside the worktree or is not an executable file, when a file in a worktree bin has the name of a non-bare allow-listed command or a system binary, or when two plugins hold the same bare tool. The deny screen and allow-list are unchanged, and nothing is added when `--cwd` is the main checkout.
