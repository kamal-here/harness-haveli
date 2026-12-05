# self-learning

Learning agents for Claude Code. So far: a local journal of subagent runs with turn and tool counters per agent, and hooks that fill it. Status: in development, version 0.1.0.

**Once the plugin is installed, every subagent run in every project is recorded automatically** (see Hooks). No lesson is written or learned yet. The `agent` skill, `sl-compile` and `sl-gate` are also in the plugin and are not documented here yet.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install self-learning@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

## Hooks
Two hooks run on every subagent. They have not been tried in a live session yet.
- **SubagentStart** records the start: agent name, session id and run id.
- **SubagentStop** records the outcome word, the number of turns and the calls per tool. It reads the subagent's transcript only to count them and to pick the outcome word. A stop with no recorded start is ignored.
- **Goal note:** an agent compiled with `sl-compile` also gets a note of at most 400 characters at start: the OBJECTIVE from its approved `GOAL.md` and its ticked DONE-WHEN count. It adds run and outcome counts and the last 3 outcomes. It is given only when the project's `.claude/agents/<name>.md` carries the `sl-compile` marker and already holds the same OBJECTIVE. Other agents get no note. After you change the OBJECTIVE, compile the agent again.
- Goals and counts are stored per agent name, so two projects that use the same agent name share them.
- Neither hook stores prompt text, tool inputs or file content. Everything stays in the data folder (see Data).
- **To turn recording off,** create a file named `DISABLED` in the data folder, or disable the plugin. `SL_REVIEW=1` in the environment also makes both hooks do nothing.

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
