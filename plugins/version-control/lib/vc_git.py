"""Git rules of the decision table, rows 1-35 (stdlib only, Python 3.9).

Purpose: given the argv of one `git` call (after wrapper stripping and variable
resolution), add deny / ask findings to the engine exactly as research/vc-policy-review.md
section 7 says. Reads option tables from vc_opts, protected-ref logic from vc_refs.

Contract:
  run_git(eng, args, scope, penv, depth, trailing) -> ("opaque", None)
  ALL_VERBS                       git verbs the guard knows (used to spot an unresolved command word)
Everything unresolved (a value only known at run time) follows row 43: ask, or row 2 (deny)
for a push destination.

adapted-from: none (original implementation)
"""
from __future__ import annotations

import fnmatch
import os
import posixpath
import re

import vc_gate
import vc_opts
import vc_refs
from vc_opts import A
from vc_state import Config, Repo

__all__ = ["run_git", "ALL_VERBS", "BUILTIN_VERBS"]

BUILTIN_VERBS = frozenset("""add am annotate apply archive bisect blame branch bundle cat-file check-attr check-ignore
check-ref-format checkout checkout-index cherry cherry-pick clean clone column commit commit-graph commit-tree config
count-objects describe diff diff-files diff-index diff-tree difftool fast-export fast-import fetch fetch-pack
filter-branch fmt-merge-msg for-each-ref for-each-repo format-patch fsck gc get-tar-commit-id grep hash-object help
http-fetch http-push init interpret-trailers log ls-files ls-remote ls-tree mailinfo mailsplit maintenance merge
merge-base merge-file merge-index merge-tree mergetool mktag mktree multi-pack-index mv name-rev notes pack-objects
pack-redundant pack-refs patch-id prune prune-packed pull push range-diff read-tree rebase receive-pack reflog remote
repack replace request-pull rerere reset restore rev-list rev-parse revert rm send-email send-pack shortlog show
show-branch show-index show-ref sparse-checkout stash status stripspace submodule switch symbolic-ref tag unpack-file
unpack-objects update-index update-ref update-server-info upload-archive upload-pack var verify-commit verify-pack
verify-tag version whatchanged worktree subtree filter-repo""".split())
ALL_VERBS = BUILTIN_VERBS

READ_ONLY = frozenset("""annotate blame cat-file check-attr check-ignore check-ref-format cherry column count-objects
describe diff diff-files diff-index diff-tree difftool for-each-ref fsck grep help log ls-files ls-remote ls-tree
merge-base name-rev range-diff rev-list rev-parse shortlog show show-branch show-ref status var verify-commit
verify-pack verify-tag version whatchanged""".split())

D8_EXACT = frozenset("""core.quotepath core.autocrlf core.safecrlf commit.gpgsign tag.gpgsign init.defaultbranch
diff.noprefix diff.renames diff.algorithm diff.colormoved diff.mnemonicprefix merge.conflictstyle merge.ff
pull.rebase pull.ff rebase.autosquash rebase.autostash fetch.prune push.autosetupremote safe.directory
protocol.version http.version http.postbuffer gc.auto maintenance.auto""".split())
D8_PREFIX = ("color.", "column.", "advice.", "status.", "log.", "i18n.")
BENIGN_CMD = ("", "cat", "less", "true", ":")
EDITOR_KEYS = ("core.pager", "core.editor", "sequence.editor")
EXEC_ENV = ("GIT_SSH", "GIT_SSH_COMMAND", "GIT_ASKPASS", "SSH_ASKPASS", "GIT_EXTERNAL_DIFF", "GIT_PROXY_COMMAND",
            "GIT_EXEC_PATH", "GIT_TEMPLATE_DIR")
EDITOR_ENV = ("GIT_EDITOR", "GIT_SEQUENCE_EDITOR", "GIT_PAGER")
_VALID_NAME = re.compile(r"^[A-Za-z0-9._/@+-]+$")
_SHA = re.compile(r"^[0-9a-f]{7,40}$")


class Globals(object):
    def __init__(self):
        self.c_dirs = []
        self.confs = []         # [(key, value or None, source)]
        self.git_dir = None
        self.work_tree = None
        self.unknown = []
        self.exec_path = False


class Call(object):
    """Everything a verb handler needs."""
    def __init__(self, eng, verb, args, repo, cfg, scope, penv, depth, trailing, g):
        self.eng = eng
        self.verb = verb
        self.args = args
        self.repo = repo
        self.cfg = cfg
        self.scope = scope
        self.penv = penv
        self.depth = depth
        self.trailing = trailing
        self.g = g
        self.opts = None

    def parse(self, spec=None, **kw):
        self.opts = vc_opts.parse(spec or self.verb, self.args, **kw)
        return self.opts


