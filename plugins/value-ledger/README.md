# value-ledger

Token use per model from Claude Code session transcripts. Building; this is the tracer slice.

```
sh bin/vl-ingest --data DIR ~/.claude/projects/<proj>/<session>.jsonl
sh bin/vl-report --data DIR [--session ID]
```

- `vl-ingest` keeps a byte-offset cursor per file in `DIR/cursors.json`, so a second run on an unchanged file adds nothing. One row per assistant request (deduped by `requestId`; a streamed repeat with a larger `output_tokens` replaces the row) goes to `DIR/rows.jsonl`: numbers and ids only, never message content, tool inputs or descriptions. Bad JSON and unknown line types are skipped and counted.
- `vl-report` prints input, output, cache-read and cache-creation tokens per model.

Python 3.9 stdlib only. Not yet: subagents, prices, hooks, outcomes.
