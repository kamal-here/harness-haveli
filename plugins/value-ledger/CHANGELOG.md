# Changelog

## 0.3.0 - 2026-12-28

### Changed
- Moved the helpers from `bin/` to `scripts/`, because the Claude desktop app and claude.ai refuse a plugin that has a `bin/` folder, so this plugin was missing from the marketplace there (issue #1). A SessionStart hook puts `scripts/` on the PATH of the Bash tool, so the helpers still run by bare name in Claude Code; from your own terminal, run them by path.

## 0.2.0 - 2026-12-06

### Changed
- Trimmed the value-analyst description and made `report` and `payoff` model-invoked with new descriptions, a confirm step before the ledger write and eval cases.

## 0.1.2 - 2026-11-25

### Fixed
- The `report`, `log`, `payoff` and `html` skills now show the exact terminal command, with the `! ` prefix so you run it yourself, when a write fails with `Operation not permitted`. `vl-ingest` now prints one `project=DIR files=N` line for each projects folder it reads, after the summary line, which is unchanged. `vl-ingest --help` and the README now say that `unknown=` counts JSON lines that are not an object or whose type is missing or not a known one. This fixes a live run where a sandboxed session printed "no rows" and gave no reason.

## 0.1.1 - 2026-11-24

### Fixed
- bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the copies can no longer drift. With no usable Python 3.9+ a hook now exits 0 and prints nothing when stdin is not a terminal; the install hint is printed once when stdin is a terminal, and --strict (exit 2) and PYRUN_STRICT=1 (exit 127) still print the reason on stderr. Every candidate must answer a version probe by printing a value it computes, in every mode, so a stub (no output, exit 0 or 1) or a Python older than 3.9 is never run. A Python reached through a symlink chain with any hop inside the project or the plugin is skipped, and the resolved file is the one run. When the working directory or CLAUDE_PROJECT_DIR is / only the system dirs (/usr/bin, /bin) are tried. The system dirs (/usr/bin, /bin) are now tried before the PATH, and python3 is now version-probed like the others: before, the first python3 on the PATH was run unchecked. The pycache prefix of the py -3 line is now absolute (it was NUL/pycache, which Python looks up under the working directory).

## 0.1.0 - 2026-11-24

### Added
- The ledger now updates by itself. Async hooks on Stop and SubagentStop ingest the transcript that just changed, and SessionStart catches up every file in the project folders the ledger already knows (and the new session's own folder), so `vl-report` shows new rows without a manual `vl-ingest`. The hooks only read transcripts under `~/.claude/projects` (or `$CLAUDE_CONFIG_DIR/projects`): a path outside it, behind a link, a FIFO or a device is ignored. They write only into `${CLAUDE_PLUGIN_DATA}` (refused when unset, relative, a link or inside the projects folder), take a lock file there so two ingests never write at once (a held lock makes a hook skip, never wait; a lock older than 120 s is taken over), stop reading after about 8 seconds and leave the rest for the next event, never print, and always exit 0. `SL_REVIEW=1` turns them off.
- `vl-html --data D [--days N] --out FILE` writes the report and payoff tables as one self-contained HTML page: inline CSS with light and dark colours, tables, inline SVG bars each labelled with its value, no script and no external link, font or image. It shows the same numbers as `vl-report` and `vl-report --payoff`, escapes every value, and writes atomically with mode 0600, refusing a link, a directory or a path inside the data folder. The new `/value-ledger:html` skill runs `vl-ingest` then `vl-html` and never opens or uploads the file.
- `vl-outcome add` records what a session achieved (revenue, time-saved, reach, quality or none) with your own estimate, unit and confidence, and `vl-outcome list` shows them. The estimate is an exact decimal string, a note is cut at 200 characters and a note that looks like a secret is refused. The new `/value-ledger:log` skill asks for the kind, estimate, unit and confidence and tags the current session.
- `vl-report --payoff [--days N]` shows cost per outcome kind (a session counts once per kind it carries, the recorded estimates are summed per unit and never converted or divided by cost), the share of tokens and known cost with no outcome tagged, and the top 10 untagged sessions. The new `/value-ledger:payoff` skill runs `vl-ingest` then the payoff report, and the read-only `value-analyst` agent explains a payoff or report table in plain words without stating a savings figure.
- Cost per row comes from a dated price table (`data/prices.json`, USD per million tokens, exact decimal at any size); a model, a day or a token count with no valid price stays unknown, never 0, a bad day is an error, and a malformed price file is refused. `cost_detail` also says when unsplit `cache_creation` was priced at the 5m write price, which can undercount if some of it was 1h writes.
- `vl-report --days N` (or `--prices FILE`) shows tokens, share of all tokens and cost by model (main session and subagents), by subagent type and for the top sessions. A cost with no price prints `unknown`, a total with some unknown prints `>= $X (some unknown)`, and unsplit cache writes priced at the 5m rate are flagged as a possible undercount. Rows with no usable timestamp are counted as `undated`. The new `/value-ledger:report` skill runs `vl-ingest` then `vl-report`.
- `vl-ingest --project DIR` also reads subagent transcripts and joins each request to its session with the subagent id and type (from `agentType`, `unknown` when the meta file is missing or broken); `description` is never stored. A `--project` path that is not a readable folder exits 2 with one line, project names are cleaned like ids, and a meta file that goes bad later keeps the known type.
- `vl-ingest` reads a session transcript into a local ledger (one row per request, tokens and ids only) and `vl-report` prints input, output and cache tokens per model.

### Fixed
- A manual `vl-ingest` now takes the same lock as the ledger hooks and waits up to 30 s for it, so a hook and a manual run never write the ledger at once. When the lock is still held it prints `the ledger is busy` on one line, writes nothing and exits 2. A data folder you cannot write is not waited on: the error is reported at once, as before.
- A row with zero tokens in every field now costs nothing even when its model has no price (for example `<synthetic>` rows), so `vl-report` shows an exact total instead of `some unknown`; a row with tokens and no price is still unknown, never 0. A row whose counts are missing or corrupt is still unknown, never 0.
