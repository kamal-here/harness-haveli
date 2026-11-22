# coding

Coding discipline for Claude Code. Status: building.

Today: `code-check --lang python [--cwd DIR]` runs the test command from `.claude/checks.json`
(`{"python": {"test": ["python3", "-m", "unittest"]}}`). Exit 0 pass, 1 fail, 2 usage, 3 nothing to run.
