## OBJECTIVE
Deliver slice F3 (api-fix) in worktree `.claude/worktrees/api-fix` on branch `fix/demo/tool/api-fix`, so that every checkable DONE-WHEN item of the slice file passes the gate.

## CONTEXT
- The slice file `/work/WORKDIR/demo/WORK-PLAN/slices/03-api-fix.md` holds the full OBJECTIVE, CONTEXT and DONE-WHEN. Read it first.
- The worktree `.claude/worktrees/api-fix` exists on branch `fix/demo/tool/api-fix` (from `feat/demo/tool/api`). The slice builds on the unmerged branch `feat/demo/tool/api`; your branch already holds it. Run every command there. Commit there; never merge, push or switch branch.
- This is round 2: the previous round failed. Read `/work/WORKDIR/demo/reports/gate/F3.json` for what failed and fix it first.

## DONE-WHEN
- [ ] `wf-gate /work/WORKDIR/demo/WORK-PLAN/slices/03-api-fix.md --cwd .claude/worktrees/api-fix` exits 0.
- [ ] `git log --oneline feat/demo/tool/api..HEAD` lists your commits on `fix/demo/tool/api-fix`.
- [ ] Report the evidence for each item and end with a status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

## BOUNDARIES
Edit only these paths: `src/api/**`.

## MODEL
builder / sonnet-medium
