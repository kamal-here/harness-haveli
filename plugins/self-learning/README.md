# self-learning

Learning agents for Claude Code: it journals subagent runs, builds agents with a persona and a goal, and keeps a draft-first path for lessons. Status: built, version 0.1.0.

## Read this first
- **No live call has been run.** The hooks, the skills, both agents, `sl-review` and the cases in `evals/` have not been tried against a live `claude`. That check is a later step.
- **Once the plugin is installed, every subagent run in every project is recorded** (see Hooks).
- **A promoted lesson is stored, not yet used.** No hook, skill or agent in 0.1.0 gives it to an agent. It is still a plain file, which a session with file tools can read. The `learning` skill does show the text of a draft that you review.
- Skill steps and agent rules are prompt text, and a model can skip them. The scripts, hooks and tool lists are the parts that run as code.
- Read Known limits before you rely on the money-path rule.

## Install
```sh
claude plugin marketplace add kamal-here/harness-haveli
claude plugin install self-learning@value-harness
```
After install or an edit, run `/reload-plugins` or start a new session. The scripts need Python 3.9 or later.

**Then add these permission rules yourself**, so Claude Code asks you before each such call. The plugin does not edit your settings. Merge them into the `permissions` block of your settings:
```json
{"permissions": {"ask": ["Bash(sl-review:*)", "Bash(sl-promote promote:*)", "Bash(sl-promote rollback:*)"]}}
```
`sl-review` spends your usage, and `sl-promote` changes lessons. Do not add an `allow` rule for either. These rules name the bare command, so do not count on them for a call by full path.

## The path of a lesson
1. A hook journals each run (counts and ids only).
2. A draft is written: by `sl-review`, or by hand as a JSON file.
3. `sl-gate` accepts or rejects it with fixed rules.
4. A verifier in a fresh context passes or fails it.
5. You approve the exact bytes. Only then does `sl-promote` store it.

## Skills
Claude can start both, and you can type them.

- `/self-learning:agent` interviews you, drafts `SOUL.md` (persona) and `GOAL.md` (the brief contract), writes them after you approve, and runs `sl-compile`. Recommended tools are read-only.
- `/self-learning:learning` shows agent counts, drafts and the trust level. It verifies a draft, then promotes or rejects it only on your own yes. It does not show the text of a promoted lesson.

## Agents
- `self-learning:harness-maintainer` (sonnet, medium; tools Read, Grep, Glob) reports on the value-harness marketplace: validator, token budget, changelog and skill health. Give it the output of `sm-validate .`, `sm-budget --root .` and `sm-version check`, which come from the `utility` plugin. It writes proposed lessons in its reply only, marked as not saved. Its source drafts are in `data/maintainer/`. The installed agent has no `GOAL.md` in your data folder, so its lessons count as money path.
- `self-learning:lesson-verifier` (sonnet, xhigh; tool list: Glob only) judges one draft for the `learning` skill. It is told to use no tool and to reply with one JSON verdict. Do not use it for anything else.

## Hooks
Two hooks run on every subagent.
- **SubagentStart** records the start: agent name, session id and run id.
- **SubagentStop** records the outcome word, the number of turns and the calls per tool. It reads the subagent's transcript only to count them and to pick the outcome word. A stop with no recorded start is ignored.
- **Goal note:** an agent compiled with `sl-compile` also gets a note of at most 400 characters at start: the OBJECTIVE from its approved `GOAL.md` and its ticked DONE-WHEN count. It adds run and outcome counts and the last 3 outcomes. It is given only when the project's `.claude/agents/<name>.md` carries the `sl-compile` marker and already holds the same OBJECTIVE. Other agents get no note. After you change the OBJECTIVE, compile the agent again.
- Goals and counts are stored per agent name, so two projects that use the same agent name share them.
- Neither hook stores prompt text, tool inputs or file content.

## Switches
The data folder of an installed copy is normally `~/.claude/plugins/data/self-learning-value-harness/`.

| Switch | What it stops |
|---|---|
| A file named `DISABLED` in the data folder | Both hooks. It does not stop the `sl-` commands. |
| `SL_REVIEW=1` in the environment | Both hooks, and `sl-review` refuses to start. |
| A file named `PAUSE` in the data folder | Every review, also one that is running. |
| `/plugin disable self-learning@value-harness` | The whole plugin. |

`sl-curate pin` keeps one lesson from being archived.

## Money path
A money path is an agent that touches money, trading, payments, credentials or broker keys. An agent counts as one when any of these holds:
- its `GOAL.md` in the data folder is missing, unreadable or lacks the plain line `money_path: false` in its frontmatter;
- the data folder holds a stored money-path record for its name;
- the project's `.claude/agents/<name>.md` says, or may say, money path. A command that is given no project cannot see this file.

`sl-compile` writes the record for a money-path agent. `sl-promote` and `sl-verify check` also write it when they find that `GOAL.md` says money path. No command of the plugin removes it, and `sl-compile` then refuses `money_path: false` for that name.

