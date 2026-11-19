# Grill: a date tool

## OBJECTIVE
A user runs `date-tool` and sees today's date in ISO, US and long form, one per line, with an exit code of 0.

## CONTEXT
| # | Question | Answer | Why |
|---|---|---|---|
| 1 | Which language? | Python 3 stdlib | Already used in this repo; no install step. |
| 2 | Which formats? | ISO, US, long | Covers the three uses the user named. |
| 3 | Where does it live? | `plugins/demo/bin/date-tool` | Next to the other bin tools. |
| 4 | Take a date argument? | No, today only | Keeps the first version small. |
| 5 | How is it tested? | A unit test with a fixed clock | Output must not depend on the day it runs. |

Open points:
- Time zone: the user has not said whether to use local or UTC. Default to local.

## DONE-WHEN
- [ ] `python3 -I -m unittest discover -s plugins/demo/tests` exits 0.
- [ ] `plugins/demo/bin/date-tool` prints three lines.
- [ ] The final report lists the branch, the test counts and one status line.
