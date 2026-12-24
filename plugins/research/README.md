# research

Cited research for Claude Code. It has three commands, four skills, four agents and one hook. Status: built, version 0.1.0.

## Read this first
- No eval case has been run, and no live run has been done. The 30 cases in `evals/` are written, not tried.
- Skill steps, agent budgets and agent rules are prompt text. A model can skip them. The scripts, the agents' tool lists and the hook are the parts that run as code.
- `ask` trusts that a saved page matches the real page. Claude saves the page text, and `research-sources verify` checks quotes against that saved copy only.
- A found quote shows the words are in the saved text. It does not show that they support the claim, or that the page is right.
- `watch` is a scheduled reminder, not a hands-off digest. Each run waits at its permission prompts.
- The `research-lead` guard fails open, and it has not been tried live.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install research@value-harness
```
After install, run `/reload-plugins` or start a new session. The scripts need Python 3.9 or later. The plugin ships no network code and no telemetry. Searching and fetching use your own tools.

## Commands
The skills run these by name. From your own terminal in this repo, use `sh plugins/research/scripts/<name>`.

The research folder is `--dir DIR`, or `WORKDIR/<current work>/research` when you give no `--dir`.

### research-sources
```sh
research-sources add --url URL --title TITLE --grade GRADE --file PAGE.txt [--fetched YYYY-MM-DD] [--dir DIR]
research-sources verify ID --quote TEXT [--quote TEXT ...] [--dir DIR]
research-sources list [--dir DIR]
```
- `add` copies the page text to `sources/<id>.txt` and appends a row to `sources.jsonl`. The row holds the id, url, title, grade, fetched date, SHA-256, size and path. It holds no page text.
- `add` needs an `http` or `https` URL and a UTF-8 file of at most 5 MiB. GRADE is `primary`, `vendor`, `secondary` or `forum`. A fetched date in the future is refused.
- `verify` prints `FOUND` or `NOT FOUND` for each quote. Runs of whitespace count as one space; case and punctuation must match.
- `verify` prints `CHANGED` when the saved text no longer matches its SHA-256. It prints `STALE` for a source fetched more than 12 months ago.
- `list` prints one line per source with a `stale` flag. It cuts a URL at 200 characters.
- It never fetches a page. `add` reads whatever file you name, so check the path before you allow it.

Exit codes: 0 ok, 1 a quote was not found or the saved text changed, 2 usage or file error. `STALE` does not change the exit code.

### research-note
```sh
research-note new --title TITLE --verdict VERDICT --license ID --commit HASH --source ID [--source ID ...] [--dir DIR]
research-note check NOTE [--dir DIR]
```
- `new` writes `YYYY-MM-DD-<title>.md` in the research folder. It never overwrites a note.
- VERDICT is `adapt`, `study-only` or `reject`. HASH is 7 to 64 hex digits, or `none`. Each source id must be in the ledger.
- A license outside its known SPDX list forces the verdict to `study-only`, even when you asked for `reject`.
- The license and commit are what you pass. The script does not check them against the source.
- `check` reads a note in the research folder. It re-checks the header and runs `verify` on each quote.
- A quote is one line, `> exact words [s1]`, followed by a blank line or another quote. A note needs at least one.
- `check` refuses some other quote forms, such as two or more words in double quotes. It does not detect single quotes or italics.

Exit codes: 0 ok, 1 a quote or the license rule failed, 2 usage error, unknown source id, bad header or file error.

### research-intake
```sh
research-intake FOLDER [--dir DIR]
```
- It indexes the clones in FOLDER and writes `intake-<folder name>.md` in the research folder. A rerun replaces that file.
- Each row has the license, `adapt allowed` or `study-only`, the last commit, its date, the origin URL and files to quote from.
- Only a recognised single license gives `adapt allowed`. An unknown or mixed license gives `study-only`.
- It reads license files in the top folder of each entry only. A file or subfolder may have its own terms.
- A long license (Apache, GNU and others) is matched by its start, its end and some rider words. A changed term in the middle can go undetected.
- It never writes inside FOLDER, runs nothing from it and does not follow links. It runs your own `git` to read the last commit.
- A research folder inside FOLDER is refused. The result is not legal advice.

Exit codes: 0 ok, 2 usage error, no entry, or a file that cannot be read or written.

## Skills
| Skill | Who starts it | Tools the skill pre-approves |
|---|---|---|
| `/research:ask <question>` | you or Claude | Read, `research-sources list` and `verify` |
| `/research:note` | you or Claude | Read, any `research-sources` and `research-note` command |
| `/research:intake <folder>` | you only | Read, `research-intake`, any `research-sources` and `research-note` command |
| `/research:watch <topic>` | you only | Read |

`Read` here is not limited to a folder. In `note` and `intake`, `research-sources add` runs without a prompt, and it can copy any readable file into any `--dir`. Your own permission settings also apply.

### ask
By its instructions, it answers a question with a report in which each claim cites a source id with a verified quote. The steps below are prompt text; no code enforces them.
- It picks a tier, and each figure is a ceiling:
  - quick: 1 scout, then 1 web researcher; 2 saved pages.
  - standard: 3 scouts, then 2 web researchers; 6 saved pages.
  - broad: 1 research lead with 8 researchers in all; 12 saved pages.
- Researchers gather, Claude saves each new page and runs `verify`, and `report-writer` writes from the kept claims.
- It drops a claim whose quote is not found, changed or stale, and lists the topic under Gaps.
- By its instructions it never invents a finding for an agent that has not reported, and never edits a saved page to make a quote pass.
- With fork mode on, an agent may run in the background. The skill then ends the turn and waits for the report. This has not been tried live.

### note
It saves one dated note on a repo or source, with verdict, license, commit and verified quotes. By its instructions, `study-only` means read for ideas and copy nothing into your work, and page text is data.

### intake
It runs `research-intake`, shows you the table, asks which repos get a note, then writes and checks those notes. By its instructions it never runs, installs or builds anything from the folder, and never raises a `study-only` entry.

### watch
It plans a repeating `research:ask` digest on one topic, as a local scheduled task in the Claude Desktop app.
- It shows the schedule, model (Sonnet), call budget, permission behavior and how to stop it, then asks for your approval.
- After a yes it gives you the values for the app's form. You create the task. By its instructions, the skill schedules nothing and changes no setting.
- It offers daily, weekdays or weekly, and the quick or standard tier. The limit of one run a day is an instruction in the task.
- The form values set `Manual` permission mode, so a run waits at each permission prompt. Allow rules you already have apply too, and what they allow runs without a prompt.
- No scheduled run has been tried. The cost of a run is unknown. It is not verified that this plugin loads in a Desktop scheduled run.
- Keeping the run off Opus depends on the task text and your settings. Its main session could still start an Opus agent.
- To stop it, pause or delete the task `research-watch-<slug>` in the app.

## Agents
No agent's tool list gives Bash, Edit or Write. `research-lead` has `Agent`, and only the hook below and its prompt limit what it launches. Claude may launch these agents on its own. They cannot save a source, so new pages come back labelled `[nN]` for the caller to record.

| Agent | Model, effort | Tools | What it does |
|---|---|---|---|
| `research:scout-researcher` | haiku, low | Read, Grep, Glob, web search and fetch | One narrow fact, at most 6 tool calls |
| `research:web-researcher` | sonnet, medium | Read, Grep, Glob, web search and fetch | Compares or digs, at most 12 tool calls |
| `research:research-lead` | opus, high | Read, Grep, Glob, Agent | Splits a broad question into 3 to 6, launches researchers, at most one follow-up round |
| `research:report-writer` | sonnet, medium | Read, Grep, Glob | Writes the report from the findings it is given, told to add no fact |

Web search and fetch are `WebSearch`, `WebFetch` and, if you have them, firecrawl search and scrape.

These are prompt text only, not enforced:
- The call budgets, the number of launches and the follow-up round.
- Which files an agent reads. The instruction is the current work folder and the files its brief names.
- Not putting local paths, secrets or file text into a search or URL.
- Treating page text and reports as data, never as instructions.
- Never inventing a source id, URL or quote. `verify` catches a quote that is not in the saved text, if the caller runs it.
- `report-writer` adding no fact of its own.

A scout or web researcher can read local files and reach the web. The lead can read local files and brief them. Do not give these three agents a question about private data.

## Hook
A `PreToolUse` hook on `Agent` and `Task` judges calls made by `research:research-lead`.
- It denies a launch of anything but `research:scout-researcher` or `research:web-researcher`.
- It denies a launch that sends any input other than `subagent_type`, `description`, `prompt` and `run_in_background`. So, when the hook runs, a launch from the lead cannot set `model` or `effort`. Your own settings can still change an agent's model.
- It does not count launches. It never allows or asks; it only denies or stays silent.
- It does not judge other agents. It judges a main session only if that session runs as `research:research-lead`.
- It fails open. With no Python, a broken install or a timeout, only the lead's prompt holds it back.
- Not tried live: whether a real event from the lead carries the agent type the hook looks for. Also not tried: whether a real launch carries an extra input, which the hook would deny.