# ---------------------------------------------------------------- entry
def run_git(eng, args, scope, penv, depth, trailing=False, alias_depth=0, force_toplevel=None):
    g = Globals()
    i = 0
    n = len(args)
    while i < n:
        a = args[i]
        t = a.t
        if not t.startswith("-") or t == "-":
            break
        if t == "-C" and i + 1 < n:
            g.c_dirs.append(args[i + 1])
            i += 2
        elif t == "-c" and i + 1 < n:
            kv = args[i + 1]
            k, eq, v = kv.t.partition("=")
            g.confs.append((k, v if eq else "true", "arg", kv.u))
            i += 2
        elif t == "--config-env" and i + 1 < n:
            k, _, e = args[i + 1].t.partition("=")
            g.confs.append((k, ("env", e), "env", args[i + 1].u))
            i += 2
        elif t.startswith("--config-env="):
            k, _, e = t[len("--config-env="):].partition("=")
            g.confs.append((k, ("env", e), "env", a.u))
            i += 1
        elif t == "--exec-path":
            i += 1
        elif t.startswith("--exec-path="):
            g.exec_path = True
            i += 1
        elif t in ("--git-dir", "--work-tree", "--namespace", "--super-prefix", "--attr-source") and i + 1 < n:
            if t == "--git-dir":
                g.git_dir = args[i + 1]
            elif t == "--work-tree":
                g.work_tree = args[i + 1]
            i += 2
        elif t.startswith(("--git-dir=", "--work-tree=", "--namespace=", "--super-prefix=", "--attr-source=")):
            key, _, val = t.partition("=")
            if key == "--git-dir":
                g.git_dir = A(val, a.u)
            elif key == "--work-tree":
                g.work_tree = A(val, a.u)
            i += 1
        elif t in ("--bare", "-p", "--paginate", "-P", "--no-pager", "--no-replace-objects", "--no-lazy-fetch",
                   "--no-optional-locks", "--no-advice", "--literal-pathspecs", "--glob-pathspecs",
                   "--noglob-pathspecs", "--icase-pathspecs", "--html-path", "--man-path", "--info-path",
                   "--version", "--help", "-h", "-v") or t.startswith("--list-cmds="):
            i += 1
            if t in ("--version", "--help", "-h", "-v", "--html-path", "--man-path", "--info-path") or t.startswith("--list-cmds="):
                return ("opaque", None)
        else:
            g.unknown.append(t)
            i += 1
    if g.unknown:
        eng.ask("G1", "git was called with a global option the guard does not know (%s)" % g.unknown[0][:30])
    if g.exec_path:
        eng.ask("33", "git runs helper programs from a path chosen on the command line")
    rest = args[i:]
    if not rest:
        if trailing:
            eng.ask("43", "the git verb is only known at run time")
        return ("opaque", None)
    verb_a = rest[0]
    if verb_a.u:
        eng.ask("43", "the git verb is only known at run time")
        return ("opaque", None)

    # location and config env
    def envv(name):
        if name in penv:
            return penv[name]
        if name in scope.env:
            return scope.env[name]
        return Ellipsis

    gd = g.git_dir
    wt = g.work_tree
    e = envv("GIT_DIR")
    if gd is None and e is not Ellipsis:
        gd = A(e or "", e is None)
    e = envv("GIT_WORK_TREE")
    if wt is None and e is not Ellipsis:
        wt = A(e or "", e is None)
    repo = eng.make_repo(scope, g.c_dirs, gd, wt)
    if force_toplevel is not None:
        repo = Repo(force_toplevel)
    overlay = []
    verdict_entries = list(g.confs)
    p = envv("GIT_CONFIG_PARAMETERS")
    if p is not Ellipsis:
        if p is None:
            verdict_entries.append(("<GIT_CONFIG_PARAMETERS>", None, "unknown", True))
        else:
            import shlex
            try:
                toks = shlex.split(p)
            except ValueError:
                toks = []
                verdict_entries.append(("<GIT_CONFIG_PARAMETERS>", None, "unknown", True))
            for tk in toks:
                k, eq, v = tk.partition("=")
                verdict_entries.append((k, v if eq else "true", "arg", False))
    cnt = envv("GIT_CONFIG_COUNT")
    if cnt is not Ellipsis:
        try:
            num = int(cnt) if cnt is not None else -1
        except ValueError:
            num = -1
        if num < 0:
            verdict_entries.append(("<GIT_CONFIG_COUNT>", None, "unknown", True))
        else:
            for idx in range(min(num, 64)):
                k = envv("GIT_CONFIG_KEY_%d" % idx)
                v = envv("GIT_CONFIG_VALUE_%d" % idx)
                if k is Ellipsis or k is None:
                    verdict_entries.append(("<GIT_CONFIG_KEY_%d>" % idx, None, "unknown", True))
                else:
                    verdict_entries.append((k, None if v is Ellipsis or v is None else v, "arg", v is None))
    for name in ("GIT_CONFIG_GLOBAL", "GIT_CONFIG_SYSTEM", "GIT_CONFIG"):
        v = envv(name)
        if v is not Ellipsis and v != "/dev/null":
            eng.ask("29", "git reads a config file chosen on the command line (%s)" % name)
    for name in EXEC_ENV:
        if envv(name) is not Ellipsis:
            eng.ask("33", "%s makes git run a program" % name)
    cfg_base = eng.eff_config(repo)
    for k, v, src, unk in verdict_entries:
        if isinstance(v, tuple):
            val = scope.env.get(v[1], penv.get(v[1], None))
            v = val
            unk = val is None
        overlay.append((k, v if v is not None else ""))
        _config_key_verdict(eng, k, v, unk, scope, repo, depth, "29")
    cfg = eng.eff_config(repo, overlay)

    for name in EDITOR_ENV:
        v = envv(name)
        if v is not Ellipsis:
            _exec_string(eng, v, scope, repo, depth, "32")

    # alias expansion
    verb = verb_a.t
    args2 = rest[1:]
    seen = []
    changed_alias = False
    for _ in range(10):
        if verb in BUILTIN_VERBS:
            break
        val = cfg.get("alias." + verb.lower())
        if val is None:
            break
        if verb in seen:
            break
        seen.append(verb)
        key = "alias." + verb.lower()
        if any(k.lower() == key for k, _v in overlay) or any(norm_k(k) == key for k, _v in eng.chain.config_writes.get(eng.repo_key(repo), [])):
            eng.ask("34", "the alias %s is defined in this same command or chain" % verb)
        if val.startswith("!"):
            top = eng.toplevel(repo)
            text = val[1:]
            import shlex
            tail = " ".join(shlex.quote(a.t) if not a.u else "$__unresolved" for a in args2)
            sc = scope.copy()
            sc.cwd = top
            eng.walk_text(text + (" " + tail if tail else ""), sc, depth, "32")
            return ("opaque", None)
        toks = vc_refs.split_cmdline(val)
        if not toks:
            eng.ask("34", "an alias that cannot be read")
            return ("opaque", None)
        # an alias may start with global options: re-run the whole call
        verb = toks[0]
        args2 = [A(x) for x in toks[1:]] + list(args2)
        changed_alias = True
    if changed_alias and verb.startswith("-"):
        return run_git(eng, [A(verb)] + args2, scope, penv, depth + 1, trailing)

    C = Call(eng, verb, args2, repo, cfg, scope, penv, depth, trailing, g)
    _generic_options(C)
    h = HANDLERS.get(verb)
    if h is not None:
        h(C)
    return ("opaque", None)


def norm_k(k):
    from vc_state import norm_key
    return norm_key(k)


# ---------------------------------------------------------------- config rows (29, 33, 15)
def _benign_value(v):
    return v is not None and v.strip() in BENIGN_CMD


def _exec_string(eng, value, scope, repo, depth, row):
    """Row 32: parse a command string and apply the table to it."""
    if value is None:
        eng.ask("32", "a command string that is only known at run time")
        return
    if value.strip() in BENIGN_CMD:
        return
    sc = scope.copy()
    top = eng.toplevel(repo)
    if top:
        sc.cwd = top
    eng.walk_text(value, sc, depth, row)


