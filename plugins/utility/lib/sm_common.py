"""Shared helpers for the skill-manager tools (stdlib only, Python 3.9).

Purpose: one place for plugin discovery, JSON loading, the routing table and
the Issue record that sm-validate, sm-new and sm-budget share.

Contract:
  Issue(code, level, path, line, msg)       level is 'error' | 'warn'
  read_json(path) -> (obj, error_or_None)
  load_routing(path=None) -> (routing_dict_or_None, error_or_None)
  routing_path_for(plugin_dir) -> str       marketplace routing.json, else this plugin's
  find_marketplace_file(plugin_dir) -> str|None   <plugin>/../../.claude-plugin/marketplace.json
  marketplace_plugins(root) -> [(name, plugin_dir)]
  today() -> 'YYYY-MM-DD'                   SM_DATE overrides it (tests)
Entry modules put this directory on sys.path before importing this file.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import datetime
import json
import os
from collections import namedtuple

__all__ = ["Issue", "read_json", "load_routing", "routing_path_for", "find_marketplace_file",
           "marketplace_plugins", "today", "LIB_DIR", "OWN_PLUGIN"]

Issue = namedtuple("Issue", "code level path line msg")

LIB_DIR = os.path.dirname(os.path.abspath(__file__))
OWN_PLUGIN = os.path.dirname(LIB_DIR)


def read_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh), None
    except (OSError, ValueError) as exc:
        return None, str(exc)


def load_routing(path=None):
    path = path or os.path.join(OWN_PLUGIN, "data", "routing.json")
    data, err = read_json(path)
    if err:
        return None, "%s: %s" % (path, err)
    if not isinstance(data, dict) or not isinstance(data.get("tiers"), dict):
        return None, "%s: no 'tiers' object" % path
    return data, None


def routing_path_for(plugin_dir):
    root = os.path.dirname(os.path.dirname(os.path.abspath(plugin_dir)))
    cand = os.path.join(root, "plugins", "utility", "data", "routing.json")
    if os.path.isfile(cand):
        return cand
    return os.path.join(OWN_PLUGIN, "data", "routing.json")


def find_marketplace_file(plugin_dir):
    root = os.path.dirname(os.path.dirname(os.path.abspath(plugin_dir)))
    cand = os.path.join(root, ".claude-plugin", "marketplace.json")
    return cand if os.path.isfile(cand) else None


def marketplace_plugins(root):
    """Return [(name, absolute plugin dir)] from root/.claude-plugin/marketplace.json."""
    data, err = read_json(os.path.join(root, ".claude-plugin", "marketplace.json"))
    out = []
    if err or not isinstance(data, dict):
        return out
    for entry in data.get("plugins", []) or []:
        if isinstance(entry, dict) and isinstance(entry.get("source"), str):
            out.append((str(entry.get("name", "")), os.path.normpath(os.path.join(root, entry["source"]))))
    return out


def today():
    return os.environ.get("SM_DATE") or datetime.date.today().isoformat()
