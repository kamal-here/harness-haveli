---
name: vc-setup
description: Set up the sandbox that stops Claude writing to main, then optionally set vc.branchUser and vc.protected.
disable-model-invocation: true
model: haiku
effort: low
allowed-tools: Read Bash(vc-sandbox *) Bash(git config *) Bash(git rev-parse *)
metadata:
  created_by: skill-manager
  created: 2026-11-16
---
# vc-setup

The command guard blocks git commands. The sandbox adds an OS layer: the shell cannot write the refs of any protected branch (`main`, `master` and every `vc.protected` value), their reflogs, or `packed-refs`, from any worktree. It also covers the guard's data folder (the off switch) and the plugin folder. Never `.git/HEAD`: denying it would break branch switching.

## Steps
1. Find the platform. On macOS, Linux and WSL2 go to step 2. On native Windows say: there is no sandbox, so the command guard is the only layer. Then go to step 7.
2. Run `vc-sandbox show --plugin-root "${CLAUDE_PLUGIN_ROOT}" --data-dir "${CLAUDE_PLUGIN_DATA}"`.
   Done when: it prints JSON with `sandbox.enabled`, `allowUnsandboxedCommands: false`, `failIfUnavailable: true` and absolute `denyWrite` paths: `refs/heads/<name>` and `logs/refs/heads/<name>` under the git common dir for `main`, `master`, each `vc.protected` value and the remote HEAD branch, then `packed-refs`, the data folder and the plugin folder.
   If stderr has `note: the plugin root ... is inside the project`, this is a development checkout. The plugin folder is left out on purpose so sandboxed tools such as `sync_shared.py` can still write there. Tell the user.
   If stderr has `warning:` lines, a settings file keeps the sandbox weak (a git, gh or shell `excludedCommands`, an `allowWrite` over protected refs, a weak flag). Pass each line on to the user.
3. Show that exact JSON to the user.
4. Ask a multiple-choice question, recommended option first: write it to `.claude/settings.local.json` (machine-local, recommended), to `.claude/settings.json` (shared), or do not write.
5. After the answer, run `vc-sandbox apply <file> --plugin-root "${CLAUDE_PLUGIN_ROOT}" --data-dir "${CLAUDE_PLUGIN_DATA}"`. It merges into existing JSON and keeps other keys.
   Done when: it prints `vc-sandbox: merged into <file>`.
   If it fails with exit 3 and prints `vc-sandbox: refused:` lines, a settings file still holds entries that keep the sandbox weak, and nothing was written. Show the lines to the user and stop with `BLOCKED`. Do not edit those settings yourself; the user removes the entries, then you run apply again.
6. State these costs:
   - Claude cannot run `git gc` or `git pack-refs`.
   - A tool that writes outside the project may need `allowWrite`.
   - After the move to GitHub, allow `github.com`. The guard and GitHub rulesets then stop pushes to `main`.
   - A new `vc.protected` branch needs this skill again, so its refs are added.
   - The guard denies Claude changes that weaken these settings and asks for other changes to them.
   - In a repo that stores refs as reftable (`extensions.refStorage`), these file-path denies cannot protect refs and only the command guard applies; `vc-sandbox` prints a warning, so pass it on.
   Tell the user to restart Claude Code or run `/sandbox` to confirm.
7. Ask whether to set `vc.branchUser` and `vc.protected`. If yes, run `git config vc.branchUser <name>` and `git config --add vc.protected <branch>`.
   Done when: `git config --get-all vc.protected` shows the value. The guard asks before each write; tell the user to approve.
8. Report what was written. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
