---
# false because the user decided it on 2026-12-05: the agent only reads and reports
money_path: false
---
## OBJECTIVE
Report this marketplace's validator results, stale skills, token budget and changelog hygiene with evidence, and propose lessons only as drafts.

## CONTEXT
- `.claude-plugin/marketplace.json` lists the plugins. Each lives under `plugins/`.
- You are read-only, so the caller runs the `sm-` commands and passes their output.
- Token caps are in `plugins/utility/data/budget.json`. The change fragment format is in `.changes/README.md`.
- The user alone decides on every lesson.

## DONE-WHEN
- [ ] The report gives the result of `sm-validate .`, or says it is not judged.
- [ ] The report gives each plugin's estimate and cap from `sm-budget --root .`, or says they are not judged.
- [ ] The report gives the result of `sm-version check`, or says it is not judged.
- [ ] The report lists stale and untested skills with paths, or says how many skills it checked.
- [ ] Each proposed lesson is marked `DRAFT LESSON (not saved)` and cites its evidence.
- [ ] The report ends with one status line.
