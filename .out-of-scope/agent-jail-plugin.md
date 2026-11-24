# agent-jail plugin

- Decision: not built in value-harness; kept as a standalone tool (user decision, 2026-11-18).
- What it is: `agent-jail`, a small wrapper that runs any agent (Claude Code, Hermes, others) so it can only read and write inside chosen directories, with secrets hidden and a domain allowlist. It renders a policy for Anthropic's `srt` (sandbox-runtime) and has a selftest that proves the boundary.
- Why not a plugin here: it is a command-line tool, not a skill, agent, hook or rule, and it must also wrap non-Claude agents; SCOPE.md and the Python 3.9 stdlib rule do not fit it. Claude's own sandbox (see `version-control` `vc-setup`) covers only the Bash tool; this tool covers the whole agent process.
- Where it lives: standalone repo `agent-jail` (local: `Project/Pure software projects/agent-jail`; not published yet).
- Revisit when: a Claude-only slice is wanted here, such as a SessionStart check that warns when a session is not running under the jail (a deterministic hook, in the owner plugin the allocation map picks).
