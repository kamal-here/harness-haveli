# Changelog

## 0.3.0 - 2026-12-28

### Changed
- Moved the helpers `code-check`, `code-redfirst` and `pyrun` from `bin/` to `scripts/`, and the skills and the format hook now call them by full path. The Claude desktop app refuses a plugin that has a `bin/` folder, so the marketplace could not be added there (issue #1). Typing `code-check` as a bare command no longer works; run it by path.

### Fixed
- Added the SessionStart hook that puts `scripts/` on the PATH, which the other eight plugins got when their helpers moved out of `bin/`. Until now `code-check` and `code-redfirst` only worked by full path.

## 0.2.0 - 2026-12-06

### Changed
- Trimmed the descriptions of diagnose and tdd to the new token targets, and made `implement` and `standards-review` model-invoked with new descriptions, input prompts and eval cases.
- `implement` now waits for you to confirm its behaviour list before it writes code. For a bug fix or a lone test request it only asks for a slice file.
- `standards-review` now asks for your confirmation before any edit and before any commit.

## 0.1.1 - 2026-11-24

### Fixed
- bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the copies can no longer drift. With no usable Python 3.9+ a hook now exits 0 and prints nothing when stdin is not a terminal; the install hint is printed once when stdin is a terminal, and --strict (exit 2) and PYRUN_STRICT=1 (exit 127) still print the reason on stderr. Every candidate must answer a version probe by printing a value it computes, in every mode, so a stub (no output, exit 0 or 1) or a Python older than 3.9 is never run. A Python reached through a symlink chain with any hop inside the project or the plugin is skipped, and the resolved file is the one run. When the working directory or CLAUDE_PROJECT_DIR is / only the system dirs (/usr/bin, /bin) are tried. The system dirs (/usr/bin, /bin) are now tried before the PATH, and python3 is now version-probed like the others: before, the first python3 on the PATH was run unchecked. The not-found message now names the coding plugin (it said "the workflow tools"), and the pycache prefix of the py -3 line is now absolute (it was NUL/pycache, which Python looks up under the working directory).

## 0.1.0 - 2026-11-23

### Added
- Added `code-check`: it runs the format, lint and test steps of a project from `.claude/checks.json` (Python and TS/JS presets, with per-step overrides), picks the language from `--lang` or a file extension, skips preset steps whose tool is not installed, and stops any step that runs past its timeout (120 s by default, set with `--timeout`). It exits 0 on pass, 1 on fail, 2 on a usage or config error and 3 when there is nothing to run.
- Added `code-redfirst`: `red <id> -- <test command>` records a failing run, `green <id> -- <test command>` passes only after a red record for the same command exists, and `status` lists the records. Records go to the active work folder, or to a private folder under `$TMPDIR` that is refused when it is a link, owned by someone else or open to others.
- Added a format-on-edit hook: after an Edit, Write or MultiEdit of a `.py` or ts-js file in a project with `.claude/checks.json`, it formats that one file with `ruff format` or `prettier`. It uses only tools found on your own PATH: never `npx`, never a binary inside the project (`node_modules/.bin`, `.venv/bin`). The formatter gets a cleaned environment: a PATH of your own entries, and no `NODE_OPTIONS`, `NODE_PATH` or `PYTHONPATH`. It does nothing without `.claude/checks.json`, for a file outside the project or behind a link that leaves it, or when the tool is not installed, and it never blocks an edit. Use it in projects you trust.
- Added `/coding:tdd`: one failing test recorded with `code-redfirst red`, the smallest fix confirmed with `code-redfirst green` (same test command as red), then a refactor checked with `code-check`.
- Added `/coding:diagnose`: reproduce a bug, shrink it, test one hypothesis at a time (logged with `util-state`), stop after 3 failed ones and suggest `utility:debugger`, then write a failing test with `code-redfirst red` and confirm the fix with `code-redfirst green`.
- Added `/coding:implement <slice file>`, which you invoke yourself: it reads the slice brief and `CODING_STANDARDS.md`, builds each behaviour with `/coding:tdd`, runs `code-check`, then `wf-gate` when the workflow plugin is installed, and reports with a status line.
- Added `/coding:standards-review [base branch]`, which you invoke yourself: it reviews the branch diff tests first, names test lies from `references/test-lies.md`, checks the code against `CODING_STANDARDS.md`, drops findings under confidence 80, and commits fixes only on a feature branch. It never merges or pushes.
