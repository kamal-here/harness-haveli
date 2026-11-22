# checks.json format

`code-check` reads `.claude/checks.json` in the project folder. Without that file it prints `nothing to run` and exits 3.

## Shape

```json
{
  "preset": ["python", "ts-js"],
  "python": {"test": ["python3", "-m", "unittest", "-v"]},
  "ts-js": {"lint": ["npx", "--no-install", "eslint", "--max-warnings", "0"]}
}
```

- `preset` is one name or a list. Each names a file in `plugins/coding/data/presets/`: `python` and `ts-js`. An unknown name exits 2.
- A language section (`python`, `ts-js`) holds up to three steps: `format`, `lint`, `test`. Each is an argv list, run as written with no shell. A string is ignored.
- A step in a language section replaces the same step from the preset. The other preset steps stay.
- Without a `preset`, only the steps you wrote run.

## Presets

| Preset | format | lint | test |
| --- | --- | --- | --- |
| `python` | `ruff format` | `ruff check` | `python3 -m unittest` |
| `ts-js` | `npx --no-install prettier --write` | `npx --no-install eslint` | `node --test` |

Format and lint get the files named on the command line, or `.` with `--lang`. Test never gets files. An override runs exactly as written and gets no files added.

## Language

`code-check FILE` picks the language from the extension: `.py` is python; `.ts .tsx .js .jsx .mjs .cjs` are ts-js. `--lang python` or `--lang ts-js` names it directly. Files of both languages in one call run both presets.

## Output and exit codes

One line per step: `pass <step>`, `fail <step> (exit N)`, `timeout <step> (after Ns)` or `skip <step>: <tool> not installed`. The last line is `code-check: pass`, `code-check: fail` or `code-check: nothing to run`.

A preset step whose tool is not on PATH is skipped and does not fail the run. For `npx` steps the tool is `prettier` or `eslint`, found on PATH or in `node_modules/.bin`. A step you wrote yourself is never skipped; if its program cannot start, it fails.

Each step has a timeout, 120 seconds by default, set with `--timeout SECONDS`. A step that runs longer is killed with its child processes and counts as a failure.

| Exit | Meaning |
| --- | --- |
| 0 | every step that ran passed |
| 1 | a step failed, timed out or could not start |
| 2 | usage error: no language, unknown language or preset, bad config, bad timeout |
| 3 | nothing to run: no config, no steps, or every step skipped |
