---
name: log
description: User-invoked: tag this session with an outcome and your own estimate. Run /value-ledger:log.
disable-model-invocation: true
model: haiku
allowed-tools: AskUserQuestion Bash(vl-outcome *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# log

Record what this session achieved, in the user's own words and numbers: revenue, time saved, reach, quality, or nothing. One line goes to the local outcomes file.

Rules:
- Never invent an estimate. Every number, unit and confidence comes from the user's answers; if they give none, record kind `none` or stop.
- Never print a savings, a counterfactual or a price figure of your own. Show only the confirmation line `vl-outcome` printed.
- Keep a note short and plain. Never put a key, a token, a password or private text in it. If `vl-outcome` refuses a note as a secret, ask for a different note and do not repeat the refused text. Never repeat the note or the estimate in any message; only the confirmation line goes back.
- Quote every value you pass to `vl-outcome` in single quotes. A note, unit or session id that holds a single quote, backtick, `$`, backslash or newline is not passed: ask for plain text instead.
- If a step that writes the data folder (`vl-outcome add`) exits 2 with `Operation not permitted`, show that one error line, then the same command as `sh ${CLAUDE_PLUGIN_ROOT}/scripts/vl-outcome ...` with the data folder and plugin path filled in as full paths, with the `! ` prefix so the user runs it in their own terminal, and stop. Keep the single-quoted values in the log command; it is the one case where the note and estimate go back in a message.

## Steps
1. Session id: use `${CLAUDE_SESSION_ID}`. If it reads as empty, still shows the literal text `${CLAUDE_SESSION_ID}` or is not a real id, ask the user to paste the session id they want to tag.
   Done when: you hold one session id.
2. Ask with AskUserQuestion: kind (revenue, time-saved, reach, quality, none), recommended option first, the one the user most likely means. If the user says none, skip to step 5 with kind `none`.
   Done when: the user picked one kind.
3. Ask with AskUserQuestion for the estimate (a plain number such as 2 or 2.5) and the unit (for example hours, USD, people, minutes). Offer the common units for the kind, recommended first, and let the user type their own. Do not suggest a number.
   Done when: the user gave a number and a unit.
4. Ask with AskUserQuestion for the confidence: low, medium, high. Recommend `low` unless the user said they measured it.
   Done when: the user picked one.
5. Run `vl-outcome add --data "${CLAUDE_PLUGIN_DATA}" --session '<id>' --kind <kind> --estimate '<N>' --unit '<U>' --confidence <C>`, with `--note '<short note>'` only if the user gave one. For kind `none` leave out `--estimate`, `--unit` and `--confidence`.
   Done when: it exits 0 and printed `recorded ...`. Exit 2 means a refused value or an unusable data folder: show the one error line, fix only what it names with the user, or stop.
6. Show the `recorded` line. Add nothing about savings.
   Done when: the reply holds that line and no figure the user did not give.
