---
name: html
description: User-invoked: write the report and payoff as one local HTML file. Run /value-ledger:html.
disable-model-invocation: true
model: haiku
allowed-tools: Bash(vl-ingest *) Bash(vl-html *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# html

Write the report and payoff tables of the last N days as one self-contained HTML file (tables and bars, no script, no network). The argument is the number of days; if none was given, use 30. If the user names a file, use it; otherwise use `value-ledger-report.html` in the current folder.

Rules:
- Only run the two commands below. Do not write, edit or read the page yourself, and do not add a figure of your own.
- Never state or estimate a savings, a counterfactual or a return. A cost the page shows as `unknown` stays `unknown`.
- Tell the user the file path. Never open the file, upload it, host it or send it anywhere.
- Put the file path in double quotes in the command, so a space or a shell character in it is not run.
- Read nothing from the transcripts yourself: `vl-ingest` does that and stores only numbers and ids.
- If a step that writes the data folder (`vl-ingest` or `vl-html`) exits 2 with `Operation not permitted`, show that one error line, then the same command as `sh ${CLAUDE_PLUGIN_ROOT}/scripts/<tool> ...` with the data folder and plugin path filled in as full paths, with the `! ` prefix so the user runs it in their own terminal, and stop.

## Steps
1. Run `vl-ingest --data "${CLAUDE_PLUGIN_DATA}" --project "$HOME/.claude/projects"`.
   Done when: it exits 0 and printed its `files=... added=...` line. If the projects folder does not exist (exit 2, "cannot read --project"), tell the user there are no Claude Code transcripts to report yet and stop. Any other exit 2 means the data folder cannot be read: show the one error line and stop.
2. Run `vl-html --data "${CLAUDE_PLUGIN_DATA}" --days N --out FILE`, with N the number of days and FILE the file path.
   Done when: it exits 0 and printed `wrote FILE`. Exit 2 means a bad argument, price file or output path: show the one error line and stop.
3. Tell the user the path of the file and that they can open it in a browser themselves.
   Done when: the reply holds the path and nothing was opened, uploaded or hosted.