def _config_key_verdict(eng, key, value, unknown, scope, repo, depth, row):
    k = key.lower()
    if k.startswith("<"):
        eng.ask("29", "git config is set through an environment value the guard cannot read")
        return
    if k == "core.hookspath":
        eng.deny("29", "core.hooksPath is not allowed on the command line")
        return
    if k == "core.logallrefupdates" and (value is None or value.strip().lower() in ("false", "0", "no", "off", "never")):
        eng.deny("15", "turning off ref logs destroys recovery data")
        return
    if re.match(r"^gc\..*expire", k):
        eng.deny("15", "gc expiry settings destroy recovery data")
        return
    if k in ("core.sshcommand", "core.fsmonitor") or k.startswith(("credential.", "include.", "includeif.")):
        eng.ask("33", "the config key %s makes git run a program or read another file" % k)
        return
    if k in EDITOR_KEYS:
        _exec_string(eng, None if unknown else value, scope, repo, depth, "32")
        return
    if k in ("user.name", "user.email"):
        return
    if k in D8_EXACT or k.startswith(D8_PREFIX):
        return
    if k.startswith("alias."):
        if value is not None and value.startswith("!") and not unknown:
            _exec_string(eng, value[1:], scope, repo, depth, "32")
        eng.ask(row, "an alias is defined on the command line")
        return
    eng.ask(row, "git config key %s is set on the command line" % k)


# ---------------------------------------------------------------- generic options (row 33, 37)
def _generic_options(C):
    eng = C.eng
    verb = C.verb
    for a in C.args:
        t = a.t
        if t == "--":
            break
        base = t.split("=", 1)[0]
        if base in ("--upload-pack", "--receive-pack", "--template", "--exec-path"):
            eng.ask("33", "%s makes git run a program or copy files from a chosen place" % base)
        if base == "--exec" and verb in ("push", "send-pack", "fetch", "pull", "ls-remote", "archive", "http-push"):
            eng.ask("33", "--exec makes git run a program")
        if verb == "clone" and t == "-u":
            eng.ask("33", "clone -u makes git run a program")
    # output files into a git dir
    out_paths = []
    for idx, a in enumerate(C.args):
        t = a.t
        if t.startswith("--output="):
            out_paths.append(A(t.split("=", 1)[1], a.u))
        elif t == "--output" and idx + 1 < len(C.args):
            out_paths.append(C.args[idx + 1])
        elif t == "-o" and verb in ("archive", "format-patch") and idx + 1 < len(C.args):
            out_paths.append(C.args[idx + 1])
    if verb == "bundle":
        # `git bundle create [options] <file> <rev-list args>` writes <file> (REV-23)
        names = [a.t for a in C.args]
        if "create" in names:
            k = names.index("create") + 1
            while k < len(C.args):
                t = C.args[k].t
                if t == "--version":
                    k += 2
                    continue
                if t.startswith("-"):
                    k += 1
                    continue
                out_paths.append(C.args[k])
                break
    for p in out_paths:
        if p.u:
            eng.ask("43", "an output path only known at run time")
            continue
        full = eng.paths.norm(p.t, C.repo.dir or C.scope.cwd)
        if eng.paths.in_git_dir(full) is not None:
            eng.deny("37", "git would write output inside a git dir")
        eng.check_settings_target(full, "write")
        eng.check_exec_target(full, "write")


# ---------------------------------------------------------------- helpers
def _cur_heads(C):
    return C.eng.heads(C.repo)


def _is_unknown_head(heads):
    return "<unknown>" in heads


def _rule11(C, what):
    """Row 11 / 12: a verb that commits or moves HEAD, on a protected HEAD."""
    eng = C.eng
    heads = _cur_heads(C)
    if "<unknown>" in heads:
        eng.ask("11", "HEAD could not be read, so %s cannot be checked" % what)
        return
    for h in sorted(heads):
        if h.startswith("<") or h.startswith("("):
            continue
        if eng.is_prot(h, C.repo):
            srepo = eng.base_repo(C.repo)
            actual = eng.state.head(srepo)
            if actual[0] == "branch" and actual[1] == h and srepo is C.repo:
                commits = eng.state.has_commits(srepo)
            else:
                commits = eng.state.branch_exists(srepo, h)
            if commits is None:
                eng.ask("11", "HEAD state could not be read, so %s cannot be checked" % what)
                continue
            if not commits:
                if what == "commit" and eng.state.repo_empty(C.repo):
                    eng.ask("12", "a first commit on an unborn %s branch" % h)
                continue
            eng.deny("11", "%s on the protected branch %s" % (what, h))
            return


def _unres_ask(C, a, what):
    if a.u or a.g:
        C.eng.ask("43", "%s is only known at run time" % what)
        return True
    return False


def _name(a):
    return vc_refs.short_branch(a.t)


def _configured_remotes(cfg):
    names = set()
    for k, _v in cfg.entries:
        m = re.match(r"^remote\.(.+)\.[a-z]+$", k)
        if m:
            names.add(m.group(1))
    return names


# ---------------------------------------------------------------- push family (rows 1-9)
def _map_dest(C, rname, src, heads):
    """D5: destination refs for a colon-less source. Returns (list of dst, unresolved)."""
    cfg = C.cfg
    names = []
    unresolved = False
    s = src
    if s in ("HEAD", "@"):
        for h in sorted(heads):
            if h.startswith("<") or h.startswith("("):
                unresolved = True
            else:
                names.append(h)
    else:
        sb = vc_refs.short_branch(s)
        if _SHA.match(sb) and not C.eng.state.branch_exists(C.repo, sb):
            return [], False
        if not _VALID_NAME.match(sb) or ".." in sb or "@{" in sb:
            return [], True
        names.append(sb)
    out = []
    default = (cfg.get("push.default") or "simple").lower()
    for n in names:
        full = "refs/heads/" + n
        mapped = None
        for spec in cfg.all("remote.%s.push" % rname) if rname else []:
            sp = spec.lstrip("+")
            ssrc, _c, sdst = sp.partition(":")
            if not _c:
                sdst = ssrc
            if "*" in ssrc:
                pre, _, post = ssrc.partition("*")
                if full.startswith(pre) and full.endswith(post) and len(full) >= len(pre) + len(post):
                    mid = full[len(pre):len(full) - len(post)]
                    mapped = sdst.replace("*", mid)
            elif ssrc in (full, n) or (ssrc == "HEAD" and s in ("HEAD", "@")):
                mapped = sdst
        if mapped is not None:
            out.append(mapped)
            continue
        if default in ("upstream", "tracking"):
            if rname is None or cfg.get("branch.%s.remote" % n) in (rname, None):
                m = cfg.get("branch.%s.merge" % n)
                if m:
                    out.append(vc_refs.short_branch(m))
                    continue
        out.append(n)
    return out, unresolved


