---
type: added
bump: minor
---
New `/coding:implement <slice file>` skill, user-invoked: reads the slice brief and `CODING_STANDARDS.md` (pointed to, never inlined), builds each behaviour with `/coding:tdd`, runs `code-check`, then `wf-gate` when the workflow plugin is installed, and reports with a status line. Inspired by mattpocock/skills `implement` (MIT); wording is our own. For the CREDITS row.
