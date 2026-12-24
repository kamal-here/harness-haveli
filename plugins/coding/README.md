# coding

Coding discipline for Claude Code: run a project's checks from one config, prove a test failed before it passed, format what Claude edits, and four skills that use them. Status: built, version 0.2.0.

## Install
```sh
claude plugin marketplace add kamal-here/harness-haveli
claude plugin install coding@value-harness
```
The helpers live in `scripts/`, not `bin/`, because claude.ai and Cowork refuse a plugin that has a `bin/` folder. The skills call them by full path (`"${CLAUDE_PLUGIN_ROOT}/scripts/code-check"`). From a terminal, run them by path too: `sh "<plugin folder>/scripts/code-check" --help`.

After an edit, run `/reload-plugins` or start a new session. Use the plugin only in projects you trust: `code-check` runs the commands your project names, and the hook runs a formatter with your permissions.

## .claude/checks.json
A project picks presets (`"preset": "python"` or `["python", "ts-js"]`) and may override a step per language. The full format is in `references/checks-format.md`. Without the file, `code-check` prints `nothing to run` and exits 3. A preset gives you the steps; a step you write in the file replaces the preset's step of the same name.

## code-check
```sh
code-check [FILE ...] [--lang python|ts-js] [--cwd DIR] [--timeout SECONDS]
```
It runs the steps format, lint and test in that order, as argv lists with no shell. The language comes from `--lang` or from each file's extension. A preset step whose tool is not installed is skipped; a step you wrote in `checks.json` is never skipped and fails the run if it cannot start. Exit codes:
- 0: every step that ran passed.
- 1: a step failed, timed out or could not start.
- 2: usage or config error, including no FILE and no `--lang`.
- 3: nothing to run (no config, no steps, or every step skipped).

Each step has its own timeout, 120 s by default (`--timeout`). A step that runs past it is killed together with its child processes, is reported as `timeout`, and makes the run exit 1.

## code-redfirst
```sh
code-redfirst red ID [--cwd DIR] [--timeout SECONDS] -- TEST COMMAND     # the command must fail; records it
code-redfirst green ID [--cwd DIR] [--timeout SECONDS] -- TEST COMMAND   # must pass, and a red record for the same command must exist
code-redfirst status [ID] [--cwd DIR]                                      # list records
```
Exit codes: 0 the expected result, 1 not the expected result (or no red record), 2 usage or error. A run past `--timeout` (default 600 s) is killed and exits 2 with nothing recorded. Records go to the active work folder, or to a private folder under `$TMPDIR`.

## Format hook
After an Edit, Write or MultiEdit of one `.py` or ts-js file, a PostToolUse hook formats that file with `ruff format` or `prettier`. It acts only when the project has `.claude/checks.json` that names a `python` or `ts-js` preset, and the file is a regular file inside the project.

What it refuses:
- It formats only with tools found on your own PATH outside the project. It never runs `npx` or any wrapper, and never a binary from `node_modules/.bin` or `.venv/bin`.
- It never runs a `format` step written in `checks.json`; only the preset formatters.
- The formatter runs with a clean environment (a PATH of your own entries, no `NODE_OPTIONS`, `NODE_PATH`, `PYTHONPATH`).
- It never blocks an edit; any error ends silently. A formatter that runs longer than 8 s is killed.

Known limits:
- Prettier 3 may reject `--no-plugin-search`. Then ts-js formatting does nothing.
- There is a small race between the check that the file is inside the project and the formatter opening it.

## Skills
- `/coding:tdd`: build or fix one behaviour test-first. One failing test recorded with `code-redfirst red`, the smallest fix confirmed with `code-redfirst green`, then a refactor checked with `code-check`. Claude can also start it when you ask for test-first work.
- `/coding:diagnose`: for a bug. Reproduce, shrink, test one hypothesis at a time, stop after 3 failed ones, then a failing test and a confirmed fix. Claude can start it when you report a bug.
- `/coding:implement <slice file>`: builds one slice test-first, runs `code-check`, then `wf-gate` when the workflow plugin is installed, and reports with a status line. Claude can also start it when you ask to build a slice from a slice file.
- `/coding:standards-review [base branch]`: reviews the branch diff tests first, names test lies, checks `CODING_STANDARDS.md`, and commits fixes only on a feature branch. It never merges or pushes. Claude can also start it when you ask for a review of a branch diff.

## Not in 0.1.0
Perf and debt skills, the type-design-analyzer agent, SystemVerilog and C/C++ presets, a Stop-gate, and guard rules.
