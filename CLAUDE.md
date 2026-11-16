# value-harness

Plugin marketplace repo. This file holds pointers only; rules live in the plugins.

- Active work: `WORKDIR/CURRENT` names the folder. Read `WORKDIR/<work>/STATE.md` before acting. State project facts only from STATE or a source you just read, and record new ones with their source.
- Plan and slices: `WORKDIR/<work>/WORK-PLAN/`.
- Layout, install, dev commands: `README.md`. What belongs here: `SCOPE.md`.
- Shared Python lives in `shared/`. Edit it there, then run `python3 -I scripts/sync_shared.py`. Never edit `plugins/*/lib/_vendor/`.
- Full check: `python3 -I scripts/check_all.py`.
- `dump/` holds read-only reference clones. Read them; never run or install anything from there.
- Work on feature branches named `<type>/<user>/<plugin>/<slug>`. The user merges.
