---
type: fixed
bump: patch
---
`wf-gate` run in a linked worktree now puts that worktree's own `plugins/*/bin` folders first on the PATH of the commands it runs, so a bare `sm-validate` or `wf-dag` checks the slice's copy instead of main's; a slice that changes a tool was being gated by the old one. Only the child PATH changes: the deny screen and allow-list are untouched, nothing is added when `--cwd` is the main checkout, and a bin folder or tool that is a link leaving the worktree stops the gate (exit 2, nothing ran).
