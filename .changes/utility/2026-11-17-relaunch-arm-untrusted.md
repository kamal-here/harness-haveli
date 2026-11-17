---
type: fixed
bump: patch
---
The restart executor no longer takes pids, flags, job ids or the working directory from the arm file in the project, which a sandboxed session can write: rewriting `argv` to `--dangerously-skip-permissions --settings evil.json` relaunched claude with those flags outside the sandbox. It now uses the hook's own process tree and environment, the launcher's recorded argv, and a name and handoff path it sanitizes and checks.
