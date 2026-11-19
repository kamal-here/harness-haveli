---
name: retro
description: Look back at a session, a pull request branch or a week of work, propose small fixes in five buckets for you to pick, and close the finished slices you approve.
disable-model-invocation: true
argument-hint: "session | pr <branch> | week"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Write Edit AskUserQuestion Bash(wf-retro *) Bash(sh *wf-retro *) Bash(wf-dag *) Bash(sh *wf-dag *) Bash(brief-lint *) Bash(util-work *) Bash(util-state add *)
metadata:
  created_by: skill-manager
  created: 2026-11-20
---
# retro

Learn from what happened. The facts come from `wf-retro gather`, never from memory. You write one report, `WORKDIR/<work>/reports/retro-<YYYYMMDD-HHMM>.md`, and change a slice or plan status only after the user approves it. You never edit a skill, a standard, `CLAUDE.md` or any code: a fix is a proposal, written as a short brief the user can hand to a builder. You never copy a prompt or a brief into the report; quote a finding or a commit subject, nothing more.

The tool is `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-retro`. Dates in the report are UTC.

## The five buckets
- check: a failure a script could have caught earlier (a gate item, a test, a lint rule that was missing).
- standard: a rule that would have stopped a repeated review finding or a failed round (one line for `CODING_STANDARDS.md` or a skill).
- nav pointer: something agents searched for that a one-line pointer in `CLAUDE.md` or a README would have found.
- tool economy: a manual step, a slow run or a retried round that a script, a cheaper model or a smaller slice would remove.
- bloat: text, files, flags or slices nobody used that cost context and can be cut.

## Steps
1. Read the argument: `session`, `pr <branch>` or `week`. With none, ask with AskUserQuestion which of the three the user means. A `pr` without a branch: ask for it.
   Done when: you hold one scope (and a branch for `pr`).
2. Run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-retro gather --scope <scope> [--branch <branch>] --json`. On exit 2 show its message and stop.
   Done when: you hold the JSON: `commits`, `slices`, `multi_round`, `gate_fails`, `review_findings`, `blockers`, `notes`.
3. Find the work folder with `util-work path work_plan` (its parent is `<work>`). Read the slice files of the `finished` and `active` slices when a proposal needs them.
   Done when: you hold `<work>` and `<DIR>`, the WORK-PLAN folder (or know there is none).
4. Classify. Walk the evidence and file each point in one bucket: every `repeated` finding (the same comment twice is a `standard` or a `check`), every `gate_fails` and `multi_round` entry (a `check`, a `standard` or `tool economy`), every blocker, and what the commits and slices show about wasted effort. Skip a bucket with no evidence; say "no evidence" for it in the report. Evidence is a slice id, a commit sha or a finding text from the JSON.
   Done when: each proposal has a bucket and a line of evidence.
5. Write each proposal as a short brief: a title, the bucket, then `OBJECTIVE` (one sentence), `CONTEXT` (the evidence and the file to change) and its own `DONE-WHEN` (a command with its expected result, or a file predicate). Keep each under 8 lines. See `${CLAUDE_PLUGIN_ROOT}/references/retro-example.md`.
   Done when: every proposal has an OBJECTIVE, a CONTEXT and a checkable DONE-WHEN.
6. Choose. Ask with AskUserQuestion, `multiSelect: true`, at most 3 proposals per question (a question allows 4 options) plus the option "None of these". Show each title with its bucket. Continue until every proposal was offered.
   Done when: you hold the list the user kept.
7. Close finished slices. For each entry in `slices.finished` with `closable: true`, ask in the same way (`multiSelect: true`, at most 3 per question plus "None of these") which to close. For each approved slice run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-dag set-status <DIR> <id> closed`. Do nothing for a slice that is not `closable` (a `merge-ready` slice is not merged yet) or that the user did not approve.
   Done when: each approved slice shows `closed` in `wf-dag board <DIR>`.
8. Plan done. Run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-dag board <DIR>`. When every slice is `closed` or `done` and the user approved closing the last one now, ask once whether to mark the plan done. If yes, set `status: done` in the frontmatter of `<DIR>/plan.md` (add the line when it is missing) and run `util-state add --kind done "retro: plan <work> marked done"`. Otherwise leave the plan as it is.
   Done when: the plan is marked done, or at least one slice is still open, or the user said no.
9. Write the report with Write to `<work>/reports/retro-<YYYYMMDD-HHMM>.md` (UTC time): a brief header (`## OBJECTIVE`, `## CONTEXT`, `## DONE-WHEN`). OBJECTIVE says which scope and range the retro covers. CONTEXT lists the numbers (commits, slices finished, rounds, gate fails, repeated findings, blockers), then the kept proposals, grouped by bucket and written as their short briefs, then the proposals the user dropped as one line each, then the closed slices. DONE-WHEN holds one checkable item per kept proposal, copied from its own DONE-WHEN. Run `brief-lint --kind plan <that file>`; on errors fix the named lines and run it again.
   Done when: `brief-lint` reports 0 errors.
10. Record each kept proposal with `util-state add --kind next "retro: <title> (<bucket>)"`. Tell the user the report path, the proposals kept per bucket, the slices closed, and that the next step is to hand each kept brief to a builder (`/workflow:run` after `/workflow:to-work-plan`). End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

User input: $ARGUMENTS
