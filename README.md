# value-harness

A personal Claude Code plugin marketplace. Each plugin is judged by what it saves or earns: money, time, or impact.

## Plugins
| Plugin | Status | What it does |
|---|---|---|
| `utility` | built | `skill-manager` authors every skill, agent, hook and rule. Routing tiers run each subagent on the right model and effort. Context survival keeps a sourced STATE file per work folder. `/fresh` starts a new session with a handoff; `/refresh` restarts and resumes the same one. |
| `version-control` | built | Git guard (protected branches, destructive commands, secret scan), Conventional Commits, branches, local PR text with Merge Danger. |
| `workflow` | built | grill, glossary, to-work-plan, run (gate and fresh review), afk (once or loop, with edit guard), qa, retro, on local WORK-PLAN files. |
| `coding` | built | `code-check` and `code-redfirst`, a format-on-edit hook for Python and TS/JS, and skills tdd, diagnose, implement, standards-review. |
| `value-ledger` | built | Per-session and per-subagent tokens, model mix and cost from transcripts, outcomes you log, payoff report, HTML page, hooks keep it current. |
| `design` | built | Contrast-checked tokens, `ui-build`, `diagram`, three layout variants, `theme`, `playground` and the read-only `design-critic` agent. Also `cad-model`, `cam`, `video-explainer`, the `design-gcode-check` text checker with a G-code hook, and `cnc-release` with `design-cnc-approve`, where you type the file's hash. A check is not a safety proof. Run live once as a dry run with no machine; `video-explainer` has not been run. |
| `docs-writing` | built | Output ladder (text → diagram → HTML → video), STE-style rewrite, doc lint. |
| `research` | built | `ask` reports with quotes checked against saved pages, four tiered research agents, `note`, `intake`, `watch` (a scheduled reminder) and the `research-sources` ledger. `ask` has been run live once on a small question. |
| `self-learning` | built | A journal of subagent runs, agents with a persona and goal, and a draft-first lesson loop with a verifier, your approval and a trust level. Lessons are stored, not yet given to agents. A live review has run, but no lesson has come out of it yet. |

## Install
```sh
claude plugin marketplace add kamal-here/claude_plugin_marketplace
claude plugin install utility@value-harness
```
Pick any plugin from the table the same way, for example `design@value-harness`. The scripts need Python 3.9 or later. Plugins run Python hooks and put commands in `bin/` on your PATH, so read a plugin's README before you install it.

## Install (local development)
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install utility@value-harness
```
A local-folder marketplace loads in place. After an edit, run `/reload-plugins` or start a new session.

## Conventions
- **Bugs and requests.** Report them at https://github.com/kamal-here/claude_plugin_marketplace/issues/new/choose, or run `/version-control:issue bug` or `/version-control:issue feature` to draft one without secrets, personal paths or emails.
- **Brief contract.** Every plan, slice, handoff, agent goal and subagent prompt has `## OBJECTIVE`, `## CONTEXT` and `## DONE-WHEN`. `brief-lint` checks it.
- **WORKDIR.** Working files live in `WORKDIR/<YYYY-MM-DD-slug>/` in each project: STATE, WORK-PLAN, handoffs, research, reports, inputs. WORKDIR is gitignored.
- **Routing.** `plugins/utility/data/routing.json` is the one source for tiers (model + effort). Agents, the routing rule and the `delegate` skill are generated from it.
- **Runtime.** Python 3.9 standard library only. Hooks run through `bin/pyrun`, which finds `python3`, `py -3` or `python`.
- **Contributing.** Outside pull requests and bug reports: see `CONTRIBUTING.md`.

## Layout
```
.claude-plugin/marketplace.json   marketplace catalog
plugins/<name>/                   one plugin each
shared/                           canonical Python modules (+ tests), vendored into plugins/*/lib/_vendor/
scripts/                          sync_shared.py, check_all.py
.changes/<plugin>/*.md            changelog fragments, compiled at release
.out-of-scope/                    ideas we decided not to build, and why
```

## Development
```sh
python3 -I scripts/sync_shared.py          # after editing shared/
python3 -I scripts/check_all.py            # tests, vendor drift, validators, budget
claude plugin validate --strict .
```
Never edit `plugins/*/lib/_vendor/` by hand. Edit `shared/` and sync.

## License
MIT. See `LICENSE`. Sources we learned from are listed in `CREDITS.md`; Apache-2.0-derived files are listed in `NOTICE`.
