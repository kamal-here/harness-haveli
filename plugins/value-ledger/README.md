# value-ledger

Token use per model from Claude Code session transcripts. Building; this is the tracer slice.

```
sh bin/vl-ingest --data DIR ~/.claude/projects/<proj>/<session>.jsonl
sh bin/vl-report --data DIR [--session ID]
```

- `vl-ingest` keeps a byte-offset cursor per file in `DIR/cursors.json`, so a second run on an unchanged file adds nothing. One row per assistant request (deduped by `requestId`; a streamed repeat with a larger `output_tokens` replaces the row) goes to `DIR/rows.jsonl`: numbers and ids only, never message content, tool inputs or descriptions. Bad JSON, unknown line types and lines over 32 MiB are skipped and counted. A transcript is read line by line from the cursor (never whole), is not opened through a link, and is read again from the start if it shrank or was replaced. A last line without a newline waits until it is whole JSON or gets its newline. No cost is computed here.
- `vl-report` prints input, output, cache-read and cache-creation tokens per model.

Python 3.9 stdlib only. Not yet: subagents, prices, hooks, outcomes.
