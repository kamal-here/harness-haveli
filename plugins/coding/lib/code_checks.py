"""code-check: run a project's format, lint and test steps (stdlib only, Python 3.9).

Contract:
  code-check [FILE ...] [--lang python|ts-js] [--cwd DIR] [--timeout SECONDS]
    The language comes from --lang or from each FILE's extension (.py; .ts .tsx .js .jsx .mjs .cjs).
    DIR/.claude/checks.json names presets ("preset": "python") and per-step overrides; see
    references/checks-format.md. Steps run in the order format, lint, test, each as an argv list with no shell
    and its own timeout (default 120 s). Output is one line per step (pass, fail, skip, timeout), then
    `code-check: pass|fail|nothing to run`.
Exit codes: 0 every step that ran passed, 1 a step failed, timed out or could not start, 2 usage error (unknown
language or preset, no language, unreadable or malformed config, bad timeout), 3 nothing to run (no config, no
steps for the language, or every step skipped).
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys

PRESET_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "data", "presets")
LANGS = ("python", "ts-js")
EXTENSIONS = {".py": "python", ".ts": "ts-js", ".tsx": "ts-js", ".js": "ts-js", ".jsx": "ts-js",
              ".mjs": "ts-js", ".cjs": "ts-js"}
STEPS = ("format", "lint", "test")
DEFAULT_TIMEOUT = 120.0
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]*$")


class UsageError(Exception):
    pass


def load_config(cwd):
    """Return (config dict or None, error text or None). A missing file is (None, None)."""
    path = os.path.join(cwd, ".claude", "checks.json")
    if not os.path.isfile(path):
        return None, None
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        return None, "cannot read %s: %s" % (path, e)
    if not isinstance(data, dict):
        return None, "%s must hold a JSON object" % path
    return data, None


def load_preset(name):
    if not isinstance(name, str) or not NAME_RE.fullmatch(name):
        raise UsageError("bad preset name %r" % (name,))
    path = os.path.join(PRESET_DIR, name + ".json")
    try:
        with open(path, encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError) as e:
        raise UsageError("unknown preset %r (%s)" % (name, e))
    if not isinstance(data, dict) or data.get("lang") not in LANGS or not isinstance(data.get("steps"), dict):
        raise UsageError("preset %r is malformed" % name)
    return data


def preset_names(cfg):
    p = cfg.get("preset")
    if p is None:
        return []
    names = p if isinstance(p, list) else [p]
    return names


def is_argv(cmd):
    return isinstance(cmd, list) and bool(cmd) and all(isinstance(c, str) for c in cmd)


def steps_for(cfg, lang, targets):
    """Return a list of dicts {name, cmd, tool, source} for one language, in STEPS order."""
    steps = {}
    for pname in preset_names(cfg):
        preset = load_preset(pname)
        if preset["lang"] != lang:
            continue
        for sname, s in preset["steps"].items():
            if sname in STEPS and is_argv(s.get("cmd")):
                cmd = list(s["cmd"]) + (list(targets) if s.get("target") else [])
                steps[sname] = {"name": sname, "cmd": cmd, "tool": s.get("tool") or s["cmd"][0],
                                "source": "preset"}
    section = cfg.get(lang)
    if isinstance(section, dict):
        for sname in STEPS:
            if sname in section and is_argv(section[sname]):
                steps[sname] = {"name": sname, "cmd": list(section[sname]), "tool": section[sname][0],
                                "source": "config"}
    return [steps[n] for n in STEPS if n in steps]


def missing_tool(step, cwd):
    """Name what a preset step needs but cannot find, or None. Covers the program and, for npx, the tool it runs."""
    if not shutil.which(step["cmd"][0]):
        return step["cmd"][0]
    tool = step["tool"]
    if shutil.which(tool):
        return None
    local = os.path.join(cwd, "node_modules", ".bin", tool)
    return None if os.path.isfile(local) and os.access(local, os.X_OK) else tool


def run_step(cmd, cwd, timeout):
    """Run argv with no shell in its own process group. Return ('pass'|'fail'|'timeout'|'error', detail)."""
    try:
        proc = subprocess.Popen(cmd, cwd=cwd, start_new_session=True)
    except OSError as e:
        return "error", "cannot start %s: %s" % (cmd[0], e)
    try:
        rc = proc.wait(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            proc.kill()
        proc.wait()
        return "timeout", "after %gs" % timeout
    except BaseException:
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except OSError:
            pass
        raise
    return ("pass", "") if rc == 0 else ("fail", "exit %d" % rc)


def positive_float(text):
    try:
        v = float(text)
    except ValueError:
        raise argparse.ArgumentTypeError("not a number: %r" % text)
    if not v > 0:
        raise argparse.ArgumentTypeError("must be greater than 0")
    return v


def main(argv=None):
    p = argparse.ArgumentParser(prog="code-check", description="Run the project's format, lint and test steps.")
    p.add_argument("files", nargs="*", help="files to check; the language comes from the extension")
    p.add_argument("--lang", help="language to check: %s" % ", ".join(LANGS))
    p.add_argument("--cwd", default=".", help="project folder (default: current folder)")
    p.add_argument("--timeout", type=positive_float, default=DEFAULT_TIMEOUT,
                   help="seconds allowed per step (default %g)" % DEFAULT_TIMEOUT)
    args = p.parse_args(argv)

    targets = {}  # lang -> list of file paths
    if args.lang is not None:
        if args.lang not in LANGS:
            print("code-check: unknown language %r (known: %s)" % (args.lang, ", ".join(LANGS)), file=sys.stderr)
            return 2
        targets[args.lang] = []
    for f in args.files:
        lang = EXTENSIONS.get(os.path.splitext(f)[1].lower())
        if lang is None:
            print("code-check: cannot tell the language of %r; pass --lang" % f, file=sys.stderr)
            return 2
        targets.setdefault(lang, []).append(os.path.abspath(f))
    if not targets:
        print("code-check: give a FILE or --lang", file=sys.stderr)
        return 2

    cwd = os.path.abspath(args.cwd)
    cfg, err = load_config(cwd)
    if err:
        print("code-check: " + err, file=sys.stderr)
        return 2
    if cfg is None:
        print("code-check: no .claude/checks.json in %s; nothing to run" % cwd)
        return 3

    try:  # build the whole plan first so a bad preset stops the run before any step starts
        plan = [step for lang in LANGS if lang in targets for step in steps_for(cfg, lang, targets[lang] or ["."])]
    except UsageError as e:
        print("code-check: " + str(e), file=sys.stderr)
        return 2
    ran = failed = 0
    for step in plan:
        name = step["name"]
        missing = missing_tool(step, cwd) if step["source"] == "preset" else None
        if missing:
            print("skip %s: %s not installed" % (name, missing), flush=True)
            continue
        status, detail = run_step(step["cmd"], cwd, args.timeout)
        ran += 1
        if status == "pass":
            print("pass %s" % name, flush=True)
        else:
            failed += 1
            print("%s %s (%s)" % ("timeout" if status == "timeout" else "fail", name, detail), flush=True)
    if ran == 0:
        print("code-check: nothing to run")
        return 3
    print("code-check: %s" % ("fail" if failed else "pass"))
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
