---
type: added
bump: minor
---
Cost per row comes from a dated price table (`data/prices.json`, USD per million tokens, exact decimal at any size); a model, a day or a token count with no valid price stays unknown, never 0, a bad day is an error, and a malformed price file is refused. `cost_detail` also says when unsplit `cache_creation` was priced at the 5m write price, which can undercount if some of it was 1h writes.
