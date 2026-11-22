# coding

Coding discipline for Claude Code. Status: building.

Today: `code-check --lang python [--cwd DIR]` runs the test command from `.claude/checks.json`
(`{"python": {"test": ["python3", "-m", "unittest"]}}`). Exit 0 pass, 1 fail, 2 usage, 3 nothing to run.

The commands in `.claude/checks.json` run as written (argv list, no shell), so only run `code-check` in a project
you trust. There is no timeout yet; a hanging test command hangs `code-check`.
