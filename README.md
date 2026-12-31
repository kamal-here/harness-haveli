<p align="center">
  <img src="docs/assets/banner.svg" alt="harness-haveli: nine Claude Code plugins in one marketplace" width="800">
</p>

<p align="center">
  <a href="https://github.com/kamal-here/harness-haveli/actions/workflows/check.yml"><img src="https://github.com/kamal-here/harness-haveli/actions/workflows/check.yml/badge.svg" alt="check"></a>
  <img src="https://img.shields.io/badge/python-3.9%2B%20stdlib%20only-9a3412" alt="Python 3.9 or later, standard library only">
  <img src="https://img.shields.io/badge/license-MIT-9a3412" alt="MIT license">
</p>

A haveli is a mansion with many rooms. This is one house of nine [Claude Code](https://claude.com/claude-code) plugins, each a room with one job. Together they help you write skills and agents, keep git safe, plan and run work in small slices, check designs and G-code, research with quotes checked against saved pages, and see what a session cost. The marketplace id is `value-harness`; each plugin is judged by what it saves or earns: money, time or impact.

## Quick start
```sh
claude plugin marketplace add kamal-here/harness-haveli
claude plugin install utility@value-harness
```
Pick any plugin from the map below the same way, for example `design@value-harness`. After you install or edit one, run `/reload-plugins` or start a new session. You need Python 3.9 or later; the plugins use only its standard library.

Plugins run Python hooks, and each one adds its `scripts/` folder to the PATH of Claude Code's shell commands. Read [What the hooks do](#what-the-hooks-do) and the plugin's own README before you install it.

## The map
<p align="center">
  <img src="docs/assets/map.svg" alt="The nine plugins grouped by job: run the work (utility, workflow, version-control, coding), make things (design, docs-writing), know and improve (research, self-learning, value-ledger)" width="800">
</p>

| Plugin | Version | What you get |
|---|---|---|
| [`utility`](plugins/utility) | 0.4.0 | `skill-manager` authors every skill, agent, hook and rule. Routing tiers run each subagent on the right model and effort. A sourced STATE file per work folder survives restarts. `/fresh` starts a new session with a handoff; `/refresh` restarts and resumes the same one. |
| [`workflow`](plugins/workflow) | 0.3.0 | `grill`, `glossary`, `to-work-plan`, `run` (gate and fresh review), `afk` (once or loop, with an edit guard), `qa` and `retro`, on local WORK-PLAN files. |
| [`version-control`](plugins/version-control) | 0.4.0 | A git guard (protected branches, destructive commands, secret scan), Conventional Commits, branches, worktrees, local PR text with a Merge Danger line, and `issue` drafts without secrets or personal paths. |
| [`coding`](plugins/coding) | 0.3.0 | `tdd`, `diagnose`, `implement` and `standards-review`, `code-check` and `code-redfirst`, and a format-on-edit hook for Python and TS/JS. |
| [`design`](plugins/design) | 0.3.0 | Contrast-checked tokens, `ui-build`, `diagram`, three layout variants, `theme`, `playground` and a read-only `design-critic` agent. Also `cad-model`, `cam`, `video-explainer`, a G-code text checker with a hook, and `cnc-release` with an approval you type yourself. A check is not a safety proof. |
| [`docs-writing`](plugins/docs-writing) | 0.4.0 | An output ladder (text, diagram, HTML, video), STE-style rewrite, `claude-md` audit, doc lint, and `teach`: one topic over many sessions, with quizzes and reviews on a schedule. |
| [`research`](plugins/research) | 0.2.0 | `ask` reports whose quotes are checked against saved pages, four tiered research agents, `note`, `intake`, `watch` and a `research-sources` ledger. |
| [`self-learning`](plugins/self-learning) | 0.2.1 | A journal of subagent runs, agents with a persona and goal, and a draft-first lesson loop with a verifier, your approval and a trust level. |
| [`value-ledger`](plugins/value-ledger) | 0.3.0 | Tokens, model mix and cost per session and per subagent, from transcripts, plus outcomes you log and a payoff report. |

55 skills, 20 agents and 71 command-line helpers in all.

## What has been tried live
These plugins were built test-first, and the tests cover the scripts and the key rules in each skill. Live use is thinner, and the notes below say where.
- `research`: `ask` ran live once on a small question.
- `design`: run once live as a dry run with no machine. `video-explainer` has not been run, and FreeCAD, CadQuery, Manim and Kokoro were not run by the tests.
- `self-learning`: lessons are stored but not yet given to agents. A live review ran, and no lesson came out of it.
- `docs-writing`: the `teach` quizzes were checked in Chrome, WebKit and Safari. Firefox is untested.

## What the hooks do
Installing a plugin adds its hooks to every project you open. They are local scripts that run through `scripts/pyrun`, outside Claude Code's sandbox, with your permissions. A small `SessionStart` hook in each plugin (`hooks/export_path.sh`) does one thing: it adds that plugin's `scripts/` folder to the PATH of Claude Code's shell commands. Each plugin's README lists what its hooks read and write. To switch one plugin off, run `/plugin disable <plugin>@value-harness`.

| Plugin | What its hooks do |
|---|---|
| `utility` | Keep the STATE log and handoff files in `WORKDIR/`, check agent briefs, scan your prompt for pasted secrets, and restart a session when you ask (`/utility:fresh`, `/utility:refresh`). |
| `version-control` | Run the git guard before Bash calls and file edits. It denies pushes to protected branches, destructive git commands and edits that weaken Claude's sandbox settings. |
| `workflow` | Guard edits and control the loop of `/workflow:afk`. |
| `coding` | Format a Python or TS/JS file after an edit, when the project's `.claude/checks.json` asks for it. |
| `design` | Add the G-code checker's report to Claude's context after an edit of a G-code file. It never blocks. |
| `research` | Deny any launch from `research-lead` except the two researcher agents. |
| `self-learning` | Record each subagent run in a journal, in every project. |
| `value-ledger` | Read changed transcripts under `~/.claude/projects` after a session or subagent ends, and update the usage and cost ledger. |

`docs-writing` has no hooks.

## How the plugins work together
- **Brief contract.** Every plan, slice, handoff, agent goal and subagent prompt has `## OBJECTIVE`, `## CONTEXT` and `## DONE-WHEN`. `brief-lint` checks it.
- **WORKDIR.** Working files live in `WORKDIR/<YYYY-MM-DD-slug>/` in each project: STATE, WORK-PLAN, handoffs, research, reports and inputs. WORKDIR is gitignored.
- **Routing.** `plugins/utility/data/routing.json` is the one source for tiers (model and effort). The agents, the routing rule and the `delegate` skill are generated from it.
- **Runtime.** Python 3.9 standard library only. Hooks run through `scripts/pyrun`, which finds `python3`, `py -3` or `python`.

## Local development
```sh
claude plugin marketplace add ~/path/to/harness-haveli
claude plugin install utility@value-harness
```
A local-folder marketplace loads in place. After an edit, run `/reload-plugins`.

```
.claude-plugin/marketplace.json   marketplace catalog
plugins/<name>/                   one plugin each
shared/                           canonical Python modules, vendored into plugins/*/lib/_vendor/
scripts/                          sync_shared.py, check_all.py
.changes/<plugin>/*.md            changelog fragments, compiled at release
.out-of-scope/                    ideas we decided not to build, and why
docs/assets/                      the images in this README
```
```sh
python3 -I scripts/sync_shared.py          # after editing shared/
python3 -I scripts/check_all.py            # tests, vendor drift, validators, budget
claude plugin validate --strict .
```
Never edit `plugins/*/lib/_vendor/` by hand. Edit `shared/` and sync.

## Contributing and security
- **Bugs and requests.** Open one at [Issues](https://github.com/kamal-here/harness-haveli/issues/new/choose), or run `/version-control:issue bug` or `/version-control:issue feature` to draft one without secrets, personal paths or emails.
- **Pull requests.** See [`CONTRIBUTING.md`](CONTRIBUTING.md).
- **Vulnerabilities.** Report them privately, as [`SECURITY.md`](SECURITY.md) says. Do not open a public issue.

## License
MIT. See [`LICENSE`](LICENSE). Sources we learned from are listed in [`CREDITS.md`](CREDITS.md); Apache-2.0-derived files are listed in [`NOTICE`](NOTICE).
