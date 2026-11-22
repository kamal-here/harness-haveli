---
type: added
bump: minor
---
Cost per row comes from a dated price table (`data/prices.json`, USD per million tokens); a model or day with no price stays unknown, never 0, and a malformed price file is refused.
