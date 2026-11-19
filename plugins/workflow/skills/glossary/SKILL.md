---
name: glossary
description: Build and keep a project glossary (GLOSSARY.md at the repo root) from the words your code already uses, with your confirmation for every term.
disable-model-invocation: true
argument-hint: "[scan|update|check]"
model: sonnet
effort: medium
allowed-tools: Read Grep Glob Write Edit AskUserQuestion Bash(wf-glossary *) Bash(sh *wf-glossary *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# glossary

Keep `GLOSSARY.md` at the repo root: one table of the terms this project uses, so people and agents use one word for one thing. The file is committed with the project. Never rename code, and never edit any file except `GLOSSARY.md`; a suggested rename is only a row in the table.

The tool is `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-glossary`. The table header is exactly `| Term | Meaning | Use in code as | Avoid |`.

## Steps
1. Read the argument: `scan`, `update` or `check`. With no argument, use `update` when `GLOSSARY.md` exists and `scan` when it does not. Any other word: ask which of the three the user means.
   Done when: you hold one mode.
2. Mode `check`. Run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-glossary check GLOSSARY.md`. Show its output. If the file is missing, say so and offer `scan`. Then go to step 7.
   Done when: the command's output is shown.
3. Mode `scan` or `update`. Run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-glossary scan --root . --limit 60 --json`. In `update`, read `GLOSSARY.md` first (if it is missing, work as `scan`) and drop every candidate whose term already has a row, compared without case.
   Done when: you hold a candidate list with counts and top files.
4. Choose terms. Ask with AskUserQuestion, `multiSelect: true`. Offer at most 3 candidates per question, highest counts first, plus the option "None of these" (a question allows 4 options). Continue until all candidates are shown or the user picks "Other" and says stop.
   Done when: you hold the list of terms the user picked.
5. Draft meanings. For each picked term, Read the top files and write one line a newcomer understands: what it is in this project, in plain words. Then fill `Use in code as` (the identifier form the code already uses) and `Avoid` (synonyms the code does not use; leave it empty when none). Show the draft table and ask with AskUserQuestion: write it (Recommended), edit a row, or drop a row. Repeat until the user picks write.
   Done when: the user confirmed the table.
6. Write `GLOSSARY.md`. In `scan`, write a new file: a `# Glossary` heading, one intro sentence, then the table sorted by term. In `update`, add the new rows to the existing table in term order and change no other row. If a file exists in `scan`, ask before you overwrite it.
   Done when: the file holds the confirmed rows.
7. Run `sh ${CLAUDE_PLUGIN_ROOT}/bin/wf-glossary check GLOSSARY.md`. On errors, fix the named lines and run it again.
   Done when: the command prints `ok`.
8. Report the mode, the terms added, and the check result. Tell the user `GLOSSARY.md` is theirs to commit. End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

User input: $ARGUMENTS
