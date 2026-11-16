"""Option parsing the way git reads it (stdlib only, Python 3.9).

Purpose: decide which flags a git command really carries. Handles unique long-option
prefixes (`--forc`), combined short flags (`-fu`), `--opt=v` and `--opt v`, and `--`.

Contract:
  A(t, u, g)                   one argument: text, "unresolved at hook time", "has an unquoted glob"
  parse(verb, args) -> Opts    args is a list of A; verb picks the option table
  Opts.has(*names)  Opts.vals(name)  Opts.pos  Opts.dd  Opts.unknown  Opts.unres
An ambiguous long prefix counts as every option it could mean (the strict reading).
`-D` style shorts may map to several flags (`D:delete+force`).

adapted-from: none (original implementation)
"""
from __future__ import annotations

from collections import namedtuple

__all__ = ["A", "Opts", "parse", "has_verb", "VERBS"]

A = namedtuple("A", "t u g")
A.__new__.__defaults__ = (False, False)


def _spec(long_s, short_s=""):
    long_o = {}
    for tok in long_s.split():
        if tok.endswith("="):
            long_o[tok[:-1]] = 1
        elif tok.endswith("?"):
            long_o[tok[:-1]] = 2
        else:
            long_o[tok] = 0
    short_o = {}
    for tok in short_s.split():
        ch, _, name = tok.partition(":")
        if name.endswith("="):
            short_o[ch] = ([name[:-1]], 1)
        elif name.endswith("?"):
            short_o[ch] = ([name[:-1]], 2)
        else:
            short_o[ch] = (name.split("+"), 0)
    return long_o, short_o


_PUSH_L = ("all branches mirror prune delete tags follow-tags force force-with-lease? force-if-includes dry-run "
           "porcelain thin atomic signed? push-option= receive-pack= exec= repo= set-upstream verify progress quiet "
           "verbose recurse-submodules= ipv4 ipv6 stateless-rpc helper-status stdin remote= rpc")
_PUSH_S = "f:force u:set-upstream d:delete n:dry-run q:quiet v:verbose o:push-option= 4:ipv4 6:ipv6"
_FETCH_L = ("all append atomic depth= deepen= shallow-since= shallow-exclude= unshallow update-shallow force dry-run "
            "keep multiple prune prune-tags tags no-tags refetch negotiate-tip= write-fetch-head jobs= "
            "recurse-submodules= upload-pack= update-head-ok verbose quiet progress porcelain set-upstream filter= "
            "auto-gc auto-maintenance stdin ipv4 ipv6 show-forced-updates submodule-prefix= recurse-submodules-default= "
            "refmap= negotiation-tip= output= server-option= update-refs")
_FETCH_S = "f:force p:prune t:tags j:jobs= n:no-tags k:keep a:append q:quiet v:verbose u:update-head-ok m:multiple 4:ipv4 6:ipv6 o:server-option="
_MERGE_L = ("commit edit ff ff-only squash stat summary log? signoff verify strategy= strategy-option= gpg-sign? "
            "message= file= abort continue quit autostash into-name= allow-unrelated-histories verify-signatures "
            "progress quiet verbose rerere-autoupdate cleanup= overwrite-ignore autostash no-ff")
_MERGE_S = "m:message= F:file= s:strategy= X:strategy-option= n:no-stat S:gpg-sign? q:quiet v:verbose e:edit"
_PULL_L = _FETCH_L + " rebase? " + _MERGE_L
_PULL_S = "r:rebase? s:strategy= X:strategy-option= q:quiet v:verbose f:force p:prune t:tags j:jobs= n:no-stat a:append k:keep m:message= F:file= e:edit S:gpg-sign? u:update-head-ok"

