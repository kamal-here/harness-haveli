---
type: added
bump: minor
---
`vl-outcome add` records what a session achieved (revenue, time-saved, reach, quality or none) with your own estimate, unit and confidence, and `vl-outcome list` shows them. The estimate is an exact decimal string, a note is cut at 200 characters and a note that looks like a secret is refused. The new `/value-ledger:log` skill asks for the kind, estimate, unit and confidence and tags the current session.
