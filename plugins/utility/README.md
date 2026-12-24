# utility

The base plugin of value-harness. Install it first; the other plugins are written with its tools.

## What it gives you
- **skill-manager**: creates, checks and releases skills, agents, hooks and rules (`sm-validate`, `sm-new`, `sm-budget`, `sm-rule-test`, `brief-lint`, `doc-lint`).
- **Routing tiers**: ten agents, each with a fixed model and effort (`scout` haiku/low up to `security-auditor` opus/max). `delegate` picks the tier and writes the brief.
- **Context survival**: `util-state` keeps a sourced, capped `WORKDIR/<work>/STATE.md`. It is re-injected at session start, after `/clear` and after compaction.
- **Work folders**: `/utility:work new|switch|list|close` manages `WORKDIR/<YYYY-MM-DD-slug>/`.
- **Restart**: `/utility:fresh` (new session + handoff) and `/utility:refresh` (restart + resume).
- **Link-safe hooks**: hooks run outside the sandbox, and everything under the project can be written by a sandboxed Claude or shipped by a hostile repo. So the hooks never follow a symlink or `..` out of the project. A STATE, INDEX, session binding, handoff pointer, log or arm file that links outside the project is skipped, and one line goes to stderr. This includes a `WORKDIR/` that is itself a symlink to a folder outside the project: keep `WORKDIR/` inside the project.
- **Binaries from outside the project only**: the hooks run `python3`, `ps`, `git` and `claude` by absolute path. `scripts/pyrun` and the restart code try `/usr/bin` and `/bin` first, then the entries of your PATH, and skip empty and relative entries and anything inside the project or the plugin folder (an activated `.venv`, `node_modules/.bin`, the in-place `plugins/utility/scripts`). If the only Python 3.9+ on your PATH is inside the project, hooks do nothing and say "Python 3.9+ not found". When your project folder is your home folder, everything under it is skipped, including a `claude` in `~/.local/bin`.

## Install
```sh
claude plugin marketplace add <path-or-repo-of-value-harness>
claude plugin install utility@value-harness
```

## Requirements
Python 3.9 or newer (`python3`, `py -3` or `python`). No other dependencies.

## Turn it off
Create the file `DISABLED` in the plugin's data folder (`~/.claude/plugins/data/utility-value-harness/`) to make every hook exit at once, or run `/plugin disable utility@value-harness`.

## Shell wrapper for automatic restart
`/utility:fresh` and `/utility:refresh` restart Claude by themselves when you start it through `claude-session`, a small launcher. The built-in `/restart` is untouched. The installer does four things: it copies the launcher, copies two helper files (`relaunch_argv.py` and `pyrun`) next to it into `~/.local/share/claude-utility/`, adds a marked block to your shell's rc file that makes `claude` call the launcher, and saves a backup of the rc file first (it prints the backup path). Running it again changes nothing. Open a new shell afterwards.

The block sits between `# >>> value-harness claude-session >>>` and `# <<< value-harness claude-session <<<`. `--uninstall` removes only that block. `--dry-run` shows what would change. Run these from the plugin folder, or use the full path to `scripts/util-relaunch`.

**Under the Claude Code sandbox.** The installer writes `~/.bashrc` (or your shell's rc file) and `~/.local/bin`, which the sandbox blocks for Bash-tool commands. Run it yourself in your own terminal, or at the Claude prompt with `!`: `! util-relaunch install-wrapper --shell bash` (use `sh /full/path/to/bin/util-relaunch` if `util-relaunch` is not on your PATH). `/utility:fresh` and `/utility:refresh` themselves need no such step: arming, disarming and status write only to `WORKDIR/.sessions/relaunch/` in the project (a linked worktree shares the main checkout's `WORKDIR/`). The Stop hook, which runs outside the sandbox, reads the arm file from there and writes the launcher state in `~/.local/state/claude-utility/`. An arm file left in the old plugin data folder is still read for one release.