VERBS = {
    "push": _spec(_PUSH_L, _PUSH_S),
    "send-pack": _spec(_PUSH_L, _PUSH_S),
    "http-push": _spec(_PUSH_L, _PUSH_S),
    "fetch": _spec(_FETCH_L, _FETCH_S),
    "pull": _spec(_PULL_L, _PULL_S),
    "merge": _spec(_MERGE_L, _MERGE_S),
    "branch": _spec(
        "delete force move copy list all remotes verbose merged? contains? points-at= format= sort= show-current "
        "set-upstream-to= unset-upstream track? edit-description create-reflog column? color? abbrev= ignore-case "
        "quiet omit-empty recurse-submodules set-upstream",
        "d:delete D:delete+force f:force m:move M:move+force c:copy C:copy+force l:list a:all r:remotes v:verbose "
        "u:set-upstream-to= t:track? i:ignore-case q:quiet"),
    "checkout": _spec(
        "orphan= force detach track? merge conflict= ours theirs patch overlay quiet progress recurse-submodules? guess "
        "ignore-other-worktrees ignore-skip-worktree-bits pathspec-from-file= pathspec-file-nul new-branch=",
        "b:new-branch= B:new-branch-force= f:force m:merge p:patch q:quiet t:track? d:detach l:reflog 2:ours 3:theirs"),
    "switch": _spec(
        "create= force-create= detach discard-changes force merge conflict= guess orphan= track? quiet progress "
        "ignore-other-worktrees recurse-submodules",
        "c:create= C:force-create= d:detach f:force m:merge t:track? q:quiet"),
    "restore": _spec(
        "source= staged worktree patch overlay merge conflict= ours theirs ignore-unmerged ignore-skip-worktree-bits "
        "pathspec-from-file= pathspec-file-nul quiet progress recurse-submodules",
        "s:source= S:staged W:worktree p:patch m:merge q:quiet"),
    "reset": _spec("soft mixed hard merge keep patch quiet pathspec-from-file= pathspec-file-nul recurse-submodules "
                   "refresh intent-to-add", "q:quiet p:patch N:intent-to-add"),
    "clean": _spec("force dry-run interactive quiet exclude=", "f:force n:dry-run i:interactive q:quiet d:d x:x X:X e:exclude="),
    "commit": _spec(
        "all amend author= date= message= file= reuse-message= reedit-message= fixup= squash= template= signoff verify "
        "verbose quiet dry-run short branch porcelain long null untracked-files? only include interactive patch edit "
        "allow-empty allow-empty-message cleanup= gpg-sign? status trailer= pathspec-from-file= pathspec-file-nul "
        "reset-author post-rewrite no-verify",
        "a:all m:message= F:file= C:reuse-message= c:reedit-message= n:no-verify s:signoff v:verbose q:quiet e:edit "
        "i:include o:only p:patch t:template= S:gpg-sign? u:untracked-files? z:null"),
    "rebase": _spec(
        "onto= keep-base continue abort skip quit edit-todo show-current-patch interactive exec= root autosquash autostash "
        "update-refs strategy= strategy-option= merge apply fork-point rebase-merges? force-rebase no-ff quiet verbose "
        "gpg-sign? signoff whitespace= committer-date-is-author-date reset-author-date empty= reapply-cherry-picks "
        "keep-empty stat verify ignore-whitespace ignore-date context= reschedule-failed-exec",
        "i:interactive x:exec= r:rebase-merges? s:strategy= X:strategy-option= m:merge f:force-rebase q:quiet v:verbose "
        "S:gpg-sign? C:context= n:no-stat"),
    "cherry-pick": _spec("edit mainline= no-commit signoff strategy= strategy-option= continue abort skip quit ff "
                         "allow-empty keep-redundant-commits gpg-sign? x append-signoff", "e:edit m:mainline= n:no-commit s:signoff "
                         "x:x X:strategy-option= S:gpg-sign?"),
    "revert": _spec("edit mainline= no-commit signoff strategy= strategy-option= continue abort skip quit gpg-sign?",
                    "e:edit m:mainline= n:no-commit s:signoff X:strategy-option= S:gpg-sign?"),
    "am": _spec("signoff keep keep-non-patch keep-cr no-keep-cr scissors utf8 3way interactive continue resolved skip "
                "abort quit show-current-patch committer-date-is-author-date ignore-date reject quiet verbose gpg-sign? "
                "whitespace= directory= include= exclude= patch-format= no-verify", "s:signoff k:keep u:utf8 3:3way i:interactive "
                "r:resolved q:quiet n:no-verify S:gpg-sign? p:p= C:C= c:scissors"),
    "worktree": _spec("branch= force detach checkout lock reason= quiet orphan track guess-remote relative-paths "
                      "expire= verbose dry-run porcelain z", "b:new-branch= B:new-branch-force= f:force q:quiet n:dry-run v:verbose"),
    "update-ref": _spec("delete message= no-deref stdin create-reflog", "d:delete m:message= z:z"),
    "symbolic-ref": _spec("delete quiet short recurse", "d:delete q:quiet m:message="),
    "gc": _spec("prune? aggressive auto quiet force cruft keep-largest-pack detach", "q:quiet"),
    "prune": _spec("dry-run verbose expire= progress", "n:dry-run v:verbose"),
    "repack": _spec("unpack-unreachable= keep-unreachable cruft cruft-expiration= window= depth= max-pack-size= "
                    "pack-kept-objects geometric= write-bitmap-index", "a:a A:A d:d l:l f:f F:F q:quiet n:n b:b k:k"),
    "read-tree": _spec("reset prefix= aggressive trivial no-sparse-checkout empty exclude-per-directory= index-output= "
                       "dry-run verbose", "u:u m:m i:i n:dry-run v:verbose"),
    "checkout-index": _spec("force all quiet index no-create prefix= stage= temp stdin", "f:force a:all q:quiet u:index n:no-create z:z"),
    "add": _spec("force all update dry-run verbose intent-to-add interactive patch edit ignore-errors ignore-missing "
                 "renormalize chmod= pathspec-from-file= pathspec-file-nul refresh sparse no-all ignore-removal",
                 "f:force A:all u:update n:dry-run v:verbose N:intent-to-add i:interactive p:patch e:edit"),
    "init": _spec("separate-git-dir= template= bare quiet shared? initial-branch= object-format=", "q:quiet b:initial-branch="),
    "clone": _spec("upload-pack= template= depth= branch= origin= recursive bare mirror shared local no-checkout quiet "
                   "verbose progress separate-git-dir= config= jobs= filter= reference= dissociate sparse single-branch "
                   "no-single-branch tags no-tags", "u:upload-pack= b:branch= o:origin= c:config= j:jobs= q:quiet v:verbose "
                   "l:local s:shared n:no-checkout"),
    "reflog": _spec("expire= expire-unreachable= all stale-fix rewrite updateref verbose dry-run single-worktree "
                    "number= n=", "n:number="),
    "difftool": _spec("extcmd= tool= no-prompt prompt gui no-gui dir-diff symlinks cached staged", "x:extcmd= t:tool= y:no-prompt g:gui d:dir-diff"),
    "stash": _spec("include-untracked all keep-index patch quiet message= staged pathspec-from-file= index", "u:include-untracked a:all k:keep-index p:patch q:quiet m:message= S:staged"),
    "remote": _spec("verbose tags no-tags track= master= fetch mirror? auto delete add push", "v:verbose t:track= m:master= f:fetch"),
    "submodule": _spec("quiet recursive cached", "q:quiet"),
    "bisect": _spec("", ""),
    "tag": _spec("annotate sign local-user= force delete verify list contains? no-contains? points-at= message= file= "
                 "create-reflog merged? no-merged? sort= format= column? color? edit cleanup= ", "a:annotate s:sign u:local-user= "
                 "f:force d:delete v:verify l:list m:message= F:file= e:edit n:n i:ignore-case"),
    "notes": _spec("", ""),
    "replace": _spec("force edit graft convert-graft-file raw format= delete list", "f:force e:edit d:delete l:list"),
    "fast-import": _spec("", ""),
    "filter-branch": _spec("", ""),
    "config": _spec("global system local worktree file= blob= get get-all get-regexp get-urlmatch replace-all add "
                    "unset unset-all rename-section remove-section list edit show-origin show-scope null name-only "
                    "includes no-includes type= bool int bool-or-int path expiry-date default= comment= fixed-value "
                    "append", "f:file= l:list e:edit z:null t:type="),
}
_DEFAULT = _spec("", "")