For a money path:
- promote and rollback ask at a terminal for the first 8 characters of the lesson's sha256. A pseudo terminal can fake this. A rollback shows what it removes and brings back first. A rollback of a lesson that was promoted as money path asks too.
- the trust level is always `manual`.
- `sl-review` still runs, because it writes drafts only.
- **`sl-curate --apply` asks nothing at a terminal.** It moves a due money-path lesson out of `learned/` like any other. The permission rules above do not cover it.

Run these commands from your own terminal, outside Claude Code, by full path: `<plugin folder>/scripts/sl-promote`, with `--data` and `--project`. The `learning` skill prints the filled-in command.

## Trust ladder
`sl-ladder` computes a level from your decisions in the agent's lesson ledger. **The level is information only**, `automatic` included. Every lesson still needs a verifier pass and your approval.

A decision is a promote, or a reject of a draft that has a verdict. You agree with the verifier when you promote what it passed or reject what it failed. Each draft's bytes count once, and a disagreement stays.

| Level | Reached when |
|---|---|
| `manual` | The start. Money-path agents and an unreadable ledger stay here. |
| `assisted` | At least 6 decisions since the last rollback, with 90 percent agreement on the last 10 of them. |
| `automatic` | 10 more promotions while assisted, with no disagreement and no rollback. |

A disagreement drops `automatic` to `assisted`. Agreement under 90 percent gives `manual`. Each rollback drops one level and restarts both counts.

## Commands
Inside a Claude Code session the commands are on the Bash tool's path. Every command takes `--data DIR` (default: the `CLAUDE_PLUGIN_DATA` environment variable). Pass `--data` when that variable is not set. Where listed, `--project DIR` is the project root; its default is `CLAUDE_PROJECT_DIR`.

### sl-ledger
```sh
sl-ledger [--data DIR]
sl-ledger show [AGENT] [--last N] [--json] [--data DIR]
sl-ledger record start|stop --agent NAME [--session ID] [--run ID] [--data DIR]
    [--outcome OUTCOME] [--turns N] [--tool NAME=COUNT ...]
```
- With no command, or with `show`, it prints each agent's counters: starts, runs, turns and tool calls. It adds calls per tool, outcome totals and the last outcomes (5, or `--last N`). `--json` prints the same as a JSON list.
- `record` adds one start or stop. `--outcome`, `--turns` and `--tool` belong to a stop. The outcome is `done`, `done_with_concerns`, `blocked`, `needs_context`, `error` or `unknown` (the default).
- `--turns` and `--tool` are the totals of that run so far. When the same session and run stop again, only the increase over its highest earlier totals is added and the run is counted once. This needs the earlier rows to still be in the journal.

Exit codes: 0 ok, 2 usage, data folder or file error.

### sl-compile
```sh
sl-compile NAME --model MODEL --effort EFFORT --description TEXT [--tools LIST]
    [--allow-wide-tools] [--overwrite] [--data DIR] [--project DIR]
```
- It turns `SOUL.md` and `GOAL.md` from `<data>/agents/NAME/` into `<project>/.claude/agents/NAME.md`.
- Model and effort must be one of: haiku/low, sonnet/low, sonnet/medium, sonnet/high, sonnet/xhigh, sonnet/max, opus/high, opus/max.
- Tools default to `Read,Grep,Glob`; wider ones need `--allow-wide-tools`. An existing file needs `--overwrite`.
- The description is at most 55 characters. A project can hold any number of compiled agents. Past 5, `sl-compile` adds a note: each description is loaded in every session, about 15 to 30 tokens per agent.
- Without `--project` and `CLAUDE_PROJECT_DIR`, the current folder is used.

Exit codes: 0 written, 2 refused, usage or file error.

### sl-review
```sh
sl-review AGENT [--wait] [--data DIR] [--project DIR]
```
- It asks a haiku reviewer for at most 3 lesson drafts, from up to 5 recent runs of the agent in this project. It runs `claude -p` and uses your usage. With `ANTHROPIC_API_KEY` set, it says that the key is billed.
- **The reviewer is sent text from those runs:** the brief, failed tool results and the final report, cut short. A piece that looks like a secret is left out.
- By default it starts in the background and writes to `review.log` in the data folder. `--wait` runs it here.
- It starts `claude` in safe and restricted mode, with tools Read, Grep and Glob, in an empty temporary folder, for at most 300 seconds.
- Only drafts that pass `sl-gate` are written, at project level, under `.claude/self-learning/<id>-<project name>/_drafts/`. Nothing is verified or promoted.
- At most 3 reviews in any 24 hours and 120 minutes apart, over all agents and projects. A failed review counts. `PAUSE` stops it.
- It does not see sessions started in a subfolder or a worktree under the main project. Pass that folder as `--project` to review its runs.
- No hook starts it. Without `--project` and `CLAUDE_PROJECT_DIR`, the current folder is used.

Exit codes: 0 started or done, 1 nothing done, 2 refused, usage, `claude` or file error.

