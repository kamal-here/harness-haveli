# CLAUDE.md rubric

A CLAUDE.md is read on every turn, so each line costs tokens. Keep it small.

1. R1 Pointers only. Each line names a file or command and says what it holds. Move long prose into the file it points to.
2. R2 No duplicated rules. Keep a rule in one place, in the plugin or doc that owns it. Replace a copy with a pointer.
3. R3 No stale paths. Every path must exist under the project root. Fix or remove the rest.
4. R4 Size. Aim for under about 800 tokens. The count is an estimate, not a tokenizer result.
