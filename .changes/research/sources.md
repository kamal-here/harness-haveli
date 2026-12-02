---
type: added
bump: minor
---
Added `research-sources`: `add` saves a page text and records its url, grade, fetch date and SHA-256 in `sources.jsonl`, and `verify` confirms each quote appears in the saved text after whitespace normalisation, rejects the rest and flags sources older than 12 months.
