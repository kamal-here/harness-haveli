# research

Cited research for Claude Code. This is the first part: a source ledger that checks every quote against the saved page text. Status: in development, version 0.1.0.

## Install
```sh
claude plugin marketplace add ~/Documents/Project-claude-plugin-activity
claude plugin install research@value-harness
```
After an edit, run `/reload-plugins` or start a new session.

## research-sources
```sh
research-sources add --url URL --title TITLE --grade GRADE --file PAGE.txt [--fetched YYYY-MM-DD] [--dir DIR]
research-sources verify ID --quote TEXT [--quote TEXT ...] [--dir DIR]
research-sources list [--dir DIR]
```
- `add` saves the page text (UTF-8, at most 5 MiB) to `sources/<id>.txt` in the research folder and appends a row to `sources.jsonl`: id, url, title, grade (`primary`, `vendor`, `secondary` or `forum`), fetched date, SHA-256 of the saved text and the path. The ledger never holds page text.
- `verify` checks that each quote appears verbatim in the saved text after whitespace is collapsed. It prints `FOUND` or `NOT FOUND` per quote, refuses an id that is not in the ledger, reports `CHANGED` when the saved text no longer matches its SHA-256, and prints `STALE` for a source fetched more than 12 months ago.
- `list` prints one line per source with a `stale` flag.

The research folder is `--dir`, or `WORKDIR/<current work>/research`. Exit codes: 0 ok, 1 a quote was not found or the saved text changed, 2 usage or file error.
