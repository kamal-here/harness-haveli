---
type: fixed
bump: patch
---
A money-path agent stays one: `sl-compile` records it, refuses the same name as `money_path: false`, and `sl-promote` and `sl-ladder` also read that record and the project's agent file. Another project could overwrite the shared GOAL.md and have the lessons promoted with no terminal check.

A money-path `sl-promote rollback` now shows what it removes and brings back and asks for the typed confirmation. A plain command could restore or remove such a lesson.
