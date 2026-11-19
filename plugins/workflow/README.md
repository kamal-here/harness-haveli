# workflow

Plan and ship work in vertical slices. A plan is a folder of slice files with a dependency graph; the plugin checks it, shows the board, and (in later slices of this plugin) grills an idea, writes the plan, runs slices through a gate and a fresh reviewer, and learns from the result. Claude never merges or pushes; you merge.

This slice (W1) ships the skeleton and `wf-dag`. The skills below are placeholders until their slices land.

## wf-dag
`wf-dag` works on a WORK-PLAN folder (`plan.md` plus `slices/NN-slug.md`). The slice format is in `references/slice-format.md`.

```sh
sh plugins/workflow/bin/wf-dag check DIR                  # frontmatter, brief contract, unknown ids, cycles
sh plugins/workflow/bin/wf-dag build DIR                  # write dag.json and the board block of plan.md
sh plugins/workflow/bin/wf-dag board DIR --batches        # one row per slice, with its batch
sh plugins/workflow/bin/wf-dag set-status DIR ID STATUS   # change one status line
sh plugins/workflow/bin/wf-dag next-id DIR --prefix W     # the next free id
```

Batches hold at most 2 unfinished slices, and a slice always lands in a later batch than every slice that blocks it.

## afk
Placeholder: `/workflow:afk` (not built yet).

## glossary
Placeholder: `/workflow:glossary` (not built yet).

## grill
`/workflow:grill [topic] [--max N]` asks you one multiple-choice question at a time about an idea and writes the answers to `WORKDIR/<work>/WORK-PLAN/grill-<YYYYMMDD-HHMM>.md` as a plan brief (OBJECTIVE, a question/answer/why table, DONE-WHEN). It runs on Opus with high effort and only when you type it.

- Each question has 2 to 4 options. The recommended one comes first with a one-line reason.
- `--max N` sets the question limit: default 25, range 5 to 100. Every 10 questions and at the limit you see a summary and choose to continue or stop.
- Each answer is recorded with `util-state add --kind decision --source user`.
- Next step: `/workflow:to-work-plan <grill file>`. A filled example is `references/summary-example.md`.

Try it: in a session with this plugin loaded (`claude --plugin-dir plugins/workflow`), run `/utility:work new demo`, then `/workflow:grill "a tool that prints today's date" --max 5`. Answer five questions and stop. Then check that one `grill-*.md` exists in the WORK-PLAN folder, that `brief-lint --kind plan` on it reports 0 errors, and that `util-state search grill` lists 5 or more user-sourced decisions.

## qa
Placeholder: `/workflow:qa` (not built yet).

## retro
Placeholder: `/workflow:retro` (not built yet).

## run
`/workflow:run gate <slice id or file> [--cwd <worktree>] [--dry-run]` runs a slice's DONE-WHEN items through `wf-gate` and shows `pass`, `fail`, `manual` or `refused` for each. The script computes the verdict, not the agent. The other modes of `/workflow:run` (dispatch, review, sync) are not built yet.

```sh
sh plugins/workflow/bin/wf-gate WORKDIR/<work>/WORK-PLAN/slices/05-x.md --cwd .claude/worktrees/x   # run the checks
sh plugins/workflow/bin/wf-gate WORKDIR/<work>/WORK-PLAN/slices/05-x.md --dry-run                   # list items, run none
```

- Checkable items are a backticked command followed by `exits N`, `passes` or `prints` and a second backticked text, or a backticked path followed by `exists` or `contains`. Anything else is `manual`. See `references/gate-grammar.md`.
- Before anything runs, every command goes through the deny list in `data/gate-deny.json`: git push, merge and rebase, `gh`, `curl`, `ssh`, `sudo`, a nested `claude`, `rm` of absolute paths. It looks inside `sh -c`, `&&` chains and `env` prefixes. The screen refuses a command it cannot read. A refused item runs nothing.
- Then a command-name allow-list in `data/gate-allow.json`: a name that is not listed is refused ("not on the allow-list"). The rule: a check may not write a file that a later check could run. So there are no output redirects (except `/dev/null`), `tee`, `cp`, `touch`, `mkdir` or `rm`, no wrappers such as `env` and `xargs`, no runners such as `make` and `npm`, and no script called by path. `sh` runs only scripts under `bin/` or `scripts/`. `python3` runs `-c` code, `-m unittest` or a `.py` file. Git is read-only. If a check needs more, reword it, put the steps in a script, or leave it manual.
- `--cwd` must be a linked worktree, not the main checkout, unless you pass `--allow-main`.
- 300 seconds per item (`--timeout`), a timeout is a fail. Output is cut at 4 KB and redacted through secretscan. The report goes to `WORKDIR/<work>/reports/gate/<id>.json`.
- Exit codes: 0 all checkable items passed, 1 any `fail` or `refused`, 2 usage or an unsafe `--cwd`, 3 nothing checkable.
- The gate runs commands outside the command guard of `version-control`, so it is a one-way door. Run it yourself or through `/workflow:run`, never from a hook. Not covered: the content of a script the repo carries and the gate calls (`sh bin/tool`, `python3 file.py`); the sandbox and the review cover that.

## to-work-plan
`/workflow:to-work-plan [--small] [<grill file|idea>]` turns a grill file or an idea into `WORKDIR/<work>/WORK-PLAN/{plan.md, slices/NN-slug.md, dag.json}` and shows the board for your approval. It runs on Opus with high effort and only when you type it. Slices are local files; it never opens a GitHub issue. It asks before it overwrites an existing `plan.md`.

- Full lane: `plan.md` holds the brief header, Problem, Solution, Stories, Implementation and Testing decisions, Modules and interfaces (deep modules flagged), Out of scope and the board markers.
- `--small`: the brief header and the board only.

`wf-plan lint DIR` checks the plan after `wf-dag check` passes. Warnings never fail it; the V4 error does.

| Code | Level | Fires when |
|---|---|---|
| V1 | warn | a slice has no item a user can run or see |
| V2 | warn | the first slice in dependency order touches one layer only ("too horizontal") |
| V3 | warn | a slice is over `slice_tokens` (default 100000): its text plus the files under its `paths`, at 4 bytes a token |
| V4 | error | two unfinished slices have overlapping `paths` and no `blocked-by` chain orders them |

```sh
sh plugins/workflow/bin/wf-plan lint DIR                       # exit 0 ok, 1 error, 2 usage
sh plugins/workflow/bin/wf-plan lint DIR --slice-tokens 60000  # or `slice_tokens: 60000` in plan.md frontmatter
```

Try it: in a session with this plugin loaded (`claude --plugin-dir plugins/workflow`), run `/utility:work new demo`, then `/workflow:to-work-plan --small "a tool that prints today's date in three formats"`. Approve the board. Then run `wf-dag check` and `wf-plan lint` on the WORK-PLAN folder (both exit 0) and `util-state search "board approved"` (shows your decision).

## Requirements
Python 3.9 or newer. Nothing else.

## Turn it off
Run `/plugin disable workflow@value-harness`.
