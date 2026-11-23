---
type: fixed
bump: patch
---
A row with zero tokens in every field now costs nothing even when its model has no price (for example `<synthetic>` rows), so `vl-report` shows an exact total instead of `some unknown`; a row with tokens and no price is still unknown, never 0. A row whose counts are missing or corrupt is still unknown, never 0.
