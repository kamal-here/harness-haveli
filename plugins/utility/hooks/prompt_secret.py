#!/usr/bin/env python3
"""prompt-secret guard (UserPromptSubmit): keep API keys out of prompts.

created_by: skill-manager
created: 2026-11-15
Contract: reads one hook event as JSON on stdin; prints at most one JSON object; always exits 0.
A high-confidence secret blocks the prompt; a generic match adds a warning to the context. The
secret value is never echoed. Fails closed: unreadable input or any error blocks the prompt
(run_guard + hooks.json onFailure "block"). Rule: rules/prompt-secret.md.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from _vendor import hookio, secretscan  # noqa: E402

BLOCK = ("Your prompt looks like it contains a %s secret, so it was not sent. "
         "Put the key in an env var or a gitignored .env file and refer to it by name.")
WARN = ("Warning: the user's prompt may contain a credential (%s). Do not repeat it. "
        "Suggest moving it to an env var or a gitignored .env file.")


def handle(event):
    prompt = event.get("prompt")
    if not isinstance(prompt, str):
        return
    findings = secretscan.scan_text(prompt)
    high = [f for f in findings if f.confidence == "high"]
    if high:
        hookio.block(BLOCK % high[0].rule_id)
    elif findings:
        hookio.add_context("UserPromptSubmit", WARN % findings[0].rule_id)


def guard():
    argv = sys.argv[1:]
    data = argv[argv.index("--data") + 1] if "--data" in argv[:-1] else None
    if hookio.should_skip(data):
        return
    ev = hookio.read_event_strict()
    if ev is None:
        hookio.block("The hook could not read your prompt, so it was not sent. Try again.")
        return
    handle(ev)


def main():
    try:
        guard()
    except BaseException:  # noqa: BLE001 - fail closed, never echo the prompt
        hookio.block("The secret check failed, so your prompt was not sent. Try again.")
    sys.exit(0)


if __name__ == "__main__":
    main()