### sl-gate
```sh
sl-gate DRAFT [--user-level] [--data DIR] [--project DIR]
```
- A draft is one JSON object of at most 4096 bytes, shaped by `data/proposal.schema.json`.
- It rejects secrets, markup, injection phrases, one-off or failure notes and cited journal rows that do not exist.
- It rejects words that name credentials, the user, approval, sandboxing, shipping or the learning system, among other topics.
- A user-level draft (or `--user-level`) is also rejected for paths, file names, code names and names from the given project folder. A product or customer name written as a plain word can pass.
- The rules are fixed phrase lists, so a rewording can pass. It is a first filter. In its code review, 24 of 30 freshly worded unsafe lessons still passed.

Exit codes: 0 accept, 1 reject, 2 usage error or not checked.

### sl-verify
```sh
sl-verify prompt DRAFT [--data DIR] [--project DIR]
sl-verify check DRAFT --reply FILE [--data DIR] [--project DIR]
```
`prompt` prints the verifier prompt and calls no model. `check` records the verdict from a reply file. A fail is permanent for those bytes. Exit codes: 0 prompt printed or pass, 1 fail, 2 refused, usage or file error.

### sl-promote
```sh
sl-promote promote DRAFT --approve SHA256 [--replace] [--data DIR] [--project DIR]
sl-promote reject DRAFT [--data DIR]
sl-promote rollback N --agent AGENT [--data DIR] [--project DIR]
sl-promote log --agent AGENT [--data DIR]
```
- `promote` needs the sha256 of the draft, a gate pass and a recorded verifier pass, with no fail or reject. A lesson with the same name needs `--replace`.
- `reject` records your no. `rollback` undoes promotion row `N`, the newest one of that lesson.
- `log` lists every ledger row.

Exit codes: 0 done, 2 refused, usage or file error.

### sl-ladder
```sh
sl-ladder AGENT [--data DIR] [--project DIR]
```
Prints the level, the decisions and why. Exit codes: 0 printed, 2 usage or data folder error.

### sl-curate
```sh
sl-curate [--apply] [--data DIR] [--project DIR]
sl-curate pin|unpin NAME --agent AGENT [--data DIR] [--project DIR]
```
- A lesson is stale 14 days after its newest promotion or rollback, and due for archive after 30.
- Without `--apply` it only reports. With it, due lessons move to `.archive/`. Nothing is deleted.
- To bring one back, promote the archived file again with `--approve` and `--replace`. The report prints its path and sha256.
- The gate checks it again. It refuses when the journal has since dropped a row that the lesson cites.

Exit codes: 0 done, 2 refused, usage or file error, or a lesson it could not curate.

## Data
The data folder must be an absolute path to a real folder: an unset, relative or linked one is refused, and so is a path with `..`.

Each agent has a folder `agents/<id>/`, where the id is the agent name in lower case with `:` written as `+`.
- `journal.jsonl`: one row per start or stop. It holds counts and ids only. It stays at or below 1 MiB by dropping the oldest rows; the counters stay.
- `state.json` and `usage.json`: counters and calls per tool.
- `ledger.jsonl`: one row per verify, promote, reject and rollback. It is never trimmed and stops at 4 MiB.
- `learned/`: user-level lessons. Project-level lessons are in the project, under `.claude/self-learning/`.
- `SOUL.md`, `GOAL.md` and the money-path record.

A session id, run id or agent name that looks like a known secret format is refused. A secret in an unknown format cannot be told from an id.

## Known limits
Open in 0.1.0, to be fixed later:
- **An agent with no `GOAL.md` is a money path, but nothing records that.** Writing a `GOAL.md` with `money_path: false` lowers it. The same holds for a money-path `GOAL.md` replaced before any compile, verify, promote or rollback.
- An existing `.claude/self-learning/.gitignore` is left alone. A repository can therefore ship planted drafts, or keep review drafts in git. Check drafts you did not make.
- The reviewer gets Read, Grep and Glob, which it does not need. A secret split into pieces can pass the gate.
- When `claude` fails, `sl-review` prints up to 500 characters of its error text or result.
- A full 4 MiB lesson ledger blocks rollback, while the lesson stays in `learned/`.
- A replaced or rolled-back lesson can be promoted again with its old verifier pass.
- The `learning` and `agent` skills pre-approve `Read` and `Glob` with no path limit.
- `sl-promote log` has no project column.
- `sl-curate --apply` writes no ledger row. After archive, restore and rollback, `learned/` can be left without the lesson. If the older row had replaced an earlier version, rolling it back is then refused.

By design:
- No script can tell who typed a command or wrote a reply file. Whoever can run the commands can write a "pass" reply and pass `--approve`.
- The terminal check can be faked with a pseudo terminal.
- Whoever can write the data folder can forge the ledger, delete the money-path record or reset the review caps.

## Credits
Ideas from [Hermes](https://github.com/NousResearch/hermes-agent) (MIT): the loop shape, the do-not-capture list, the threat scan, the mutation ledger and the curator. Code is written new. See `CREDITS.md`.
