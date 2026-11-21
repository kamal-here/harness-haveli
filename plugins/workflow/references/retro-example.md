# Retro: week 2026-11-14 to 2026-11-20

## OBJECTIVE
Record what the week of 2026-11-14T00:00:00Z to 2026-11-21T00:00:00Z showed and which small fixes the user kept, so each kept fix can go to a builder as its own brief.

## CONTEXT
- Numbers from `wf-retro gather --scope week`: 14 commits, 3 slices finished (A1, A3, A5), 2 slices with more than one round (A1: 2, A3: 3), 1 gate fail (A1), 1 finding repeated on 3 slices, 1 open blocker.
- Kept, bucket check. Title: gate item for empty input. Evidence: A1 failed its gate once and the finding "Missing test for the empty-input case" came back on A1, A3 and A4.
  - OBJECTIVE: add an empty-input test to the slice template, so a builder writes it first.
  - CONTEXT: `plugins/workflow/templates/slice.md` has no test line for edge input.
  - DONE-WHEN: `plugins/workflow/templates/slice.md` contains `empty input`.
- Kept, bucket standard. Title: one reviewer comment, one rule. Evidence: the same review comment appeared on 3 slices (A1, A3, A4).
  - OBJECTIVE: add one line to `CODING_STANDARDS.md` that names the repeated comment.
  - CONTEXT: the comment text is in `reports/review/A1-1.md`, `A3-1.md` and `A4-1.md`.
  - DONE-WHEN: `CODING_STANDARDS.md` contains `empty input`.
- Kept, bucket tool economy. Title: skip the fix round for a lint-only failure. Evidence: A3 took 3 rounds, two for a lint failure the builder could run itself.
  - OBJECTIVE: make the build brief tell the builder to run `doc-lint` before it reports.
  - CONTEXT: the build brief is written by `plugins/workflow/lib/wf_run.py`.
  - DONE-WHEN: `python3 -I -m unittest discover -s plugins/workflow/tests` exits 0.
- Dropped by the user: nav pointer (no evidence this week), bloat: remove the `--width` flag.
- Closed after approval: A1, A5. A3 stays `merge-ready` until you merge it.
- Open blocker, not a proposal: A9 blocked, tests hang (util-state, source wf-run).

## DONE-WHEN
- [ ] `plugins/workflow/templates/slice.md` contains `empty input`.
- [ ] `CODING_STANDARDS.md` contains `empty input`.
- [ ] `python3 -I -m unittest discover -s plugins/workflow/tests` exits 0.
- [ ] The final report lists the proposals kept per bucket, the slices closed and one status line.
