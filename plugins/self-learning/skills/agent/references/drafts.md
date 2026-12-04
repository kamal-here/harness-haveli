# Draft shapes

Fill every `<placeholder>`. Each file stays under 16 KiB.

## SOUL.md
Who the agent is. Its text becomes the top of the agent file.

```markdown
# Soul

<Role and tone, in one or two sentences.>

## Priorities
- <What it puts first.>

## Never
- <What it must not do.>
```

## GOAL.md
The brief contract. `money_path` is required: write `false` only when the user said the agent is not on a money path. A missing or any other value counts as money path.

```markdown
---
money_path: <true or false>
---
## OBJECTIVE
<One positive sentence, 40 words or fewer: the outcome to deliver.>

## CONTEXT
<Only what the agent cannot discover: why this matters, decisions already made. Name paths.>

## DONE-WHEN
- [ ] <A command and its expected result, or a file predicate.>
- [ ] <Report the evidence and one status line.>
```
