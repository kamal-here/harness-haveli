---
type: fixed
bump: patch
---
bin/pyrun is now one script shared by all plugins (shared/pyrun, copied by scripts/sync_shared.py), so the five copies can no longer drift. A hook that finds no usable Python 3.9+ now exits 0 and prints nothing when stdin is not a terminal, instead of writing a line to stderr on every event; the install hint is printed once when stdin is a terminal, and --strict, --ask and PYRUN_STRICT=1 behave as before. The not-found message now names this plugin. The bytecode protection (-B and a pycache prefix that cannot exist) now applies to this plugin's hooks too: before, a __pycache__ planted in the project could be read by them.
