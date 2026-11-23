# Changelog

## 0.1.1 - 2026-11-23

### Fixed
- `vc-prbody` now lists at most 30 files in the Files section, then one line naming how many more there are and the `git diff --stat` command that shows them, then git's summary line. A wide branch such as the 11-slice checkpoint produced 874 stat lines and buried the merge message.

## 0.1.0 - 2026-11-18

### Added
- Initial release of version-control 0.1.0. It adds a guard that denies pushes to `main`, history rewrites and secret commits for Bash, Monitor, PowerShell and file edits, plus `vc-setup` for the sandbox that blocks Claude from moving `main`. It also adds the commit, pr and merge-conflict skills with `vc-msglint` and `vc-prbody`.
