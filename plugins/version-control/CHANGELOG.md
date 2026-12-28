# Changelog

## 0.4.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

## 0.3.0 - 2026-12-06

### Added
- A user who hit a bug or wanted a feature had no checked way to report it, so reports could leak a secret, a personal path or an email into a public issue; `/version-control:issue` and the `vc-issue` helper now draft the report, refuse private data and give a prefilled link.

## 0.2.0 - 2026-12-06

### Changed
- Commit and pr descriptions are trimmed to fit the token targets; merge-conflict keeps its previous description. Branch and worktree are now model-invoked, so asking for a branch or a worktree runs them without typing the command. Both ask for missing input and confirm before creating anything. `worktree` also confirms the path before it removes a worktree.

## 0.1.2 - 2026-11-24

### Fixed
- bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the copies can no longer drift. With no usable Python 3.9+ a hook now exits 0 and prints nothing when stdin is not a terminal; the install hint is printed once when stdin is a terminal, and --strict (exit 2) and PYRUN_STRICT=1 (exit 127) still print the reason on stderr. Every candidate must answer a version probe by printing a value it computes, in every mode, so a stub (no output, exit 0 or 1) or a Python older than 3.9 is never run. A Python reached through a symlink chain with any hop inside the project or the plugin is skipped, and the resolved file is the one run. When the working directory or CLAUDE_PROJECT_DIR is / only the system dirs (/usr/bin, /bin) are tried. The system dirs (/usr/bin, /bin) are now tried before the PATH, and python3 is now version-probed like the others: before, the first python3 on the PATH was run unchecked. New for this plugin: the bytecode protection (-B and an absolute pycache prefix that cannot exist) now applies to its guards, so a __pycache__ planted in the project is no longer read by them. The guard timing budget is now 60 ms (median), for the version probe.

## 0.1.1 - 2026-11-23

### Fixed
- `vc-prbody` now lists at most 30 files in the Files section, then one line naming how many more there are and the `git diff --stat` command that shows them, then git's summary line. A wide branch such as the 11-slice checkpoint produced 874 stat lines and buried the merge message.

## 0.1.0 - 2026-11-18

### Added
- Initial release of version-control 0.1.0. It adds a guard that denies pushes to `main`, history rewrites and secret commits for Bash, Monitor, PowerShell and file edits, plus `vc-setup` for the sandbox that blocks Claude from moving `main`. It also adds the commit, pr and merge-conflict skills with `vc-msglint` and `vc-prbody`.
