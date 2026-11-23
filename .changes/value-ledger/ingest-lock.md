---
type: fixed
bump: patch
---
A manual `vl-ingest` now takes the same lock as the ledger hooks and waits up to 30 s for it, so a hook and a manual run never write the ledger at once. When the lock is still held it prints `the ledger is busy` on one line, writes nothing and exits 2. A data folder you cannot write is not waited on: the error is reported at once, as before.
