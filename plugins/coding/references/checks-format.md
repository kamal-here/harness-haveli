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

One line per step: `pass <step>`, `fail <step> (exit N)`, `fail <step> (cannot start ...)`, `timeout <step> (after Ns)` or `skip <step>: <tool> not installed`. The last line is `code-check: pass`, `code-check: fail` or `code-check: nothing to run`.

A step that comes from a preset is skipped, and does not fail the run, when its program or tool is not installed. For `npx` steps both `npx` and the tool (`prettier` or `eslint`) must be found, on PATH or, for the tool, in `node_modules/.bin`; the skip line names the one that is missing. If every step is skipped, the run exits 3.

A step you wrote in a language section is never skipped, even when it replaces a preset step. If its program cannot start, the line is `fail <step> (cannot start <program>: ...)` and the run exits 1.

`.claude/checks.json` is project data, but its steps are commands that run with your permissions and are not checked. Run `code-check` only in projects you trust. Preset names are limited to lowercase letters, digits and `-` and never read a file outside `plugins/coding/data/presets/`. Files named on the command line are passed as absolute paths, so a name that starts with `-` cannot become an option.

Each step has a timeout, 120 seconds by default, set with `--timeout SECONDS`. A step that runs longer is killed with its child processes and counts as a failure.

| Exit | Meaning |
| --- | --- |
| 0 | every step that ran passed |
| 1 | a step failed, timed out or could not start |
| 2 | usage error: no language, unknown language or preset, bad config, bad timeout |
| 3 | nothing to run: no config, no steps, or every step skipped |