def h_push(C, verb=None):
    eng = C.eng
    verb = verb or C.verb
    o = C.parse(verb if verb in vc_opts.VERBS else "push")
    cfg = C.cfg
    if o.has("force"):
        eng.deny("3", "a force push can destroy remote history")
    if o.has("mirror"):
        eng.deny("3", "a mirror push replaces every remote ref")
    if o.has("prune"):
        eng.deny("3", "push --prune deletes remote refs")
    allb = o.has("all", "branches", "mirror")
    if o.has("no-verify"):
        eng.ask("8", "--no-verify skips the push hooks")
    if o.has("receive-pack", "exec"):
        eng.ask("7", "--receive-pack or --exec makes git run a program")
    delete = o.has("delete")
    tags_flag = o.has("tags", "follow-tags") or cfg.truthy("push.followtags")
    pos = list(o.all_pos)
    repo_opt = o.first("repo")
    if repo_opt is not None:
        remote = A(repo_opt)
        refspecs = pos
    else:
        remote = pos[0] if pos else None
        refspecs = pos[1:]
    heads = _cur_heads(C)
    configured = _configured_remotes(cfg)
    rname = None
    if remote is not None:
        if remote.u:
            eng.ask("43", "the push remote is only known at run time")
        elif remote.t in configured and remote.t not in eng.chain.remote_changes:
            rname = remote.t
        elif remote.t in eng.chain.remote_changes:
            eng.ask("7", "the push remote was changed earlier in this command")
        elif _urlish(remote.t, C.scope):
            eng.ask("7", "the push remote is a URL or path that is not a configured remote")
        # else: a plain name that is not a configured remote; git itself will refuse it
    else:
        cur = sorted(h for h in heads if not h.startswith(("<", "(")))
        rname = None
        if len(cur) >= 1:
            rname = cfg.get("branch.%s.pushremote" % cur[0]) or cfg.get("remote.pushdefault") or \
                cfg.get("branch.%s.remote" % cur[0]) or "origin"
        else:
            rname = cfg.get("remote.pushdefault") or "origin"
        if rname in eng.chain.remote_changes:
            eng.ask("7", "the push remote was changed earlier in this command")
    dests = []
    unresolved = bool(C.trailing)
    tag_dests = []
    if allb:
        dests.append("*")
    if verb in ("send-pack", "http-push") and not refspecs and not allb:
        dests.append("*")
    i = 0
    while i < len(refspecs):
        rs = refspecs[i]
        i += 1
        if rs.u:
            # a partly known refspec still names its destination: `$X:feat` pushes to feat
            _src, _c, _dst = rs.t.partition(":")
            if _c and _dst and "\x00" not in _dst and not delete:
                dests.append(_dst)
            else:
                unresolved = True
            continue
        t = rs.t
        if t == "tag" and i < len(refspecs):
            tag_dests.append(refspecs[i].t)
            i += 1
            continue
        if t.startswith("+"):
            eng.deny("3", "a + refspec forces the push")
            t = t[1:]
        if t == ":":
            dests.append("*")
            continue
        if delete:
            dests.append(t)
            continue
        if ":" in t:
            src, _, dst = t.partition(":")
            if src == "":
                if dst.startswith("refs/tags/"):
                    tag_dests.append(dst)
                    eng.deny("5", "deleting a remote tag")
                else:
                    if eng.is_prot(dst, C.repo):
                        eng.deny("1", "a push that would delete a protected branch")
                    else:
                        eng.ask("5", "deleting a remote branch")
                continue
            if dst == "":
                dst = src
            dests.append(dst)
            continue
        # colon-less source
        full_tag = t.startswith("refs/tags/")
        if full_tag:
            tag_dests.append(t)
            continue
        if eng.state.tag_exists(C.repo, t) and not eng.state.branch_exists(C.repo, t) and t not in ("HEAD", "@"):
            tag_dests.append(t)
            continue
        mapped, unres = _map_dest(C, rname, t, heads)
        if unres:
            unresolved = True
        dests.extend(mapped)
    config_needed = (not refspecs and not allb and verb == "push") or any(":" not in r.t for r in refspecs if not r.u)
    if repo_unknown(C) and config_needed:
        unresolved = True
    if not refspecs and not allb and verb == "push" and not repo_unknown(C):
        mirror = cfg.truthy("remote.%s.mirror" % rname) if rname else None
        specs = cfg.all("remote.%s.push" % rname) if rname else []
        default = (cfg.get("push.default") or "simple").lower()
        if mirror:
            dests.append("*")
        elif specs:
            for sp in specs:
                if sp.startswith("+"):
                    eng.deny("3", "a configured + refspec forces the push")
                    sp = sp[1:]
                src, c, dst = sp.partition(":")
                dests.append(dst if c else src)
        elif default == "nothing":
            pass
        elif default == "matching":
            for b in eng.state.local_branches(C.repo):
                if eng.is_prot(b, C.repo) and eng.state.ref_exists(C.repo, "refs/remotes/%s/%s" % (rname, b)) is not False:
                    dests.append(b)
        elif default in ("upstream", "tracking"):
            for h in sorted(heads):
                if h.startswith("<") or h.startswith("("):
                    unresolved = True
                    continue
                m = cfg.get("branch.%s.merge" % h)
                if m:
                    dests.append(vc_refs.short_branch(m))
        else:
            for h in sorted(heads):
                if h.startswith(("<", "(")):
                    unresolved = True
                else:
                    dests.append(h)
        if C.trailing:
            unresolved = True
    for d in dests:
        if d == "*" or eng.is_prot(d, C.repo):
            if delete and d != "*":
                eng.deny("1", "a remote delete of a protected branch")
            else:
                eng.deny("1", "a push to a protected branch")
            continue
        if delete:
            if d.startswith("refs/tags/") or (eng.state.tag_exists(C.repo, d) and not eng.state.branch_exists(C.repo, d)):
                eng.deny("5", "deleting a remote tag")
            else:
                eng.ask("5", "deleting a remote branch")
    for d in tag_dests:
        if delete:
            eng.deny("5", "deleting a remote tag")
        else:
            eng.ask("6", "this push sends tags")
    if tags_flag and not delete:
        eng.ask("6", "this push sends tags")
    if unresolved:
        eng.deny("2", "the push destination cannot be resolved before it runs")
    ask_paths = cfg.all("vc.askpaths")
    if ask_paths and not allb:
        _push_range_ask(C, ask_paths)


