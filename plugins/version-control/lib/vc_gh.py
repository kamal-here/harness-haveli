"""gh rules of the decision table, rows 40-42 and the gh part of row 34 (stdlib only, Python 3.9).

Purpose: classify one `gh` call as deny, ask or none. `-R`/`--repo` and `--hostname` are
skipped. gh aliases are expanded from the gh config file (and from `gh alias set` earlier in
the same chain) before the call is classified. A command gh does not know is an ask.

Contract:
  run_gh(eng, args, scope, depth, alias_depth=0) -> ("opaque", None)

adapted-from: none (original implementation)
"""
from __future__ import annotations

import os
import re

from vc_opts import A

__all__ = ["run_gh", "read_gh_aliases"]

KNOWN = frozenset("""alias api attestation auth browse cache co codespace completion config copilot extension gist gpg-key
help issue label licenses org pr project release repo ruleset run search secret ssh-key status variable workflow
agent-task preview skill""".split())

DENY_PAIRS = {("pr", "merge"), ("repo", "delete"), ("release", "delete"), ("release", "delete-asset"), ("auth", "token")}
ASK_PAIRS = {("repo", "create"), ("repo", "edit"), ("repo", "rename"), ("repo", "archive"), ("repo", "sync"),
             ("repo", "deploy-key"), ("repo", "unarchive"), ("release", "create"), ("release", "edit"),
             ("release", "upload"), ("workflow", "run"), ("workflow", "enable"), ("workflow", "disable"),
             ("run", "delete"), ("secret", "set"), ("secret", "delete"), ("secret", "remove"), ("variable", "set"),
             ("variable", "delete"), ("variable", "remove"), ("auth", "login"), ("auth", "logout"),
             ("auth", "refresh"), ("auth", "switch"), ("auth", "setup-git"), ("config", "set"), ("alias", "set"),
             ("alias", "import"), ("alias", "delete"), ("extension", "install"), ("extension", "upgrade"),
             ("extension", "exec"), ("extension", "remove"), ("gist", "create"), ("gist", "edit"),
             ("ssh-key", "add"), ("gpg-key", "add"), ("issue", "delete")}
DENY_MUTATIONS = ("mergepullrequest", "enablepullrequestautomerge", "createref", "updateref", "updaterefs", "deleteref",
                  "createcommitonbranch", "deletebranchprotectionrule", "deleterepository")
_API_ARG1 = ("-X", "--method", "-f", "-F", "--field", "--raw-field", "--input", "-H", "--header", "-q", "--jq", "-t",
             "--template", "--cache", "--hostname", "-p", "--preview")


def read_gh_aliases(env_dir=None, home=None):
    """Aliases from gh's config.yml: {name: expansion}. Read-only, tolerant of format."""
    dirs = []
    if env_dir:
        dirs.append(env_dir)
    dirs.append(os.environ.get("GH_CONFIG_DIR") or "")
    xdg = os.environ.get("XDG_CONFIG_HOME")
    if xdg:
        dirs.append(os.path.join(xdg, "gh"))
    dirs.append(os.path.join(home or os.path.expanduser("~"), ".config", "gh"))
    for d in dirs:
        if not d:
            continue
        p = os.path.join(d, "config.yml")
        try:
            with open(p, encoding="utf-8", errors="replace") as fh:
                lines = fh.read().splitlines()
        except OSError:
            continue
        out = {}
        inblock = False
        for ln in lines:
            if re.match(r"^aliases:\s*$", ln):
                inblock = True
                continue
            if inblock:
                if ln and not ln.startswith((" ", "\t")):
                    break
                m = re.match(r"^\s+([A-Za-z0-9_-]+):\s*(.*?)\s*$", ln)
                if m:
                    v = m.group(2)
                    if len(v) >= 2 and v[0] == v[-1] and v[0] in "'\"":
                        v = v[1:-1]
                    out[m.group(1)] = v
        return out
    return {}


def _graphql_text(args):
    parts = []
    i = 0
    while i < len(args):
        t = args[i].t
        if t in ("-f", "-F", "--field", "--raw-field") and i + 1 < len(args):
            parts.append(args[i + 1].t)
            i += 2
            continue
        if t.startswith(("--field=", "--raw-field=")):
            parts.append(t.split("=", 1)[1])
        elif t[:2] in ("-f", "-F") and len(t) > 2:
            # pflag: `-fkey=v` and `-f=key=v`
            parts.append(t[3:] if t[2] == "=" else t[2:])
        i += 1
    return parts


_TRUE = ("1", "t", "true")


def _flag_set(tokens, long_name, short, value_letters=""):
    """True when the boolean flag `--long_name` / `-short` is on in `tokens`, the way pflag reads it:
    `--name`, `--name=true`, `-s`, `-s=true`, and short clusters (`-ab`: a, then b). A letter that takes a
    value (`-ba` is `-b a`) ends the cluster. `--name=false` is off."""
    for t in tokens:
        if t == "--":
            break
        if t.startswith("--"):
            key, eq, val = t[2:].partition("=")
            if key == long_name and (not eq or val.lower() in _TRUE):
                return True
        elif t.startswith("-") and len(t) > 1 and short:
            body = t[1:]
            for k, c in enumerate(body):
                if c == "=":
                    break
                if c == short:
                    rest = body[k + 1:]
                    if not rest or not rest.startswith("=") or rest[1:].lower() in _TRUE:
                        return True
                    break
                if c in value_letters:
                    break
    return False


