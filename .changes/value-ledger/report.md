---
type: added
bump: minor
---
`vl-report --days N` (or `--prices FILE`) shows tokens, share of all tokens and cost by model (main session and subagents), by subagent type and for the top sessions. A cost with no price prints `unknown`, a total with some unknown prints `>= $X (some unknown)`, and unsplit cache writes priced at the 5m rate are flagged as a possible undercount. Rows with no usable timestamp are counted as `undated`. The new `/value-ledger:report` skill runs `vl-ingest` then `vl-report`.
