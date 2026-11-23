# Changelog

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