def has_verb(verb):
    return verb in VERBS


class Opts(object):
    def __init__(self):
        self.flags = {}       # canonical name -> list of values ('' for flags)
        self.pos = []         # positionals before `--`
        self.dd = []          # args after `--`
        self.has_dd = False
        self.unknown = []
        self.unres = False    # an option word itself was unresolved
        self.order = []       # (kind, name, A) in original order, kind in 'opt' / 'pos'

    def has(self, *names):
        return any(n in self.flags for n in names)

    def vals(self, name):
        return [v for v in self.flags.get(name, []) if v is not True]

    def first(self, name):
        v = self.vals(name)
        return v[0] if v else None

    @property
    def all_pos(self):
        return self.pos + self.dd


def _add(opts, name, val):
    opts.flags.setdefault(name, []).append(val)


def _resolve_long(name, long_o):
    """Return the list of (canonical, arity) a long option name may mean."""
    if name in long_o:
        return [(name, long_o[name])]
    if name.startswith("no-"):
        base = name[3:]
        if base in long_o:
            return [(name, 0)]
    cands = []
    for k, ar in long_o.items():
        if k.startswith(name):
            cands.append((k, ar))
        if ar == 0 and ("no-" + k).startswith(name) and name.startswith("no-"):
            cands.append(("no-" + k, 0))
    seen, out = set(), []
    for c in cands:
        if c[0] not in seen:
            seen.add(c[0])
            out.append(c)
    return out


