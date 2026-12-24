---
name: report
description: Claude Code tokens and cost by model or subagent.
model: haiku
allowed-tools: Bash(vl-ingest *) Bash(vl-report *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# report

Show where Claude Code usage went in the last N days: tokens, share of all tokens and cost, by model (main session and subagents), by subagent type and for the top sessions. The argument is the number of days; if none was given, use 7.

Rules:
- Print the tables exactly as `vl-report` gives them. Do not reword, round or add to them.
- Never state or estimate a savings, a counterfactual or a price of your own. A cost the tables show as `unknown` stays `unknown`.
- Read nothing from the transcripts yourself: `vl-ingest` does that and stores only numbers and ids.
- If a step that writes the data folder (`vl-ingest`) exits 2 with `Operation not permitted`, show that one error line, then the same command as `sh ${CLAUDE_PLUGIN_ROOT}/scripts/vl-ingest ...` with the data folder and plugin path filled in as full paths, with the `! ` prefix so the user runs it in their own terminal, and stop.
- `vl-ingest` writes the ledger under the plugin data folder. Before step 1, tell the user that and ask the user to confirm; if they decline, stop. If the user gave a number of days that is not a whole number, ask for it instead of failing; if none was given, keep the default above.

## Steps
1. Run `vl-ingest --data "${CLAUDE_PLUGIN_DATA}" --project "$HOME/.claude/projects"`. `--project` takes a projects folder and reads every session and subagent transcript under it; it can be given again for another folder.
   Done when: it exits 0 and printed its `files=... added=...` line. If the projects folder does not exist (exit 2, "cannot read --project"), tell the user there are no Claude Code transcripts to report yet and stop. Any other exit 2 means the data folder cannot be read: show the one error line and stop.
2. Run `vl-report --data "${CLAUDE_PLUGIN_DATA}" --days N`, with N the number of days.
   Done when: it exits 0 and printed the tables. Exit 2 means a bad argument or price file: show the one error line and stop.
3. Show the output of step 2 unchanged. Add nothing about savings.
   Done when: the reply holds the tables and the note lines (unknown cost, undercount, undated) as printed, and no figure that is not in them.
