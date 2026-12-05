---
name: design-tokens
description: Write one light and dark token file for a project and check its contrast.
disable-model-invocation: true
argument-hint: "[out folder]"
allowed-tools: Read Glob AskUserQuestion Bash(design-tokens check *)
metadata:
  created_by: skill-manager
  created: 2026-12-05
---
# design-tokens

Write `tokens.json` and `tokens.css` with `design-tokens`. File format: `${CLAUDE_PLUGIN_ROOT}/references/tokens-format.md`.

## Steps
1. Take the out folder from `$ARGUMENTS`. If it is empty, ask for one.
   Done when: you hold one folder path.
2. If the folder already holds `tokens.json` or `tokens.css`, say that `init` replaces both. Ask whether to replace them or use another folder.
   Done when: neither file exists, or the user chose to replace them.
3. Ask which look with AskUserQuestion: `neutral` (recommended), `warm` or `cool`. If the project has a style sheet with CSS variables, ask whether to start from it.
   Done when: you hold one look, and the style sheet path or none.
4. Run `design-tokens init --out '<folder>' --look <look>`. Add `--from-css '<file>'` only for a style sheet the user chose.
   Done when: it exits 0 and prints both written paths. On exit 1, show the failing pairs and ask which colour to change. Change it in a copy of the style sheet, never in the original, and run again from the copy. On exit 2, show the error line and fix only what it names.
5. Run `design-tokens check '<folder>/tokens.json'`.
   Done when: it exits 0 and prints `0 under AA`.
6. Report the two paths, the look, the pair count, and any `not checked`, `skipped` or `kept` line. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the reply holds those items and one status word.
