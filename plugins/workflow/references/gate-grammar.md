# Gate grammar

`wf-gate` runs the checkable items of a slice's `## DONE-WHEN` list and computes the verdict itself. A script decides, not the agent that did the work. This file says which item text is checkable, what the deny screen refuses, and what the gate cannot see.

## Which items are checkable
An item is a `- [ ]` or `- [x]` line under `## DONE-WHEN`. Indented lines under it join the item. Checkbox lines inside a fence are ignored.

A checkable item is one or more clauses joined by `and`, a comma or a semicolon. Each clause is one of these, with the code in single backticks:

| Clause | Holds when |
|---|---|
| `` `CMD` `` | the command exits 0 (the default) |
| `` `CMD` exits N `` | the exit code is N (0 to 255); also `exit N`, `exits with N`, `exits with code N`, `returns N` |
| `` `CMD` exits non-zero `` | the exit code is not 0 |
| `` `CMD` passes `` | the command exits 0; also `succeeds` |
| `` `CMD` prints `X` `` | stdout and stderr together contain `X`; also `contains`, `outputs` |
| `` `CMD` prints nothing `` | stdout and stderr are empty and the exit code is 0 |
| `` `P` exists `` | the path exists |
| `` `P` contains `S` `` | the file holds the text `S` |

Rules:
- "and" means all hold. The clauses run in order and the item stops at the first failure.
- Expectations on one command combine: `` `CMD` exits 0 and prints `OK` ``. Without an exit expectation the exit code must be 0, also when the item has a `prints` clause.
- A leading `Run` or `Running` is allowed. Any other leading word makes the item `manual`.
- A path is one plain word: no spaces, no `*?[]{}`, no `~`. It must resolve inside `--cwd`, links included, or the item is `refused`.
- A single-word span followed by `contains` is a file, not a command. Write `` `./check` prints `OK` `` to run it.
- After `prints `X``, a second span joined by `and` is ambiguous (`` prints `A` and `B` ``). The item is `manual`; write two items, or repeat the verb: `` prints `A` and prints `B` ``.
- Anything else is `manual`: an unknown word, a `<placeholder>`, `...`, an unclosed backtick, two different exit codes, a code above 255, a note after a colon or in brackets. The gate never guesses.

Examples:

| Item text | Status |
|---|---|
| `` `sh bin/x --check` exits 0 `` | checkable |
| `` `python3 -I -m unittest discover -s tests` prints `OK` `` | checkable |
| `` `false` exits non-zero `` | checkable |
| `` `README.md` exists and `LICENSE` exists `` | checkable |
| `` `ls skills` lists all nine skills `` | `manual` ("lists" is not in the grammar) |
| `` `ls <dir>` exits 0 `` | `manual` (placeholder) |
| The reviewer reports DONE | `manual` (no code span) |

## Statuses and exit codes
| Status | Meaning |
|---|---|
| `pass` | the script ran every clause and each held |
| `fail` | a clause did not hold, the command timed out (300 s per item by default), or a file was missing |
| `manual` | not machine-checkable; a human or the reviewer decides |
| `refused` | the deny screen or a path rule said no; nothing in that item ran |

Exit codes:
- 0: at least one item passed and none failed or was refused.
- 1: any `fail` or `refused`.
- 2: a usage error, an unreadable deny file, or a `--cwd` that is the main checkout.
- 3: no item is checkable.

A dry run exits 0, or 3 when it finds nothing checkable.

The report goes to `<work>/reports/gate/<id>.json` when the slice sits in `<work>/WORK-PLAN/slices/`, or to `--out FILE`. Its top-level `verdict` is `pass`, `fail` or `none`.

## What the screen refuses
`data/gate-deny.json` holds the rules. The screen reads each command the way a shell does and refuses it when any simple command inside matches. It looks inside `;`, `&&`, `||`, `|`, newlines, groups, `$(...)`, backticks, `sh -c` strings and wrappers (`env`, `command`, `exec`, `timeout`, `nice`, `nohup`, `time`, `xargs`, `find -exec`).

- Commands: `gh`, `curl`, `wget`, `ssh`, `scp`, `nc`, `sudo`, a nested `claude`, `docker`, package installs, `kill`, `eval`, `source`, `trap`, `alias`.
- git, always refused: `push`, `merge`, `rebase`, `pull`, `fetch`, `clone`, `update-ref`, `symbolic-ref`, `cherry-pick`, `revert`, `gc`.
- git, allowed only in a safe form: `reset --soft` or `--mixed`; `branch` to list or create; `clean` as a dry run; `stash list` or `show`; `-C` to a plain relative folder.
- git `checkout` and `switch`: never to `main`, `master` or `-`, never with force; `checkout` only with `-b` or `--detach`.
- A git subcommand the screen does not know is refused, since it could be an alias.
- Files: `rm` and the writing commands (`cp`, `mv`, `tee`, `touch`, `mkdir`, `tar`, `sed -i` and more) refuse absolute, `~`, `..`, dynamic and `.git`, `.claude`, `.github` paths. Redirects follow the same rule. `cd` may not leave the worktree.
- Environment: `PATH`, `HOME`, `GIT_*`, `LD_*`, `DYLD_*`, `BASH_ENV`, `PYTHON*` and similar names may not be set in a prefix, `export` or `env`.
- Shells and interpreters: an `sh -c` string is screened. A shell or interpreter with no script, `-c` text or module would read stdin, so it is refused. `-c` code is matched against denied patterns (`subprocess`, `os`, `open(`, sockets and so on).
- Text the screen cannot read: heredocs, `$((`, `$'`, process substitution, comments, background `&`, control flow (`if`, `for`, `while`, `case`), function definitions, dynamic command names, unbalanced quotes. These are refused, not guessed.

Refused items are never run. If an item must do something the screen forbids, move it into a script that a human reviews, or make it a manual item.

## What the gate does not see
The sandbox, the worktree rule and the review cover these:
- The content of a script file (`sh x.sh`, `python3 x.py`, `make`, `npm test`) is not read.
- A renamed or symlinked binary is not recognised.
- Interpreter code is matched by patterns, not parsed.
- A script can still run any program it holds, whatever git is told.
- Reads are not restricted, except a list of credential and network paths. Output is redacted through `secretscan`, so a secret that matches a known format never reaches the report.

Defence in depth: the child process gets a clean environment with no tokens and no SSH agent. Git inside it has its credential helper, ssh command, pager, fsmonitor and hooks switched off.

## Rules for running it
- `--cwd` must be a linked git worktree. The main checkout needs `--allow-main`, which the user types.
- The gate never runs from a hook. Its own code writes only the report file and uses no network code. The commands it runs may write files in the worktree.