def parse(verb, args, stop_at_positional=False):
    """Parse args (list of A) for `verb`. With stop_at_positional the first positional ends
    option parsing and the rest stay in .pos untouched."""
    long_o, short_o = VERBS.get(verb, _DEFAULT)
    o = Opts()
    i = 0
    n = len(args)
    while i < n:
        a = args[i]
        t = a.t
        if o.has_dd:
            o.dd.append(a)
            i += 1
            continue
        if t == "--" and not a.u:
            o.has_dd = True
            i += 1
            continue
        if a.u and t.startswith("-") is False and False:
            pass
        if t.startswith("--") and len(t) > 2:
            if a.u:
                o.unres = True
            body = t[2:]
            name, eq, val = body.partition("=")
            cands = _resolve_long(name, long_o)
            if not cands:
                o.unknown.append(t)
                _add(o, name, val if eq else True)
                i += 1
                continue
            consumed_next = False
            for canon, ar in cands:
                if eq:
                    _add(o, canon, val)
                elif ar == 1:
                    if i + 1 < n:
                        _add(o, canon, args[i + 1].t)
                        if args[i + 1].u:
                            o.unres = True
                        consumed_next = True
                    else:
                        _add(o, canon, True)
                else:
                    _add(o, canon, True)
                o.order.append(("opt", canon, a))
            i += 2 if consumed_next else 1
            continue
        if t.startswith("-") and len(t) > 1 and not (len(t) == 2 and t[1] == "-"):
            if a.u:
                o.unres = True
            j = 1
            consumed_next = False
            while j < len(t):
                ch = t[j]
                ent = short_o.get(ch)
                if ent is None:
                    o.unknown.append("-" + ch)
                    _add(o, "-" + ch, True)
                    j += 1
                    continue
                names, ar = ent
                if ar == 0:
                    for nm in names:
                        _add(o, nm, True)
                    j += 1
                    continue
                rest = t[j + 1:]
                if rest:
                    for nm in names:
                        _add(o, nm, rest)
                elif ar == 1 and i + 1 < n:
                    for nm in names:
                        _add(o, nm, args[i + 1].t)
                    if args[i + 1].u:
                        o.unres = True
                    consumed_next = True
                else:
                    for nm in names:
                        _add(o, nm, True)
                break
            i += 2 if consumed_next else 1
            continue
        o.pos.append(a)
        o.order.append(("pos", t, a))
        i += 1
        if stop_at_positional:
            o.pos.extend(args[i:])
            break
    return o