def _push_range_ask(C, ask_paths):
    # a pushed range check is only done for a plain branch push with a readable range
    pats = []
    for v in ask_paths:
        pats.extend(x for x in v.replace(",", " ").split() if x)
    if not pats:
        return
    fn = getattr(C.eng.state, "range_paths", None)
    if fn is None:
        return
    paths = fn(C.repo) or []
    for r in paths:
        for p in pats:
            if fnmatch.fnmatchcase(r, p):
                C.eng.ask("28", "the pushed range touches a money path (%s)" % p)
                return


def _urlish(name, scope):
    """A push 'remote' that is a URL or a path (git accepts both), not a remote name."""
    if any(ch in name for ch in "/:\\@") or name.startswith((".", "~")) or name.endswith(".git"):
        return True
    return bool(scope.cwd) and os.path.isdir(os.path.join(scope.cwd, name))


def repo_unknown(C):
    return C.repo is None or C.repo.dir is None


def h_subtree(C):
    eng = C.eng
    pos = [a for a in C.args if not a.t.startswith("-")]
    if not pos:
        return
    sub = pos[0].t
    if sub == "push":
        o = vc_opts.parse("push", C.args[1:] if C.args and C.args[0].t == "push" else C.args)
        p = o.pos
        # <repository> <refspec>
        if len(p) >= 2:
            dst = p[1]
            if dst.u:
                eng.deny("2", "the push destination cannot be resolved before it runs")
            else:
                d = dst.t.split(":")[-1]
                if eng.is_prot(d, C.repo):
                    eng.deny("1", "a push to a protected branch")
        elif len(p) < 2:
            eng.deny("2", "the push destination cannot be resolved before it runs")
        if len(p) >= 1 and not p[0].u and p[0].t not in _configured_remotes(C.cfg) and _urlish(p[0].t, C.scope):
            eng.ask("7", "the push remote is a URL or path")
    elif sub in ("merge", "pull"):
        heads = _cur_heads(C)
        if any(eng.is_prot(h, C.repo) for h in heads if not h.startswith(("<", "("))):
            eng.deny("10", "subtree %s into a protected branch" % sub)
        if "<unknown>" in heads:
            eng.ask("10", "HEAD could not be read")


# ---------------------------------------------------------------- protected refs (rows 10, 13, 14)
def _merged_into_protected(C, name):
    eng = C.eng
    for p in eng.protected(C.repo):
        if "*" in p or "?" in p or "[" in p:
            continue
        if not eng.state.branch_exists(C.repo, p):
            continue
        r = eng.state.is_ancestor(C.repo, name, p)
        if r:
            return True
    return False


def h_branch(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.all_pos)
    if o.has("list", "all", "remotes", "contains", "merged", "no-merged", "points-at", "show-current", "format", "sort",
             "column", "set-upstream-to", "unset-upstream", "edit-description"):
        return
    for a in pos:
        if _unres_ask(C, a, "a branch name"):
            return
    if o.has("delete"):
        force = o.has("force")
        for a in pos:
            nm = _name(a)
            if eng.is_prot(nm, C.repo):
                eng.deny("10", "deleting the protected branch %s" % nm)
            elif force:
                if not _merged_into_protected(C, nm):
                    eng.ask("14", "force-deleting a branch that is not merged into a protected branch")
        return
    if o.has("move", "copy"):
        heads = [h for h in sorted(_cur_heads(C)) if not h.startswith(("<", "("))]
        if len(pos) == 1:
            old, new = None, pos[0]
        elif len(pos) >= 2:
            old, new = pos[0], pos[1]
        else:
            return
        newn = _name(new)
        moving = o.has("move")
        if eng.is_prot(newn, C.repo):
            eng.deny("10", "%s onto the protected branch %s" % ("renaming" if moving else "copying", newn))
            return
        if moving:
            olds = [_name(old)] if old is not None else heads
            if any(eng.is_prot(x, C.repo) for x in olds):
                eng.deny("10", "renaming a protected branch")
                return
        if o.has("force") and eng.state.branch_exists(C.repo, newn):
            eng.ask("14", "overwriting the existing branch %s" % newn)
        return
    if pos:
        nm = _name(pos[0])
        if eng.is_prot(nm, C.repo):
            eng.deny("10", "creating or moving the protected branch %s" % nm)


def _switch_head(C, name):
    C.eng.set_heads(C.repo, [name])


def _whole_tree(C, t):
    s = t.rstrip("/") if t not in ("/",) else t
    if t in (":/", ":(top)") or s in (".", "..", "*", "") or t.startswith(":(top)") or t in ("./", "../"):
        return True
    if s.startswith(":(") and "top" in s.split(")")[0]:
        return True
    top = C.eng.toplevel(C.repo)
    if top and C.scope.cwd:
        full = posixpath.normpath(t if t.startswith("/") else posixpath.join(C.scope.cwd, t))
        tops = top.rstrip("/")
        if full == tops or tops.startswith(full.rstrip("/") + "/"):
            return True
    return False


def _paths_rule(C, paths):
    """Row 20: checkout/restore of paths."""
    eng = C.eng
    for a in paths:
        if a.u:
            eng.ask("43", "a path only known at run time")
            return
    specs = [a.t for a in paths]
    if not specs:
        return
    _settings_paths(C, paths, "write")
    whole = any(_whole_tree(C, s) for s in specs)
    ch = eng.state.changes(C.repo, specs, untracked=False)
    if ch is None:
        eng.ask("20", "the changes under these paths could not be read")
        return
    if not ch:
        return
    if whole:
        eng.deny("20", "this would discard tracked changes across the whole tree")
    else:
        eng.ask("20", "this would discard tracked changes in the named paths")


def _settings_paths(C, paths, kind):
    """Rows 39b and 39f: git writing, removing or moving a Claude settings file, or code that Claude Code runs
    outside the sandbox, named on the command line."""
    eng = C.eng
    base = C.repo.dir if C.repo is not None and C.repo.dir else C.scope.cwd      # `git -C dir` paths are relative to dir
    for a in paths:
        if a.u or not a.t or a.t.startswith(":") or (not base and not a.t.startswith("/")):
            continue
        full = eng.paths.norm(a.t, base)
        eng.check_settings_target(full, kind)
        eng.check_exec_target(full, kind)                        # row 39f
        if posixpath.basename(full).lower() == ".claude":         # `.` and other whole-tree specs are left out
            eng.check_settings_dir_remove(full, kind)


def _plain_args(C, value_opts=()):
    """Positional words of a verb without an option table (`--` ends options)."""
    out, i, dd = [], 0, False
    while i < len(C.args):
        a = C.args[i]
        if not dd and a.t == "--":
            dd = True
        elif not dd and a.t.startswith("-") and a.t != "-":
            if a.t in value_opts:
                i += 1
        else:
            out.append(a)
        i += 1
    return out


