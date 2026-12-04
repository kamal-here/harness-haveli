# self-learning

Learning agents for Claude Code. This is the first part: a local journal of subagent runs, with turn and tool counters per agent. Status: in development, version 0.1.0.

No hook, skill or agent ships yet, so nothing is recorded until you run `sl-ledger record`. No lesson is written or learned.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install self-learning@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

## sl-ledger
```sh
sl-ledger [--data DIR]
sl-ledger show [AGENT] [--last N] [--json] [--data DIR]
sl-ledger record start|stop --agent NAME [--session ID] [--run ID] [--data DIR]
    [--outcome OUTCOME] [--turns N] [--tool NAME=COUNT ...]
```
- With no command, or with `show`, it prints each agent's counters: starts, runs, turns and tool calls. It adds calls per tool, outcome totals and the last outcomes (5, or `--last N`). `--json` prints the same as a JSON list.
- `record` adds one start or stop. `--outcome`, `--turns` and `--tool` belong to a stop. The outcome is `done`, `done_with_concerns`, `blocked`, `needs_context`, `error` or `unknown` (the default).
- `--turns` and `--tool` are the totals of that run so far. When the same session and run stop again, only the increase over its highest earlier totals is added and the run is counted once. This needs the earlier rows to still be in the journal: a run that stops again after they were dropped is counted as new.

Exit codes: 0 ok, 2 usage, data folder or file error.

## Data
The data folder is `--data DIR`, else the `CLAUDE_PLUGIN_DATA` environment variable. It must be an absolute path to a real folder: an unset, relative or linked one is refused, and so is a path with `..`.

Each agent has a folder `agents/<id>/`, where the id is the agent name in lower case with `:` written as `+`.
- `journal.jsonl`: one row per start or stop, with a row number, time, event, session id and run id. A stop row adds the outcome, turns and calls per tool.
- `state.json`: the counters.
- `usage.json`: calls per tool.

The journal holds counts and ids only. No command takes prompt text, tool inputs or file content. A tool name that is not a plain identifier is counted as `other`, and an id with other characters is refused. A session id, run id or agent name that looks like a secret (a known token format or a JWT) is refused, and such a tool name is counted as `other`. A secret in an unknown format cannot be told from an id.

The journal stays at or below 1 MiB: when it would pass that, the oldest rows are dropped and the counters stay. A linked file or agent folder is refused. A `state.json` or `usage.json` that cannot be read as valid is left as it is.
