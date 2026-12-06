---
type: added
bump: minor
---
A user who hit a bug or wanted a feature had no checked way to report it, so reports could leak a secret, a personal path or an email into a public issue; `/version-control:issue` and the `vc-issue` helper now draft the report, refuse private data and give a prefilled link.
