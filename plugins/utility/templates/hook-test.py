"""Fixture test for hooks/{{module}}.py: input event JSON -> expected output."""
import json
import os
import subprocess
import sys
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "hooks", "{{module}}.py")

# (name, event JSON, expected stdout JSON or None for silence)
CASES = [
    ("silent on an empty event", {}, None),
]


def run(event):
    proc = subprocess.run([sys.executable, "-I", SCRIPT], input=json.dumps(event),
                          capture_output=True, text=True, timeout=30)
    return proc.returncode, proc.stdout.strip()


class Test{{classname}}(unittest.TestCase):
    def test_cases(self):
        for name, event, expected in CASES:
            with self.subTest(name):
                code, out = run(event)
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out) if out else None, expected)


if __name__ == "__main__":
    unittest.main()
