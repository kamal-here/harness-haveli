# Changelog

## 0.4.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

### Fixed
- `sm-new` now creates `scripts/pyrun`, not `bin/pyrun`, in a plugin that has no helper folder yet, and writes the hook path to match. The Claude desktop app skips a plugin that has a `bin/` folder, so a plugin made with the old default would not have been listed there.

## 0.3.1 - 2026-12-06

### Fixed
- `util-relaunch install-wrapper` now replaces the launcher and its helper files by rename instead of rewriting them in place, and claude-session reads its whole body before running it. Before, installing a new launcher while a session ran inside the old one made that shell resume in the middle of the new text, so /utility:fresh ended with `syntax error near unexpected token '('` and did not relaunch.

## 0.3.0 - 2026-12-06

### Changed
- Trimmed the descriptions of delegate, skill-manager and the 10 tier agents to the new token targets, and made `which` and `work` model-invoked with trigger-first descriptions and eval cases. state keeps its previous description.
- Refitted sm-budget to real /context figures on both the before and after fixtures, set the final plugin caps (design, research and self-learning keep provisional caps), and made the agent template scaffold a short description.
- sm-budget now labels the claude plugin details number as a reference.

### Fixed
- claude-session and claude-session.ps1 drop a restart request left under their own pid by an earlier launcher. claude-session also records in launcher.log when a signal stops it while a restart is pending.

## 0.2.1 - 2026-11-24

### Fixed
- bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the copies can no longer drift. With no usable Python 3.9+ a hook now exits 0 and prints nothing when stdin is not a terminal; the install hint is printed once when stdin is a terminal, and --strict (exit 2) and PYRUN_STRICT=1 (exit 127) still print the reason on stderr. Every candidate must answer a version probe by printing a value it computes, in every mode, so a stub (no output, exit 0 or 1) or a Python older than 3.9 is never run. A Python reached through a symlink chain with any hop inside the project or the plugin is skipped, and the resolved file is the one run. When the working directory or CLAUDE_PROJECT_DIR is / only the system dirs (/usr/bin, /bin) are tried. New for this plugin: it now runs with -S (no site module) and the bytecode protection (-B and an absolute pycache prefix that cannot exist), so a __pycache__ planted in the project is no longer read by its hooks; it now accepts the --strict and --ask flags; the not-found message names the plugin, and the PYRUN_ON_MISSING=ask reason now reads "the utility plugin cannot run, so confirm this call yourself".

## 0.2.0 - 2026-11-23

### Added
- `sm-version check <plugin>` checks only that plugin, and an unknown plugin exits 2 with one line. A release gate had to run the global check, which failed on unreleased fragments in other plugins that the release had nothing to do with.

### Changed
- The README now says where the restart log is. A successful restart was logged to the plugin data directory while the project log showed only `armed`, so a working restart looked like a silent failure.

### Fixed
- `sm-index` writes no empty `## <plugin>` heading for a plugin with no skills or agents, so the `which` index is not stale right after a plugin is added.

## 0.1.0 - 2026-11-18

### Added
- Initial release of utility 0.1.0. It adds skill-manager with its sm-* tools, subagent routing, a sourced STATE per work folder and /fresh and /refresh restarts. It also adds the prompt-secret guard that keeps API keys out of prompts.

### Fixed
- `util-handoff write` now scans the `--title` for secrets as well as the body. A key in the title went into the handoff's front matter and, slugified, into its file name, where the next session read it. A refusal names the rule and the title and never echoes the value.
- Hooks and the restart executor no longer run a `python3`, `ps`, `git` or `claude` found inside the project. With `.venv/bin` or `plugins/utility/bin` on PATH, a planted `python3` ran on every hook event outside the sandbox. `pyrun` and a new `safe_which` now take binaries from `/usr/bin`, `/bin` or PATH entries that are absolute and outside the project and the plugin.
- Hooks no longer follow a symlink or `..` out of the project: SessionStart wrote `STATE.md.tmp` through a planted link and overwrote the user file it pointed at, and the state log, INDEX, session bindings, handoff pointer, relaunch log and arm file did the same. All of them now go through a new link-safe `safefs` module, and a refused path is skipped with one line on stderr.
- `claude-session` ran `relaunch_argv.py` from the plugin root, which sits inside the project in a development checkout, so a sandboxed edit to it ran in the user's terminal at the next restart. `install-wrapper` now copies the helper and `pyrun` to `~/.local/share/claude-utility/`, the launcher prefers that copy and refuses any helper inside the current project, and it calls its own tools from `/usr/bin` and `/bin` first.
- The restart executor no longer takes pids, flags, job ids or the working directory from the arm file in the project, which a sandboxed session can write: rewriting `argv` to `--dangerously-skip-permissions --settings evil.json` relaunched claude with those flags outside the sandbox. It now uses the hook's own process tree and environment, the launcher's recorded argv, and a name and handoff path it sanitizes and checks.