**bash**
```sh
sh scripts/util-relaunch install-wrapper --shell bash        # edits ~/.bashrc
sh scripts/util-relaunch install-wrapper --shell bash --uninstall
```
**zsh**
```sh
sh scripts/util-relaunch install-wrapper --shell zsh         # edits ~/.zshrc
sh scripts/util-relaunch install-wrapper --shell zsh --uninstall
```
**fish**
```sh
sh scripts/util-relaunch install-wrapper --shell fish        # edits ~/.config/fish/config.fish
sh scripts/util-relaunch install-wrapper --shell fish --uninstall
```
**PowerShell** (copies `claude-session.ps1` to `%USERPROFILE%\bin`, edits your profile)
```sh
sh scripts/util-relaunch install-wrapper --shell pwsh
sh scripts/util-relaunch install-wrapper --shell pwsh --uninstall
```
Pass `--rc FILE` to use a different rc or profile file.

**By hand.** Copy `scripts/claude-session` to `~/.local/bin/` and make it executable. For bash, zsh and fish also copy `lib/relaunch_argv.py` and `scripts/pyrun` to `~/.local/share/claude-utility/`. Then add one of these to your rc file.
```sh
# bash, zsh
claude() { "$HOME/.local/bin/claude-session" "$@"; }
```
```fish
# fish
function claude; "$HOME/.local/bin/claude-session" $argv; end
```
```powershell
# PowerShell
function claude { & "$env:USERPROFILE\bin\claude-session.ps1" @args }
```

**Without the wrapper.** Nothing restarts on its own. `/utility:fresh` writes the handoff and tells you to type `/clear`; the new context then opens with "Handoff waiting: read <path> first". `/utility:refresh` records a checkpoint and tells you to type `/restart`. In a background session no wrapper is needed: `/utility:refresh` runs `claude respawn`, and `/utility:fresh` starts a new background session and stops the old one only when the new one started.

**Exact arguments.** The launcher records the exact arguments it started claude with (in `~/.local/state/claude-utility/relaunch/<pid>.orig`, removed when the launcher exits), so `/utility:refresh` relaunches with them unchanged, including quoted values with spaces. That record is the only source of the flags: without it `/utility:refresh` does not restart and the log says so (type `/restart`).

**Where the restart log is.** Two files, because two processes write them. `WORKDIR/.sessions/relaunch/log` (in the project) records `armed` and `disarmed`. The restart itself is logged outside the project, in `${CLAUDE_PLUGIN_DATA}/relaunch/log` (`~/.claude/plugins/data/utility-<marketplace>/relaunch/log`): `ok: SIGTERM sent, launcher <pid> will restart claude` for a wrapper restart, `ok: claude respawn <job> rc=0` for a background one, or `abort: <reason>`. An `armed` line with nothing after it in the project log is normal; look in the data log.

**The launcher runs only helper code from outside the project.** After claude exits, the launcher runs `relaunch_argv.py` in your terminal. In a development checkout that file sits inside the project, where a sandboxed edit could have changed it, so the launcher prefers the copy in `~/.local/share/claude-utility/` and refuses any helper whose real path is inside the current project (the nearest folder with `.git` or `WORKDIR/`). With none left it prints "cannot read the relaunch request" and does not restart: run the installer again. The tools the launcher itself calls come from `/usr/bin` and `/bin` first.

**The arm file is not trusted.** `WORKDIR/.sessions/relaunch/arm-<session>.json` sits in the project, so a sandboxed Claude can write it, while the Stop hook and the restart executor run outside the sandbox. They take from it only the mode (`fresh` or `refresh`), the new session's name (control characters and leading dashes removed, 60 characters at most) and the handoff path, which must be a regular file directly inside `WORKDIR/<work>/handoffs/`. Everything else comes from the hook itself: the claude process is the hook's own ancestor, its parent must be the launcher named by `CLAUDE_UTILITY_LAUNCHER_PID`, a background job comes from `CLAUDE_JOB_DIR`, and a restart acts only when the arm file's session id equals the hook's. If the hook cannot see `CLAUDE_UTILITY_LAUNCHER_PID` or find a claude ancestor, nothing restarts.

**Notes.**
- On the first `--resume` a one-time "Teach auto mode about your environment?" dialog can appear. Esc dismisses it without changing settings.
- The Windows (`.ps1`) launcher is untested.
- The launcher is optional. Without it `/utility:refresh` tells you to type `/restart`.

**When it asks first.** The restart pauses when background tasks or crons are running, or the git tree has uncommitted changes. Confirm with `--force` (`/utility:fresh --force`) or wait.

**Windows.** The PowerShell launcher is written to the same design but untested (spike S17). Report problems before relying on it.
