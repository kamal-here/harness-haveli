"""sm-new: scaffold one harness item from templates/ (stdlib only, Python 3.9).

Purpose: every new skill, agent, hook, rule or check starts from a template that
already passes sm-validate and carries provenance (created_by, created).

Contract:
  scaffold(kind, name, plugin_dir, model_invoked=False, tier=None, event=None, guard=False)
      -> [created file paths]; raises SmNewError on bad input or an existing item.
  CLI: sm-new <skill|agent|hook|guard-rule|context-rule|check> <name> --plugin <dir>
              [--model-invoked] [--tier T] [--event E] [--guard]
      Refuses to overwrite. Runs sm-validate on the plugin afterwards; exit 1 on any error.
  Files made:
      skill        skills/<name>/SKILL.md           (user-invoked unless --model-invoked)
      agent        agents/<name>.md                 (model and effort from --tier, default builder)
      hook         hooks/<name_>.py, tests/test_hook_<name_>.py, handler in hooks/hooks.json,
                   scripts/pyrun when the plugin has none; --guard adds onFailure block + data/guards.json
      guard-rule   rules/<name>.md
      context-rule rules/<name>.md
      check        checks/<name_>.py, tests/test_check_<name_>.py
  SM_DATE=YYYY-MM-DD overrides the created date (tests).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import stat
import sys

LIB = os.path.dirname(os.path.abspath(__file__))
if LIB not in sys.path:
    sys.path.insert(0, LIB)

import sm_common  # noqa: E402
import sm_validate  # noqa: E402

__all__ = ["scaffold", "SmNewError", "main"]

KINDS = ("skill", "agent", "hook", "guard-rule", "context-rule", "check")
NAME_RX = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
TEMPLATES = os.path.join(sm_common.OWN_PLUGIN, "templates")


class SmNewError(Exception):
    pass


def _template(name):
    with open(os.path.join(TEMPLATES, name), encoding="utf-8") as fh:
        return fh.read()


def _render(text, values):
    for k, v in values.items():
        text = text.replace("{{%s}}" % k, v)
    return text


def _write_new(path, text, created, mode=None):
    if os.path.exists(path):
        raise SmNewError("refusing to overwrite existing %s" % path)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)
    if mode:
        os.chmod(path, mode)
    created.append(path)


def _camel(module):
    return "".join(p.capitalize() for p in module.split("_"))


def _hooks_json(plugin_dir, event, module, guard, created):
    hdir = "bin" if os.path.isdir(os.path.join(plugin_dir, "bin")) and not os.path.isdir(os.path.join(plugin_dir, "scripts")) else "scripts"
    path = os.path.join(plugin_dir, "hooks", "hooks.json")
    if os.path.isfile(path):
        data, err = sm_common.read_json(path)
        if err or not isinstance(data, dict) or not isinstance(data.get("hooks"), dict):
            raise SmNewError("hooks/hooks.json exists but is not a {\"hooks\": {...}} object")
    else:
        data = {"hooks": {}}
        created.append(path)
    handler = {
        "type": "command",
        "command": "/bin/sh",
        "args": ["${CLAUDE_PLUGIN_ROOT}/%s/pyrun" % hdir, "${CLAUDE_PLUGIN_ROOT}/hooks/%s.py" % module],
        "timeout": 10,
    }
    if guard:
        handler["onFailure"] = "block"
    group = {"hooks": [handler]}
    if event in ("PreToolUse", "PostToolUse"):
        group = {"matcher": "Bash", "hooks": [handler]}
    data["hooks"].setdefault(event, []).append(group)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def _register_guard(plugin_dir, module):
    path = os.path.join(plugin_dir, "data", "guards.json")
    data = {"guards": []}
    if os.path.isfile(path):
        data, err = sm_common.read_json(path)
        if err or not isinstance(data, dict) or not isinstance(data.get("guards"), list):
            raise SmNewError("data/guards.json exists but is not {\"guards\": [...]}")
    if module not in data["guards"]:
        data["guards"].append(module)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")


def scaffold(kind, name, plugin_dir, model_invoked=False, tier=None, event=None, guard=False):
    if kind not in KINDS:
        raise SmNewError("kind must be one of %s" % ", ".join(KINDS))
    if not NAME_RX.match(name):
        raise SmNewError("name %r must be lowercase letters, digits and hyphens" % name)
    plugin_dir = os.path.abspath(plugin_dir)
    if not os.path.isfile(os.path.join(plugin_dir, ".claude-plugin", "plugin.json")):
        raise SmNewError("%s is not a plugin dir (no .claude-plugin/plugin.json)" % plugin_dir)
    module = name.replace("-", "_")
    values = {"name": name, "date": sm_common.today(), "module": module, "classname": _camel(module)}
    created = []
    if kind == "skill":
        tpl = "skill-model-invoked.md" if model_invoked else "skill-user-invoked.md"
        _write_new(os.path.join(plugin_dir, "skills", name, "SKILL.md"), _render(_template(tpl), values), created)
    elif kind == "agent":
        routing, err = sm_common.load_routing(sm_common.routing_path_for(plugin_dir))
        if err:
            raise SmNewError("routing table: %s" % err)
        tier = tier or "builder"
        if tier not in routing["tiers"]:
            raise SmNewError("tier %r is not in routing.json (%s)" % (tier, ", ".join(sorted(routing["tiers"]))))
        t = routing["tiers"][tier]
        values.update(tier=tier, model=t["model"], effort=t["effort"], tools=", ".join(t["tools"]))
        _write_new(os.path.join(plugin_dir, "agents", name + ".md"), _render(_template("agent.md"), values), created)
    elif kind == "hook":
        event = event or "PreToolUse"
        if event not in sm_validate.HOOK_EVENTS:
            raise SmNewError("unknown hook event %r" % event)
        values["runner"] = "hookio.run_guard" if guard else "hookio.run_quiet"
        script = os.path.join(plugin_dir, "hooks", module + ".py")
        _write_new(script, _render(_template("hook.py"), values), created, 0o755)
        _write_new(os.path.join(plugin_dir, "tests", "test_hook_%s.py" % module),
                   _render(_template("hook-test.py"), values), created)
        _hooks_json(plugin_dir, event, module, guard, created)
        if guard:
            _register_guard(plugin_dir, module)
        hdir = "bin" if os.path.isdir(os.path.join(plugin_dir, "bin")) and not os.path.isdir(os.path.join(plugin_dir, "scripts")) else "scripts"
        pyrun = os.path.join(plugin_dir, hdir, "pyrun")
        if not os.path.isfile(pyrun):
            os.makedirs(os.path.dirname(pyrun), exist_ok=True)
            shutil.copyfile(os.path.join(sm_common.OWN_PLUGIN, "scripts", "pyrun"), pyrun)
            os.chmod(pyrun, os.stat(pyrun).st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
            created.append(pyrun)
        if not os.path.isdir(os.path.join(plugin_dir, "lib", "_vendor")):
            print("note: %s has no lib/_vendor/; add hookio with scripts/sync_shared.py (vendor.json)" % plugin_dir,
                  file=sys.stderr)
    elif kind == "guard-rule":
        values["regex"] = re.escape(name).replace("'", "''")
        _write_new(os.path.join(plugin_dir, "rules", name + ".md"), _render(_template("guard-rule.md"), values), created)
    elif kind == "context-rule":
        _write_new(os.path.join(plugin_dir, "rules", name + ".md"), _render(_template("context-rule.md"), values), created)
    elif kind == "check":
        _write_new(os.path.join(plugin_dir, "checks", module + ".py"), _render(_template("check.py"), values),
                   created, 0o755)
        _write_new(os.path.join(plugin_dir, "tests", "test_check_%s.py" % module),
                   _render(_template("check-test.py"), values), created)
    return created


def main(argv=None):
    ap = argparse.ArgumentParser(prog="sm-new", description="Scaffold a harness item from templates/")
    ap.add_argument("kind", choices=KINDS)
    ap.add_argument("name")
    ap.add_argument("--plugin", required=True, help="plugin directory to add the item to")
    ap.add_argument("--model-invoked", action="store_true", help="skill: let the model fire it (costs always-on tokens)")
    ap.add_argument("--tier", help="agent: routing tier (default builder)")
    ap.add_argument("--event", help="hook: event name (default PreToolUse)")
    ap.add_argument("--guard", action="store_true", help="hook: fail closed (onFailure block) and list in data/guards.json")
    a = ap.parse_args(argv)
    try:
        created = scaffold(a.kind, a.name, a.plugin, a.model_invoked, a.tier, a.event, a.guard)
    except SmNewError as exc:
        print("sm-new: %s" % exc, file=sys.stderr)
        return 1
    for p in created:
        print("created %s" % p)
    issues = sm_validate.validate_plugin(a.plugin)
    errs = [i for i in issues if i.level == "error"]
    for i in issues:
        print("%s: %s %s %s" % (i.path, i.level, i.code, i.msg))
    print("sm-validate: %d errors, %d warnings" % (len(errs), len(issues) - len(errs)))
    return 1 if errs else 0


if __name__ == "__main__":
    sys.exit(main())
