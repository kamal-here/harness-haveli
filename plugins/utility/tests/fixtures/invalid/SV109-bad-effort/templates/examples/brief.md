## OBJECTIVE
Add the `--json` flag to `sm-budget` so it prints one JSON object with the per-plugin estimate and cap.

## CONTEXT
`sm-budget` is the skill-manager tool that keeps always-on token cost under the caps in `plugins/utility/data/budget.json`. Scripts that gate merges need machine-readable output, and the text table is hard to parse. The entry module is `plugins/utility/lib/sm_budget.py`.

## DONE-WHEN
- [ ] `sh plugins/utility/scripts/sm-budget --json --root .` prints valid JSON and exits 0.
- [ ] `/usr/bin/python3 -I -m unittest discover -s plugins/utility/tests -p 'test_sm_budget*.py'` prints `OK`.
- [ ] Report the command output for both items and end with a status line.

## BOUNDARIES
Out of scope: the `--details` flag and any file outside `plugins/utility/lib/` and `plugins/utility/tests/`.

## MODEL
builder / sonnet-medium
