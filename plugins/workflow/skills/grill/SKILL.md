---
name: grill
description: Ask you one multiple-choice question at a time about an idea, then write the answers as a plan brief that /workflow:to-work-plan can use.
disable-model-invocation: true
argument-hint: "[topic] [--max N]"
model: opus
effort: high
allowed-tools: Read Grep Glob Write Agent AskUserQuestion Bash(brief-lint *) Bash(util-work *) Bash(util-state *) Bash(date *)
metadata:
  created_by: skill-manager
  created: 2026-11-19
---
# grill

Ask the user one question at a time until the plan is clear, then write `WORKDIR/<work>/WORK-PLAN/grill-<YYYYMMDD-HHMM>.md` as a plan brief. Write only that file. The next step is `/workflow:to-work-plan <that file>`.

## Rules for every question
- Ask with AskUserQuestion, one question per turn. Never batch two questions.
- Offer 2 to 4 options. Put your recommended option first, label it `(Recommended)`, and give a one-line reason in its description.
- Answer from the code first. If Grep, Glob or Read can settle a question, settle it there and do not ask.
- Ask the question whose answer unlocks the most others. Walk one branch of the decision tree to its end before you open the next.
- Challenge a term that clashes with `GLOSSARY.md`. Offer the glossary term as the recommended option.
- After each answer, run `util-state add --kind decision --source user "grill: <question> -> <answer>"`.
- Keep a numbered list in memory: question, answer, one-line why.

## Steps
1. Read the arguments. `--max N` sets the question limit, default 25, allowed 5 to 100. Everything else is the topic. If N is outside 5 to 100, ask the user for a valid N.
   Done when: you hold the topic (or know to ask for it) and a limit between 5 and 100.
2. Find the work folder. Run `util-work path work_plan`.
   If it prints no path, ask the user to run `/utility:work new <slug>` first, then stop.
   If this session is already long, say once that `/utility:fresh` gives a cleaner start, and go on.
   Done when: you hold the absolute path `<DIR>` of a WORK-PLAN folder.
3. Load context. Read `GLOSSARY.md` (repo root) and `inputs/*` of the work folder when they exist. If you hold the topic, launch the `utility:scout` agent for a one-page summary of the code the topic touches. Give it a short brief with these headings, filled in:
   ```
   ## OBJECTIVE
   Summarise, in one page, the code that `<topic>` touches.
   ## CONTEXT
   - The topic: `<topic>`. The repo root: `<root>`.
   ## DONE-WHEN
   - [ ] The reply lists `path:line` entries with a one-line note each.
   - [ ] The final report ends with one status line.
   ```
   If the topic is empty, skip the scout. Ask for the topic as your first question, then launch it.
   Done when: you can state, in one sentence, what you still need to learn. If the topic is empty, that sentence is your first question.
4. Grill. Ask questions by the rules above until the end state, the scope, the main decisions and the acceptance checks are clear, or the limit is reached.
   After question 10, 20, 30 and so on, and at the limit, show a summary: the end state so far, the decisions so far, the open points. Then ask with AskUserQuestion: continue (Recommended when open points remain), or stop and write the brief. At the limit, `continue` adds 10 questions.
   Done when: the user chose stop, or no open point remains.
5. Write the brief. Run `date +%Y%m%d-%H%M` for the stamp. Write `<DIR>/grill-<stamp>.md` in the shape of `${CLAUDE_PLUGIN_ROOT}/references/summary-example.md`.
   - OBJECTIVE: the agreed end state in one sentence, 40 words or fewer, with what the user can run or see.
   - CONTEXT: a table of question, answer and why, one row per question asked, then the open points.
   - DONE-WHEN: checkbox items, each a command with an expected result or a file predicate.
   Run `brief-lint --kind plan <file>`.
   Done when: the lint reports 0 errors. On errors, fix the named lines and run it again.
6. Report the file path, the number of questions, the open points, and the next command: `/workflow:to-work-plan <file>`. End with one status line: `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.

User input: $ARGUMENTS
