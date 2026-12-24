---
name: implement
description: "Build one slice test-first from a slice file"
allowed-tools: Read Grep Glob Edit Write Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-check" *) Bash("${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" *) Bash(wf-gate *)
metadata:
  created_by: skill-manager
  created: 2026-11-23
---
# implement

Build the one slice the user names, a behaviour at a time, and show that its DONE-WHEN items pass. The argument is the path of a slice file with OBJECTIVE, CONTEXT, DONE-WHEN and BOUNDARIES sections. If no path was given, or the request is a bug fix or a lone test (use `/coding:diagnose` or `/coding:tdd`), ask for the slice file and do nothing else.

Rules:
- Edit only the paths in BOUNDARIES. Anything outside them is out of scope: stop and ask.
- Never edit a test to make it pass. Change the code.
- Never edit the slice file or its status. Never merge, push or switch branch: the user does that.
- Cover one behaviour per cycle, with a new id per cycle.

## Steps
1. Read the slice file. Read `CODING_STANDARDS.md` when it exists at the repo root, and apply it; do not copy it into the slice or into your notes.
   Done when: you can quote the OBJECTIVE, list the DONE-WHEN items and the BOUNDARIES paths, and have named the standards file or noted that none exists.
2. Split the OBJECTIVE into behaviours, each small enough for one test. Put them in order, the simplest first.
   Done when: the list is written, one sentence per behaviour, and the user confirmed it before you wrote any code.
3. For each behaviour, follow `/coding:tdd` per behaviour, with the steps below as its detail. Pick an id such as `parse-empty-input` and a test command as an argv list. Write one test at the public interface and no code that makes it pass. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" red <id> -- <test command>`.
   Done when: it exits 0, which means the test failed, and the failure message shows the behaviour that is missing, not a typo or an import error. Exit 1 means the test passed before any change: stop and ask the user. Exit 2 means the command did not run: fix the command and try again.
4. Write the smallest change that makes the test pass. Leave every test as it is. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" green <id> -- <test command>` with exactly the argv of the red step.
   Done when: `green` exits 0 and no test file changed after the red step. If `green` says its command differs, use the argv of the red step. Then repeat steps 3 and 4 for the next behaviour.
5. Run `"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" <changed files>`, listing every file you changed. It reads the language from each extension. `--lang <lang>` with no files checks the whole project instead (`"${CLAUDE_PLUGIN_ROOT}/scripts/code-check" --help` lists the names).
   Done when: `code-check` exits 0. Exit 1 means a step failed: fix the code and run it again. Exit 3 means no check is configured: run the test commands instead and say so in the report.
6. Run `wf-gate <slice file> --cwd .` only when the workflow plugin is installed. If `wf-gate` is not on the PATH, skip it and check each DONE-WHEN item by hand: run its command and read the output. An item that no command can check (`wf-gate` lists it as manual), other than one that only asks for the report of step 7: stop and ask the user how to check it. Do not invent a check for it.
   Done when: `wf-gate` exits 0 and every manual item is either the report or settled with the user, or, without workflow, every item was run by hand and passed. Exit 1 means an item failed: fix the code and run it again. Exit 2 is a usage error and exit 3 means no checkable item: say which in the report.
7. Report the files changed, the test counts, the result of each DONE-WHEN item and the output of `"${CLAUDE_PLUGIN_ROOT}/scripts/code-redfirst" status` for each id. End with `DONE`, `DONE_WITH_CONCERNS`, `BLOCKED` or `NEEDS_CONTEXT`.
   Done when: the report lists the files, the counts, every DONE-WHEN item with its result and one status line.
