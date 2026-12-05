---
type: fixed
bump: patch
---
A money-path agent stays one: `sl-compile` records it, refuses the same name as `money_path: false`, and `sl-promote` and `sl-ladder` also read that record and the project's agent file. Another project could overwrite the shared GOAL.md and have the lessons promoted with no terminal check.