def _api(eng, args):
    ep = None
    method = None
    has_body = False
    i = 0
    while i < len(args):
        t = args[i].t
        if t in ("-X", "--method") and i + 1 < len(args):
            method = args[i + 1].t.upper()
            i += 2
            continue
        if t.startswith("--method="):
            method = t.split("=", 1)[1].upper()
            i += 1
            continue
        if t.startswith("-X") and len(t) > 2:
            # pflag accepts an attached short value: -XPUT, -X=PUT
            method = (t[3:] if t[2] == "=" else t[2:]).upper()
            i += 1
            continue
        if t[:2] in ("-f", "-F") and len(t) > 2:
            has_body = True
            i += 1
            continue
        if t in ("-f", "-F", "--field", "--raw-field", "--input"):
            has_body = True
            i += 2
            continue
        if t.startswith(("--field=", "--raw-field=", "--input=")):
            has_body = True
            i += 1
            continue
        if t in _API_ARG1:
            i += 2
            continue
        if t.startswith("-"):
            i += 1
            continue
        if ep is None:
            ep = args[i]
        i += 1
    if ep is None:
        return
    if ep.u:
        eng.ask("43", "a gh api endpoint only known at run time")
        return
    if method is None:
        method = "POST" if has_body else "GET"
    path = ep.t.split("?", 1)[0].lstrip("/")
    if path == "graphql" or path.endswith("/graphql"):
        texts = _graphql_text(args)
        joined = "\n".join(texts)
        low = joined.lower()
        for t in texts:
            if re.match(r"^query=@", t):
                eng.ask("41", "gh api graphql with a query read from a file")
                return
        if re.search(r"\bmutation\b", low):
            if any(m in low for m in DENY_MUTATIONS) or ("addpullrequestreview" in low and "approve" in low):
                eng.deny("40", "a GraphQL mutation that merges, writes refs or deletes")
            else:
                eng.ask("41", "a GraphQL mutation")
        return
    if method == "DELETE":
        eng.deny("40", "gh api DELETE")
        return
    if method in ("GET", "HEAD"):
        return
    if re.search(r"(^|/)git/refs", path) or re.search(r"(^|/)merges$", path) or re.search(r"pulls/[^/]+/merge$", path) \
            or re.search(r"(^|/)contents/", path):
        eng.deny("40", "a gh api write to refs, merges or file contents")
        return
    eng.ask("41", "a gh api write call (%s)" % method)


def run_gh(eng, args, scope, depth, alias_depth=0):
    i = 0
    n = len(args)
    while i < n:
        t = args[i].t
        if t in ("-R", "--repo", "--hostname") and i + 1 < n:
            i += 2
        elif t.startswith(("--repo=", "--hostname=")) or (t.startswith("-R") and len(t) > 2):
            i += 1
        elif t in ("--help", "-h", "--version"):
            return ("opaque", None)
        elif t.startswith("-"):
            i += 1
        else:
            break
    words = args[i:]
    if not words:
        return ("opaque", None)
    cmd = words[0]
    if cmd.u:
        eng.ask("43", "the gh command is only known at run time")
        return ("opaque", None)
    name = cmd.t
    rest = words[1:]
    # aliases
    chain_aliases = getattr(eng.chain, "gh_aliases", {})
    if name not in KNOWN or name in chain_aliases:
        aliases = dict(read_gh_aliases(home=eng.home))
        aliases.update(chain_aliases)
        if name in aliases and alias_depth < 10:
            if name in chain_aliases:
                eng.ask("34", "the gh alias %s is defined in this same chain" % name)
            exp = aliases[name]
            if exp.startswith("!"):
                eng.walk_text(exp[1:], scope.copy(), depth, "34")
                return ("opaque", None)
            import shlex
            try:
                toks = shlex.split(exp)
            except ValueError:
                eng.ask("34", "a gh alias that cannot be read")
                return ("opaque", None)
            return run_gh(eng, [A(x) for x in toks] + list(rest), scope, depth, alias_depth + 1)
        if name not in KNOWN:
            eng.ask("41", "a gh command the guard does not know (%s)" % name[:30])
            return ("opaque", None)
    sub = None
    k = 0
    while k < len(rest):
        a = rest[k]
        if a.t in ("-R", "--repo") and k + 1 < len(rest):
            # cobra finds the subcommand after flags: `gh pr -R o/r merge`
            k += 2
            continue
        if not a.t.startswith("-"):
            sub = a
            break
        k += 1
    flags = [a.t for a in rest]
    s = sub.t if sub is not None else ""
    if name == "api":
        _api(eng, rest)
        return ("opaque", None)
    if name == "alias" and s == "set":
        pos = [a for a in rest if not a.t.startswith("-")]
        if len(pos) >= 3:
            if not hasattr(eng.chain, "gh_aliases"):
                eng.chain.gh_aliases = {}
            eng.chain.gh_aliases[pos[1].t] = pos[2].t
    if (name, s) in DENY_PAIRS:
        if (name, s) == ("repo", "delete") or True:
            eng.deny("40", "gh %s %s" % (name, s))
        return ("opaque", None)
    if name == "pr" and s == "review" and _flag_set(flags, "approve", "a", "bFR"):
        eng.deny("40", "approving a pull request")
        return ("opaque", None)
    if name == "repo" and s == "sync" and _flag_set(flags, "force", "f", "bsR"):
        eng.deny("40", "gh repo sync --force")
        return ("opaque", None)
    if name == "auth" and s == "status" and _flag_set(flags, "show-token", "t", "h"):
        eng.deny("40", "printing a gh token")
        return ("opaque", None)
    if (name, s) in ASK_PAIRS:
        eng.ask("41", "gh %s %s changes a repo or account" % (name, s))
        return ("opaque", None)
    if name == "pr" and s == "close" and _flag_set(flags, "delete-branch", "d", "cR"):
        eng.ask("41", "closing a pull request and deleting its branch")
        return ("opaque", None)
    return ("opaque", None)
