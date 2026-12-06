---
name: agent
description: Use when the user wants a new agent with a goal.
allowed-tools: Read Glob AskUserQuestion
metadata:
  created_by: skill-manager
  created: 2026-12-04
---
# agent

Interview the user, draft SOUL.md (persona) and GOAL.md (the brief contract), and compile them into a project agent file after approval.

Write nothing without the user's explicit approval. Silence, or an answer to another question, is not approval.

## Steps
1. Interview with AskUserQuestion, one question per turn. Offer 2 to 4 options, with the recommended option first and labelled `(Recommended)`. Skip what the user already said. Ask for:
   - the name: lower-case letters, digits and `-`, called `NAME` below;
   - a one-line description of at most 55 characters, trigger first;
   - the outcome, the context it cannot discover, and the checks that show it is done;
   - the money path: does it touch money, trading, payments, credentials or broker keys? Recommend `true` when unsure, and say that `true` keeps its learning manual only;
   - the tools: recommend read-only (`Read, Grep, Glob`);
   - the model and effort, from the table below;
   - the persona: tone, priorities and what it must never do.
   Done when: you hold an answer for each item.
2. Look for what is already there: `${CLAUDE_PLUGIN_DATA}/agents/NAME/` and `.claude/agents/NAME.md` in the project root. Tell the user what a write would replace. Every project shares the data folder by name. If `${CLAUDE_PLUGIN_DATA}/agents/NAME/money_path` exists, the name is a money path: tell the user, and that only `money_path: true` or another name will compile.
   Done when: you know which of the three files exist, and whether the name is a money path.
3. Show both drafts in full in your reply, in the shapes of `references/drafts.md`. Write no file yet.
   Done when: the reply holds SOUL.md and GOAL.md with no `<placeholder>` left.
4. Show the three paths you will write and the `sl-compile` command of step 6. Ask with AskUserQuestion: Approve and write, Change a draft, or Stop. On a change, return to step 3.
   Done when: the user chose Approve and write, or chose Stop and you wrote nothing.
5. Save the approved text unchanged with Write to `${CLAUDE_PLUGIN_DATA}/agents/NAME/SOUL.md` and `${CLAUDE_PLUGIN_DATA}/agents/NAME/GOAL.md`.
   Done when: both files hold the approved text.
6. Run `sl-compile NAME --data "${CLAUDE_PLUGIN_DATA}" --project "ROOT" --model MODEL --effort EFFORT --description 'TEXT'`. `ROOT` is the absolute path of the project root. Keep quotes, `$` and backticks out of `TEXT`. For other tools than the default, add `--tools Read,Grep,...`.
   If it asks for `--allow-wide-tools` or `--overwrite`, name the tools or the file, ask, and add the flag only after the user says yes to that. If it says the name is already a money path, the user decides: keep `money_path: true`, or take another name. Never delete or edit a file to get past it. Any other refusal: fix the cause. A changed draft goes through step 4 again.
   Done when: it prints `wrote` and the path of `.claude/agents/NAME.md`.
7. Report the three paths, model and effort, tools, and whether it is money path (manual only). Say that a new session loads the agent. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the reply holds those items and one status word.

## Model and effort
`sl-compile` accepts these pairs only.

| Pair | For |
|---|---|
| `haiku/low` | search, exact mechanical work |
| `sonnet/low` | tests at agreed seams |
| `sonnet/medium` | ordinary work (recommend this by default) |
| `sonnet/high` | hard work, review |
| `sonnet/xhigh` | money paths: never a cheaper pair |
| `sonnet/max` | a bug nobody can find |
| `opus/high` | planning |
| `opus/max` | security audit |
