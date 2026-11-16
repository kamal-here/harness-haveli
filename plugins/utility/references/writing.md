# Writing for agents

Rules for any text an agent reads: skills, agent prompts, rules, briefs, handoffs. skill-manager loads this file before it writes or edits one. Three things enforce it: `doc-lint`, the fresh `reviewer` and the eval cases.

adapted-from: mattpocock/skills writing-for-agents and SKILL-MECHANICS (MIT). The ideas are theirs; the wording, the budgets and the checks are ours. See `CREDITS.md`.

## The two loads
Every line you add spends one of two budgets.

- **Context load**: text that sits in the window every turn, such as a skill description, an agent description or a context rule. It costs tokens and attention whether or not it fires.
- **Cognitive load**: what the human must remember, such as which commands exist and when to use each. The human is the index.

Text reached only through a pointer escapes context load. Text with no pointer rides on cognitive load. Spend each budget where it buys the most.

## Pointers, not pastes
A context pointer names material outside the window and says when to open it. A skill description is one. A line in `CLAUDE.md` that names a doc is another.

- Name the file path and the trigger. Do not paste the file.
- Put the leading word first. The first words decide whether the agent reaches for the material.
- Give each distinct case one trigger. Synonyms for one case are one case written twice.
- Cut anything the body already says.
- Sharpen a weak pointer before you inline its target. Inline only when a sharper pointer still fails.
- Treat the environment as a source of truth. Do not copy what `--help`, a config file or the directory listing already shows. Write down what no lookup reveals: the reason for a choice, the unwritten convention, the gotcha.

## Trigger-first descriptions
A model-invoked skill needs a description, and it sits in context all session.

- Start with the trigger: `Use when <situation or phrase>.`
- Keep it at 250 characters or fewer. `sm-validate` rejects longer ones (SV121).
- Add one clause for what the skill does. Leave out its internals.
- A user-invoked skill sets `disable-model-invocation: true`. Its description is a one-line summary for the human and costs nothing in context.
- Choose model-invocation only when the agent, or another skill, must reach the skill on its own. If you only ever type it, make it user-invoked.

## Progressive disclosure
Rank every piece of content by how soon the agent needs it.

1. **In-file steps**: what the agent does, in order.
2. **In-file reference**: rules and facts consulted on demand.
3. **Disclosed reference**: a sibling file under `references/`, opened by a pointer.

Rules:
- Keep `SKILL.md` under 500 lines. `sm-validate` rejects more (SV111). Aim for 150.
- Inline what every branch needs. Push behind a pointer what only some branches reach.
- Keep a concept's definition, rules and caveats under one heading.
- Split a long run of steps at a real boundary, such as a hand-off or a subagent, when later steps tempt the agent to rush the current one.
- A router skill, a user-invoked skill that lists the others, cures a pile of commands the human cannot remember.

## Checkable completion criteria
Every step ends on a condition that tells the agent it is done.

- Name a command and its expected result, or a file predicate: `test -f out/report.md`, `exit 0`, `prints OK`.
- Make the criterion exhaustive. "Every modified module is listed" forces more legwork than "produce a list".
- A vague bound such as "until it looks good" invites early stopping. Sharpen the bound first. Hide later steps only if it stays vague.
- The last item of every brief asks for a report with evidence.

## Positive steering
State the behaviour you want. A ban puts the banned act in context and makes it more likely.

- Write `Use one-line comments`, not `Do not write long comments`.
- Keep a prohibition only for a hard guardrail. Pair it with the target behaviour.
- Reach for a word the model already knows (a tight loop, a tracer bullet, a red test) before you coin a term. A coined term needs a definition; a known word carries one.

## Prune no-ops
- Keep each meaning in one place. A copy drifts and inflates the idea's weight.
- Test every sentence: does it change what the agent does compared with having no sentence? If not, delete the whole sentence.
- The test is relative to the model. Settle disputes by running the skill, not by debate.
- Remove stale lines when behaviour changes. Short documents stay true longer.
- Do not add a line "to be safe". Add one after a failure you observed.

## Stable first, volatile last
The prompt cache reuses an unchanged prefix.

- Put fixed text at the top: role, rules, tables.
- Put text that changes per run at the bottom: dates, paths, arguments, `!` command output.
- Do not put a timestamp or a counter near the top of a skill.
- Keep the always-loaded text identical between turns.

## Procedures in STE style
Write steps in a simplified technical English.

- One instruction per sentence. Twenty words or fewer.
- Active voice, imperative mood: `Run sm-validate.`
- One term for one thing. Do not alternate "skill", "command" and "tool".
- Put the condition before the action: `If the exit code is 1, read the first error.`
- Number steps that happen in order. Use bullets for sets.
- Say exactly what to do with each result: fix it, report it, or stop.

## The brief contract
Every plan, slice, handoff, goal and agent prompt has three required sections.

| Section | Holds | Test |
|---|---|---|
| `## OBJECTIVE` | One positive sentence, 40 words or fewer | Can you name the deliverable? |
| `## CONTEXT` | What the agent cannot discover: the why, decisions made, paths | Is every line a pointer or a reason? |
| `## DONE-WHEN` | Checkbox items, each a command with an expected result or a file predicate | Can a stranger run each item? |

Optional sections: `INPUTS`, `OUTPUT` (with a status of `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`), `BOUNDARIES`, `CONSTRAINTS`, `MODEL`, `STOP-IF`, `BUDGET`, `BLOCKED-BY` and `TYPE`.

Check with `brief-lint --kind <agent|plan|slice|handoff|goal> FILE`. A filled example lives in `templates/examples/brief.md`.

## Before you ship a text
1. Run `sm-validate <plugin>` and `doc-lint <file>`.
2. Read every line and ask what changes if it is missing.
3. Check that each pointer names a file that exists.
4. Ask a fresh `reviewer` to read it cold.
5. Run the eval cases for any skill that the model should fire.