def h_rm(C):
    """`git rm` deletes the named files from the work tree unless --cached."""
    if any(a.t == "--cached" for a in C.args):
        return
    _settings_paths(C, _plain_args(C), "remove")


def h_mv(C):
    """`git mv <src>... <dst>`: the sources go away and the destination is written."""
    args = _plain_args(C)
    if len(args) < 2:
        return
    _settings_paths(C, args[:-1], "remove")
    _settings_paths(C, args[-1:], "write")
    if not args[-1].u and C.scope.cwd:
        C.eng.settings_into_dir(args[:-1], args[-1], C.scope)


def h_checkout(C):
    eng = C.eng
    verb = C.verb
    o = C.parse()
    pos = list(o.pos)
    dd = list(o.dd)
    creates = []
    for key in ("new-branch", "new-branch-force", "create", "force-create", "orphan"):
        creates.extend(o.vals(key))
    force = o.has("force", "discard-changes")
    for nm in creates:
        n = vc_refs.short_branch(nm)
        if eng.is_prot(n, C.repo):
            eng.deny("10", "creating or resetting the protected branch %s" % n)
    if o.unres:
        eng.ask("43", "an option value only known at run time")
    # row 19
    if force:
        ch = eng.state.changes(C.repo, None, untracked=False)
        if ch is None:
            eng.ask("19", "the changes in the tree could not be read")
        elif ch:
            eng.deny("19", "a forced %s would discard tracked changes" % verb)
    if creates:
        _switch_head(C, vc_refs.short_branch(creates[-1]))
        return
    if o.has("detach"):
        _switch_head(C, "(detached)")
        for a in pos[1:]:
            pass
        return
    if verb == "switch":
        if pos:
            _set_head_for_target(C, pos[0])
        return
    # checkout: paths or branch
    restore_mode = o.has("ours", "theirs", "merge", "conflict")
    if o.has_dd:
        treeish = pos[0] if pos else None
        if not restore_mode and not o.has("patch"):
            _paths_rule(C, dd)
        elif o.has("patch"):
            _paths_rule(C, dd)
        return
    if not pos:
        return
    first = pos[0]
    if first.u:
        eng.ask("43", "a checkout target only known at run time")
        return
    is_ref = eng.state.rev_exists(C.repo, first.t) if first.t not in ("-",) else True
    exists_path = bool(C.scope.cwd) and os.path.exists(os.path.join(C.scope.cwd, first.t))
    path_like = _whole_tree(C, first.t) or first.g or first.t.startswith(":")
    if len(pos) == 1 and not path_like and (is_ref or not exists_path or first.t == "-" or first.t.startswith("@{")):
        _set_head_for_target(C, first)
        return
    if len(pos) >= 2 and is_ref:
        if not restore_mode:
            _paths_rule(C, pos[1:])
        return
    if restore_mode:
        return
    _paths_rule(C, pos)


def _set_head_for_target(C, a):
    eng = C.eng
    t = a.t
    if a.u:
        _switch_head(C, "<unknown>")
        return
    if t == "-" or re.match(r"^@\{-(\d+)\}$", t):
        n = 1 if t == "-" else int(re.match(r"^@\{-(\d+)\}$", t).group(1))
        pb = eng.state.prev_branch(C.repo, n)
        _switch_head(C, pb if pb else "<unknown>")
        return
    nm = vc_refs.short_branch(t)
    if eng.state.branch_exists(C.repo, nm) or eng.is_prot(nm, C.repo):
        _switch_head(C, nm)
    elif eng.state.rev_exists(C.repo, t):
        _switch_head(C, "(detached)")
    else:
        _switch_head(C, nm)


def h_restore(C):
    eng = C.eng
    o = C.parse()
    paths = list(o.all_pos)
    if o.has("ours", "theirs", "merge", "conflict"):
        return
    if o.has("staged") and not o.has("worktree"):
        return
    _paths_rule(C, paths)


def h_reset(C):
    eng = C.eng
    o = C.parse()
    if o.has("hard"):
        eng.deny("17", "reset --hard discards work")
    pos = list(o.pos)
    dd = list(o.dd)
    commit = None
    paths = []
    if o.has("patch"):
        return
    if o.has_dd:
        commit = pos[0] if pos else None
        paths = dd
    elif pos:
        first = pos[0]
        if len(pos) == 1 and not first.u and not eng.state.rev_exists(C.repo, first.t) and C.scope.cwd and \
                os.path.exists(os.path.join(C.scope.cwd, first.t)):
            paths = [first]
        else:
            commit = first
            paths = pos[1:]
    if commit is not None and not paths:
        _rule11(C, "reset")


def h_clean(C):
    o = C.parse()
    if not o.has("dry-run"):
        C.eng.deny("18", "git clean deletes untracked files")


def h_read_tree(C):
    o = C.parse()
    if o.has("u") and o.has("reset", "m"):
        C.eng.deny("17", "read-tree -u with --reset or -m discards work")


def h_checkout_index(C):
    o = C.parse()
    if o.has("force"):
        ch = C.eng.state.changes(C.repo, None, untracked=False)
        if ch is None:
            C.eng.ask("19", "the changes in the tree could not be read")
        elif ch:
            C.eng.deny("19", "checkout-index -f would overwrite tracked changes")


def h_stash(C):
    o = C.parse()
    sub = None
    for a in C.args:
        if not a.t.startswith("-"):
            sub = a.t
            break
    if sub == "clear":
        C.eng.deny("22", "stash clear deletes every stash entry")
    elif sub == "drop":
        C.eng.ask("22", "stash drop deletes a stash entry")


def h_worktree(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.pos)
    if not pos:
        return
    sub = pos[0].t
    if sub == "remove":
        n_force = sum(1 for a in C.args if a.t in ("-f", "--force")) + sum(1 for a in C.args if re.match(r"^-f+$", a.t) and len(a.t) > 2)
        if o.has("force"):
            eng.ask("23", "worktree remove --force can delete uncommitted work")
        return
    if sub != "add":
        return
    rest = pos[1:]
    names = o.vals("new-branch") + o.vals("new-branch-force")
    for nm in names:
        if eng.is_prot(nm, C.repo):
            eng.deny("10", "creating or resetting the protected branch %s" % nm)
    path = rest[0] if rest else None
    commitish = rest[1] if len(rest) > 1 else None
    if path is None or path.u:
        return
    head = None
    if names:
        head = names[-1]
    elif o.has("detach"):
        head = "(detached)"
    elif commitish is not None:
        head = vc_refs.short_branch(commitish.t) if (eng.state.branch_exists(C.repo, vc_refs.short_branch(commitish.t))
                                                     or eng.is_prot(vc_refs.short_branch(commitish.t), C.repo)) else "(detached)"
    else:
        head = posixpath.basename(path.t.rstrip("/"))
        if eng.is_prot(head, C.repo):
            eng.deny("10", "worktree add would create the protected branch %s" % head)
    full = eng.paths.norm(path.t, C.scope.cwd)
    new_repo = Repo(full)
    eng.set_heads(new_repo, [head])
    eng.chain.sim_base[eng.repo_key(new_repo)] = eng.base_repo(C.repo)


