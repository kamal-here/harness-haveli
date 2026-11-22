---
name: implement
description: Build one slice test-first from its brief, check it and report. Run /coding:implement <slice file>.
disable-model-invocation: true
allowed-tools: Read Grep Glob Edit Write Bash(code-check *) Bash(code-redfirst *) Bash(wf-gate *) Bash(util-state *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# implement

Build the one slice the user names, a behaviour at a time, and show that its DONE-WHEN items pass. The argument is the path of a slice file with OBJECTIVE, CONTEXT, DONE-WHEN and BOUNDARIES sections. If no path was given, ask for it.

Rules:
- Edit only the paths in BOUNDARIES. Anything outside them is out of scope: stop and ask.
- Never edit a test to make it pass. Change the code.
- Cover one behaviour per cycle, with a new id per cycle.

## Steps
1. Read the slice file. Read `CODING_STANDARDS.md` when it exists at the repo root, and apply it; do not copy it into the slice or into your notes.
   Done when: you can quote the OBJECTIVE, list the DONE-WHEN items and the BOUNDARIES paths, and have named the standards file or noted that none exists.
2. Split the OBJECTIVE into behaviours, each small enough for one test. Put them in order, the simplest first.
   Done when: the list is written, one sentence per behaviour.
3. For each behaviour, follow `/coding:tdd` per behaviour, with the steps below as its detail. Pick an id such as `parse-empty-input` and a test command as an argv list. Write one test at the public interface and no code that makes it pass. Run `code-redfirst red <id> -- <test command>`.
   Done when: it exits 0, which means the test failed, and the failure message shows the behaviour that is missing, not a typo or an import error. Exit 1 means the test passed before any change: stop and ask the user. Exit 2 means the command did not run: fix the command and try again.
4. Write the smallest change that makes the test pass. Leave every test as it is. Run `code-redfirst green <id> -- <test command>` with exactly the argv of the red step.
   Done when: `green` exits 0 and no test file changed after the red step. Then repeat steps 3 and 4 for the next behaviour.
5. Run `code-check --lang <lang>` on the changed files, where `<lang>` names the language of the files you changed (`code-check --help` lists the names, or pass the files and it reads their extensions). Run it once per language when you changed more than one.
   Done when: every `code-check` run exits 0. Exit 3 means no check is configured: run the test commands instead and say so in the report.
6. Run `wf-gate <slice file> --cwd .` only when the workflow plugin is installed. If `wf-gate` is not on the PATH, skip it and check each DONE-WHEN item by hand: run its command and read the output.
   Done when: `wf-gate` exits 0, or, without workflow, every checkable item was run by hand and passed. Exit 1 means an item failed: fix the code and run it again. Exit 2 is a usage error and exit 3 means no checkable item: say which in the report.
7. Report the files changed, the test counts, the result of each DONE-WHEN item and the output of `code-redfirst status` for each id. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the report lists the files, the counts, every DONE-WHEN item with its result and one status line.
