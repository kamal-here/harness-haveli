# value-ledger

Token use, model mix, cost and outcomes per session, read from your Claude Code transcripts. It all stays on your machine. Version 0.2.0. Python 3.9 stdlib only.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install value-ledger@value-harness
```
The skills run the `scripts/` commands for you. To run one by hand, use `sh plugins/value-ledger/scripts/<command>`.

## Data folder
The ledger lives in the plugin data folder, `${CLAUDE_PLUGIN_DATA}`, passed to every command as `--data DIR`:

| File | What it holds |
|---|---|
| `rows.jsonl` | one row per assistant request: ids, model, timestamp and token counts |
| `cursors.json` | how far each transcript has been read |
| `outcomes.jsonl` | outcomes you recorded with `vl-outcome` |

## What is never stored
Message text, tool inputs and subagent descriptions never reach the ledger. Rows hold numbers and ids only. A note on an outcome is cut at 200 characters, and a note, unit or session id that looks like a secret is refused. The hooks refuse a data folder that is relative, a link or inside the projects folder. `vl-html` refuses an output file inside the data folder or the projects folder.

## Cost and the price table
Cost comes from `data/prices.json`, USD per million tokens, dated from 2026-11-14. Models in it: `claude-opus-5-5`, `claude-sonnet-5-5`, `claude-haiku-5-5`, `claude-opus-4-8`. Pass `--prices FILE` to use your own.

- Cost shows `unknown` until a model is priced for that day. It is never shown as 0.
- A row whose token counts are all zero (for example a `<synthetic>` row) costs 0. A row with any tokens and no price, or with a missing or corrupt count, still shows `unknown`.
- A total with some unknown rows prints `>= $X (some unknown)`.
- Cache writes the transcript does not split by tier are priced at the 5 minute write price (`cache_tier_assumed`). If some were 1 hour writes, the cost undercounts, and the report says so.
- No savings or counterfactual figure is ever printed. Every figure comes from a transcript, the dated price table or your own estimate, and nothing else is counted.

## Commands
- `vl-ingest --data DIR [--project DIR] [files...]` reads transcripts into the ledger. `--project` takes a projects folder (for example `~/.claude/projects`) and reads every session and subagent transcript under it. A second run on an unchanged file adds nothing. Bad lines are skipped and counted. One `project=DIR files=N` line per `--project` follows the summary line. `unknown=` counts valid JSON lines that are not an object. It also counts objects whose type is missing or not a known one. Lines that are not JSON count as `bad_json`.
- `vl-report --data DIR [--session ID] [--days N] [--prices FILE]` has three modes:
  - plain: input, output, cache-read and cache-creation tokens per model;
  - `--days N` or `--prices FILE`, the full report: tokens, share and cost by model (main session and subagents), by subagent type and for the top 10 sessions. Rows with no usable timestamp are counted as `undated`;
  - `--payoff [--days N] [--prices FILE]`: cost per outcome kind, the share of tokens and known cost with no outcome tagged, and the top 10 untagged sessions. Your estimates are summed per unit and never converted or divided by cost.
- `vl-outcome add --data DIR --session ID --kind KIND [--estimate N --unit U --confidence C --note TEXT]` records what a session achieved. The kind is revenue, time-saved, reach, quality or none. The estimate is your own, an exact decimal, with a unit (a short word such as hours or USD) and a confidence (low, medium or high). Kind `none` takes no estimate or unit. `vl-outcome list --data DIR [--session ID]` prints them.
- `vl-html --data DIR [--days N] [--prices FILE] --out FILE` writes the report and payoff as one self-contained HTML page: inline CSS and SVG, no script, no external link, font or image. It writes one local file with mode 0600 and never opens or uploads it. It refuses a link, a directory or a path inside the data folder.

## Skills and agent
`report` and `payoff` are model-invoked: you can type them, and Claude can also start them for a matching request. `log` and `html` are user-invoked: only you start them. The skills that read the ledger run `vl-ingest` first.

| Skill | Does |
|---|---|
| `/value-ledger:report` | ingest, then the full report |
| `/value-ledger:payoff` | ingest, then the payoff report |
| `/value-ledger:log` | asks kind, estimate, unit and confidence, then tags the current session |
| `/value-ledger:html` | ingest, then writes the HTML page |

The `value-analyst` agent is read-only. It explains a report or payoff table in plain words and states no savings figure.

## Hooks
Async hooks keep the ledger current without a manual run: Stop and SubagentStop ingest the transcript that changed, and SessionStart catches up the project folders the ledger already knows. They read only transcripts under `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`), write only into the data folder, never print and always exit 0. They stop reading after about 8 seconds and leave the rest for the next event. Setting `SL_REVIEW=1` turns them off.

## The ingest lock
Hooks and `vl-ingest` take the same lock file in the data folder, so two writers never run at once. A hook that finds it held skips. A manual `vl-ingest` waits up to 30 s; if the lock is still held it prints `the ledger is busy`, writes nothing and exits 2. A lock older than 120 s is taken over. A data folder you cannot write is reported at once, not waited on.

## Tests
`python3 -I -m unittest discover -s plugins/value-ledger/tests`
