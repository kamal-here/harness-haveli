# Changelog

## 0.3.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

## 0.2.0 - 2026-12-06

### Changed
- Made glossary, qa and to-work-plan model-invoked with new descriptions and eval cases.
- Up to 4 slices may now run at once instead of 2: `wf-frontier` defaults to 4, `--max` takes 1 to 4, and `/workflow:run` launches up to 4 builders. The cap of 2 left ready slices with separate paths waiting.

## 0.1.2 - 2026-11-24

### Fixed
- bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the copies can no longer drift. With no usable Python 3.9+ a hook now exits 0 and prints nothing when stdin is not a terminal; the install hint is printed once when stdin is a terminal, and --strict (exit 2) and PYRUN_STRICT=1 (exit 127) still print the reason on stderr. Every candidate must answer a version probe by printing a value it computes, in every mode, so a stub (no output, exit 0 or 1) or a Python older than 3.9 is never run. A Python reached through a symlink chain with any hop inside the project or the plugin is skipped, and the resolved file is the one run. When the working directory or CLAUDE_PROJECT_DIR is / only the system dirs (/usr/bin, /bin) are tried. The system dirs (/usr/bin, /bin) are now tried before the PATH, and python3 is now version-probed like the others: before, the first python3 on the PATH was run unchecked. The pycache prefix of the py -3 line is now absolute (it was NUL/pycache, which Python looks up under the working directory).
- A stacked build brief now tells the builder to merge the blocker's branch with `git merge --no-edit` (and to run `git merge --abort` and stop `BLOCKED` on a conflict, or stop `BLOCKED` when it fails any other way) instead of `git merge --ff-only`, which was refused whenever main had moved after the blocker's branch was cut; `wf-frontier` offers a stacked slice only when the merge-ready blocker's branch exists and prints the reason otherwise; it looks the branch up in the repository above WORKDIR, never in one placed inside it. `wf-run brief` refuses a run record whose branch or base is not a plain branch name.

## 0.1.1 - 2026-11-23

### Fixed
- A plan written by `to-work-plan` now runs through `/workflow:run` and `/workflow:afk` without a hand edit. `wf-plan lint` warns (V5) on an AFK slice whose DONE-WHEN has no item the gate can check, and `wf-run next --gate manual` blocks such a slice at once instead of retrying. `wf-afk pick` refuses a slice whose base branch is missing, a failing git call now names its command, exit code, stderr and folder, `wf-glossary scan` skips `.claude`, and the qa, grill and to-work-plan skills say the right next step.
- `wf-gate` run in a linked worktree now runs that worktree's own copy of each bare repo tool (`sm-validate`, `doc-lint`, `brief-lint` and the other `bare` entries of the allow-list) instead of main's; a slice that changes a tool was being gated by the old one. The gate writes a launcher for only those names into a private folder (mode 0700, removed after the run) and puts only that folder first on the child PATH. So a worktree file named `python3`, `sh` or `git` can never shadow a system tool. The run is refused when TMPDIR can be written by others and has no sticky bit. Each launcher execs the worktree's real file by its full path, so a tool that finds `pyrun` and `../lib` next to itself through `$0` still finds them. Before each command the gate looks again: a worktree tool that changed, or a private folder that no longer holds exactly its launchers, fails that check without running it. The run is refused (exit 2, nothing ran) when a worktree bin folder or tool resolves outside the worktree or is not an executable file, when a file in a worktree bin has the name of a non-bare allow-listed command or a system binary, or when two plugins hold the same bare tool. The deny screen and allow-list are unchanged, and nothing is added when `--cwd` is the main checkout.

## 0.1.0 - 2026-11-21

### Added
- Added the workflow plugin skeleton and `wf-dag`: it checks a WORK-PLAN folder (frontmatter, brief contract, unknown ids, cycles), writes a byte-stable `dag.json`, prints the slice board with batches, sets one slice status and gives the next free id.
- Added `wf-gate` and `/workflow:run gate`: the script runs a slice's DONE-WHEN items after a deny screen and computes pass, fail, manual or refused itself, so a builder's "done" is no longer taken on trust.
- Added `/workflow:afk` (once, loop, status, stop) with `wf-afk`, `wf-paths`, a Stop hook and an edit guard: it builds slices unattended in an isolated worktree, checks the agent stayed inside the slice paths, and marks the slice merge-ready for you to merge.
- Added `/workflow:glossary` and `wf-glossary`: they build and keep a GLOSSARY.md at the repo root from the words your code already uses, with your confirmation for every term (scan, update, check).
- Added `/workflow:grill`: it asks you one multiple-choice question at a time about an idea and writes the answers as a plan brief that `/workflow:to-work-plan` can use.
- Added `/workflow:qa` and `wf-qa new`: it walks through a merged slice check by check and files each bug or polish finding as a new slice.
- Added `/workflow:retro` and `wf-retro gather`: it looks back at a session, PR or week and proposes small fixes in five buckets that you choose from, and lets you close finished slices.
- Added `/workflow:run` with `wf-run` and `wf-frontier`: it dispatches ready slices, runs the gate and a fresh reviewer on each, prints merge commands, and `sync` marks merged slices done.
- Added `/workflow:to-work-plan` and `wf-plan`: it turns a grill file or an idea into a plan.md and a board of vertical slice files, linted and shown for your approval.
