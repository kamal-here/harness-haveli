---
name: diagnose
description: "Bug or wrong behaviour: find cause, fix test-first"
allowed-tools: Read Grep Glob Edit Write Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *) Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *) Bash(util-state *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# diagnose

A bug hunt ends in two things: a test that failed before the fix, and a fix that makes it pass. Test one hypothesis at a time, so each run tells you something. Pick an id such as `crash-on-empty-name` and a test command as an argv list. Give that same test command to `red` and to `green`.

Rules:
- Test one hypothesis at a time, cheapest first.
- Never edit a test to make it pass. Change the code.
- Log each hypothesis and its result with `util-state add --kind fact`.

## Steps
1. Reproduce the bug with one command you can run again.
   Done when: you can quote the command and the wrong output it gives.
2. Shrink the input: cut data, options and steps until the bug still shows and nothing else is left.
   Done when: the command still shows the bug on the smaller input.
3. List 3 or more hypotheses and order them by cost, cheapest check first.
   Done when: the list is written with the check for each.
4. Test the first hypothesis, then the next, one at a time. After each, run `util-state add --kind fact` with the hypothesis and whether it held. After 3 failed hypotheses, stop and suggest the `utility:debugger` tier to the user.
   Done when: one hypothesis held, or you stopped after 3 failed ones and named `utility:debugger`.
5. Write one test for the cause, at the public interface. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red <id> -- <test command>`.
   Done when: it exits 0, which means the test failed, and the failure message shows the bug from step 1, not a typo or an import error. Exit 1 means the test passed before any fix: stop and ask the user. Exit 2 means the command did not run: fix the command and try again.
6. Write the smallest fix. Leave every test as it is.
   Done when: the fix is saved and no test file changed after step 5.
7. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green <id> -- <test command>` with exactly the argv of the red step. Then run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" --lang <lang>`, where `<lang>` names the language of the files you changed (`"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" --help` lists the names).
   Done when: `green` exits 0 and `code-check` exits 0. Exit 3 from `code-check` means no check is configured: run the test command instead.
8. Report the id, the cause, the files changed and the output of `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" status <id>`. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the report names the id, the cause, the files and one status line.
