# version-control

A git and gh guard for Claude Code. It watches every shell call (`Bash`, `Monitor`, `PowerShell`) and every file write (`Edit`, `Write`, `NotebookEdit`) and answers deny, ask or nothing. It never approves anything: "nothing" hands the call back to Claude Code's normal permission flow.

This slice (V2) holds the guard engine. The secret scan hook, the skills and the installer come in later slices.

## What it blocks
- **Pushes to a protected branch**, however the destination is spelled: `HEAD:main`, `HEAD:heads/main`, `MAIN`, `--all`, `--mirror`, a config-driven push (`push.default=upstream`, `remote.<r>.push`), `send-pack`, a push from a script or alias. Force pushes. Remote deletes of protected branches and tags.
- **Moving local `main`**: `branch -f`, `update-ref`, `fetch . x:main`, `checkout -B main`, `rebase x main`, and a commit, merge, pull, rebase or reset while `main` is checked out. Protected branches are `main`, `master`, every `vc.protected` value and the branch `refs/remotes/<r>/HEAD` points to.
- **Work and history loss**: `reset --hard`, `clean`, `checkout .` with changes, `filter-branch`, `reflog expire`, `gc --prune=now`, `stash clear`.
- **`.git` edits and deletes** from Bash and from the file tools, `gh pr merge` and other `gh api` writes, secret-looking files and secrets in a commit, and attempts to switch the guard off.

- **Changes that weaken the sandbox** (V3, rows 39a-39c; strict JSON in V3b). The sandbox (`vc-setup`) is what keeps runners such as `make` or `python -c` from moving `main`, and Edit and Write run outside it, so the guard compares a Claude settings file before and after an edit. It denies turning `sandbox.enabled` off, `allowUnsandboxedCommands: true`, `failIfUnavailable: false`, `filesystem.disabled`, `allowAppleEvents` or `allowNestedUserNamespaces` set to true, removing or narrowing a `denyWrite` entry for the refs of `main` (entries are read as Claude Code reads them, case kept), an `allowWrite` or an `Edit` allow rule that covers them, and an `excludedCommands` entry for git, gh, a shell or a runner. A result that is not strict JSON (a comment, a trailing comma, a BOM, or plain invalid JSON), a file the guard cannot read and an edit it cannot apply are denied when the file holds the sandbox, because Claude Code reads settings files as strict JSON and skips one it cannot parse; a file without a `sandbox` key asks. It asks for any other change to the `sandbox` object, for an allow rule that covers git, gh, a shell or a runner, for `defaultMode` set to `bypassPermissions` or `acceptEdits`, and (row 39e) for adding or changing `hooks`, `statusLine`, `apiKeyHelper`, `awsAuthRefresh`, `awsCredentialExport`, `otelHeadersHelper`, `mcpServers`, `enabledMcpjsonServers`, `enableAllProjectMcpServers`, `extraKnownMarketplaces` or `env`, or enabling a plugin: these run or set things outside the sandbox. `disableAllHooks` and turning `version-control@*` off are read from the parsed file, so JSON escapes do not hide them. A file that a settings file links to counts as that settings file. A shell write to a settings file (redirect, `tee`, `cp`, `mv`, `sed -i`, `jq ... >`) is denied when the file has a `sandbox` key, and `claude --settings` with a weakening value is denied. A Bash call with `dangerouslyDisableSandbox: true` is denied when it has a git, gh or runner word and asks otherwise.
- **Code that runs outside the sandbox** (V3b, row 39f). An Edit, Write, NotebookEdit or Bash write asks for `~/.claude.json`, any `.mcp.json`, anything under `~/.claude/plugins/`, anything under a `.claude/hooks/` dir, and every script that a `hooks` or `statusLine` entry of the user and project settings files names (`$CLAUDE_PROJECT_DIR`, `$HOME`, `~` and relative paths are resolved; words that cannot be resolved are skipped). The version-control plugin's own root (UD3 asks for it), `~/.claude/projects`, `~/.claude/jobs` and `~/.claude/plans` are exempt. Removing a file is not a write.
- **Secrets**: an Edit, Write or NotebookEdit on `.env*`, `*.pem`, `id_rsa*`, `*.key` and the other secret filenames asks (row 39d). The commit gate runs `gitleaks` when it is on PATH and always runs its own scan as well.

It asks before rare, riskier things: `--no-verify`, tag pushes, pushes to a URL or path, remote changes, git config writes, inline interpreter code that runs git or names the guard switch, a settings file or a shell start-up file, writes to shell start-up files (`~/.bashrc`, `~/.zshrc`, `$CLAUDE_ENV_FILE`), a nested `claude --bare`. Everything else (feature-branch work, `git add -A`, `git fetch --prune`, `git stash drop` after a conflict, reading anything) passes.

