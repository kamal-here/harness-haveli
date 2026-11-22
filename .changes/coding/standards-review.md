---
type: added
bump: minor
---
New `/coding:standards-review [base branch]` skill, user-invoked: reviews the branch diff tests first, names test lies from `references/test-lies.md`, then checks the code against `CODING_STANDARDS.md` (pointed to, never inlined), validates each finding and drops those under confidence 80, and commits fixes only on a feature branch. The reviewer is never the author; it never merges or pushes. Inspired by anthropics/claude-plugins-official `code-review` and `feature-dev` reviewer (Apache-2.0) and mattpocock/skills `code-review` (MIT); wording is our own and no text is copied, so no `adapted-from:` line and no `NOTICE` row. For the CREDITS rows.
