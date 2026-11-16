---
name: state
description: Use when you make a decision, verify a fact, hit a blocker, finish something or pick next steps, or must check a remembered fact. Records it in the work STATE log with a source.
allowed-tools: Bash(util-state *)
---
# state

Each work folder keeps `WORKDIR/<work>/state-log.jsonl` (append-only) and a capped `STATE.md` rendered from it. Never edit STATE.md by hand.

## When
- Read STATE (path is in the session-start context) at the start of work and before relying on a remembered fact.
- Record as you go: a decision and why, a verified fact, a blocker, something done, what is next.

## Record
```
util-state add --kind fact --source path/to/file:12-20 "what you verified"
util-state add --kind fact --source "cmd: python3 --version 2026-11-15" "python is 3.9"
util-state add --kind decision "chose X over Y because Z"
util-state add --kind assumption "unverified belief"
util-state add --kind blocker "what is stuck and who unblocks it"
util-state add --kind next "next action"
util-state add --kind done "finished thing"
util-state add --kind focus "what we are doing now"
util-state add --kind resolve --ref <id> "why closed"   # closes a blocker, next or assumption
```
- A fact needs a source: `file:line`, `file:a-b` (hashed, goes stale when those lines change) or free text such as a command and date. A fact without a source is stored as an assumption.
- Text with a secret is refused. Never put secret values in state.

## Check
- `util-state search <terms>` searches the full log, closed items included.
- `util-state verify` re-hashes `file:line` sources and marks changed ones stale; re-verify stale facts before use.