## How it works
- **Own bash-subset lexer** (`lib/vc_lex.py`), not `shlex`: newlines separate commands, heredoc bodies are data, `$()`, backticks, `$'...'`, brace expansion, functions, `sh -c`, `eval`, and stdin-fed shells are parsed. Wrappers (`sudo`, `env`, `xargs`, `find -exec`, `timeout`, ...) are stripped.
- **Decision table** from `research/vc-policy-review.md` section 7, rows 1-46 and 48, plus 39a-39f (`lib/vc_settings.py` holds the settings analysis, `lib/vc_paths.py` the 39f path rules). Row 47 (git hooks as a second layer) is not built; the `vc.layer2` git config switch (default false) only changes the wording of the "run it yourself" hint.
- **Fast path**: a string-only check skips calls that cannot match any row (median about 23 ms per call, mostly Python start-up). The hook has no `if` filter.
- **Fails closed**: unreadable input or an error asks, a timeout or a missing Python blocks (`pyrun --strict` exits 2, `onFailure: "block"`, `timeout: 10`).
- **Nothing from the repo runs** (`lib/vc_exec.py` is the only place that starts a program). The guard runs outside the sandbox, so `git`, `gitleaks` and the Python that `pyrun` picks are resolved to an absolute path that is not inside the project or the plugin root; empty and relative PATH entries are skipped (a `python3` planted in `.venv/bin` never runs). A git call that reads worktree files runs with `safe.bareRepository=explicit`, no system config, an empty attribute source and every `filter.*` driver of the repo emptied, so a nested or embedded repo cannot run a clean filter, textconv or external diff. If the files cannot be read safely the commit is denied as not knowable.
- **Commit scan limits**: `git commit -a` and `git commit <paths>` scan the worktree bytes they take, up to 400 files and 2 MiB each. Above that the commit is denied as too large to scan (stage and commit in smaller parts); a plain staged commit keeps its complete scan of the staged diff.

## Skills
Claude never merges into `main` and never pushes. The skills prepare work and print the exact command for you to run.

| Skill | Use | What it does |
|---|---|---|
| `commit` | model | Conventional Commit, why-body, no trailers, explicit paths; `vc-msglint` checks it |
| `pr` | model | What changed, Evidence, **Merge Danger**; local mode writes the message and prints `git merge --no-ff -F <file> <branch>` |
| `merge-conflict` | model | resolves conflicts on a feature branch, then continues |
| `branch` | model | `<type>/<user>/<area>/<slug>` from `main` (or `origin/main` with a remote) |
| `clean-gone` | `/version-control:clean-gone` | lists branches with a gone upstream, asks, then `git branch -d` |
| `worktree` | model | add, list, remove under `.claude/worktrees/`; never force-removes |
| `release` | `/version-control:release` | version from Conventional Commits, notes, a tag; you push |
| `repo-bootstrap` | `/version-control:repo-bootstrap` | `git init -b main`, `.gitignore`, bootstrap commit, first branch |
| `issue` | `/version-control:issue bug\|feature [plugin]` | asks you for the facts, `vc-issue draft` refuses secrets, home paths and emails and builds the new-issue URL; sends with `gh issue create` only after you say yes, else you open the URL |
| `vc-setup` | `/version-control:vc-setup` | proposes the sandbox that blocks writes to the refs and reflogs of `main`, `master` and every `vc.protected` branch, to `packed-refs`, the guard's data folder and the plugin folder; writes only after you choose a file |

Helpers in `scripts/`: `vc-msglint`, `vc-prbody`, `vc-gone`, `vc-sandbox`, `vc-issue` (Python 3.9 stdlib, tests in `tests/test_bin_*.py`). `vc-sandbox show` and `apply` print a warning when `git config extensions.refStorage` is `reftable`: refs then live in `.git/reftable`, the file-path denies cannot protect them and only the command guard applies (`apply` still writes the other entries). `vc-sandbox` also reads the user, project and local settings files (and the managed file): `apply` refuses, prints each entry and exits 3 without writing when one keeps the sandbox weak (`excludedCommands` for git, gh, a shell or a runner; `allowWrite` over a denied path; `filesystem.disabled`; `enabled` false or `allowUnsandboxedCommands` true in a scope that outranks the target; an unreadable scope). `show` prints the same findings as `warning:` lines.

## Settings (git config)
| Key | Meaning |
|---|---|
| `vc.protected` | extra protected branch names or globs (repeatable) |
| `vc.askPaths` | globs for money paths: a commit or push touching them asks |
| `vc.maxFileMb` | commit gate size limit, default 5 |
| `vc.layer2` | `true` once git hooks enforce the same rules; changes the hint wording only |

## Install
```sh
claude plugin marketplace add <path-or-repo-of-value-harness>
claude plugin install version-control@value-harness
```

## Turn it off
You, not Claude: create the file `DISABLED` in the plugin's data folder (`~/.claude/plugins/data/version-control-value-harness/`). The guard then says "version-control guard is off" once per session. Claude cannot create that file, edit the guard settings or the plugin while it runs in place (those ask or deny). Commands you type yourself with `!` do not pass through the guard.

## Requirements
Python 3.9 or newer (`python3`, `py -3` or `python`) and git. No other dependencies. `gitleaks` is optional: when it is on PATH the commit gate runs `gitleaks git --staged --redact --no-banner --exit-code 3`; a timeout or error falls back to the built-in scan and the reason says so. A `gitleaks` found inside the repo or the session dir is never run, because the hook runs outside the sandbox; it starts with a locked-down environment (trusted PATH, no system config, empty attribute source).
