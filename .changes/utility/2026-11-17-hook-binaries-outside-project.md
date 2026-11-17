---
type: fixed
bump: patch
---
Hooks and the restart executor no longer run a `python3`, `ps`, `git` or `claude` found inside the project. With `.venv/bin` or `plugins/utility/bin` on PATH, a planted `python3` ran on every hook event outside the sandbox. `pyrun` and a new `safe_which` now take binaries from `/usr/bin`, `/bin` or PATH entries that are absolute and outside the project and the plugin.
