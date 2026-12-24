---
name: setup
description: Check this machine for what the harness needs and recommend fixes, including the opusplan model setting.
disable-model-invocation: true
model: haiku
effort: low
allowed-tools: Read Bash(python3 --version) Bash(which *) Bash(grep *) Bash(claude plugin list) Bash(true)
metadata:
  created_by: skill-manager
  created: 2026-11-15
---
# setup

Check the environment and report each item as `ok`, `missing` or `action`. Change nothing without a yes from the user.

## Checks
| Item | Need | Evidence below |
|---|---|---|
| Python | 3.9 or newer | python line |
| gitleaks | on PATH, for secret scans | gitleaks line |
| Shell wrapper | block `value-harness claude-session` in the shell rc file | wrapper line |
| Main model | `opusplan` (Opus plans, Sonnet executes) | model line |
| Third-party plugins | see below | plugin list |

Third-party plugins from plan section 8. Install each one only with the user's yes, and only when the matching harness plugin is in use:
- `security-guidance`: with version-control.
- `pyright-lsp` (binary `pyright`), `typescript-lsp` (binary `typescript-language-server`), `clangd-lsp` (binary `clangd`): with coding.
- `duckdb-skills` (binary `duckdb`): with value-ledger.
- `chrome-devtools-mcp`: with design.

## Evidence
Python line: !`python3 --version || true`
gitleaks line: !`which gitleaks || true`
wrapper line: !`grep -c "value-harness claude-session" ~/.zshrc ~/.bashrc || true`
model line: !`grep -n '"model"' ~/.claude/settings.json || true`
plugin list: !`claude plugin list || true`

## Steps
1. Mark each check from the evidence. An empty line means `missing`. If the model line is empty, ask the user for their model setting.
   Done when: every table row has a status.
2. For each `missing` item, give one `action`: `brew install gitleaks`, `sh "${CLAUDE_PLUGIN_ROOT}/scripts/util-relaunch" install-wrapper --shell zsh` (see `README.md` of this plugin), or the plugin install command.
   Done when: every `missing` row names an action.
3. If the model is not `opusplan`, show this change to `~/.claude/settings.json` and ask before editing: set `"model": "opusplan"`.
   Done when: the user answered yes or no. Edit the file only after a yes, and keep every other key.
4. Report the table, then the actions the user declined.
