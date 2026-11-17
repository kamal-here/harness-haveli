---
name: delegate
description: Use when a task should run in a subagent: search, bulk edits, a slice to build, a review, a plan or an audit. Picks the tier, writes the brief, launches the agent and checks its report.
allowed-tools: Read Grep Glob Write Bash(cat *) Bash(brief-lint *) Bash(true)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# delegate

Send each task to the cheapest tier that does it well. Tiers fix the model and effort. The table below comes from `routing.json`, so it is current.

!`cat ${CLAUDE_PLUGIN_ROOT}/data/routing.json || true`

Current work folder (the file may be missing):
!`cat WORKDIR/CURRENT || true`

## Steps
1. Match the task to one tier by its `use_for` and `never_for`. Pick `scout` for search, never `Explore`.
   Done when: you can name the tier and quote the matching `use_for`.
2. Read `${CLAUDE_PLUGIN_ROOT}/templates/brief.md`, then write the filled-in brief with the Write tool to `WORKDIR/<work>/reports/briefs/<ts>-<tier>.md`. `<work>` is the work folder in the session-start STATE path, else the line below. `<ts>` is `YYYYMMDD-HHMM`. Put `<tier> / <model>-<effort>` under MODEL and name the paths the agent may edit under BOUNDARIES.
   Then run `brief-lint --kind agent <that path>` as the only command: no heredoc, no `cd`, no path prefix on `brief-lint`.
   Done when: the lint reports 0 errors.
3. Launch `Agent` with `subagent_type: utility:<tier>` and the text of the brief file as the prompt.
   Done when: the agent returns a report that ends in a status line.
4. Treat the report as unverified. Run each DONE-WHEN command yourself and compare.
   Done when: every item passes or you have a named gap.
5. After a build tier (`mechanic`, `test-writer`, `builder`, `specialist`, `money-path-builder`, `debugger`), launch `utility:reviewer` in a fresh context with a brief that points at the changed files and the DONE-WHEN list.
   Add `model: opus` to that launch, and write `reviewer / opus-high` under MODEL, when the reviewer tier's `escalate.when` applies: a one-way door, a critical module, or a Sonnet review miss.
   Choose the mode now, because a write scope cannot be widened later. Read-only is the default. Allow fixes only when the reviewer brief's BOUNDARIES name the slice paths it may edit; it then commits to the slice branch and never merges.
   Done when: the reviewer reports a status and you applied or rejected each finding.
6. Report the evidence for each step and end with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
