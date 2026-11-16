#!/usr/bin/env python3
"""{{name}} hook: <one line: what it checks or adds, and on which event>.

created_by: skill-manager
created: {{date}}
Contract: reads one hook event as JSON on stdin; prints at most one JSON object;
always exits 0. Silent when it has nothing to say.
"""
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))

from _vendor import hookio  # noqa: E402


def handle(event):
    """Return None to stay silent. Replace the body with the real check."""
    return None


def main():
    if hookio.should_skip():
        return
    event = hookio.read_event()
    handle(event)


if __name__ == "__main__":
    {{runner}}(main)
