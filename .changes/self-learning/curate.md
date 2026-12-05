---
type: added
bump: minor
---
Added `sl-curate`: it reports a promoted lesson as stale 14 days after its newest promotion or rollback and as due for archive after 30, and moves due ones to `.archive/` only with `--apply`, never deleting; `sl-curate pin` keeps one in place. Promoted lessons otherwise stayed in force for ever.