def h_update_ref(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.all_pos)
    if o.has("stdin"):
        eng.ask("13", "update-ref --stdin changes refs the guard cannot see")
        return
    if not pos:
        return
    ref = pos[0]
    if ref.u or ref.g:
        eng.ask("43", "a ref name only known at run time")
        return
    if eng.is_prot(ref.t, C.repo):
        eng.deny("10", "update-ref on the protected ref %s" % ref.t)
        return
    if ref.t == "HEAD" and not o.has("no-deref"):
        # update-ref dereferences HEAD: it moves (or with -d deletes) the branch HEAD is on
        heads = _cur_heads(C)
        if _is_unknown_head(heads):
            eng.ask("10", "HEAD could not be read, so update-ref HEAD cannot be checked")
            return
        for h in sorted(heads):
            if not h.startswith(("<", "(")) and eng.is_prot(h, C.repo):
                eng.deny("10", "update-ref HEAD moves the protected branch %s" % h)
                return
    if o.has("delete"):
        eng.ask("14", "update-ref -d deletes a ref")


def h_symbolic_ref(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.all_pos)
    if len(pos) >= 2 and not o.has("delete"):
        name, ref = pos[0], pos[1]
        if ref.u:
            eng.ask("43", "a ref name only known at run time")
            return
        if eng.is_prot(ref.t, C.repo):
            eng.deny("10", "symbolic-ref to the protected branch %s" % vc_refs.short_branch(ref.t))
            return
        if name.t == "HEAD":
            _switch_head(C, vc_refs.short_branch(ref.t))


def h_fetch(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.all_pos)
    refspecs = pos[1:]
    for a in refspecs:
        if a.u:
            eng.ask("43", "a fetch refspec only known at run time")
            continue
        t = a.t.lstrip("+")
        if ":" in t:
            dst = t.partition(":")[2]
            if dst and eng.is_prot(dst, C.repo):
                eng.deny("10", "%s into the protected ref %s" % (C.verb, dst))


def h_rebase(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.all_pos)
    if o.has("update-refs") and not o.has("no-update-refs"):
        eng.ask("13", "rebase --update-refs moves other branches")
    elif C.cfg.truthy("rebase.updaterefs") and not o.has("no-update-refs"):
        eng.ask("13", "rebase.updateRefs moves other branches")
    for ex in o.vals("exec"):
        _exec_string(eng, ex, C.scope, C.repo, C.depth, "32")
    branch = None
    if o.has("root"):
        branch = pos[0] if pos else None
    elif len(pos) >= 2:
        branch = pos[1]
    if branch is not None:
        if branch.u:
            eng.ask("43", "a branch name only known at run time")
        else:
            nm = _name(branch)
            if eng.is_prot(nm, C.repo):
                eng.deny("10", "rebasing the protected branch %s" % nm)
            _switch_head(C, nm)
        return
    if o.has("show-current-patch", "edit-todo"):
        return
    _rule11(C, "rebase")


def h_commit(C):
    eng = C.eng
    o = C.parse()
    if o.has("no-verify"):
        eng.ask("27", "--no-verify skips the commit hooks")
    _rule11(C, "commit")
    specs = []
    unknown = False
    for a in o.all_pos:
        if a.u:
            unknown = True
        else:
            specs.append(a.t)
    for a in C.args:
        pass
    if o.has("dry-run"):
        pass
    if "<unknown>" in _cur_heads(C):
        pass
    # gate
    vc_gate.commit_gate(eng, C.repo, C.cfg, specs, unknown, o.has("all"), C.scope)


def h_merge(C):
    eng = C.eng
    o = C.parse()
    if o.has("no-verify", "no-stat"):
        eng.ask("27", "--no-verify (or -n) skips the merge hooks")
    _rule11(C, "merge")


def h_pull(C):
    eng = C.eng
    h_fetch(C)
    o = C.opts
    if o.has("no-verify"):
        eng.ask("27", "--no-verify skips the merge hooks")
    if o.has("rebase") and C.cfg.truthy("rebase.updaterefs"):
        eng.ask("13", "rebase.updateRefs moves other branches")
    _rule11(C, "pull")


def h_cherry_pick(C):
    C.parse()
    _rule11(C, C.verb)


def h_am(C):
    o = C.parse()
    if o.has("no-verify"):
        C.eng.ask("27", "--no-verify skips the am hooks")
    _rule11(C, "am")


# ---------------------------------------------------------------- history (row 15)
def h_filter(C):
    C.eng.deny("15", "%s rewrites or destroys history" % C.verb)


def h_reflog(C):
    sub = next((a.t for a in C.args if not a.t.startswith("-")), None)
    if sub in ("expire", "delete"):
        C.eng.deny("15", "reflog %s destroys recovery data" % sub)


def h_gc(C):
    o = C.parse()
    vals = o.vals("prune")
    for v in vals:
        if vc_refs.expiry_is_recent(v):
            C.eng.deny("15", "gc --prune with a recent expiry destroys recovery data")
            return
    for v in o.vals("expire"):
        pass


def h_prune(C):
    o = C.parse()
    if not o.has("dry-run"):
        C.eng.deny("15", "prune deletes unreachable objects")


def h_repack(C):
    o = C.parse()
    for key in ("unpack-unreachable", "cruft-expiration"):
        for v in o.vals(key):
            if vc_refs.expiry_is_recent(v):
                C.eng.deny("15", "repack with an immediate unreachable expiry destroys recovery data")
                return


def h_unsafe_ask(C):
    if C.verb == "replace":
        o = C.parse()
        if not o.has("list"):
            C.eng.ask("13", "git replace changes what a branch shows")
        return
    C.eng.ask("13", "%s writes refs the guard cannot see" % C.verb)


