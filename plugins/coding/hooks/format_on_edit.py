"""PostToolUse hook: format the one file Claude just edited, with the project's own formatter.

created_by: skill-manager
created: 2026-11-23
Acts only when all of this holds, and otherwise does nothing at all:
  - SL_REVIEW is not 1;
  - the project (CLAUDE_PROJECT_DIR, else the event's cwd) has a `.claude/checks.json`;
  - the edited file is a .py or ts-js file (extensions of lib/code_checks.py) that is a regular file whose real location,
    after resolving links, is inside the project root. A file outside the root, or behind a link that leaves it, is left alone;
  - the language has a `format` step that comes from a preset. That step gets the file, and only that file. A `format` you
    wrote in a language section of checks.json gets no files by the checks.json contract, so it would reformat the whole
    project on every edit; this hook does not run it.
The step comes from lib/code_checks.py (preset, argv, no shell), but the hook does not run it as written. It runs the formatter
itself and nothing else: `npx` and any other wrapper are never started (ts-js: `prettier --no-config --no-plugin-search
--write FILE`, so a project config or plugin is never loaded; python: `ruff format FILE`). The formatter is found with
safefs.safe_which, so the hook formats only with tools found on the user's own PATH (/usr/bin, /bin and PATH entries outside the
project and the plugin). A binary that is only inside the project (node_modules/.bin, an activated .venv, the project root) is
never run; when there is no such tool the hook does nothing, so with no prettier on the user's PATH the ts-js preset does
nothing here (the manual `code-check` command keeps its own rules). The process runs in its own process group and is killed
after FORMAT_TIMEOUT seconds, well under the hook timeout of 15 s. Its output is discarded: the hook prints nothing, so the
edited file on disk is the result.

Trust: `.claude/checks.json` is project data, not trusted. It only chooses a preset; this hook runs only the formatters those
presets name, taken from the user's own PATH, with your permissions and outside the sandbox. The user must trust the project
before using this plugin in it. checks.json is read through safefs, so a link out of the project is refused.
It never blocks and never raises: every error, an unreadable config, a bad preset, a formatter that fails or times out,
ends with exit 0 and no output. Hooks run outside the sandbox; this one starts a process only after the checks above.
"""
import json
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, "..", "lib"))
from _vendor import hookio, safefs  # noqa: E402
import code_checks  # noqa: E402

FORMAT_TIMEOUT = 8.0
CONFIG_LIMIT = 65536


def _project_root(event):
    for base in (os.environ.get("CLAUDE_PROJECT_DIR"), event.get("cwd")):
        if isinstance(base, str) and base and os.path.isabs(base) and "\0" not in base:
            real = os.path.realpath(base)
            if os.path.isdir(real):
                return real
    return None


def _read_config(root):
    """The parsed .claude/checks.json (a dict), or None when it is missing, refused or not a JSON object."""
    try:
        text = safefs.read_text(root, os.path.join(root, ".claude", "checks.json"), limit=CONFIG_LIMIT)
    except (OSError, safefs.SafeFsError):
        return None
    try:
        cfg = json.loads(text)
    except ValueError:
        return None
    return cfg if isinstance(cfg, dict) else None


def _target(root, event):
    """The real path of the edited file, or None when it is not a code file inside the root."""
    tool_input = event.get("tool_input")
    path = tool_input.get("file_path") if isinstance(tool_input, dict) else None
    if not isinstance(path, str) or not path or "\0" in path:
        return None
    if not os.path.isabs(path):
        path = os.path.join(root, path)
    if code_checks.EXTENSIONS.get(os.path.splitext(path)[1].lower()) is None:
        return None
    if not safefs.inside(root, path):
        return None
    real = os.path.realpath(path)
    return real if os.path.isfile(real) else None


def _formatter_argv(step):
    """The formatter's own argv from a preset step, never a wrapper: [tool, flags..., file], or None.

    `npx --no-install prettier --write FILE` becomes `prettier --no-config --no-plugin-search --write FILE`. Any other
    wrapper (a first word that is not the tool) is refused.
    """
    cmd, tool = step["cmd"], step["tool"]
    if not isinstance(tool, str) or not tool or "/" in tool or tool not in cmd:
        return None
    if cmd[0] != tool and cmd[0] != "npx":
        return None
    argv = cmd[cmd.index(tool):]
    if tool == "prettier":
        argv = [tool, "--no-config", "--no-plugin-search"] + argv[1:]
    return argv


def _quiet_fds():
    """Point stdin, stdout and stderr at /dev/null so a formatter can write nothing into the hook's output."""
    null = os.open(os.devnull, os.O_RDWR)
    for fd in (0, 1, 2):
        os.dup2(null, fd)


def run():
    if hookio.should_skip():
        return
    event = hookio.read_event()
    root = _project_root(event)
    if root is None:
        return
    cfg = _read_config(root)
    if cfg is None:
        return
    target = _target(root, event)
    if target is None:
        return
    lang = code_checks.EXTENSIONS[os.path.splitext(target)[1].lower()]
    try:
        steps = code_checks.steps_for(cfg, lang, [target])
    except code_checks.UsageError:
        return
    for step in steps:
        if step["name"] != "format" or step["source"] != "preset":
            continue
        argv = _formatter_argv(step)
        if argv is None:
            return
        program = safefs.safe_which(argv[0], root, os.path.dirname(HERE))
        if program is None:                  # not on the user's own PATH (or only inside the project): do not run it
            return
        _quiet_fds()
        code_checks.run_step([program] + argv[1:], root, FORMAT_TIMEOUT)
        return


if __name__ == "__main__":
    hookio.run_quiet(run)
