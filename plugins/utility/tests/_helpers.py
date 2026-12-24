import json
import os
import subprocess
import tempfile

PLUGIN = os.path.realpath(os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))


def clean_env(**extra):
    env = {k: v for k, v in os.environ.items() if not k.startswith("CLAUDE") and k != "SL_REVIEW"}
    env.update(extra)
    return env


def run_tool(tool, args, cwd, sid=None, stdin=None):
    env = clean_env()
    if sid:
        env["CLAUDE_CODE_SESSION_ID"] = sid
    p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", tool)] + list(args), cwd=cwd, env=env,
                       input=stdin, capture_output=True, text=True)
    return p.returncode, p.stdout, p.stderr


def run_hook(script, event, data, cwd=None, env_extra=None):
    p = subprocess.run(["sh", os.path.join(PLUGIN, "scripts", "pyrun"), os.path.join(PLUGIN, "hooks", script),
                        "--data", data], input=json.dumps(event), capture_output=True, text=True,
                       cwd=cwd, env=clean_env(**(env_extra or {})))
    return p.returncode, p.stdout.strip(), p.stderr


def make_root():
    tmp = tempfile.TemporaryDirectory()
    root = os.path.realpath(tmp.name)
    os.makedirs(os.path.join(root, "WORKDIR"))
    return tmp, root
