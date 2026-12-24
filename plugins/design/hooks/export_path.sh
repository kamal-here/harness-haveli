#!/bin/sh
# export_path: put this plugin's scripts/ folder on the PATH of the Bash commands Claude runs later in the session.
# claude.ai and Cowork refuse a plugin that has a bin/ folder (which Claude Code puts on the PATH by itself), so the
# helpers live in scripts/ and this SessionStart hook does what bin/ did. It prints nothing and never fails a session.
# It writes one line to CLAUDE_ENV_FILE, which only SessionStart, Setup, CwdChanged and FileChanged hooks receive.
[ -n "${CLAUDE_ENV_FILE:-}" ] || exit 0
here=$(cd "$(dirname "$0")/.." 2>/dev/null && pwd) || exit 0
dir="$here/scripts"
[ -d "$dir" ] || exit 0
# The path goes into a shell line that Claude Code sources, so only a plain path is written: no quote, space,
# dollar sign, backtick, backslash, newline or glob character.
case "$dir" in
  ""|*[!A-Za-z0-9._/+@:~-]*) exit 0 ;;
esac
printf 'export PATH=%s:"$PATH"\n' "'$dir'" >> "$CLAUDE_ENV_FILE" 2>/dev/null
exit 0
