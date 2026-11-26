---
name: payoff
description: Cost per kind of work, outcomes, untagged spend.
model: sonnet
allowed-tools: Bash(vl-ingest *) Bash(vl-report *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# payoff

Show what recent Claude Code usage cost per outcome kind (revenue, time-saved, reach, quality, none), how much of the spend has no outcome tagged, and which untagged sessions cost most. The argument is the number of days; if none was given, use 30.

Rules:
- Print the tables exactly as `vl-report --payoff` gives them. Do not reword, round, convert or add to them.
- Never state or estimate a savings, a counterfactual, a return or a price of your own. Never divide an estimate by a cost or add estimates of different units. A cost the tables show as `unknown` stays `unknown`.
- The estimates in the tables are what the user recorded; show them as printed and do not invent one.
- A session tagged `none` counts as tagged (the user judged it had no outcome); only a session with no outcome at all is untagged. A session with two outcome kinds appears under both, so the kind rows do not add up to the total.
- Read nothing from the transcripts yourself: `vl-ingest` does that and stores only numbers and ids.
- If a step that writes the data folder (`vl-ingest`) exits 2 with `Operation not permitted`, show that one error line, then the same command as `sh ${CLAUDE_PLUGIN_ROOT}/bin/vl-ingest ...` with the data folder and plugin path filled in as full paths, with the `! ` prefix so the user runs it in their own terminal, and stop.
- `vl-ingest` writes the ledger under the plugin data folder. Before step 1, say so and ask the user to confirm; stop if they decline. If the number of days is unclear or not a whole number, ask for it instead of failing.

## Steps
1. Run `vl-ingest --data "${CLAUDE_PLUGIN_DATA}" --project "$HOME/.claude/projects"`.
   Done when: it exits 0 and printed its `files=... added=...` line. If the projects folder does not exist (exit 2, "cannot read --project"), tell the user there are no Claude Code transcripts to report yet and stop. Any other exit 2 means the data folder cannot be read: show the one error line and stop.
2. Run `vl-report --data "${CLAUDE_PLUGIN_DATA}" --payoff --days N`, with N the number of days.
   Done when: it exits 0 and printed the tables. Exit 2 means a bad argument or price file: show the one error line and stop.
3. Show the output of step 2 unchanged. Add nothing about savings.
   Done when: the reply holds the tables and the lines under them as printed, and no figure that is not in them.
4. If the output says most spend is untagged (the `untagged spend` line shows more than half of the tokens) or that no outcomes were recorded, tell the user to tag sessions with `/value-ledger:log`, so the next payoff table can show them.
   Done when: the hint is given in that case and left out otherwise.
