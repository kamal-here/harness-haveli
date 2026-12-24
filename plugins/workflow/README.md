# workflow

Plan and ship work in vertical slices. A plan is a folder of slice files with a dependency graph. The plugin checks the plan and shows the board. It also grills an idea, writes the plan, runs slices through a gate and a fresh reviewer, and learns from the result. Claude never merges or pushes; you merge.

## wf-dag
`wf-dag` works on a WORK-PLAN folder (`plan.md` plus `slices/NN-slug.md`). The slice format is in `references/slice-format.md`.

```sh
sh plugins/workflow/scripts/wf-dag check DIR                  # frontmatter, brief contract, unknown ids, cycles
sh plugins/workflow/scripts/wf-dag build DIR                  # write dag.json and the board block of plan.md
sh plugins/workflow/scripts/wf-dag board DIR --batches        # one row per slice, with its batch
sh plugins/workflow/scripts/wf-dag set-status DIR ID STATUS   # change one status line
sh plugins/workflow/scripts/wf-dag next-id DIR --prefix W     # the next free id
```

Batches hold at most 2 unfinished slices, and a slice always lands in a later batch than every slice that blocks it.

## afk
`/workflow:afk once [<work>] [--dry-run]` runs one supervised iteration. It picks the next slice an unattended agent may build and builds it in an isolated worktree. It runs the gate, checks that the agent stayed inside the slice's paths, has a fresh reviewer look, and marks the slice `merge-ready`. You merge. `/workflow:afk loop [--max N]` repeats that, unattended, up to N times (default 3, hard cap 10). `status` shows the loops and `stop` ends them (see Loop mode below).

This is a one-way door. An unattended agent has no one to catch a mistake, so the scripts fail closed: when a check cannot run or is unsure, the slice goes `blocked` and nothing is ticked.

```sh
sh plugins/workflow/scripts/wf-afk pick DIR [--json]                  # what may be built unattended, in order, and what is refused and why
sh plugins/workflow/scripts/wf-afk start DIR ID --session SID         # the picked slice only: in-progress, run record, state file
sh plugins/workflow/scripts/wf-afk brief DIR ID [--note PATH]         # the builder's brief (afk rules, `git log -5 --oneline`)
sh plugins/workflow/scripts/wf-afk check DIR ID                       # after every agent returns: path check; a failure blocks the slice
sh plugins/workflow/scripts/wf-afk finish DIR ID --session SID [--message F]   # end the iteration; prints the merge command: checked commit, message inline
sh plugins/workflow/scripts/wf-afk loop DIR --session SID [--max N]   # start a loop (state only; the skill runs the iterations)
sh plugins/workflow/scripts/wf-afk status [--root R]                  # every afk session of the project
sh plugins/workflow/scripts/wf-afk stop [--abandon] [--root R]        # write the STOP file and end every loop (you run --abandon, not the agent)
sh plugins/workflow/scripts/wf-paths check --worktree WT --base BASE --allow 'src/**' [--deny FILE]
```

