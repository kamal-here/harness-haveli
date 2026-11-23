---
type: added
bump: minor
---
`vl-html --data D [--days N] --out FILE` writes the report and payoff tables as one self-contained HTML page: inline CSS with light and dark colours, tables, inline SVG bars each labelled with its value, no script and no external link, font or image. It shows the same numbers as `vl-report` and `vl-report --payoff`, escapes every value, and writes atomically with mode 0600, refusing a link, a directory or a path inside the data folder. The new `/value-ledger:html` skill runs `vl-ingest` then `vl-html` and never opens or uploads the file.
