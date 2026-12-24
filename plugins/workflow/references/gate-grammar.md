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
- 2: a usage error, an unreadable deny or allow file, or a `--cwd` that is the main checkout.
- 3: no item is checkable.

A dry run exits 0, or 3 when it finds nothing checkable.

The report goes to `<work>/reports/gate/<id>.json` when the slice sits in `<work>/WORK-PLAN/slices/`, or to `--out FILE`. Its top-level `verdict` is `pass`, `fail` or `none`.

## The allow-list
After the deny screen, `data/gate-allow.json` decides what may run at all. A command whose name is not listed is refused with "not on the allow-list". The rule behind it is closed: a check may not write a file that a later check could run. So nothing that writes, wraps another command or starts a runner is listed.

Listed (read and inspect): `ls`, `cat`, `head`, `tail`, `wc`, `grep`, `diff`, `cmp`, `sort`, `uniq`, `cut`, `tr`, `jq`, `awk`, `sed`, `find`, `stat`, `date`, `echo`, `printf`, `test`, `[`, `cd`, `export` and similar.

Closed forms:
- Redirects: input redirects are fine. An output redirect may only target `/dev/null`, `/dev/stdout` or `/dev/stderr`. There is no `tee`, `cp`, `mv`, `touch`, `mkdir`, `rm`, `ln`, `chmod`, `tar` or `mktemp`. `sed -i`, `sort -o`, `find -delete` and `find -exec` are refused, and so is `uniq IN OUT`.
- Wrappers: `env`, `timeout`, `nice`, `time`, `xargs` and the like are not listed. Call the command directly.
- By path: a command given with a slash (`./ls`, `bin/tool`) is refused. Only a system folder (`/usr/bin`, `/bin`) is accepted, so a planted `./grep` does not count.
- Runners: `make`, `npm`, `cargo`, `go`, `node`, `perl`, `ruby` and `just` are not listed.
- `sh` and `bash`: `-c` text (screened again), `-n FILE`, or a script under `bin/`, `plugins/*/bin/`, `plugins/*/scripts/` or `scripts/`. Any other file is refused.
- `python3`: `-c` code that passed the deny screen, `-m unittest|pytest|json.tool|doctest`, or a relative `.py` file inside the worktree. Also `pytest`.
- git: read-only subcommands only, such as `status`, `log`, `diff`, `show`, `rev-parse`, `ls-files` and `blame`. `branch` and `tag` only list. `stash` only `list` or `show`. `worktree` only `list`. `add`, `commit`, `checkout`, `switch`, `reset`, `init`, `mv`, `rm` and `apply` are refused.
- The plugin's own tools, by bare name: `wf-dag check|board|next-id`, `wf-plan lint`, `sm-validate`, `sm-budget`, `sm-index --check`, `sm-version check`, `brief-lint`, `doc-lint`, `vc-msglint`, `util-state search`, `util-work path|current|list`.

To add a command, edit `data/gate-allow.json` in a reviewed change. A refusal tells the author what to do: reword the item with a listed command, put the steps in a script under `bin/` or `scripts/`, or leave the item manual.

## What the screen refuses
`data/gate-deny.json` holds the rules; the deny screen runs first, so a denied command keeps its own reason. The screen reads each command the way a shell does and refuses it when any simple command inside matches. It looks inside `;`, `&&`, `||`, `|`, newlines, groups, `$(...)`, backticks, `sh -c` strings and wrappers (`env`, `command`, `exec`, `timeout`, `nice`, `nohup`, `time`, `xargs`, `find -exec`).

- Commands: `gh`, `curl`, `wget`, `ssh`, `scp`, `nc`, `sudo`, a nested `claude`, `docker`, package installs, `kill`, `eval`, `source`, `trap`, `alias`.
- Shell state and runners: `hash`, `read`, `let`, `[[` and `setsid`. Also programs that run a command string from their arguments: `vim`, `ed`, `sqlite3`, `expect`, `screen`, `tmux`, `lldb`, `gdb`, `dc`, `man`.
- git, always refused: `push`, `merge`, `rebase`, `pull`, `fetch`, `clone`, `update-ref`, `symbolic-ref`, `cherry-pick`, `revert`, `gc`.
- git, allowed only in a safe form: `reset --soft` or `--mixed`; `branch` to list or create; `clean` as a dry run; `stash list` or `show`; `-C` to a plain relative folder.
- git `checkout` and `switch`: never to `main`, `master` or `-`, never with force; `checkout` only with `-b` or `--detach`.
- A git subcommand the screen does not know is refused, since it could be an alias. Long options match their abbreviations too (`--out` is `--output`), and `grep -O` is refused.
- git `worktree add` may not use `-B` or `--force`, or check out main or master; `init` may not use `--separate-git-dir`.
- Files: `rm` and the writing commands (`cp`, `mv`, `tee`, `touch`, `mkdir`, `tar`, `sed -i` and more) refuse absolute, `~`, `..`, dynamic and `.git`, `.claude`, `.github` paths, in any letter case. Redirects follow the same rule. `cd` may not leave the worktree. `tar` and `zip` options that run a program are refused, and so are `sed -f`, `sed -I` and any sed script with a command other than the read-only ones (`w`, `e`, `r`, `a` and the like).
- Environment: `PATH`, `HOME`, `GIT_*`, `LD_*`, `DYLD_*`, `BASH_ENV`, `PYTHON*` and similar names may not be set in a prefix, `export`, `declare` or `env`, or unset.
- Shells and interpreters: an `sh -c` string is screened. A shell or interpreter with no script, `-c` text or module would read stdin, so it is refused. So is a script path such as `/dev/stdin`. `python3 -c` code is matched against denied patterns and then parsed. It may import only `sys`, `json`, `re` and `math`, and use listed names from them. It may not use an underscore attribute, `def`, `class` or `del`. Inline code for `perl`, `ruby`, `node`, `php` and `lua` is refused. `python3 -m` refuses modules that install, serve or run code from their arguments (`pip`, `http`, `timeit`, `pdb` and more).
- Text the screen cannot read: heredocs, `$((`, `$[`, `((`, `${a[i]}`, `${s:n}`, `$'`, process substitution, comments, background `&`, control flow (`if`, `for`, `while`, `case`), function definitions, dynamic command names, unbalanced quotes. These are refused, not guessed.

Refused items are never run. If an item must do something the screen forbids, move it into a script that a human reviews, or make it a manual item.

## What the gate does not see
The sandbox, the worktree rule and the review cover these:
- The content of a script the repo carries (`sh bin/tool`, `python3 file.py`, a unittest module) is not read. If such a script or test itself writes a file under `bin/`, `scripts/` or a `.py` file, a later check could run it.
- A renamed or symlinked binary is not recognised.
- A bare listed name finds whatever the user's PATH finds first, so a tool planted in a PATH folder inside the project would run.
- A script can still run any program it holds, whatever git is told.
- Reads are not restricted, except a list of credential and network paths. Output is redacted through `secretscan`, so a secret that matches a known format never reaches the report.

Defence in depth: the child process gets a clean environment with no tokens and no SSH agent. Git inside it has its credential helper, ssh command, pager, fsmonitor and hooks switched off.

## Rules for running it
- `--cwd` must be a linked git worktree. The main checkout needs `--allow-main`, which the user types.
- The gate never runs from a hook. Its own code writes only the report file and uses no network code. The allow-list lets no check write a file; the code a check runs, such as a test, still may.
