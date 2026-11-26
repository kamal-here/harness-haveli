# Mechanism picker

Pick the cheapest mechanism that fixes the observed failure. Work down the table and stop at the first row that fits. skill-manager runs this step before it scaffolds anything.

Costs are model-visible always-on tokens, the number `sm-budget` counts. "On use" is paid each time the item fires.

| If the lesson is... | Use | Always-on cost | Example | Scaffold |
|---|---|---|---|---|
| Mechanical: a script can decide pass or fail | **Check** or **hook** | 0 (harness only) | `file_rules` asks before an edit to `.env` | `sm-new check <name>` or `sm-new hook <name>` |
| A pattern in a command, file write, prompt or reply that deserves a warning, question or block | **Guard rule** | 0 until it fires, then at most 300 characters | Warn when a commit message adds a `Co-Authored-By` trailer | `sm-new guard-rule <name>` |
| True on every turn and tiny (three sentences or fewer) | **Context rule** | its body, at most 60 tokens each | "State project facts only from STATE or a source." | `sm-new context-rule <name>` |
| A class of task the model must start by itself | **Model-invoked skill** | about 40 to 70 per skill; the body loads on use | `commit` fires when the user asks to commit | `sm-new skill <name> --model-invoked` |
| A rare task the user starts by hand | **User-invoked skill** | 0 in context; `claude plugin details` still counts it (about 30) | `/utility:work new <slug>` | `sm-new skill <name>` |
| Work that needs its own context window, model, tools or fresh eyes | **Agent** on a routing tier | about 50 to 60 per agent | `reviewer` reads a diff it did not write | `sm-new agent <name> --tier <tier>` |
| A judgement call a reviewer should make | **CODING_STANDARDS** entry | 0; only the reviewer reads it | "Tests assert behaviour, not implementation." | edit `CODING_STANDARDS.md` |
| Navigation: where something lives | **CLAUDE.md pointer** | about 10 to 20 per line, in that project | "Plans live in `WORKDIR/<work>/WORK-PLAN/`." | edit `CLAUDE.md` |

## How to choose
1. Can a script decide? Write the check or hook. It never drifts and costs nothing in context.
2. Does a regex over a command, file or prompt catch it? Write a guard rule. Start at `warn`. Move to `ask` or `block` only after a false-positive run.
3. Does the model need it on every turn? Write a context rule, and count it against the plugin cap.
4. Must the model reach it on its own? Write a model-invoked skill with a trigger-first description.
5. Will the user always type it? Write a user-invoked skill. It costs nothing in context.
6. Does it need a separate window, a different model or a second opinion? Write an agent. Use `data/routing.json` to pick the tier.
7. Is it judgement? Add a standard to `CODING_STANDARDS.md`, and add it only after a review found the same problem twice.
8. Is it only a location? Add a pointer to `CLAUDE.md`.

## Check before you build
- Search `.out-of-scope/` for a past decision against the idea.
- Search existing skills and rules for the same trigger. Extend one before you add another.
- Write the failure you observed in one sentence. If you cannot, wait.
- Native project rules in `.claude/rules/` apply only when a project asks for them. skill-manager edits this repository only.

## Cost checks after you build
- `sm-budget --root .` compares the estimate with the cap in `data/budget.json`.
- `claude --plugin-dir <plugin> plugin details <name>` counts user-invoked skills and leaves out rules and hooks, so treat it as a reference. `sm-budget` is fitted to `/context`.
- A model-invoked skill that never fires is waste. Make it user-invoked or delete it.
