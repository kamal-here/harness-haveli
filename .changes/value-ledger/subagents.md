---
type: added
bump: minor
---
`vl-ingest --project DIR` also reads subagent transcripts and joins each request to its session with the subagent id and type (from `agentType`, `unknown` when the meta file is missing or broken); `description` is never stored.
