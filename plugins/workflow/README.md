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
`/workflow:glossary [scan|update|check]` builds and keeps `GLOSSARY.md` at the repo root, a table of the terms your project uses. The file is committed with the project. It runs on Sonnet with medium effort and only when you type it. It never renames code; a suggested name is only a row in the table.

- `scan` offers the most used words in a multi-select and drafts a meaning for each from the code. It writes the file after you confirm. `update` adds terms that are not in the file yet and changes no other row. `check` runs `wf-glossary check`.
- Table header: `| Term | Meaning | Use in code as | Avoid |`. `/workflow:grill` reads this file and challenges a term that clashes with it.

```sh
sh plugins/workflow/bin/wf-glossary scan [--root R] [--limit 60] [--json]   # candidates, counts, top 3 files each
sh plugins/workflow/bin/wf-glossary check GLOSSARY.md                       # exit 0 ok, 1 errors, 2 usage
```

- A candidate is a lowercase word of 3 or more letters taken from the parts of CamelCase and snake_case identifiers (non-markdown files), markdown headings, and the `name:` line of frontmatter. It needs 2 or more occurrences. Words in `data/glossary-stop.txt` never appear; add a line there to silence a word.
- The scan skips `.git`, `dump`, `WORKDIR`, `node_modules`, `_vendor` and `__pycache__`, symlinks, binaries, files that are not UTF-8, and files over 1 MB. The output is sorted, with no timestamps, so the same tree gives the same bytes.
- `check` fails on a missing or different header, a row without 4 columns, an empty Term or Meaning, and a duplicate Term (case-insensitive).

Try it: run `/workflow:glossary scan`, pick 2 terms, confirm the table. Then `sh plugins/workflow/bin/wf-glossary check GLOSSARY.md` prints `ok`.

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
`/workflow:run [<work>] [--dry-run]` dispatches the ready slices of a plan, gates and reviews them, walks the fix ladder and prints the merge commands. `/workflow:run sync [<work>]` marks merged slices `done`. `/workflow:run gate <slice id or file> [--cwd <worktree>] [--dry-run]` runs one slice's DONE-WHEN items through `wf-gate` and shows `pass`, `fail`, `manual` or `refused` for each. Scripts decide: `wf-frontier` picks, `wf-gate` judges, `wf-run` says what comes next. The agent launches builders and reviewers and relays the output. You merge.

The run loop, per slice: `wf-run start` (status `in-progress`), a worktree, a launch brief, a builder at the slice's tier, `wf-gate`, a fresh `reviewer` in fix mode (Opus when the slice has `door: one-way`), `wf-gate` again, status `merge-ready`, then a `vc-prbody` message and the exact `git merge --no-ff -F <file> <branch>`. At most 2 slices run at once. A `type: HITL` slice is listed, never dispatched. After you merge, `/workflow:run sync` sets `done` for each merged slice and nothing else.

```sh
sh plugins/workflow/bin/wf-frontier DIR [--max 2] [--json]   # who may start now, and why the rest wait
sh plugins/workflow/bin/wf-run start DIR ID                  # in-progress + run record + the worktree command
sh plugins/workflow/bin/wf-run brief DIR ID --role build     # the launch brief (or --role review)
sh plugins/workflow/bin/wf-run adopt DIR ID --worktree PATH # record where the isolated builder works (checks the branch name)
sh plugins/workflow/bin/wf-run next DIR ID --gate fail       # one action: review, merge-ready, dispatch-same|fresh, blocked
sh plugins/workflow/bin/wf-run sync DIR                      # merge-ready -> done when `git branch --merged main` lists the branch
```

- A slice may start when it is `ready` and `AFK` and a slot is free. Every blocker must be `done` or `closed`, or `merge-ready`: the slice then stacks, and its base is that blocker's branch. Its `paths` must overlap no slice in `in-progress` or `review`, and none picked in the same run. The slice that unblocks the longest chain goes first. The `model:` line names the tier (`builder / sonnet-medium` is `builder`; none means builder).
- Names: branch `<type>/<prefix>/<slug>` (`bug` is `fix`, `infra` is `chore`, `refactor` is `refactor`, else `feat`), worktree `.claude/worktrees/<slug>`, slug from the file name. Set `branch_prefix: <user>/<area>` in `plan.md` frontmatter, or pass `--branch-prefix`; a slice may carry its own `branch:` line. Names are checked: letters, digits, `.`, `_`, `-`, `/` only.
- Fix ladder, from `data/ladder.json`: a failed gate, a failed review, or a gate that fails after the review ends a round. Round 2 is the same agent with the failure text. Round 3 is a fresh agent one tier up (`mechanic` and `test-writer` to `builder`, `builder` to `specialist`, `specialist` and `money-path-builder` to `debugger`). Round 4 is `blocked`: the status becomes `blocked` and `wf-run next` prints a `util-state add --kind blocker` command. A `debugger` slice is blocked at round 3, since nothing is above it.
- The run record `reports/run/<id>.json` keeps the tier, branch, base and one event per verdict, so a retro can see which slices took more than one round. `wf-run next --dry-run` writes nothing.
- The launch brief names the worktree and branch, says "commit here, never merge", holds the `wf-gate` command as its first DONE-WHEN item and passes `brief-lint --kind agent`. The slice file stays the source: the brief points at it. See `references/launch-brief-example.md`.
- `wf-run sync` marks a slice `done` only when its branch is in `git branch --merged main` and its status is `merge-ready`. Run it before you delete a merged branch. A squash merge does not count as merged to git; set `done` yourself with `wf-dag set-status`.
- Worktrees: a sandboxed session cannot commit in a worktree it did not create, so the skill launches each builder with Agent `isolation: "worktree"`. The build brief (`wf-run brief --isolated`) has the builder run `git branch -m <slice branch>` first (a stacked slice then runs `git merge --ff-only <blocker branch>`; if that is refused, merge the blocker first) and start its report with `worktree: <pwd>`. `wf-run adopt DIR ID --worktree PATH` checks the branch name and records that path; the gate, the fix rounds and the reviewer use it. The `create:` line of `wf-run start` is for you to run in your own terminal when you work outside the sandbox and want a named worktree.

### gate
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
