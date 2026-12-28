# Coding standards (for reviewers)

The `reviewer` agent and `coding:standards-review` load this file. Implementers do not need to read it. Each standard says what to check and why. Add a standard only after a review or retro found the same problem twice.

## One-way doors (Opus reviewer + security-auditor)
- Git guard policy (`plugins/version-control/hooks/`), secret scanning (`shared/secretscan.py`), guard rules with `action: block`.
- Self-learning promotion gate and anything that writes to `learned/` or agent memory.
- The restart executor (it signals the Claude process).
- Any money path in a user project: auth, payments, trading orders, broker keys.
- Workflow gate (`wf-gate`), afk path allow-list, afk guard hook (`plugins/workflow/`).

## Runtime
- Python 3.9 standard library only. No 3.10+ syntax. Why: the only interpreter on the main machine is 3.9.6.
- Entry scripts run as `python3 -I` and add their own `lib/` to `sys.path`. Why: `-I` drops the script directory from the path.
- Hooks use exec form through `${CLAUDE_PLUGIN_ROOT}/scripts/pyrun`. Never rely on PATH inside a hook. Why: spike S3, a plugin's helper folder is not on the hook PATH. Keep helpers in `scripts/`, never `bin/`: claude.ai and Cowork refuse a plugin that has a `bin/` folder (issue #1).
- No GNU-only tools (`timeout`, `sed -i` without a suffix, `readlink -f`). Use `command rm`, not `rm`. Why: macOS + user shell aliases.

## Hooks
- Guards (`vc_guard`, `file_rules`, `prompt-secret`) fail closed: `onFailure: "block"`, explicit `timeout`, and an exception becomes `ask`. Every other hook fails open and stays silent. Why: spike S14, a timed-out hook otherwise lets the tool run.
- No hook ever returns `allow`. Hooks only deny, ask, warn or add context.
- Every hook script has a fixture test (input JSON → expected output).
- Hooks must be fast. Plugin hooks also fire for tool calls inside subagents (spike E6).

## Secrets and privacy
- Never print, log or store a secret value. Report `file:line rule_id` and a redacted preview.
- Never store prompt text, file contents or tool arguments in ledgers.
- No telemetry and no network calls from hooks.

## Skills, agents and rules
- Every brief, template and agent prompt passes `brief-lint` (OBJECTIVE, CONTEXT, DONE-WHEN).
- Model-invoked skill descriptions start with the trigger and stay at 250 characters or fewer.
- `!` dynamic-context lines follow spike E1: the `!` comes after whitespace, every command (including `true`) is in `allowed-tools`, and there is no `$VAR`.
- Agents declare `model` and `effort` that match a tier in `routing.json`. Reviewers and auditors are read-only unless in fix-mode on a slice branch.
- An adapted file carries `adapted-from:` and has a row in `CREDITS.md`; Apache-derived files are also listed in `NOTICE`.

## Tests
- Test at the module interface, not its internals.
- Watch for tests that lie: tautological asserts, tests that read the source under test, over-stubbed tests that cannot fail.
- Fake secrets in tests are built at runtime, never written as full literals.
