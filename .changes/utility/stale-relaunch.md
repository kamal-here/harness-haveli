---
type: fixed
bump: patch
---
claude-session drops a restart request left under its own pid by an earlier launcher, and records in launcher.log when a signal stops it while a restart is pending.