- `pick` lists a slice under `refused` when its base branch (`main`, or a blocker's branch) does not exist in the repository; `start` refuses it too.
- Pick order: kind `bug`, `infra`, `tracer`, `polish`, `refactor`, then no kind; within a kind the id, numbers counting as numbers (`B2` before `B10`). The frontier rules of `/workflow:run` apply (blockers, running work, cap of 4); refused slices take no slot.
- Refused, with the reasons listed: a `type: HITL` slice, `door: one-way`, and `needs: network` or `needs: secrets` (no Docker runner yet). Also refused: a slice with no `paths` (nothing to check the changes against), a path that leaves the repo, and a path that names a denied place. Anything refused is yours to do.
- Deny list, `data/afk-paths.json`: `.git/** .github/** .claude/settings*.json **/.env* **/*.pem **/*.key **/*secret* **/*broker* **/*payment* **/auth/** plugins/*/hooks/** plugins/version-control/** shared/secretscan.py CODING_STANDARDS.md`. The list also holds these:
  - `.claude/one-way-doors`, `.claude/hooks/**`, `**/guards.json`, `**/hooks.json`, `.mcp.json`, `.gitmodules`.
  - What can start a process outside the sandbox: `**/.claude-plugin/**` (can declare hooks and MCP servers inline), `**/.mcp.json`, `**/.lsp.json` and `plugins/*/scripts/pyrun` (runs every hook; `plugins/*/bin/pyrun` too, for a plugin not moved yet).
  - The afk and gate policy files: `**/afk-paths.json`, `**/gate-allow.json`, `**/gate-deny.json`. A slice on `plugins/workflow/**` is still picked. The path check blocks a change to them.
  - What Claude Code loads as instructions: `.claude/agents/**`, `.claude/skills/**`, `.claude/commands/**`, `.claude/rules/**`, `.claude/output-styles/**`, `.claude/CLAUDE.md`, `CLAUDE.md`, `**/CLAUDE.md` and `**/CLAUDE.local.md` (nested ones too).
  - A repo adds its own in `.claude/one-way-doors`, one glob per line (`#` comments). Nothing there removes a default.
  - `*` stays inside one folder name and `**` crosses folders. Matching ignores case. A glob that matches a folder covers what is below it.
- `wf-paths check` lists every changed path outside the allow globs or inside the deny list. The changed paths come from `git diff --name-only BASE...HEAD`, `git diff --name-only HEAD` (staged and unstaged) and untracked files. Renames count as a deletion plus an addition, so the old path is checked too. An ignored file is checked against the deny list only (a stray `.env` is a finding, `__pycache__` is not). A symlink that leaves the worktree is a finding. So is a symlink in the checked commit.
  - Each changed path is also read from the commit's tree (`git ls-tree -r`, no pathspec).
  - A committed symlink is followed through the other committed links the way the OS does. It must end inside the allow list and outside the deny list.
  - An absolute target, a target leaving the repo, a loop, or more than 40 hops is a finding.
  - A submodule entry (mode 160000) is refused.
  - A target is also a finding when it holds a NUL (the OS link stops there).
  - A target is also a finding when `..` follows a name that is no folder of the checked tree.
  - A target is also a finding when a name folds (case, Unicode form) to another tree entry.
  - A target is also a finding when it ends in a dot or space, looks like an 8.3 short name (`~1`) or holds a format character.
  - Each of these is a name some file system reads as another one.
  - A link replaced by a plain file in the working tree after the commit is still found.
  - Exit 0 clean, 1 violations (each path is named, never its content), 2 the check could not run.
- `wf-paths` runs git with system and global config off, fsmonitor, hooks and external diff disabled, and replace refs and grafts ignored. It refuses a repo whose config defines filter drivers or holds replace refs. A symlink that points at `.git`, a denied path or a path outside the allow list is a finding, and `.git/info/exclude` or `core.excludesFile` cannot hide a file.
- `wf-afk check` runs after the gate and again after the reviewer. `wf-run next --gate pass` on an afk slice refuses unless a passing check came last. The worktree must be on the slice's branch. Branch and base must match the plan. The git config, hooks and info files must match the snapshot taken at `start`. Its allow list is the slice's `paths` as they were at `start`. These block the slice: a slice file that changed during the iteration, a worktree that is not a checkout of the repository, or any error. A block sets the status and the run record and prints a `util-state add --kind blocker` command. `wf-run next` refuses a blocked slice, so it is never ticked.
- State: `WORKDIR/.sessions/afk/<session id>.json` (`mode: once`, then `done` with the result). `WORKDIR`, `.sessions` and `afk` must be real folders. A link anywhere on that path is refused and nothing is written outside `WORKDIR/.sessions`. A state of `mode: loop` is never overwritten. The state sits where the hooks look. The project is the folder above the plan's one `WORKDIR`. It must equal what `workdir.find_root` gives, which maps a linked worktree to its main checkout. `--root` must name that same folder. These are refused: a plan with no or two `WORKDIR` folders, a plan under a worktree's `WORKDIR`, and another `--root`. A session id other than the active loop's cannot start a slice while any loop is active.
- Each iteration's context is the slice file plus `git log -5 --oneline`, and it ends with `util-state add --kind done`.
- Second sources: `start` writes one snapshot (allow list, blocked-by, branch, base, base commit, git config and hooks) into both the run record and the session state. `check` blocks when the two copies disagree or when the plan's branch or base differ. It also blocks when the base branch moved (finish, set the slice `ready`, start again on the new base). It also blocks when the git folder changed. The branch commit is resolved once, before the diff. A branch that moves during the check blocks. A pass records that commit. `wf-run next --gate pass` refuses when the plan's branch (not the record's) moved after it.
- Main checkout: `start` takes a snapshot of what `git status` reports in the main checkout. It holds tracked changes and untracked files, with a content hash of each. It also holds ignored files the deny list names, such as a `.env` that `.gitignore` hides. It holds one entry that covers every `.gitignore` git itself ignores. This is needed since a `*` in a new `.gitignore` hides its whole folder from `git status`. `WORKDIR` and `.claude/worktrees` are left out. `check` compares after every agent returns, and any difference blocks the slice. It starts only when the main checkout has at most 100 changed paths, so commit or stash first. A change you make there yourself during an iteration blocks the slice too. Files that your own `.git/info/exclude` hides are not seen.
- The merge command: `finish --message F` prints `merge: git merge --no-ff -m '<message>' <sha>`, where the sha is the branch commit the last passing path check covered. It names the commit, not the branch. A commit that lands after the check is not merged by it (a warning says when the branch moved). The message is the text of `F`, read once and printed shell-quoted (quotes, newlines and `$()` stay one argument). So no agent-writable path is left in the command. `F` must meet all of these:
  - It lies in `<work>/reports`.
  - It is reached without a link (each folder is opened with `O_NOFOLLOW` from a directory fd).
  - It is a regular file with one name and your owner.
  - It is at most 16 KB of UTF-8.
  - It holds no control or format character other than newline and tab (a terminal could show something else than the command).
  - It holds no secret.
- The merge command can span several lines; paste it whole.
- In-place plugin: `loop` and `start` refuse, exit 2, when the workflow plugin's own folder lies inside the project or the repository. A local-folder marketplace loads a plugin in place. There a sandboxed builder can rewrite its hooks and checks, and those run outside the sandbox. For unattended runs, install it from a copy outside the project. Use `claude plugin install`, which uses the cache folder. `pick`, `check` and the rest still run in place. `scripts/pyrun` also runs Python with `-B` and a pycache prefix that cannot exist. So a `__pycache__` planted beside the sources is never read (each hook compiles its imports, about 100 ms).
- Not covered (residual risk):
  - The agent runs in the same sandbox as these checks, and `WORKDIR` is writable from it through Bash. So no snapshot can be out of its reach.
  - An agent that rewrites the slice file, the run record and the session state together and consistently with shell commands can widen its own allow list. It can change its recorded base commit or git-folder snapshot. It can drop the afk marker so `wf-run next` skips the path-check rule. It can point the record's worktree at another checkout.
  - An agent that moves `main` itself has changed main, which no branch check sees.
  - A background job can commit after the last check, so merge the commit the report names.
  - The edit guard below stops the Edit tools doing this inside a loop. Bash is held only by the sandbox, the checks, the fresh reviewer and your merge.
  - Deferred from the security audit (low):
    - L1: the work folder's `STATE.md` and `state-log.jsonl` are not in the snapshot.
    - L2: `wf-run next --gate pass` takes the model's word about the gate.
    - L4: the default deny list lacks some secret and money file names. Add them in `.claude/one-way-doors`.
    - L6: the checked diff is not scanned for secrets.
    - L7: skill frontmatter `hooks` keys are not checked.
  - Committed-link name aliasing, left open (Windows-specific or weaker):
    - A link-target name with `:` (NTFS streams) or a Windows device name (`CON`, `NUL`, ...) is not refused.
    - The index of names that fold to another tree entry uses case and Unicode folding only.
    - So a tree entry that differs from a target name only by a trailing dot or space or a format character is not seen as its twin.
    - The target-side name check refuses such target names, not such tree entries.
  - Run afk loops on macOS or Linux.

### Loop mode
`wf-afk loop` writes `WORKDIR/.sessions/afk/<session id>.json` with `mode: loop`, `iteration`, `max` (cut at 10), `phase` (`idle` or `running`), the running `slice`, the `next` pick and the `results`. `start` and `finish` move the phase. Nothing else changes the slice. `start` builds one slice per iteration. A second `start` in the same turn is refused, so `--max` bounds the slices, not only the turns. Two hooks (`hooks/hooks.json`, `/bin/sh` through `scripts/pyrun`) read that state, and only that session's:
- Stop hook `afk_stop.py` (timeout 10, fails open: any doubt ends the loop). At the end of each turn it ends the loop, without a block and with `mode: done`, in any of these cases:
  - the STOP file exists;
  - the last message holds `<afk-done/>`;
  - a slice is still running;
  - the last slice went blocked;
  - nothing is left to pick;
  - the iteration reached the max.
  - Otherwise it counts the iteration up and blocks with "Run the next /workflow:afk iteration for <id>".
  - `stop_hook_active` is ignored on purpose; the counter is the bound.
  - The hook starts no process and runs no slice command (hooks run outside the sandbox).
  - A malformed state never blocks.
- Edit guard `afk_guard.py` (PreToolUse `Edit|Write|MultiEdit|NotebookEdit`, timeout 5, `onFailure: "block"`, `data/guards.json`). With no loop for the session it prints nothing. Subagents are covered: their events carry the parent's session id. A call it cannot read, a state it cannot trust or a missing Python is `ask` or a block, never silent. While a loop is active it denies an edit to:
  - the plan folder, `reports/run`, `WORKDIR/.sessions` and everything else in the main checkout (except `reports/review`);
  - a path on the deny list;
  - any path of a worktree that is not on the running slice's branch (read from the worktree's `HEAD`, no process). The builder's first command renames its branch, so nothing it edits before that is allowed;
  - any path outside the slice's `paths`.
- Not covered by the guard: Bash and every other tool. `wf-paths`, the main-checkout snapshot and the sandbox are the layers for those. The guard trusts the `branch` and allow list the state holds (see the residual risk above).
- `wf-afk stop` writes `WORKDIR/.sessions/afk/STOP` and sets every loop of the project to `done` (it also replaces an unreadable state). It stops all loops, not one. A loop can end (stop, the Stop hook, the max) while a slice may still run. That loop keeps the slice: phase, slice and allow list stay in the state, and the edit guard keeps judging it whatever the mode. `start` is refused for every session. Only `wf-afk finish` closes it, or `wf-afk stop --abandon` (yours to run) releases it. The slice then stays `in-progress` in the plan. In loop mode the skill needs synchronous Agent calls (no background agents). A new `loop` clears STOP, and it is refused while another loop is active.
- Run `/workflow:afk stop` before `/utility:fresh`. The restart check of `/utility:fresh` does not look for an afk loop. A restart in the middle of an iteration leaves a slice `in-progress` and the guard on until the state says `done`. Changing utility is out of scope here.

## glossary
`/workflow:glossary [scan|update|check]` builds and keeps `GLOSSARY.md` at the repo root, a table of the terms your project uses. The file is committed with the project. It runs on Sonnet with medium effort, when you type it or when Claude starts it for a matching request. It never renames code; a suggested name is only a row in the table.

- `scan` offers the most used words in a multi-select and drafts a meaning for each from the code. It writes the file after you confirm. `update` adds terms that are not in the file yet and changes no other row. `check` runs `wf-glossary check`.
- Table header: `| Term | Meaning | Use in code as | Avoid |`. `/workflow:grill` reads this file and challenges a term that clashes with it.

```sh
sh plugins/workflow/scripts/wf-glossary scan [--root R] [--limit 60] [--json]   # candidates, counts, top 3 files each
sh plugins/workflow/scripts/wf-glossary check GLOSSARY.md                       # exit 0 ok, 1 errors, 2 usage
```

- A candidate is a lowercase word of 3 or more letters taken from the parts of CamelCase and snake_case identifiers (non-markdown files), markdown headings, and the `name:` line of frontmatter. It needs 2 or more occurrences. Words in `data/glossary-stop.txt` never appear; add a line there to silence a word.
- The scan skips `.git`, `dump`, `WORKDIR`, `node_modules`, `_vendor` and `__pycache__`, symlinks, binaries, files that are not UTF-8, and files over 1 MB. The output is sorted, with no timestamps, so the same tree gives the same bytes.
- `check` fails on a missing or different header, a row without 4 columns, an empty Term or Meaning, and a duplicate Term (case-insensitive).

Try it: run `/workflow:glossary scan`, pick 2 terms, confirm the table. Then `sh plugins/workflow/scripts/wf-glossary check GLOSSARY.md` prints `ok`.

## grill
`/workflow:grill [topic] [--max N]` asks you one multiple-choice question at a time about an idea and writes the answers to `WORKDIR/<work>/WORK-PLAN/grill-<YYYYMMDD-HHMM>.md` as a plan brief (OBJECTIVE, a question/answer/why table, DONE-WHEN). It runs on Opus with high effort and only when you type it.

- Each question has 2 to 4 options. The recommended one comes first with a one-line reason.
- `--max N` sets the question limit: default 25, range 5 to 100. Every 10 questions and at the limit you see a summary and choose to continue or stop.
- Each answer is recorded with `util-state add --kind decision --source user`.
- Next step: `/workflow:to-work-plan <grill file>`. A filled example is `references/summary-example.md`.

Try it: in a session with this plugin loaded (`claude --plugin-dir plugins/workflow`), run `/utility:work new demo`, then `/workflow:grill "a tool that prints today's date" --max 5`. Answer five questions and stop. Then check that one `grill-*.md` exists in the WORK-PLAN folder, that `brief-lint --kind plan` on it reports 0 errors, and that `util-state search grill` lists 5 or more user-sourced decisions.

## qa
`/workflow:qa <slice-id>` walks you through a merged slice by hand and files each finding as a new slice in the plan folder. It runs on Sonnet with medium effort, when you type it or when Claude starts it for a matching request. It reads the slice's OBJECTIVE and DONE-WHEN, asks one question per check (works, bug, taste, skip), drafts each finding as a short brief and writes it only after you confirm.

- A mechanical bug becomes an `AFK` slice (kind `bug`); a taste call or a design choice becomes a `HITL` slice (kind `polish`). Bugs come first.
- The skill never edits an existing slice. New slices have `status: ready`, so the next `/workflow:run` or `/workflow:afk once` can take them.
- It finishes with `wf-plan lint` and the board.

```sh
sh plugins/workflow/scripts/wf-qa new DIR --title "fix x" --kind bug --type AFK
sh plugins/workflow/scripts/wf-qa new DIR --title "calmer help text" --kind polish --type HITL --blocked-by G2 --paths "src/cli/**"
```

- `new` takes the id from `wf-dag next-id` and writes `slices/NN-slug.md`. `--objective`, `--context` and `--done-when` fill the brief (the last two can repeat); without them it writes generic lines. Then it checks the plan (`brief-lint --kind slice`, ids, cycles) and rebuilds `dag.json` and the board block of `plan.md`. If the check fails, the new file is removed again.
- `new` holds a lock on `.wf-qa.lock` in the plan folder while it picks the id and writes, so two at once get two ids and two files.
- The file is written once, atomically: a temp file whose name starts with a dot is renamed into place, so a running afk loop never reads half a slice.
- Exit 0 is ok and exit 1 means the new slice does not pass the plan check. Exit 2 is a usage error (kind not `bug` or `polish`, type not `AFK` or `HITL`, unknown `--blocked-by` id, a title or path with characters that break the frontmatter, no `slices/` folder).

Try it: copy a plan folder, run `wf-qa new <copy> --title "fix x" --kind bug --type AFK`, then `wf-dag check <copy>` (exit 0) and `wf-dag board <copy>` (the new slice is `ready`).

## retro
`/workflow:retro session|pr <branch>|week` looks back at what happened and writes `WORKDIR/<work>/reports/retro-<YYYYMMDD-HHMM>.md`. It runs on Sonnet with medium effort and only when you type it. Facts come from `wf-retro gather`; the skill sorts them into five buckets, writes each proposal as a short brief with its own DONE-WHEN and lets you keep some in a multi-select.

- Buckets:
  - check: a script could have caught it.
  - standard: one rule would have stopped a repeated comment.
  - nav pointer: a one-line pointer in `CLAUDE.md` or a README.
  - tool economy: a script, a cheaper model or a smaller slice.
  - bloat: cut it.
- Retro never edits a skill, a standard or code. A kept proposal is a brief for a builder.
- It asks which finished slices to close and runs `wf-dag set-status DIR ID closed` only for those you approve and only for slices that are `done` (merged). When every slice is closed it offers to set `status: done` in `plan.md`.
- A filled report is `references/retro-example.md`; it passes `brief-lint --kind plan`.

```sh
sh plugins/workflow/scripts/wf-retro gather --scope week --json              # 7 UTC days ending today
sh plugins/workflow/scripts/wf-retro gather --scope session --json           # the last 24 hours (--since D to change it)
sh plugins/workflow/scripts/wf-retro gather --scope pr --branch B --json     # commits of main..B and B's slice
```

- Range: `since` is inclusive, `until` exclusive, both UTC; `--since` and `--until` take `YYYY-MM-DD` or an ISO time with `Z` or an offset. Commits are compared by their epoch time, so the machine's time zone changes nothing.
- Output has sorted keys, so the same inputs give the same bytes. The keys are:
  - `range`, `work`, `commits`, `slices.finished` and `slices.active`.
  - `multi_round`: slices with more than one round, from `reports/run/<id>.json`.
  - `gate_fails`: from the run events and `reports/gate/<id>.json`.
  - `review_findings`: from `reports/review/<id>-<n>.md`. The same finding on 2 or more slices is listed under `repeated`.
  - `blockers`: open `util-state` blockers.
  - `notes`.
- A slice is finished at the tip of its branch, else at the mtime of its run record; a finished slice with neither is left out with a note.
- It stores no prompt text: briefs, slice bodies, gate output and run-record extras are never copied. A commit subject, title, finding, gate item or blocker text that looks like a secret is replaced. Every text is cut at 240 characters. A file too big to read is named in `notes`. It only reads: no file is written, nothing runs, git calls are read-only.
- Exit codes: 0 ok, 2 usage or environment error (no branch, unknown branch, a bad date).

Try it: run `/workflow:retro week`, keep one proposal, approve no slice. Then check that one `retro-*.md` exists in `reports/` and that `brief-lint --kind plan` on it reports 0 errors.

## run
`/workflow:run [<work>] [--dry-run]` dispatches the ready slices of a plan. It gates and reviews them, walks the fix ladder and prints the merge commands. `/workflow:run sync [<work>]` marks merged slices `done`. `/workflow:run gate <slice id or file> [--cwd <worktree>] [--dry-run]` runs one slice's DONE-WHEN items through `wf-gate`. It shows `pass`, `fail`, `manual` or `refused` for each. Scripts decide: `wf-frontier` picks, `wf-gate` judges, `wf-run` says what comes next. The agent launches builders and reviewers and relays the output. You merge.

The run loop, per slice, has these steps in order:
1. `wf-run start` (status `in-progress`).
2. A worktree.
3. A launch brief.
4. A builder at the slice's tier.
5. `wf-gate`.
6. A fresh `reviewer` in fix mode (Opus when the slice has `door: one-way`).
7. `wf-gate` again.
8. Status `merge-ready`.
9. A `vc-prbody` message and the exact `git merge --no-ff -F <file> <branch>`.

At most 4 slices run at once. A `type: HITL` slice is listed, never dispatched. After you merge, `/workflow:run sync` sets `done` for each merged slice and nothing else.

```sh
sh plugins/workflow/scripts/wf-frontier DIR [--max 4] [--json]   # who may start now, and why the rest wait
sh plugins/workflow/scripts/wf-run start DIR ID                  # in-progress + run record + the worktree command
sh plugins/workflow/scripts/wf-run brief DIR ID --role build     # the launch brief (or --role review)
sh plugins/workflow/scripts/wf-run adopt DIR ID --worktree PATH # record where the isolated builder works (checks the branch name)
sh plugins/workflow/scripts/wf-run next DIR ID --gate fail       # one action: review, merge-ready, dispatch-same|fresh, blocked
sh plugins/workflow/scripts/wf-run sync DIR                      # merge-ready -> done when `git branch --merged main` lists the branch
```

- A slice may start when it is `ready` and `AFK` and a slot is free. Every blocker must be `done` or `closed`, or `merge-ready`: the slice then stacks, and its base is that blocker's branch. Its `paths` must overlap no slice in `in-progress` or `review`, and none picked in the same run. The slice that unblocks the longest chain goes first. The `model:` line names the tier (`builder / sonnet-medium` is `builder`; none means builder).
- Names: branch `<type>/<prefix>/<slug>` (`bug` is `fix`, `infra` is `chore`, `refactor` is `refactor`, else `feat`), worktree `.claude/worktrees/<slug>`, slug from the file name. Set `branch_prefix: <user>/<area>` in `plan.md` frontmatter, or pass `--branch-prefix`; a slice may carry its own `branch:` line. Names are checked: letters, digits, `.`, `_`, `-`, `/` only.
- Fix ladder, from `data/ladder.json`: a failed gate, a failed review, or a gate that fails after the review ends a round. Round 2 is the same agent with the failure text. Round 3 is a fresh agent one tier up (`mechanic` and `test-writer` to `builder`, `builder` to `specialist`, `specialist` and `money-path-builder` to `debugger`). Round 4 is `blocked`: the status becomes `blocked` and `wf-run next` prints a `util-state add --kind blocker` command. A `debugger` slice is blocked at round 3, since nothing is above it.
- The run record `reports/run/<id>.json` keeps the tier, branch, base and one event per verdict, so a retro can see which slices took more than one round. `wf-run next --dry-run` writes nothing.
- The launch brief names the worktree and branch, says "commit here, never merge", holds the `wf-gate` command as its first DONE-WHEN item and passes `brief-lint --kind agent`. The slice file stays the source: the brief points at it. See `references/launch-brief-example.md`.
- `wf-run sync` marks a slice `done` only when its branch is in `git branch --merged main` and its status is `merge-ready`. Run it before you delete a merged branch. A squash merge does not count as merged to git; set `done` yourself with `wf-dag set-status`.
- Worktrees: a sandboxed session cannot commit in a worktree it did not create, so the skill launches each builder with Agent `isolation: "worktree"`. The build brief (`wf-run brief --isolated`) has the builder run `git branch -m <slice branch>` first and start its report with `worktree: <pwd>`. A stacked slice then runs `git merge --ff-only <blocker branch>`. If that is refused, merge the blocker first. `wf-run adopt DIR ID --worktree PATH` checks the branch name and records that path. The gate, the fix rounds and the reviewer use it. The `create:` line of `wf-run start` is for you to run in your own terminal when you work outside the sandbox and want a named worktree.

### gate
- `wf-run next ID --gate manual` is the verdict for a gate exit 3 (nothing checkable): the slice is `blocked` at once with "DONE-WHEN not machine-checkable: rewrite the slice", never retried.
- Checkable items are a backticked command followed by `exits N`, `passes` or `prints` and a second backticked text, or a backticked path followed by `exists` or `contains`. Anything else is `manual`. See `references/gate-grammar.md`.
- Before anything runs, every command goes through the deny list in `data/gate-deny.json`: git push, merge and rebase, `gh`, `curl`, `ssh`, `sudo`, a nested `claude`, `rm` of absolute paths. It looks inside `sh -c`, `&&` chains and `env` prefixes. The screen refuses a command it cannot read. A refused item runs nothing.
- Then a command-name allow-list in `data/gate-allow.json`: a name that is not listed is refused ("not on the allow-list"). The rule: a check may not write a file that a later check could run. So these are refused: output redirects (except `/dev/null`), `tee`, `cp`, `touch`, `mkdir` and `rm`. Wrappers such as `env` and `xargs` are refused. So are runners such as `make` and `npm`, and a script called by path. `sh` runs only scripts under `bin/` or `scripts/`. `python3` runs `-c` code, `-m unittest` or a `.py` file. Git is read-only. If a check needs more, reword it, put the steps in a script, or leave it manual.
- Runners with options that write files, load code or read a program from a file take only listed options (`flags_only` in the allow file).
  - `awk`, `gawk`, `nawk` and `mawk`: `-F`, `-v`, `--version`, `--help`; no `-f`, `-i`, `-l`, `-E`, `-o` or `--profile`.
  - `pytest` and `python3 -m pytest`: `-q -v -x -s -k -m --co --lf --tb= --maxfail= --durations= --color= -r<chars>` and `-p no:<plugin>`; no `--junitxml`, `--basetemp`, `--pastebin`, `--rootdir`, `-c`, `-o`, `--cache-dir`, `--log-file` or other `-p`.
  - The awk program text itself is refused when it holds a lone `|`, `system(`, `getline` or `@include`. It is also refused when it holds both `print` and `>` anywhere (also inside a string or after `;` and `}`).
  - `awk '/a|b/'` and `awk '$1 > 5 {print}'` must be reworded (for example with `grep -E`), because the screen cannot tell a comparison from a redirect.
  - `sed` scripts are parsed. Only read-only commands pass (`p P d D n N g G h H x z = F l q Q s y b t T :`, braces and comments).
  - For `sed`, `e`, `w`, `W`, `r`, `R`, `a`, `i`, `c` and the `s///w` and `s///e` flags are refused wherever they sit. So is a delimiter inside a bracket expression (GNU and BSD sed split it differently).
  - `sed` options: `-n -E -r -s -u -z -e` and their long forms; no `-f`, `-i`, `-I` (BSD in place) or `-l`.
  - A dynamic word, or a glob that starts with a pattern character, is refused for sed and for every `flags_only` runner, because the shell may turn it into an option.
  - The environment names `XDG_*` and `PYTEST*` join `GIT_*` as names a check may not set.
  - Gate children run git with no user or system config (`GIT_CONFIG_GLOBAL=/dev/null`, `GIT_CONFIG_NOSYSTEM`) and with `diff.external` and attributes off.
- `--cwd` must be a linked worktree, not the main checkout, unless you pass `--allow-main`.
- 300 seconds per item (`--timeout`), a timeout is a fail. Output is cut at 4 KB and redacted: secretscan, plus any line with an unquoted `KEY=value` (name holding KEY, TOKEN, SECRET, PASS or CREDENTIAL) or a credential in a URL. The report goes to `WORKDIR/<work>/reports/gate/<id>.json`.
- Exit codes: 0 all checkable items passed, 1 any `fail` or `refused`, 2 usage or an unsafe `--cwd`, 3 nothing checkable.
- The gate runs commands outside the command guard of `version-control`, so it is a one-way door. Run it yourself or through `/workflow:run`, never from a hook. Not covered: the content of a script the repo carries and the gate calls (`sh bin/tool`, `python3 file.py`); the sandbox and the review cover that.

## to-work-plan
`/workflow:to-work-plan [--small] [<grill file|idea>]` turns a grill file or an idea into `WORKDIR/<work>/WORK-PLAN/{plan.md, slices/NN-slug.md, dag.json}` and shows the board for your approval. It runs on Opus with high effort, when you type it or when Claude starts it for a matching request. Slices are local files; it never opens a GitHub issue. It asks before it overwrites an existing `plan.md`.

- Full lane: `plan.md` holds the brief header, Problem, Solution, Stories, Implementation and Testing decisions, Modules and interfaces (deep modules flagged), Out of scope and the board markers.
- `--small`: the brief header and the board only.

`wf-plan lint DIR` checks the plan after `wf-dag check` passes. Warnings never fail it; the V4 error does.

| Code | Level | Fires when |
|---|---|---|
| V1 | warn | a slice has no item a user can run or see |
| V2 | warn | the first slice in dependency order touches one layer only ("too horizontal") |
| V3 | warn | a slice is over `slice_tokens` (default 100000): its text plus the files under its `paths`, at 4 bytes a token |
| V5 | warn | a `type: AFK` slice has no DONE-WHEN item the gate can check (all would be `manual`, gate exit 3), so a run would block |
| V4 | error | two unfinished slices have overlapping `paths` and no `blocked-by` chain orders them |

```sh
sh plugins/workflow/scripts/wf-plan lint DIR                       # exit 0 ok, 1 error, 2 usage
sh plugins/workflow/scripts/wf-plan lint DIR --slice-tokens 60000  # or `slice_tokens: 60000` in plan.md frontmatter
```

Try it: in a session with this plugin loaded (`claude --plugin-dir plugins/workflow`), run `/utility:work new demo`, then `/workflow:to-work-plan --small "a tool that prints today's date in three formats"`. Approve the board. Then run `wf-dag check` and `wf-plan lint` on the WORK-PLAN folder (both exit 0) and `util-state search "board approved"` (shows your decision).

## Requirements
Python 3.9 or newer. Nothing else.

## Turn it off
Run `/plugin disable workflow@value-harness`.
