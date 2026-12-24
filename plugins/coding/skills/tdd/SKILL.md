---
name: tdd
description: "Build or fix test-first: red, green, refactor"
allowed-tools: Read Grep Glob Edit Write Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *) Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *)
metadata:
  created_by: skill-manager
  created: 2026-11-22
---
# tdd

One cycle proves one behaviour: a test fails, the smallest fix makes it pass, then the code gets cleaner. `code-redfirst` keeps the proof. Pick an id for the cycle, such as `parse-empty-input`, and a test command as an argv list, such as `python3 -m unittest tests.test_parse`. Give that same test command to `red` and to `green`: `green` fails when its command differs from the one in `red`.

Rules:
- Cover one behaviour per cycle. Start the next behaviour in a new cycle with a new id.
- Test at the public interface: call the code the way its users do, not its private helpers.
- Never edit a test to make it pass. Change the code. Change a test only when the wanted behaviour changed, then start a new cycle.
- Never edit a record. `code-redfirst` writes it in the work folder, or in a private temp folder.

## Steps
1. Name the behaviour in one sentence and find the test file and the public interface it uses.
   Done when: you can quote the sentence and name the test file.
2. Write one test for that behaviour. Write no code that makes it pass.
   Done when: the test is saved and calls the public interface.
3. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red <id> -- <test command>`.
   Done when: it exits 0, which means the test failed, and the failure message names the missing behaviour, not a typo or an import error. Exit 1 means the test passed before any fix: stop and ask the user, because the behaviour may already exist or the test checks nothing. Exit 2 means the command did not run: fix the command and try again.
4. Write the smallest change that makes the test pass. Leave every test as it is.
   Done when: the change is saved and no test file changed after step 3.
5. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green <id> -- <test command>` with exactly the argv of step 3.
   Done when: it exits 0. If it fails, fix the code and run it again. If it says the command differs, use the argv of step 3.
6. Refactor with the tests green: remove duplication and sharpen names. After each change, run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" --lang <lang>`, where `<lang>` names the language of the files you changed (`"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" --help` lists the names). Run it once per language when you changed more than one.
   Done when: every `code-check` run exits 0. Exit 3 means no check is configured: run the test command of step 3 instead.
7. Report the id, the files changed and the output of `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" status <id>`. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the report names the id, the files and one status line.
