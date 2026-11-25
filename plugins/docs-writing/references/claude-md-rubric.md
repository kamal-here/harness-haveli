# CLAUDE.md rubric

A CLAUDE.md is read on every turn, so each line costs tokens. Keep it small.

1. R1 Pointers only. Each line names a file or command and says what it holds. Move long prose into the file it points to. The script marks a sentence over 25 words, or a line whose sentences with no pointer total over 25 words, as R1.
2. R2 No duplicated rules. Keep a rule in one place, in the plugin or doc that owns it. Replace a copy with a pointer. The script marks a line with must, never, always, should, do not or don't and no pointer as R2.
3. R3 No stale paths. Every path must exist under the project root. Fix or remove the rest. The script marks a missing path or one outside the root as R3.
4. R4 Size. Aim for under about 800 tokens. The count is an estimate, not a tokenizer result.
