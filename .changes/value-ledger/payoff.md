---
type: added
bump: minor
---
`vl-report --payoff [--days N]` shows cost per outcome kind (a session counts once per kind it carries, the recorded estimates are summed per unit and never converted or divided by cost), the share of tokens and known cost with no outcome tagged, and the top 10 untagged sessions. The new `/value-ledger:payoff` skill runs `vl-ingest` then the payoff report, and the read-only `value-analyst` agent explains a payoff or report table in plain words without stating a savings figure.