# ---------------------------------------------------------------- staging (rows 24, 26)
def h_add(C):
    eng = C.eng
    o = C.parse()
    if o.has("force"):
        eng.ask("26", "add -f stages ignored files")
    paths = list(o.all_pos)
    scope = C.scope
    texts = []
    for a in paths:
        if a.u:
            eng.chain.add_unknown = True
            continue
        texts.append(a.t)
    vc_gate.add_filename_gate(eng, texts)
    key = eng.repo_key(C.repo)
    if o.has("all", "update") or not paths:
        eng.chain.staged.append((key, ("ALL", not o.has("update"))))
    for t in texts:
        if t in (".", "./") or _whole_tree(C, t):
            eng.chain.staged.append((key, ("ALL", True)))
        else:
            absn = eng.paths.norm(t, C.scope.cwd) if (C.scope.cwd or t.startswith("/")) else t
            eng.chain.staged.append((key, absn))
    for a in paths:
        if a.g:
            pass


# ---------------------------------------------------------------- config / remote (rows 30, 31)
def h_config(C):
    eng = C.eng
    o = C.parse()
    pos = [a for a in o.all_pos]
    sub = None
    if pos and pos[0].t in ("list", "get", "set", "unset", "rename-section", "remove-section", "edit"):
        sub = pos[0].t
        pos = pos[1:]
    read_flags = o.has("get", "get-all", "get-regexp", "get-urlmatch", "list", "show-origin", "show-scope", "name-only") \
        and not o.has("add", "replace-all", "unset", "unset-all", "rename-section", "remove-section", "edit")
    write = False
    if sub in ("set", "unset", "rename-section", "remove-section", "edit"):
        write = True
    elif o.has("add", "replace-all", "unset", "unset-all", "rename-section", "remove-section", "edit"):
        write = True
    elif not read_flags and sub is None and len(pos) >= 2:
        write = True
    if not write:
        return
    scope_wide = o.has("global", "system") or bool(o.vals("file"))
    keys = []
    if o.has("edit") or sub == "edit":
        eng.ask("30", "git config --edit changes git settings")
        return
    if pos:
        keys.append(pos[0])
    if o.has("rename-section", "remove-section") or sub in ("rename-section", "remove-section"):
        eng.ask("30", "renaming or removing a git config section")
        return
    if not keys:
        eng.ask("30", "a git config write")
        return
    key = keys[0]
    if key.u:
        eng.ask("43", "a config key only known at run time")
        return
    k = key.t.lower()
    val = pos[1].t if len(pos) >= 2 else None
    if k == "core.logallrefupdates" and (val is None or val.strip().lower() in ("false", "0", "no", "off", "never")):
        eng.deny("15", "turning off ref logs destroys recovery data")
        return
    if re.match(r"^gc\..*expire", k):
        eng.deny("15", "gc expiry settings destroy recovery data")
        return
    benign = (k in D8_EXACT or k.startswith(D8_PREFIX) or
              (k in EDITOR_KEYS and (val is None or val.strip() in BENIGN_CMD)))
    if scope_wide or k.startswith("user.") or not benign:
        eng.ask("30", "a git config write (%s)" % k)
    # record for later commands in the chain (D4), also executing alias strings
    if val is not None:
        eng.chain.config_writes.setdefault(eng.repo_key(C.repo), []).append((key.t, val))
        if k.startswith("alias.") and val.startswith("!"):
            eng.ask("34", "an alias that runs a shell command")


def h_remote(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.pos)
    if not pos:
        return
    sub = pos[0].t
    if sub in ("add", "set-url", "rename", "remove", "rm", "set-head", "set-branches"):
        eng.ask("31", "git remote %s changes where pushes go" % sub)
        for a in pos[1:3]:
            eng.chain.remote_changes.add(a.t)
            if a.u:
                pass


# ---------------------------------------------------------------- exec strings (row 32)
def h_submodule(C):
    eng = C.eng
    o = C.parse()
    pos = list(o.pos)
    if pos and pos[0].t == "foreach":
        rest = [a for a in pos[1:] if a.t != "--recursive"]
        if rest:
            a = rest[-1]
            _exec_string(eng, None if a.u else a.t, C.scope, C.repo, C.depth, "32")


def h_bisect(C):
    eng = C.eng
    args = C.args
    if args and args[0].t == "run":
        cmd = args[1:]
        if cmd:
            eng.run_command(cmd, C.scope.copy(), {}, C.depth + 1, None)
        else:
            eng.ask("32", "bisect run without a command")


def h_difftool(C):
    o = C.parse()
    for v in o.vals("extcmd"):
        _exec_string(C.eng, v, C.scope, C.repo, C.depth, "32")


def h_init(C):
    o = C.parse()
    if o.has("separate-git-dir"):
        C.eng.deny("36", "git init --separate-git-dir moves a git dir")
    if o.has("template"):
        C.eng.ask("33", "--template copies files from a chosen place")


def h_clone(C):
    o = C.parse()
    if o.has("upload-pack"):
        C.eng.ask("33", "--upload-pack makes git run a program")
    if o.has("template"):
        C.eng.ask("33", "--template copies files from a chosen place")
    for v in o.vals("config"):
        k = v.partition("=")[0].lower()
        if k == "core.hookspath":
            C.eng.deny("29", "core.hooksPath is not allowed on the command line")
        elif k not in D8_EXACT and not k.startswith(D8_PREFIX):
            C.eng.ask("29", "clone -c sets the git config key %s" % k)


HANDLERS = {
    "push": h_push, "send-pack": lambda C: h_push(C, "send-pack"), "http-push": lambda C: h_push(C, "http-push"),
    "subtree": h_subtree,
    "branch": h_branch, "checkout": h_checkout, "switch": h_checkout, "restore": h_restore, "reset": h_reset,
    "clean": h_clean, "read-tree": h_read_tree, "checkout-index": h_checkout_index, "stash": h_stash,
    "worktree": h_worktree, "update-ref": h_update_ref, "symbolic-ref": h_symbolic_ref,
    "fetch": h_fetch, "pull": h_pull, "rebase": h_rebase, "commit": h_commit, "merge": h_merge,
    "cherry-pick": h_cherry_pick, "revert": h_cherry_pick, "am": h_am,
    "filter-branch": h_filter, "filter-repo": h_filter, "reflog": h_reflog, "gc": h_gc, "prune": h_prune,
    "repack": h_repack, "replace": h_unsafe_ask, "fast-import": h_unsafe_ask,
    "add": h_add, "config": h_config, "remote": h_remote, "submodule": h_submodule, "bisect": h_bisect,
    "difftool": h_difftool, "init": h_init, "clone": h_clone, "rm": h_rm, "mv": h_mv,
}
