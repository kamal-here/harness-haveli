---
type: fixed
bump: patch
---
Hooks no longer follow a symlink or `..` out of the project: SessionStart wrote `STATE.md.tmp` through a planted link and overwrote the user file it pointed at, and the state log, INDEX, session bindings, handoff pointer, relaunch log and arm file did the same. All of them now go through a new link-safe `safefs` module, and a refused path is skipped with one line on stderr.
