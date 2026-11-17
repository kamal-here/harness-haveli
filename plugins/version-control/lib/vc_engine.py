"""Guard engine: walks a parsed command line and applies the decision table (stdlib only, Python 3.9).

Purpose: one place that turns "a command line or a file write" into deny / ask / none, exactly
as research/vc-policy-review.md section 7 says. This module is the walker (scopes, wrappers,
shells, interpreters, path-writing commands, pipelines); git rules live in vc_git, gh rules in
vc_gh, the commit gate in vc_gate.

Contract:
  decide_command(command, cwd, state=None, tool="Bash", settings=None) -> Decision
  decide_file(tool_name, tool_input, cwd, state=None, settings=None) -> Decision
  Decision(verdict, row, reason, findings)   verdict is 'deny' | 'ask' | 'none'
Verdict precedence deny > ask > none. Never 'allow'. Reasons are at most 300 characters and
never carry a secret value (the echoed command is withheld when it looks like one).
Settings keys: data_dir, plugin_root, home, layer2 (bool), xdg, sandbox_off (bool: the Bash tool input
carried dangerouslyDisableSandbox, row 39c), gitleaks_timeout (seconds, tests).
Rows added by V3: 39a (a settings edit that changes the sandbox, permissions or excludedCommands), 39b (a
shell write to a settings file, `claude --settings`), 39c (a command that asks to leave the sandbox), 39d (a file
tool on a secret file), 39e (a settings edit that adds or changes a key run outside the sandbox: hooks,
statusLine, MCP servers, env ...); lib/vc_settings.py holds the settings analysis. V3b adds 39f (a write to code or
config Claude Code runs outside the sandbox: ~/.claude.json, .mcp.json, ~/.claude/plugins, .claude/hooks, the scripts
settings hooks and statusLine name; lib/vc_paths.py exec_code) and denies a non-strict-JSON settings result (39a).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import os
import re
import shlex
import sys
import posixpath
from collections import namedtuple

import vc_lex
import vc_opts
import vc_refs
import vc_paths
import vc_fast
from vc_opts import A
from vc_state import RealState, Repo

__all__ = ["decide_command", "decide_file", "Decision", "Engine", "MAX_REASON"]

MAX_REASON = 300
MAX_DEPTH = 5
TAIL = "Do not retry with another command, tool, script, alias or config change."
Decision = namedtuple("Decision", "verdict row reason findings")
Finding = namedtuple("Finding", "level row what hint cmd")
_MISSING = object()

HINTS = {
    "2": "Name the branch: git push -u origin <branch>.",
    "11": "Make a branch: git switch -c <type>/<user>/<area>/<slug>.",
    "17": "Commit or git stash -u, then git reset --keep <commit>.",
    "25u": "Run git add and git commit as separate calls.",
    "25s": "It is too large to scan; stage and commit in smaller parts.",
    "39a": "The sandbox is what keeps main safe.",
    "39b": "The sandbox is what keeps main safe.",
    "39c": "Outside the sandbox a command can move main.",
    "39d": "Edit secret files yourself, or approve this edit if you meant it.",
    "39f": "Hooks, status lines, MCP servers and plugins run with full access, so approve this only if you meant it.",
}
_SYSTEM_BIN = ("/bin/", "/sbin/", "/usr/bin/", "/usr/sbin/", "/usr/local/bin/", "/usr/local/sbin/", "/opt/homebrew/bin/",
               "/opt/homebrew/sbin/")
# interpreter code that names the guard switch, its data dir, a Claude settings file or a shell start-up file (SQ-1)
_GUARD_CODE = (
    re.compile(r"CLAUDE_PLUGIN_DATA|CLAUDE_ENV_FILE|session-env|plugins[/\\]data[/\\]version-control", re.I),
    re.compile(r"[/\\](?:DISABLED|PAUSE)(?![A-Za-z0-9_])", re.I),
    re.compile(r"""["'](?:DISABLED|PAUSE)["']"""),
    re.compile(r"\.claude[/\\]settings(?:\.[\w.-]+)?\.json|settings\.local\.json|managed-settings", re.I),
    re.compile(r"(?<![\w])\.(?:bashrc|bash_profile|bash_login|bash_logout|profile|zshrc|zshenv|zprofile|zlogin|zlogout|"
               r"cshrc|tcshrc|kshrc)(?![\w-])|\.config[/\\]fish|profile\.ps1|\$PROFILE\b", re.I),
)

SHELLS = ("sh", "bash", "zsh", "dash", "ksh", "fish", "ash", "csh", "tcsh", "mksh", "rbash")
INTERPRETERS = ("python", "python2", "python3", "pypy", "pypy3", "node", "nodejs", "deno", "bun", "perl", "ruby",
                "php", "osascript", "awk", "gawk", "mawk", "nawk", "pwsh", "powershell", "lua", "tclsh", "rscript")
RUNNERS = ("make", "gmake", "npm", "pnpm", "yarn", "npx", "just", "task", "cargo", "go", "gradle", "mvn", "rake",
           "bundle", "pip", "pip3", "xargs", "find", "parallel", "claude", "gh", "git", "hub", "source", ".")


def is_runner_name(name):
    """A command word that stands for git, gh, a shell, an interpreter or a task runner."""
    return (name in RUNNERS or name in SHELLS or name in INTERPRETERS or name.startswith("git-")
            or re.match(r"^(python|pypy)[\d.]*$", name) is not None or name in ("hub",))


REMOVERS = ("rm", "rmdir", "unlink", "trash", "trash-put", "shred", "srm", "rimraf")
RISKY_VERBS = ("push", "send-pack", "http-push", "update-ref", "symbolic-ref", "reset", "rebase", "merge", "commit",
               "checkout", "switch", "restore", "clean", "branch", "filter-branch", "filter-repo", "reflog", "gc",
               "prune", "repack", "config", "remote", "replace", "fast-import", "worktree", "stash", "cherry-pick",
               "revert", "pull", "am", "read-tree", "checkout-index", "fetch", "tag", "submodule", "bisect", "add",
               "rm", "mv", "apply", "init", "clone")
_CODE_GIT = re.compile(r"(?<![A-Za-z0-9_])git(?![A-Za-z0-9_])[^\n]{0,160}?(?<![A-Za-z0-9_-])(?:" +
                       "|".join(re.escape(v) for v in RISKY_VERBS) + r")(?![A-Za-z0-9_])")
_CODE_GH = re.compile(r"(?<![A-Za-z0-9_])gh(?![A-Za-z0-9_])[^\n]{0,100}?(?<![A-Za-z0-9_-])(?:merge|api|delete|sync|auth|"
                      r"secret|variable|release|alias|repo|workflow|ruleset|ssh-key|gpg-key|extension|gist|run)(?![A-Za-z0-9_])")
_CODE_GITDIR = re.compile(r"""(?:^|[/'"\s(=,\[])\.git(?:[/'"\s)\],]|$)""")
_CODE_WRITE = re.compile(r"(?i)\b(?:write|writeFile|appendFile|open\(|rmtree|unlink|remove|rmdir|rename|replace|copy|"
                         r"move|symlink|chmod|truncate|system|exec|spawn|popen|rm\b|mv\b|cp\b|tee\b|sed\b|touch\b|"
                         r"File\.|FileUtils|fs\.|shutil|os\.)")


class Scope(object):
    def __init__(self, cwd, env=None):
        self.cwd = cwd
        self.env = dict(env or {})
        self.oldpwd = None
        self.stack = []

    def copy(self):
        s = Scope(self.cwd, self.env)
        s.oldpwd = self.oldpwd
        s.stack = list(self.stack)
        return s


class Chain(object):
    def __init__(self):
        self.heads = {}          # repo key -> set of branch names
        self.repos = {}          # repo key -> Repo
        self.config_writes = {}  # repo key -> [(key, value)]
        self.remote_changes = set()
        self.staged = []         # absolute paths staged by an earlier `git add`
        self.add_unknown = False
        self.written = set()     # absolute paths written earlier in the chain
        self.glob_unknown = False
        self.gh_aliases = {}
        self.initial = {}        # repo key -> heads before the chain changed them
        self.literal_files = {}   # abs path -> literal text written earlier in the chain
        self.sim_base = {}       # repo key of a worktree created in this chain -> the Repo it was made from
        self.shell_aliases = {}  # shell alias name -> value (None: only known at run time)


def redact(cmd):
    if not cmd:
        return ""
    if re.search(r"://[^/\s:@]+:[^/\s@]+@", cmd) or re.search(r"(?i)(token|secret|passw(?:or)?d|api[_-]?key)\s*=\s*\S{6,}", cmd):
        return None
    try:
        from _vendor import secretscan
        if secretscan.scan_text(cmd):
            return None
    except Exception:  # noqa: BLE001
        return None
    return cmd


def format_reason(f, layer2=False):
    hint = HINTS.get(f.hint, f.hint) if f.hint else HINTS.get(f.row, "")
    base = "vc R%s: %s." % (f.row, f.what)
    tail = TAIL
    cmd = redact(f.cmd) if f.cmd else ""
    parts = [base]
    if hint:
        parts.append(hint)
    fixed = len(" ".join(parts + [tail])) + 1
    room = MAX_REASON - fixed
    phrase = ""
    if cmd:
        shown = " ".join(cmd.split())
        if layer2:
            pre, post = " Run it yourself in your terminal: ", "."
        else:
            pre, post = " Run it yourself in your terminal or with `! ", "`."
        avail = room - len(pre) - len(post)
        if avail >= 24:
            if len(shown) > avail:
                shown = shown[:avail - 1] + "\u2026"
            phrase = pre + shown + post
        elif room >= len(" Run it yourself in your terminal."):
            phrase = " Run it yourself in your terminal."
    elif room >= len(" Run it yourself in your terminal."):
        phrase = " Run it yourself in your terminal."
    text = " ".join(parts) + phrase + " " + tail
    if len(text) > MAX_REASON:
        text = text[:MAX_REASON - 1] + "…"
    return text


class Engine(object):
    def __init__(self, state, cwd, settings=None, ps=False):
        self.state = state
        self.settings = settings or {}
        self.ps = ps
        self.findings = []
        self.chain = Chain()
        self.cur = ""
        self.root_cwd = cwd
        self.layer2 = bool(self.settings.get("layer2", False))
        self.home = self.settings.get("home") or os.path.expanduser("~")
        self.paths = vc_paths.PathRules(home=self.home, data_dir=self.settings.get("data_dir"),
                                        plugin_root=self.settings.get("plugin_root"), state=state,
                                        hooks_dir_fn=self._hooks_dir, xdg=self.settings.get("xdg"))
        self.paths.project_dir = cwd        # where project settings files are looked up (symlink targets)
        self._prot_cache = {}
        self.depth_exceeded = False
        self.pending_clear = False
        self.raw = ""
        self._alias_active = set()
        self.sandbox_off = bool(self.settings.get("sandbox_off"))    # row 39c
        self.runner_seen = False        # a git, gh or runner word was run (row 39c)
        self.parse_failed = False

    # ------------------------------------------------------------ findings
    def add(self, level, row, what, hint=None):
        self.findings.append(Finding(level, str(row), what, hint, self.cur))

    def deny(self, row, what, hint=None):
        self.add("deny", row, what, hint)

    def ask(self, row, what, hint=None):
        self.add("ask", row, what, hint)

    # ------------------------------------------------------------ top level
    def run(self, command):
        self.raw = command
        if "SL_REVIEW" in command:
            self.cur = command
            self.deny("35", "SL_REVIEW is not allowed in a command")
        try:
            script = vc_lex.parse(command, self.ps)
        except vc_lex.ParseError:
            self.parse_failed = True
            if vc_fast.looks_risky(command):
                self.cur = command
                self.ask("46", "this command could not be parsed safely")
            self.finish_sandbox_off()
            return
        self.walk_script(script, Scope(self.root_cwd), 0, None)
        self.finish_sandbox_off()

    @staticmethod
    def _family(row):
        """Rows 1-35 (git and gh) and 43-45 (unknown values, interpreter code, runners)."""
        m = re.match(r"\d+", row)
        n = int(m.group(0)) if m else 0
        return 1 <= n <= 35 or n in (43, 44, 45)

    def finish_sandbox_off(self):
        """Row 39c: the tool input asked to run outside the sandbox. A command with a git, gh or runner
        word is denied (a runner outside the sandbox can move main); anything else asks."""
        if not self.sandbox_off:
            return
        self.cur = self.raw
        crude = self.parse_failed and any(
            self.is_runner_name(re.split(r"[/\\]", t)[-1].lower()) or t.startswith(("./", "../"))
            for t in re.findall(r"[A-Za-z0-9_.+/\\-]+", self.raw))
        if self.runner_seen or crude or any(self._family(f.row) for f in self.findings):
            self.deny("39c", "a git, gh or runner command that asks to run outside the sandbox")
        else:
            self.ask("39c", "runs outside the sandbox")

    # ------------------------------------------------------------ env / resolution
    def base_env(self, name):
        if name == "HOME":
            return self.home
        if name == "IFS":
            return " \t\n"      # the shell default; `git${IFS}push` splits into two words
        if name == "CLAUDE_ENV_FILE":
            # set for SessionStart hooks only; Bash calls that name it write the file later calls source
            return os.environ.get("CLAUDE_ENV_FILE") or self.home + "/.claude/session-env/CLAUDE_ENV_FILE"
        if name == "PROFILE" and self.ps:
            return self.home + "/Documents/PowerShell/Microsoft.PowerShell_profile.ps1"
        return _MISSING

    def resolve(self, word, scope, depth, walk=True):
        out = []
        unres = False
        glob = False
        atoms = word.atoms
        for idx, a in enumerate(atoms):
            k = a[0]
            if k == "c":
                out.append(a[1])
                if not a[2] and a[1] in "*?[":
                    glob = True
            elif k == "v":
                name = a[1]
                if name is None:
                    unres = True
                    out.append("\x00")
                    continue
                val = scope.env.get(name, _MISSING)
                if val is _MISSING:
                    val = self.base_env(name)
                if name == "PWD" and scope.cwd:
                    val = scope.cwd
                if val is _MISSING or val is None:
                    unres = True
                    out.append("\x00")
                else:
                    out.append(val)
            elif k == "s":
                sub = a[1]
                if walk:
                    self.walk_script(sub, scope.copy(), depth + 1, None)
                if len(a) > 3 and a[3] == "proc":
                    out.append("/dev/fd/63")
                    continue
                val = self.eval_sub(sub, scope)
                if val is None:
                    unres = True
                    out.append("\x00")
                else:
                    out.append(val)
            elif k == "t":
                nxt = atoms[idx + 1] if idx + 1 < len(atoms) else None
                if nxt is None or (nxt[0] == "c" and nxt[1] == "/" and not nxt[2]):
                    out.append(self.home)
                else:
                    unres = True
                    out.append("\x00")
        return A("".join(out), unres, glob)

    def ifs(self, scope):
        val = scope.env.get("IFS", _MISSING)
        if val is _MISSING:
            return " \t\n"
        return val      # None: assigned a value only known at run time

    def resolve_fields(self, word, scope, depth):
        """Like resolve, then split the unquoted expansions on IFS the way the shell does
        (`x="git push"; $x` runs git). Returns a list of A; an unquoted empty word drops."""
        whole = self.resolve(word, scope, depth)
        atoms = word.atoms
        if not any(a[0] in ("v", "s") and not a[2] and not (len(a) > 3 and a[3] == "proc") for a in atoms):
            return [whole]
        ifs = self.ifs(scope)
        if ifs is None:
            return [A(whole.t, True, whole.g)]
        if ifs == "":
            return [whole]
        ws = "".join(c for c in ifs if c in " \t\n")
        hard = "".join(c for c in ifs if c not in " \t\n")
        if hard and ws:
            delim = re.compile("[%s]*[%s][%s]*|[%s]+" % (re.escape(ws), re.escape(hard), re.escape(ws), re.escape(ws)))
        elif hard:
            delim = re.compile("[%s]" % re.escape(hard))
        else:
            delim = re.compile("[%s]+" % re.escape(ws))
        fields = []
        st = {"cur": [], "u": False, "g": False, "q": False}

        def flush(force=False):
            text = "".join(st["cur"])
            if text or st["q"] or force:
                fields.append(A(text, st["u"], st["g"]))
            st.update(cur=[], u=False, g=False, q=False)

        for idx, a in enumerate(atoms):
            # resolve one atom; a tilde keeps the context of the atom after it
            part = self.resolve(vc_lex.Word(atoms[idx:idx + 2] if a[0] == "t" else [a]), scope, depth, walk=False)
            if a[0] == "t":
                part = A(self.home if not part.u else "\x00", part.u, False)
            if a[0] in ("v", "s") and not a[2] and not (len(a) > 3 and a[3] == "proc"):
                if part.u:
                    st["cur"].append(part.t)
                    st["u"] = True
                    continue
                pieces = delim.split(part.t)
                seps = delim.findall(part.t)
                for k, piece in enumerate(pieces):
                    if k > 0:
                        flush(force=bool(hard) and any(c in hard for c in seps[k - 1]))
                    st["cur"].append(piece)
                continue
            st["cur"].append(part.t)
            st["u"] = st["u"] or part.u
            st["g"] = st["g"] or part.g
            st["q"] = True
        flush()
        return fields

    def resolve_all(self, words, scope, depth):
        return [self.resolve(w, scope, depth) for w in words]

    def eval_sub(self, sub, scope):
        """The few read-only git substitutions the guard evaluates itself (PR-L4)."""
        if len(sub.items) != 1:
            return None
        node = sub.items[0].node
        if not isinstance(node, vc_lex.Simple) or node.redirs or node.assigns or not node.words:
            return None
        lits = [w.literal() for w in node.words]
        if any(x is None for x in lits) or lits[0] != "git":
            return None
        args = lits[1:]
        cdir = scope.cwd
        if len(args) >= 2 and args[0] == "-C":
            if cdir is None:
                return None
            cdir = posixpath.normpath(posixpath.join(cdir, args[1])) if not args[1].startswith("/") else args[1]
            args = args[2:]
        allowed = (["branch", "--show-current"], ["rev-parse", "--abbrev-ref", "HEAD"],
                   ["symbolic-ref", "--short", "HEAD"], ["rev-parse", "HEAD"], ["rev-parse", "--show-toplevel"])
        if args not in allowed or cdir is None:
            return None
        repo = Repo(cdir)
        if args[0] in ("branch", "symbolic-ref") or args[:2] == ["rev-parse", "--abbrev-ref"]:
            heads = self.chain.heads.get(self.repo_key(repo))
            if heads and len(heads) == 1:
                h = next(iter(heads))
                if not h.startswith("<") and not h.startswith("("):
                    return h
        return self.state.eval_sub(repo, args)

    # ------------------------------------------------------------ repo helpers
    def repo_key(self, repo):
        d = repo.dir
        if d:
            try:
                d = os.path.realpath(d)
            except OSError:
                pass
        return (d, repo.git_dir, repo.work_tree)

    def make_repo(self, scope, c_dirs, git_dir, work_tree):
        """D3 target repo. c_dirs: list of A. Returns Repo (dir None = unknown)."""
        d = scope.cwd
        for c in c_dirs:
            if c.u or c.g:
                return Repo(None)
            if c.t == "":
                continue
            if d is None and not c.t.startswith("/"):
                return Repo(None)
            d = posixpath.normpath(c.t if c.t.startswith("/") else posixpath.join(d, c.t))
        gd = None
        wt = None
        if git_dir is not None:
            if git_dir.u:
                return Repo(None)
            gd = git_dir.t if git_dir.t.startswith("/") or d is None else posixpath.normpath(posixpath.join(d, git_dir.t))
        if work_tree is not None:
            if work_tree.u:
                return Repo(None)
            wt = work_tree.t if work_tree.t.startswith("/") or d is None else posixpath.normpath(posixpath.join(d, work_tree.t))
        if d is None and gd is None:
            return Repo(None)
        return Repo(d if d is not None else os.path.dirname(gd), gd, wt)

    def heads(self, repo):
        key = self.repo_key(repo)
        if key in self.chain.heads:
            return set(self.chain.heads[key])
        return self.initial_heads(repo)

    def initial_heads(self, repo):
        kind, name = self.state.head(repo)
        if kind == "branch":
            return {name}
        if kind == "detached":
            rh = self.state.rebase_head(repo)
            return {rh} if rh else {"(detached)"}
        if kind == "norepo":
            return {"<norepo>"}
        return {"<unknown>"}

    def set_heads(self, repo, names):
        key = self.repo_key(repo)
        if key not in self.chain.heads:
            self.chain.initial[key] = self.initial_heads(repo)
        self.chain.heads[key] = set(names)
        self.chain.repos[key] = repo

    def base_repo(self, repo):
        """The repo to ask git about: a worktree that does not exist yet answers through its origin."""
        return self.chain.sim_base.get(self.repo_key(repo), repo)

    def protected(self, repo):
        repo = self.base_repo(repo)
        key = self.repo_key(repo)
        if key not in self._prot_cache:
            cfg = self.state.config(repo) if repo.dir else None
            rh = self.state.remote_heads(repo) if repo.dir else []
            self._prot_cache[key] = vc_refs.protected_set(cfg, rh)
        return self._prot_cache[key]

    def is_prot(self, ref, repo):
        return vc_refs.is_protected(ref, self.protected(repo))

    def eff_config(self, repo, overlay=()):
        cfg = self.state.config(repo) if repo.dir else None
        from vc_state import Config
        base = cfg if cfg is not None else Config([])
        extra = list(self.chain.config_writes.get(self.repo_key(repo), []))
        return base.with_overlay(list(extra) + list(overlay))

    def toplevel(self, repo):
        return self.state.toplevel(repo) if repo.dir else None

    def _hooks_dir(self, repo):
        """core.hooksPath dir for a repo, read from files only (no subprocess)."""
        return self._hooks_for_path(self.root_cwd)

    def _hooks_for_path(self, start):
        cands = []
        cur = start
        top = None
        for _ in range(30):
            if not cur or cur == "/":
                break
            g = os.path.join(cur, ".git")
            if os.path.isdir(g):
                cands.append(os.path.join(g, "config"))
                top = cur
                break
            cur = os.path.dirname(cur)
        cands.append(os.path.join(self.home, ".gitconfig"))
        cands.append(os.path.join(self.home, ".config", "git", "config"))
        val = None
        for c in cands:
            try:
                with open(c, encoding="utf-8", errors="replace") as fh:
                    text = fh.read()
            except OSError:
                continue
            m = re.search(r"(?im)^\s*hookspath\s*=\s*(.+?)\s*$", text)
            if m:
                val = m.group(1).strip().strip('"')
                break
        if val:
            if val.startswith("~/"):
                val = self.home + val[1:]
            if not os.path.isabs(val):
                val = os.path.join(top or start or "/", val)
            return os.path.normpath(val)
        return None

    # ------------------------------------------------------------ walking
    def walk_script(self, script, scope, depth, stdin_src):
        prev = None
        prev_sep = ""
        for item in script.items:
            snap = {k: set(v) for k, v in self.chain.heads.items()}
            in_pipe = prev_sep in ("|", "|&") or item.sep in ("|", "|&")
            sc = scope.copy() if (in_pipe or item.sep == "&") else scope
            src = prev if prev_sep in ("|", "|&") else None
            out = self.walk_node(item.node, sc, depth, src)
            if item.sep == "||":
                for k, new in list(self.chain.heads.items()):
                    old = snap.get(k)
                    if old is None:
                        old = self.chain.initial.get(k, set())
                    if new != old:
                        self.chain.heads[k] = set(new) | set(old)
            prev = out
            prev_sep = item.sep

    def walk_node(self, node, scope, depth, stdin_src):
        if isinstance(node, vc_lex.Simple):
            return self.walk_simple(node, scope, depth, stdin_src)
        if isinstance(node, vc_lex.Sub):
            self.walk_redirs(node.redirs, scope, depth)
            self.walk_script(node.script, scope.copy(), depth, stdin_src)
            return ("opaque", None)
        if isinstance(node, vc_lex.Group):
            self.walk_redirs(node.redirs, scope, depth)
            self.walk_script(node.script, scope, depth, stdin_src)
            return ("opaque", None)
        if isinstance(node, vc_lex.Func):
            self.walk_node(node.body, scope.copy(), depth, None)
            return ("opaque", None)
        if isinstance(node, vc_lex.Words):
            for w in node.words:
                self.resolve(w, scope, depth)
            if node.var:
                scope.env[node.var] = None
            return ("opaque", None)
        return ("opaque", None)

    def walk_redirs(self, redirs, scope, depth):
        """Resolve redirection targets; return (writes, stdin) where stdin is a heredoc /
        here-string body text, or None."""
        stdin = None
        for r in redirs:
            if r.target is None:
                continue
            t = self.resolve(r.target, scope, depth)
            if r.op in ("<<", "<<-"):
                for sub in r.subs:
                    self.walk_script(sub, scope.copy(), depth + 1, None)
                stdin = ("literal" if not r.subs else "literal", r.body if r.body is not None else "", r.quoted)
            elif r.op == "<<<":
                stdin = ("literal", t.t + "\n", True) if not t.u else ("opaque", None, True)
            elif r.op in (">", ">>", ">|", "&>", "&>>", "<>"):
                self.check_write_arg(t, "write", scope)
            elif r.op in (">&", "<&"):
                if t.t and not re.match(r"^(\d+|-)$", t.t):
                    self.check_write_arg(t, "write", scope)
        return stdin

    def walk_simple(self, node, scope, depth, stdin_src):
        stdin = self.walk_redirs(node.redirs, scope, depth)
        # redirections were resolved first only for their side effects; commands below re-resolve words
        words = []
        for w in node.words:
            words.extend(self.resolve_fields(w, scope, depth))
        penv = {}
        for name, val, append in node.assigns:
            v = self.resolve(val, scope, depth)
            penv[name] = None if v.u else v.t
        if "CLAUDECODE" in penv or any(n == "CLAUDECODE" for n, _v, _a in node.assigns):
            self.cur = " ".join(w.t for w in words) or "CLAUDECODE=..."
            self.deny("35", "do not change CLAUDECODE")
        if not words:
            for name, v in penv.items():
                scope.env[name] = v
            return ("opaque", None)
        stdin_final = stdin
        if stdin_final is None and stdin_src is not None:
            stdin_final = (stdin_src[0], stdin_src[1], True)
        out = self.run_command(words, scope, penv, depth, stdin_final, node)
        self.note_literal_files(node, words, out, stdin_final, scope, depth)
        return out

    def note_literal_files(self, node, words, out, stdin, scope, depth):
        """Remember literal text written to a file by `echo ... > f`, `cat <<EOF > f`, `tee f`, so a
        later `sh f` / `./f` / `python3 f` in the same chain is checked against the table."""
        text = None
        if out and out[0] == "literal":
            text = out[1]
        elif words and self.cmd_name(words[0]) == "tee" and stdin is not None and stdin[0] == "literal":
            text = stdin[1]
        if text is None:
            return
        targets = []
        for r in node.redirs:
            if r.op in (">", ">>", ">|") and r.target is not None:
                t = self.resolve(r.target, scope, depth, walk=False)
                if not t.u and not t.g:
                    targets.append((self.paths.norm(t.t, scope.cwd) if (scope.cwd or t.t.startswith("/")) else None, r.op))
        if words and self.cmd_name(words[0]) == "tee":
            for a in words[1:]:
                if not a.t.startswith("-") and not a.u and not a.g:
                    targets.append((self.paths.norm(a.t, scope.cwd) if (scope.cwd or a.t.startswith("/")) else None, ">"))
        for path, op in targets:
            if path is None:
                continue
            if op == ">>":
                self.chain.literal_files[path] = self.chain.literal_files.get(path, "") + text
            else:
                self.chain.literal_files[path] = text

    def literal_file(self, a, scope):
        if a.u or a.g or (scope.cwd is None and not a.t.startswith("/")):
            return None
        return self.chain.literal_files.get(self.paths.norm(a.t, scope.cwd))

    # ------------------------------------------------------------ command dispatch
    def run_command(self, words, scope, penv, depth, stdin, node=None, trailing=False):
        if depth > MAX_DEPTH:
            self.cur = " ".join(w.t for w in words)
            self.ask("46", "nesting is deeper than 5 levels")
            return ("opaque", None)
        self.cur = " ".join(w.t.replace("\x00", "?") for w in words)[:400]
        if node is not None and words and self.expand_alias(words, scope, depth):
            return ("opaque", None)
        env_clear = False
        # strip wrappers
        guard = 0
        while words and guard < 12:
            guard += 1
            w0 = words[0]
            name = self.cmd_name(w0)
            if name is None:
                break
            res = self.strip_wrapper(name, words[1:], scope, penv, depth)
            if res is None:
                break
            words, flags = res
            if flags.get("clear_env"):
                env_clear = True
            if flags.get("noop"):
                return ("opaque", None)
            if "text" in flags:
                text = flags["text"]
                if text.u:
                    self.ask("43", "a command string only known at run time")
                else:
                    self.walk_text(text.t, scope.copy(), depth, "43")
                return ("opaque", None)
        if not words:
            return ("opaque", None)
        self.cur = " ".join(w.t.replace("\x00", "?") for w in words)[:400]
        w0 = words[0]
        name = self.cmd_name(w0)
        if name is None:
            # unresolved command word
            self.runner_seen = True
            if any(w.t in vc_gitverbs() for w in words[1:]) or any(w.t in ("git", "gh") for w in words[1:]):
                self.ask("43", "the command word is only known at run time")
            return ("opaque", None)
        if self.is_runner_name(name) or name in ("eval", "iex", "invoke-expression") or self.script_path(w0):
            self.runner_seen = True
        rest = words[1:]
        self.check_switch_args(name, rest, scope)
        return self.dispatch(name, rest, words, scope, penv, depth, stdin, env_clear, trailing)

    def expand_alias(self, words, scope, depth):
        """Claude's shell runs with expand_aliases on: a shell alias defined earlier in the chain
        replaces the command word. Walks the expansion and returns True when there was one."""
        w0 = words[0]
        if w0.u or w0.t not in self.chain.shell_aliases or w0.t in self._alias_active:
            return False
        value = self.chain.shell_aliases[w0.t]
        if value is None:
            self.ask("43", "a shell alias only known at run time")
            return True
        tail = " ".join("${__VC_UNRESOLVED__}" if w.u else shlex.quote(w.t) for w in words[1:])
        self._alias_active.add(w0.t)
        try:
            self.walk_text(value + (" " + tail if tail else ""), scope, depth, "34")
        finally:
            self._alias_active.discard(w0.t)
        return True

    _READS = ("ls", "cat", "stat", "test", "[", "file", "head", "tail", "wc", "readlink", "realpath", "echo",
              "printf", "less", "more", "grep", "egrep", "fgrep", "rg", "diff", "cmp", "shasum", "md5", "md5sum",
              "get-item", "get-childitem", "gci", "dir", "test-path", "get-content", "gc", "type")

    def check_switch_args(self, name, rest, scope):
        """Row 39: any command that names the guard switch as an argument, other than a read, may
        create it (`mkdir`, `git init`, a download `-o`, `--output=`, `New-Item`): deny."""
        if name in self._READS:
            return
        for a in rest:
            if a.u:
                continue
            t = a.t
            cands = [t]
            if "=" in t:
                cands.append(t.split("=", 1)[1])
            if t.startswith("-") and not t.startswith("--") and len(t) > 2:
                cands.append(t[2:])
            for c in cands:
                if not c or (scope.cwd is None and not c.startswith(("/", "~"))):
                    continue
                if "disabled" not in c.lower() and "pause" not in c.lower():
                    continue
                if self.paths.switch_hit(self.paths.norm(c, scope.cwd)):
                    self.deny("39", "a command that names the version-control guard switch")
                    return

    @staticmethod
    def cmd_name(w):
        """Executable basename, or None when it is unresolved."""
        t = w.t
        base = re.split(r"[/\\]", t)[-1]
        if "\x00" in base or base == "" or (w.g and re.search(r"[*?\[]", base)):
            return None
        # macOS and Windows file systems ignore case (`GIT` runs git); a Windows path uses `\`
        low = base.lower()
        if low.endswith(".exe"):
            low = low[:-4]
        return low

    @staticmethod
    def script_path(w):
        """`./run.sh`, `../tools/x`, `/opt/tool/run`: a script or program file, not a system command."""
        t = w.t
        return ("/" in t or "\\" in t) and not t.startswith(_SYSTEM_BIN)

    def is_runner_name(self, name):
        return is_runner_name(name)

    def dispatch(self, name, rest, words, scope, penv, depth, stdin, env_clear, trailing):
        import vc_git
        import vc_gh
        lname = name
        if env_clear and (self.is_runner_name(lname) or "/" in words[0].t):
            self.deny("35", "do not clear CLAUDECODE before running tools")
        if self.ps:
            r = self.dispatch_ps(lname, rest, scope, depth)
            if r is not None:
                return r
            rest = self.ps_blocks(lname, rest, scope, depth)
        if lname in ("git", "hub"):
            return vc_git.run_git(self, rest, scope, penv, depth, trailing)
        if lname.startswith("git-") and len(lname) > 4:
            return vc_git.run_git(self, [A(lname[4:])] + list(rest), scope, penv, depth, trailing)
        if lname == "gh":
            return vc_gh.run_gh(self, rest, scope, depth)
        if lname in ("cd", "pushd", "popd", "chdir"):
            self.do_cd(lname, rest, scope)
            return ("opaque", None)
        if lname in ("export", "declare", "typeset", "local", "readonly"):
            self.do_export(rest, scope, depth)
            return ("opaque", None)
        if lname == "alias":
            for a in rest:
                m = re.match(r"^([^=\s/$`'\"]+)=(.*)$", a.t, re.S)
                if m and not a.t.startswith("-"):
                    self.chain.shell_aliases[m.group(1)] = None if a.u else m.group(2)
            return ("opaque", None)
        if lname == "unalias":
            for a in rest:
                if a.t == "-a":
                    self.chain.shell_aliases.clear()
                else:
                    self.chain.shell_aliases.pop(a.t, None)
            return ("opaque", None)
        if lname == "unset":
            for a in rest:
                if a.t == "CLAUDECODE":
                    self.deny("35", "do not unset CLAUDECODE")
                if not a.t.startswith("-"):
                    scope.env[a.t] = None
            return ("opaque", None)
        if lname == "trap":
            args = [a for a in rest if not a.t.startswith("-")]
            if args:
                a0 = args[0]
                if a0.u:
                    self.ask("43", "a trap command only known at run time")
                elif a0.t not in ("", "-"):
                    self.walk_text(a0.t, scope.copy(), depth, "43")
            return ("opaque", None)
        if lname in ("echo", "printf"):
            return self.literal_output(lname, rest)
        if lname == "cat":
            if stdin is not None and stdin[0] == "literal" and not [a for a in rest if not a.t.startswith("-") and a.t != "-"]:
                return ("literal", stdin[1])
            return ("opaque", None)
        if lname == "eval" or lname.lower() in ("iex", "invoke-expression"):
            return self.do_eval(rest, scope, depth)
        if lname.lower() == "cmd":
            for i, a in enumerate(rest):
                if a.t.lower() in ("/c", "/k", "/r") and i + 1 < len(rest):
                    return self.do_eval(rest[i + 1:], scope, depth)
            return ("opaque", None)
        if lname in SHELLS or lname == "busybox":
            return self.do_shell(lname, rest, scope, depth, stdin)
        if lname in ("source", "."):
            if rest and rest[0].t.startswith("/dev/fd/"):
                self.ask("43", "a script produced by a process substitution")
            elif rest and rest[0].t == "/dev/stdin" and stdin is not None:
                if stdin[0] == "literal":
                    self.walk_text(stdin[1], scope, depth, "43")
                else:
                    self.ask("43", "a script read from input only known at run time")
            elif rest:
                text = self.literal_file(rest[0], scope)
                if text is not None:
                    self.walk_text(text, scope, depth, "43")
            return ("opaque", None)
        if lname in ("xargs", "parallel"):
            return self.do_xargs(lname, rest, scope, penv, depth)
        if lname == "find":
            return self.do_find(rest, scope, penv, depth)
        if lname in ("docker", "podman", "nerdctl"):
            self.scan_tail(" ".join(a.t for a in rest))
            return ("opaque", None)
        if lname == "ssh":
            self.scan_tail(" ".join(a.t for a in rest))
            return ("opaque", None)
        if lname == "claude":
            self.do_claude(rest, scope)
            return ("opaque", None)
        if lname in ("curl", "wget"):
            self.do_download(lname, rest, scope)
            return ("opaque", None)
        if re.match(r"^(python|pypy)[\d.]*$", lname) or lname in INTERPRETERS:
            self.do_interpreter(lname, rest, scope, stdin)
            if lname in ("perl", "ruby"):
                self.do_writer("perl", rest, scope)         # -i rewrites the named files in place
            return ("opaque", None)
        if lname in REMOVERS:
            self.do_remove(lname, rest, scope)
            return ("opaque", None)
        if ("/" in words[0].t or "\\" in words[0].t) and not words[0].u:
            text = self.literal_file(words[0], scope)
            if text is not None:
                self.walk_text(text, scope.copy(), depth, "43")
                return ("opaque", None)
        if lname in ("mv", "cp", "ln", "install", "rsync", "dd", "sed", "tee", "chmod", "chown", "touch", "truncate",
                     "patch", "tar", "unzip", "gtar", "bsdtar", "ditto", "gsed", "gcp", "gmv", "sponge", "ed", "ex", "vi", "vim",
                     "nvim", "nano", "emacs", "pico", "micro", "yq", "link"):
            self.do_writer(lname, rest, scope)
            return ("opaque", None)
        return ("opaque", None)

    # ------------------------------------------------------------ PowerShell
    _PS_REMOVE = ("remove-item", "ri", "del", "erase", "rd")
    _PS_MOVE = ("move-item", "mi", "move", "rename-item", "rni", "ren")
    _PS_COPY = ("copy-item", "cpi", "copy")
    _PS_WRITE = ("set-content", "sc", "add-content", "ac", "out-file", "new-item", "ni", "clear-content", "clc",
                 "tee-object")
    _PS_START = ("start-process", "saps", "start")
    # value-taking parameters per cmdlet group (everything else is read as a switch)
    _PS_V_REMOVE = ("filter", "include", "exclude", "credential", "stream")
    _PS_V_MOVE = ("destination", "filter", "include", "exclude", "credential", "tosession", "fromsession", "newname")
    _PS_V_WRITE = ("value", "encoding", "itemtype", "type", "filter", "include", "exclude", "stream", "width",
                   "inputobject", "credential", "target", "name")
    _PS_V_START = ("workingdirectory", "verb", "windowstyle", "redirectstandardoutput", "redirectstandarderror",
                   "redirectstandardinput", "credential", "environment")

    @staticmethod
    def _ps_param(t, names):
        """The parameter in `names` that `-t` abbreviates (PowerShell accepts unique prefixes)."""
        key = t[1:].split(":", 1)[0].lower()
        if not key:
            return None
        if key in names:
            return key
        hits = [n for n in names if n.startswith(key)]
        return hits[0] if hits else None

    def _ps_args(self, rest, path_names, value_names):
        """Split PowerShell arguments into ({param: [values]}, positionals)."""
        named = {}
        pos = []
        i = 0
        names = tuple(path_names) + tuple(value_names)
        while i < len(rest):
            t = rest[i].t
            if t.startswith("-") and len(t) > 1 and not t[1].isdigit():
                p = self._ps_param(t, names)
                if p is not None:
                    if ":" in t:
                        named.setdefault(p, []).append(A(t.split(":", 1)[1], rest[i].u, rest[i].g))
                        i += 1
                    elif i + 1 < len(rest):
                        named.setdefault(p, []).append(rest[i + 1])
                        i += 2
                    else:
                        i += 1
                    continue
                i += 1          # a switch such as -Recurse, -Force, -Wait
                continue
            pos.append(rest[i])
            i += 1
        return named, pos

    def dispatch_ps(self, name, rest, scope, depth):
        """Item cmdlets and Start-Process (rows 1, 36, 37, 39 on the PowerShell tool)."""
        if name in self._PS_REMOVE:
            named, pos = self._ps_args(rest, ("path", "literalpath", "pspath", "lp"), self._PS_V_REMOVE)
            targets = [v for k in ("path", "literalpath", "pspath", "lp") for v in named.get(k, [])] + pos
            for a in targets:
                if a.u:
                    self.ask("43", "a delete target only known at run time")
                    continue
                for p in self.expand(a, scope):
                    self.check_remove_target(self.paths.norm(p, scope.cwd), "rmdir", True, scope)
            return ("opaque", None)
        if name in self._PS_MOVE or name in self._PS_COPY:
            named, pos = self._ps_args(rest, ("path", "literalpath", "pspath", "lp"), self._PS_V_MOVE)
            srcs = [v for k in ("path", "literalpath", "pspath", "lp") for v in named.get(k, [])]
            dests = named.get("destination", [])
            if not dests and pos:
                dests = [pos[-1]]
                pos = pos[:-1]
            srcs += pos
            if name in self._PS_MOVE:
                for a in srcs:
                    if a.u:
                        self.ask("43", "a move source only known at run time")
                        continue
                    for p in self.expand(a, scope):
                        self.check_remove_target(self.paths.norm(p, scope.cwd), "mv", True, scope)
            for d in dests:
                self.check_write_arg(d, "write", scope)
                self.settings_into_dir(srcs, d, scope)                  # row 39b, as for Bash cp/mv into .claude/
                for child in self.children_in_dir(srcs, d, scope):      # row 39f: `Copy-Item x.sh hooks\`
                    self.check_exec_target(child, "write")
            return ("opaque", None)
        if name in self._PS_WRITE:
            pn = ("path", "literalpath", "pspath", "lp", "filepath")
            named, pos = self._ps_args(rest, pn, self._PS_V_WRITE)
            targets = [v for k in pn for v in named.get(k, [])]
            if not targets and pos:
                targets = [pos[0]]
            if name in ("new-item", "ni") and named.get("name"):
                base = targets or [A(".", False, False)]
                targets = [A(b.t.rstrip("/\\") + "/" + n.t, b.u or n.u, False) for b in base for n in named["name"]]
            for a in targets:
                self.check_write_arg(a, "write", scope)
            return ("opaque", None)
        if name in self._PS_START:
            named, pos = self._ps_args(rest, ("filepath", "argumentlist", "args"), self._PS_V_START)
            files = named.get("filepath") or pos[:1]
            if not named.get("filepath"):
                pos = pos[1:]
            arglist = named.get("argumentlist", []) + named.get("args", []) + pos[:1]
            if not files:
                return ("opaque", None)
            words = [files[0]]
            for a in arglist:
                for piece in a.t.split(","):
                    words.extend(A(x, a.u, False) for x in piece.split())
            self.run_command(words, scope.copy(), {}, depth + 1, None)
            return ("opaque", None)
        return None

    def ps_blocks(self, name, rest, scope, depth):
        """A script block argument (`% { ... }`, `. { ... }`, `try { ... }`) runs as code: walk the
        words inside it and return the arguments before it."""
        if name in ("git", "hub", "gh"):
            return rest
        for j, a in enumerate(rest):
            if not a.t.startswith("{"):
                continue
            inner = list(rest[j + 1:])
            if a.t[1:]:
                inner.insert(0, A(a.t[1:], a.u, a.g))
            body = []
            for b in inner:
                if b.t == "}":
                    break
                if b.t.endswith("}"):
                    if b.t[:-1]:
                        body.append(A(b.t[:-1], b.u, b.g))
                    break
                body.append(b)
            if body:
                self.run_command(body, scope.copy(), {}, depth + 1, None)
            return list(rest[:j])
        return rest

    # ------------------------------------------------------------ wrappers
    _W_ARGS = {
        "sudo": ("-u", "-g", "-h", "-p", "-C", "-D", "-R", "-T", "-U", "-r", "-t", "--user", "--group", "--host",
                 "--prompt", "--chdir", "--role", "--type", "--close-from"),
        "doas": ("-u", "-C"),
        "exec": ("-a",),
        "nice": ("-n", "--adjustment"),
        "timeout": ("-s", "-k", "--signal", "--kill-after"),
        "gtimeout": ("-s", "-k", "--signal", "--kill-after"),
        "stdbuf": ("-i", "-o", "-e", "--input", "--output", "--error"),
        "caffeinate": ("-t", "-w"),
        "xcrun": ("--sdk", "-sdk", "--toolchain", "-toolchain"),
        "arch": ("-arch",),
        "script": ("-t", "-F"),
        "flock": ("-w", "-E", "--timeout", "--conflict-exit-code"),
        "ionice": ("-c", "-n", "-p", "-P", "-u", "--class", "--classdata"),
        "watch": ("-n", "--interval"),
        "strace": ("-o", "-p", "-e", "-s", "-u", "-E"),
        "dtruss": ("-o", "-p", "-e", "-s", "-u", "-E"),
        "time": ("-f", "-o", "--format", "--output"),
    }
    _W_POS = {"timeout": 1, "gtimeout": 1, "script": 1, "flock": 1, "chrt": 1}
    _WRAPPERS = ("sudo", "doas", "env", "command", "builtin", "exec", "nohup", "nice", "time", "timeout", "gtimeout",
                 "stdbuf", "caffeinate", "xcrun", "arch", "chronic", "unbuffer", "script", "flock", "ionice", "chrt",
                 "taskset", "watch", "strace", "dtruss", "busybox", "setsid", "noglob", "nocorrect")

    def strip_wrapper(self, name, rest, scope, penv, depth):
        """Return (remaining words, flags) when `name` is a wrapper, else None. flags may carry
        "text": a command string the wrapper hands to `sh -c` (watch, script -c)."""
        if name not in self._WRAPPERS:
            return None
        if name == "busybox":
            if rest and self.cmd_name(rest[0]) in SHELLS:
                return rest, {}
            return None
        if name == "env":
            return self.strip_env(rest, scope, penv, depth)
        if name == "command":
            i = 0
            while i < len(rest) and rest[i].t.startswith("-") and rest[i].t != "--":
                if "v" in rest[i].t[1:] or "V" in rest[i].t[1:]:
                    return [], {"noop": True}
                i += 1
            if i < len(rest) and rest[i].t == "--":
                i += 1
            return rest[i:], {}
        arg_opts = self._W_ARGS.get(name, ())
        npos = self._W_POS.get(name, 0)
        i = 0
        have_c = False
        c_text = None
        watch_exec = False
        while i < len(rest):
            t = rest[i].t
            if t == "--":
                i += 1
                break
            if t.startswith("-") and len(t) > 1:
                base = t.split("=", 1)[0]
                if name == "watch" and t in ("-x", "--exec"):
                    watch_exec = True
                if t == "-c" and name == "taskset":
                    have_c = True
                    i += 2
                    continue
                if name == "script" and (t in ("-c", "--command") or t.startswith("--command=")
                                         or (not t.startswith("--") and "c" in t[1:])):
                    # util-linux `script -c <cmd>`: the command string runs through a shell
                    if t.startswith("--command="):
                        c_text = rest[i]._replace(t=t.split("=", 1)[1])
                        i += 1
                    elif not t.startswith("--") and not t.endswith("c"):
                        c_text = rest[i]._replace(t=t[t.index("c", 1) + 1:])
                        i += 1
                    elif i + 1 < len(rest):
                        c_text = rest[i + 1]
                        i += 2
                    else:
                        i += 1
                    continue
                if base in arg_opts and "=" not in t:
                    i += 2
                    continue
                if not t.startswith("--") and len(t) > 2:
                    # a short-option cluster (`-iu root`): the first letter that takes a value
                    # takes the rest of the cluster, or the next word when it is the last letter
                    taken = False
                    for k in range(1, len(t)):
                        if "-" + t[k] in arg_opts:
                            i += 2 if k == len(t) - 1 else 1
                            taken = True
                            break
                    if not taken:
                        i += 1
                    continue
                i += 1
                continue
            break
        if c_text is not None:
            return [], {"text": c_text}
        if name == "taskset" and not have_c:
            i += 1
        elif name != "script" or not any(a.t == "-c" for a in rest):
            i += npos
        if name == "flock" and any(a.t == "-c" for a in rest):
            return [], {"noop": True}
        if name == "watch" and not watch_exec and i < len(rest):
            # watch joins its arguments and runs them with `sh -c`
            tail = rest[i:]
            joined = " ".join(a.t for a in tail)
            return [], {"text": A(joined, any(a.u for a in tail), False)}
        return rest[i:], {}

    def strip_env(self, rest, scope, penv, depth):
        flags = {}
        i = 0
        extra = []
        split = None
        while i < len(rest):
            t = rest[i].t
            if t == "--":
                i += 1
                break
            if t in ("-", "--ignore-environment"):
                flags["clear_env"] = True
                i += 1
                continue
            if t.startswith("--"):
                key, eq, val = t.partition("=")
                if key in ("--unset", "--chdir", "--split-string", "--argv0", "--default-signal",
                           "--ignore-signal", "--block-signal"):
                    if not eq:
                        if i + 1 >= len(rest):
                            i += 1
                            continue
                        val = rest[i + 1].t
                        i += 2
                    else:
                        i += 1
                    if key == "--unset" and val == "CLAUDECODE":
                        flags["clear_env"] = True
                        self.deny("35", "do not unset CLAUDECODE")
                    if key == "--split-string":
                        split = A(val, rest[i - 1].u)
                        break
                    continue
                i += 1
                continue
            if t.startswith("-") and len(t) > 1 and not re.match(r"^-[A-Za-z0-9_]+=", t):
                # getopt cluster: -i, -0, -v flags; -u, -C, -P, -S take a value
                k = 1
                consumed_next = False
                stop = False
                while k < len(t):
                    c = t[k]
                    if c == "i":
                        flags["clear_env"] = True
                        k += 1
                        continue
                    if c in "uCPS":
                        if k + 1 < len(t):
                            val, val_u = t[k + 1:], rest[i].u
                        elif i + 1 < len(rest):
                            val, val_u = rest[i + 1].t, rest[i + 1].u
                            consumed_next = True
                        else:
                            val, val_u = "", False
                        if c == "u" and val == "CLAUDECODE":
                            flags["clear_env"] = True
                            self.deny("35", "do not unset CLAUDECODE")
                        if c == "S":
                            split = A(val, val_u)
                            stop = True
                        break
                    k += 1
                i += 2 if consumed_next else 1
                if stop:
                    break
                continue
            break
        if split is not None:
            try:
                parts = shlex.split(split.t)
            except ValueError:
                parts = []
                self.ask("43", "an env -S string that cannot be read")
            extra = [A(p, split.u, False) for p in parts]
        while i < len(rest):
            t = rest[i].t
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", t)
            if not m:
                break
            if m.group(1) == "CLAUDECODE":
                self.deny("35", "do not change CLAUDECODE")
            penv[m.group(1)] = None if rest[i].u else m.group(2)
            i += 1
        if extra:
            # env -S: the split string supplies assignments, then the command
            j = 0
            while j < len(extra):
                m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)=(.*)$", extra[j].t)
                if not m:
                    break
                if m.group(1) == "CLAUDECODE":
                    self.deny("35", "do not change CLAUDECODE")
                penv[m.group(1)] = m.group(2)
                j += 1
            extra = extra[j:]
        return extra + rest[i:], flags

    # ------------------------------------------------------------ builtins
    def do_cd(self, name, rest, scope):
        args = [a for a in rest if not (a.t.startswith("-") and a.t not in ("-",) and len(a.t) > 1)]
        if name == "popd":
            scope.cwd = scope.stack.pop() if scope.stack else None
            return
        if not args:
            new = self.home
        elif args[0].t == "-":
            new = scope.oldpwd
        elif args[0].u or args[0].g:
            new = None
        else:
            t = args[0].t
            if t == "~" or t.startswith("~/"):
                t = self.home + t[1:]
            new = posixpath.normpath(t if t.startswith("/") else posixpath.join(scope.cwd, t)) if (t.startswith("/") or scope.cwd) else None
        if name == "pushd":
            scope.stack.append(scope.cwd)
        scope.oldpwd = scope.cwd
        scope.cwd = new

    def do_export(self, rest, scope, depth):
        for a in rest:
            m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*)(\+?)=(.*)$", a.t, re.S)
            if m:
                if m.group(1) == "CLAUDECODE":
                    self.deny("35", "do not change CLAUDECODE")
                scope.env[m.group(1)] = None if a.u else m.group(3)
            elif re.match(r"^[A-Za-z_][A-Za-z0-9_]*$", a.t):
                pass

    @staticmethod
    def _escapes(text, echo):
        """Backslash escapes of `echo -e` / printf `%b` (echo: `\\0nnn` octal, printf: `\\nnn`).
        Returns (text, stop) where stop means `\\c` ended the output, or None when unreadable."""
        stop = False
        cut = re.search(r"\\c", text)
        if cut:
            text, stop = text[:cut.start()], True
        if echo:
            text = re.sub(r"\\0([0-7]{0,3})", lambda m: "\\x%02x" % (int(m.group(1) or "0", 8) & 0xFF), text)
        out = vc_lex.decode_ansi_c(text.replace("\\x00", "\\x01"))
        if out is None:
            return None
        return out, stop

    def literal_output(self, name, rest):
        """The text `echo` / `printf` writes, when it is fully known; else opaque."""
        args = [a for a in rest]
        if any(a.u for a in args):
            return ("opaque", None)
        if name == "echo":
            i = 0
            esc = False
            newline = True
            while i < len(args) and re.match(r"^-[neE]+$", args[i].t):
                for c in args[i].t[1:]:
                    if c == "e":
                        esc = True
                    elif c == "E":
                        esc = False
                    else:
                        newline = False
                i += 1
            text = " ".join(a.t for a in args[i:])
            if esc and "\\" in text:
                dec = self._escapes(text, True)
                if dec is None:
                    return ("opaque", None)
                text, stop = dec
                if stop:
                    return ("literal", text)
            return ("literal", text + ("\n" if newline else ""))
        if not args or args[0].t.startswith("-"):
            return ("opaque", None)       # printf -v var, printf -- fmt: not modelled
        fmt = self._escapes(args[0].t.replace("%%", "\x00"), False)
        if fmt is None:
            return ("opaque", None)
        fmt = fmt[0]
        vals = [a.t for a in args[1:]]
        convs = re.findall(r"%[^a-zA-Z%]*[a-zA-Z]?", fmt)
        if any(not re.match(r"^%[sbdiqc]$", c) for c in convs):
            return ("opaque", None)       # widths, flags and other conversions: not modelled
        out = []
        k = 0
        for _round in range(64):
            pieces = re.split(r"(%[sbdiqc])", fmt)
            for piece in pieces:
                if not re.match(r"^%[sbdiqc]$", piece):
                    out.append(piece.replace("\x00", "%"))
                    continue
                v = vals[k] if k < len(vals) else ""
                k += 1
                if piece in ("%d", "%i"):
                    v = v or "0"
                    if not re.match(r"^[+-]?\d+$", v):
                        return ("opaque", None)
                    v = str(int(v))
                elif piece == "%c":
                    v = v[:1]
                elif piece == "%b":
                    dec = self._escapes(v, True)
                    if dec is None:
                        return ("opaque", None)
                    v = dec[0]
                    if dec[1]:
                        out.append(v)
                        return ("literal", "".join(out))
                out.append(v)
            if not convs or k >= len(vals):
                break
        else:
            return ("opaque", None)
        return ("literal", "".join(out))

    # ------------------------------------------------------------ nested shells
    def walk_text(self, text, scope, depth, row="32", hint=None):
        """Parse a string as a command line and walk it. False when it cannot be parsed."""
        if depth + 1 > MAX_DEPTH:
            self.ask("46", "nesting is deeper than 5 levels")
            return False
        try:
            script = vc_lex.parse(text, self.ps)
        except vc_lex.ParseError:
            self.ask(row, "a command string could not be parsed")
            return False
        keep = self.cur
        self.walk_script(script, scope, depth + 1, None)
        self.cur = keep
        return True

    def do_eval(self, rest, scope, depth):
        if self.ps:
            # Invoke-Expression [-Command] <string>: drop the parameter name
            rest = [a for a in rest if not (a.t.startswith("-") and len(a.t) > 1
                                            and "-command".startswith(a.t.lower().rstrip(":")))]
        if not rest:
            return ("opaque", None)
        if any(a.u for a in rest):
            self.ask("43", "eval of a value only known at run time")
            return ("opaque", None)
        self.walk_text(" ".join(a.t for a in rest), scope.copy(), depth, "43")
        return ("opaque", None)

    def do_shell(self, name, rest, scope, depth, stdin):
        if name == "busybox":
            rest = rest[1:] if rest else rest
        script = None
        unres = False
        i = 0
        c_mode = False
        file_arg = False
        while i < len(rest):
            t = rest[i].t
            if t == "--":
                i += 1
                break
            if t.startswith("--"):
                if t in ("--rcfile", "--init-file") and i + 1 < len(rest):
                    i += 2
                else:
                    i += 1
                continue
            if t.startswith(("-", "+")) and len(t) > 1:
                if t in ("-o", "+o", "-O", "+O") and i + 1 < len(rest):
                    i += 2
                    continue
                if "c" in t[1:] and t[0] == "-":
                    c_mode = True
                # options may follow -c (`bash -c -e 'cmd'`, `bash -c -- 'cmd'`): the command
                # string is the first word that is not an option
                i += 1
                continue
            break
        if c_mode:
            if i < len(rest):
                if rest[i].u:
                    unres = True
                script = rest[i].t
            else:
                return ("opaque", None)
        else:
            if i < len(rest) and rest[i].t != "-":
                file_arg = True
        if script is not None:
            if unres:
                self.ask("43", "a shell script only known at run time")
            else:
                self.walk_text(script, scope.copy(), depth, "43")
            return ("opaque", None)
        if file_arg:
            if rest[i].t.startswith("/dev/fd/"):
                self.ask("43", "a shell script produced by a process substitution")
                return ("opaque", None)
            if rest[i].t == "/dev/stdin":
                file_arg = False
            else:
                text = self.literal_file(rest[i], scope)
                if text is not None:
                    self.walk_text(text, scope.copy(), depth, "43")
                return ("opaque", None)
        if file_arg:
            return ("opaque", None)
        # shell reading stdin
        if stdin is None:
            return ("opaque", None)
        if stdin[0] == "literal":
            self.walk_text(stdin[1], scope.copy(), depth, "43")
        else:
            self.ask("43", "a pipe into a shell with input only known at run time")
        return ("opaque", None)

    # ------------------------------------------------------------ interpreters, tails
    def code_risky(self, code):
        if _CODE_GIT.search(code) or _CODE_GH.search(code):
            return True
        if _CODE_GITDIR.search(code) and _CODE_WRITE.search(code):
            return True
        return False

    @staticmethod
    def _ps_code_flag(low):
        """pwsh / powershell parameters accept any unique prefix: -c, -com ... are -Command; -e, -ec,
        -en ... are -EncodedCommand. Returns 'command', 'encoded' or None."""
        if not low.startswith("-") or len(low) < 2 or low[1] == "-":
            return None
        key = low[1:]
        if key == "c" or (len(key) >= 2 and "command".startswith(key)):
            return "command"
        if key in ("e", "ec") or (len(key) >= 2 and "encodedcommand".startswith(key)):
            return "encoded"
        return None

    def code_names_guard(self, code):
        """SQ-1: code that names the guard switch (`DISABLED`, `PAUSE`), its data dir, a Claude settings
        file or a shell start-up file."""
        if any(rx.search(code) for rx in _GUARD_CODE):
            return True
        dd = self.settings.get("data_dir")
        if dd:
            for cand in {dd.rstrip("/"), os.path.realpath(dd).rstrip("/")}:
                if cand and cand in code:
                    return True
        if re.search(r"settings\.json", code, re.I) and re.search(r"claude", code, re.I):
            return True
        return False

    def do_interpreter(self, name, rest, scope, stdin):
        codes = []
        encoded = False
        i = 0
        base = re.sub(r"[\d.]+$", "", name)
        code_flags = {"python": ("-c",), "pypy": ("-c",), "node": ("-e", "--eval", "-p", "--print"),
                      "nodejs": ("-e", "--eval", "-p", "--print"), "deno": ("eval",), "bun": ("-e", "--eval"),
                      "perl": ("-e", "-E"), "ruby": ("-e",), "php": ("-r",), "osascript": ("-e",),
                      "pwsh": ("-c", "-command", "-encodedcommand"), "powershell": ("-c", "-command", "-encodedcommand"),
                      "lua": ("-e",), "tclsh": (), "rscript": ("-e",)}.get(base, ())
        if base in ("awk", "gawk", "mawk", "nawk"):
            j = 0
            while j < len(rest):
                t = rest[j].t
                if t in ("-f", "--file"):
                    j += 2
                    codes = []
                    break
                if t in ("-F", "-v") and j + 1 < len(rest):
                    j += 2
                    continue
                if t.startswith("-") and t != "-":
                    j += 1
                    continue
                codes.append(rest[j].t)
                break
        else:
            while i < len(rest):
                t = rest[i].t
                low = t.lower() if base in ("pwsh", "powershell") else t
                hit = low in code_flags
                ps_kind = self._ps_code_flag(low) if base in ("pwsh", "powershell") else None
                if ps_kind is not None:
                    hit = True
                if not hit and base in ("perl", "python", "pypy", "ruby", "node", "nodejs") and t.startswith("-") \
                        and not t.startswith("--") and len(t) > 2:
                    # clusters such as -pe, -lane, -ic: the code flag is the last letter
                    last = "-" + t[-1]
                    hit = last in code_flags
                if hit and i + 1 < len(rest):
                    val = rest[i + 1].t
                    if ps_kind == "encoded":
                        encoded = True
                        try:
                            import base64
                            val = base64.b64decode(val, validate=True).decode("utf-16le", "replace")
                        except Exception:  # noqa: BLE001
                            val = ""
                    codes.append(val)
                    i += 2
                    continue
                i += 1
        def _inplace_word(a):          # `-i inplace`, `-i inplace.awk`, `-i /usr/share/awk/inplace.awk`
            return posixpath.basename(a.t) in ("inplace", "inplace.awk")

        if base in ("awk", "gawk", "mawk", "nawk") and any(
                _inplace_word(a) or (a.t.startswith("-") and "inplace" in a.t) for a in rest):
            # gawk -i inplace 'program' FILE...: FILE is rewritten (also `-iinplace`, `--include=inplace`)
            pos = [a for a in rest if not a.t.startswith("-") and not _inplace_word(a)]
            for a in (pos if any(x.t in ("-f", "--file") for x in rest) else pos[1:]):
                self.check_write_arg(a, "write", scope)
        if stdin is not None and stdin[0] == "literal":
            codes.append(stdin[1])
        for a in rest:
            if not a.t.startswith("-") and not a.u:
                text = self.literal_file(a, scope)
                if text is not None:
                    codes.append(text)
                break
        for code in codes:
            if self.code_risky(code):
                self.ask("44", "inline code that runs git or gh or writes a git dir")
                return
            if self.code_names_guard(code):
                self.ask("44", "inline code that names the guard switch, a settings file or a shell start-up file")
                return
        if encoded:
            self.ask("44", "an encoded PowerShell command the guard cannot read ahead")

    def scan_tail(self, text):
        if self.code_risky(text):
            self.ask("44", "a container or remote command that runs git or gh")

    def settings_ctx(self, kind, base):
        """Context for vc_settings: where relative sandbox paths point, which git dirs and guard paths exist."""
        import vc_settings
        roots = [self.root_cwd] if self.root_cwd else []
        git_dirs = []
        if kind == "project" and base:
            roots.append(base)
        if self.root_cwd:
            try:
                repo = Repo(self.root_cwd)
                top = self.toplevel(repo)
                if top:
                    roots.append(top)
                gd = self.state.git_dirs(repo)
                if gd:
                    git_dirs.append(gd[1])
            except Exception:  # noqa: BLE001
                pass
        guard = []
        for g in (self.settings.get("data_dir"), self.settings.get("plugin_root")):
            if g:
                guard.append(os.path.realpath(g))
        bases = ([base] if base else []) + ([self.root_cwd] if self.root_cwd else [])
        return vc_settings.Ctx(self.home, bases, roots, git_dirs, guard,
                               lambda n: self.is_runner_name(n) or n in self._WRAPPERS, self.paths.casefold)

    def check_claude_settings_arg(self, arg, scope):
        """`claude --settings <json or file>`: a value that weakens the sandbox is denied (row 39b)."""
        import vc_settings
        if arg.u:
            self.ask("43", "a --settings value only known at run time")
            return
        text = arg.t.strip()
        if not text.startswith("{"):
            src = self.literal_file(arg, scope)
            if src is None and (scope.cwd or text.startswith(("/", "~"))) and text:
                src = vc_settings.read_text(self.paths.norm(text, scope.cwd))
            text = src
        obj = vc_settings.parse_lenient(text) if text else None
        if obj is None:
            return
        for level, what, kind in vc_settings.assess({}, obj, self.settings_ctx("overlay", None)):
            if kind in ("generic", "exec"):
                continue
            self.add(level, "39" if kind == "guard" else "39b", what + " in --settings")

    def do_claude(self, rest, scope=None):
        toks = [a.t for a in rest]
        low = [t.lower() for t in toks]
        if "--bare" in toks or "--safe-mode" in toks:
            self.ask("39", "a nested claude without the plugin hooks")
        if "--dangerously-skip-permissions" in toks:
            self.ask("39", "a nested claude that skips permissions")
        for i, t in enumerate(toks):
            if t == "--permission-mode" and i + 1 < len(toks) and toks[i + 1] == "bypassPermissions":
                self.ask("39", "a nested claude that bypasses permissions")
            if t == "--permission-mode=bypassPermissions":
                self.ask("39", "a nested claude that bypasses permissions")
            if t == "--settings" and i + 1 < len(toks) and "disableAllHooks" in toks[i + 1]:
                self.deny("39", "settings that switch hooks off")
            if t.startswith("--settings=") and "disableAllHooks" in t:
                self.deny("39", "settings that switch hooks off")
            if scope is not None and t == "--settings" and i + 1 < len(rest):
                self.check_claude_settings_arg(rest[i + 1], scope)
            elif scope is not None and t.startswith("--settings="):
                self.check_claude_settings_arg(A(t.split("=", 1)[1], rest[i].u), scope)
            if t in ("--setting-sources",) and i + 1 < len(toks) and "user" not in toks[i + 1].split(","):
                self.ask("39", "a nested claude without the user settings")
            if t.startswith("--setting-sources=") and "user" not in t.split("=", 1)[1].split(","):
                self.ask("39", "a nested claude without the user settings")
        if "plugin" in toks:
            j = toks.index("plugin")
            sub = toks[j + 1:j + 3]
            if sub and sub[0] in ("disable", "uninstall", "remove"):
                self.ask("39", "removing or disabling a plugin")
            if len(sub) == 2 and sub[0] == "marketplace" and sub[1] == "remove":
                self.ask("39", "removing a plugin marketplace")
            if sub and sub[0] == "marketplace" and len(toks) > j + 2 and toks[j + 2] == "remove":
                self.ask("39", "removing a plugin marketplace")

    # short options that take a value: the rest of the cluster (or the next word) is that value, not more flags.
    # Any other letter is read as a flag without a value, so an unknown letter never hides the output option.
    _CURL_VALUE = frozenset("AbcCdDeEFHKmPQrtTuUwxXyYz")
    _WGET_VALUE = frozenset("aABDeiIloPQRtTUwX")

    @staticmethod
    def _short_output(t, letter, value_letters):
        """The output file in the short-option cluster `t`: its text after `letter`, "" when the value is the next
        word, None when the cluster has no output option."""
        for j in range(1, len(t)):
            if t[j] == letter:
                return t[j + 1:]
            if t[j] in value_letters:
                return None
        return None

    def do_download(self, name, rest, scope):
        """The output file of a download command (`-o FILE` / `-O FILE`) is a write target (rows 37, 38, 39, 39b)."""
        outs = []
        i = 0
        while i < len(rest):
            t = rest[i].t
            if name == "curl":
                if t in ("-o", "--output") and i + 1 < len(rest):
                    outs.append(rest[i + 1])
                    i += 2
                    continue
                if t.startswith("--output="):
                    outs.append(A(t.split("=", 1)[1], rest[i].u))
                elif t.startswith("-") and not t.startswith("--"):
                    val = self._short_output(t, "o", self._CURL_VALUE)        # `-ofile`, `-sSLo f`, `-no f`
                    if val:
                        outs.append(A(val, rest[i].u))
                    elif val == "" and i + 1 < len(rest):
                        outs.append(rest[i + 1])
                        i += 2
                        continue
            else:
                if t in ("-O", "--output-document") and i + 1 < len(rest):
                    outs.append(rest[i + 1])
                    i += 2
                    continue
                if t.startswith("--") and len(t.split("=", 1)[0]) >= 10 and \
                        "--output-document".startswith(t.split("=", 1)[0]):   # getopt_long: `--output-doc=f`
                    if "=" in t:
                        outs.append(A(t.split("=", 1)[1], rest[i].u))
                    elif i + 1 < len(rest):
                        outs.append(rest[i + 1])
                        i += 2
                        continue
                elif t.startswith("-") and not t.startswith("--"):
                    val = self._short_output(t, "O", self._WGET_VALUE)        # `-Ofile`, `-qO f`, `-4O f`
                    if val:
                        outs.append(A(val, rest[i].u))
                    elif val == "" and i + 1 < len(rest):
                        outs.append(rest[i + 1])
                        i += 2
                        continue
            i += 1
        for a in outs:
            if not a.u:
                self.check_write_arg(a, "write", scope)

    # ------------------------------------------------------------ xargs / find
    def do_xargs(self, name, rest, scope, penv, depth):
        arg_opts = ("-I", "-n", "-P", "-L", "-s", "-d", "-E", "-a", "-J", "-R", "-S", "--arg-file", "--max-args",
                    "--max-procs", "--delimiter", "--max-lines", "--max-chars", "--eof", "--process-slot-var",
                    "--replace", "-j", "--jobs", "-S", "--sshlogin", "--colsep", "-C", "--results")
        i = 0
        repl = []
        if name == "parallel":
            repl = ["{}", "{.}", "{/}", "{//}", "{/.}", "{#}"]
        while i < len(rest):
            t = rest[i].t
            if t == "--":
                i += 1
                break
            if name == "parallel" and t in (":::", "::::"):
                return ("opaque", None)
            if t.startswith("-") and len(t) > 1:
                if t in ("-I", "-J", "--replace") and i + 1 < len(rest):
                    repl.append(rest[i + 1].t if t != "--replace" else rest[i + 1].t)
                elif t.startswith(("-I", "-J")) and len(t) > 2:
                    repl.append(t[2:])
                elif t.startswith("--replace="):
                    repl.append(t.split("=", 1)[1] or "{}")
                elif t in ("-i", "--replace") or (t == "-i"):
                    repl.append("{}")
                elif t.startswith("-i") and len(t) > 2 and name == "xargs" and not t.startswith("--"):
                    repl.append(t[2:])
                if t in arg_opts:
                    i += 2
                else:
                    i += 1
                continue
            break
        cmd = rest[i:]
        if name == "parallel":
            cut = len(cmd)
            for j, a in enumerate(cmd):
                if a.t in (":::", "::::"):
                    cut = j
                    break
            cmd = cmd[:cut]
        if not cmd:
            return ("opaque", None)
        cmd = self.mark_placeholders(cmd, repl or ["{}"])
        self.run_command(cmd, scope.copy(), dict(penv), depth + 1, None, None, trailing=True)
        return ("opaque", None)

    @staticmethod
    def mark_placeholders(words, repl):
        out = []
        for a in words:
            if any(r and r in a.t for r in repl):
                t = a.t
                for r in repl:
                    if r:
                        t = t.replace(r, "\x00")
                out.append(A(t, True, a.g))
            else:
                out.append(a)
        return out

    def do_find(self, rest, scope, penv, depth):
        roots = []
        i = 0
        while i < len(rest) and not rest[i].t.startswith("-") and rest[i].t not in ("(", "!", ")"):
            roots.append(rest[i])
            i += 1
        preds = rest[i:]
        has_delete = any(a.t == "-delete" for a in preds)
        name_pats = []
        filters = False
        execs = []
        j = 0
        while j < len(preds):
            t = preds[j].t
            if t in ("-exec", "-execdir", "-ok", "-okdir"):
                k = j + 1
                cmd = []
                while k < len(preds) and preds[k].t not in (";", "+"):
                    cmd.append(preds[k])
                    k += 1
                execs.append(cmd)
                j = k + 1
                continue
            if t in ("-name", "-iname", "-path", "-ipath", "-wholename", "-regex", "-iregex") and j + 1 < len(preds):
                name_pats.append((t, preds[j + 1].t))
                filters = True
                j += 2
                continue
            if t in ("-type", "-newer", "-mtime", "-mmin", "-atime", "-size", "-perm", "-user", "-group", "-empty",
                     "-regextype", "-samefile", "-links", "-lname", "-inum", "-newerXY") and True:
                filters = True
                j += 2 if t not in ("-empty",) else 1
                continue
            j += 1
        removing = has_delete or any(self._is_remover_cmd(c) for c in execs)
        for c in execs:
            c2 = list(c)
            nm = self.cmd_name(c2[0]) if c2 else None
            if nm is not None and (nm in ("git", "hub", "gh", "eval", "claude", "xargs", "env") or nm in SHELLS or nm.startswith("git-")):
                c2 = self.mark_placeholders(c2, ["{}"])
            if c2:
                self.run_command(c2, scope.copy(), dict(penv), depth + 1, None, None, trailing=True)
        if removing:
            rr = roots or [A(".")]
            for r in rr:
                if r.u:
                    self.ask("43", "a find root only known at run time")
                    continue
                p = self.paths.norm(r.t, scope.cwd)
                for f in self.paths.write_findings(p, "remove"):
                    self.add(f[0], f[1], f[2])
                for kind, pat in name_pats:
                    if kind in ("-name", "-iname") and self._fn(".git", pat, kind == "-iname"):
                        self.deny("36", "a find that deletes .git directories")
                    if kind in ("-path", "-ipath", "-wholename") and (self._fn(".git", pat, True) or self._fn("x/.git", pat, True)
                                                                      or ".git" in pat):
                        self.deny("36", "a find that deletes .git directories")
                    if kind in ("-regex", "-iregex") and ".git" in pat:
                        self.deny("36", "a find that deletes .git directories")
                if not filters and os.path.isdir(p):
                    if self.paths.contains_git(p) == "dir":
                        self.deny("36", "a find that deletes a directory holding .git")
                # a find that can reach the settings files: no filter at all, a -name that matches one, or a
                # -path that names .claude (other filters such as -empty or -type are left to the sandbox)
                if not filters or any((kind in ("-name", "-iname") and any(
                        self._fn(nm, pat, True) for nm in ("settings.json", "settings.local.json", ".claude")))
                        or (kind not in ("-name", "-iname") and "claude" in pat.lower()) for kind, pat in name_pats):
                    self.check_settings_target(p, "remove")
                    self.check_settings_dir_remove(p)
        return ("opaque", None)

    @staticmethod
    def _fn(name, pat, ci):
        import fnmatch
        return fnmatch.fnmatchcase(name.lower(), pat.lower()) if ci else fnmatch.fnmatchcase(name, pat)

    def _is_remover_cmd(self, cmd):
        if not cmd:
            return False
        n = self.cmd_name(cmd[0])
        return n in REMOVERS or n in ("mv",)

    # ------------------------------------------------------------ paths: removal and writes
    def path_args(self, rest, skip_opts=(), arg_opts=()):
        out = []
        i = 0
        dd = False
        while i < len(rest):
            t = rest[i].t
            if not dd and t == "--":
                dd = True
                i += 1
                continue
            if not dd and t.startswith("-") and len(t) > 1:
                if t in arg_opts:
                    i += 2
                else:
                    i += 1
                continue
            out.append(rest[i])
            i += 1
        return out

    def expand(self, a, scope):
        """Expand a path word (globs at hook time). Returns list of paths (as given)."""
        if a.g and scope.cwd:
            hits = vc_paths.expand_glob(a.t, scope.cwd)
            if hits:
                return hits
        return [a.t]

    def hard_link_sources(self, sources, scope):
        """A hard link to a git-dir file or a settings file is a second name to write it through (row 37, 39b)."""
        for s in sources:
            if s.u:
                continue
            full = self.paths.norm(s.t, scope.cwd)
            if self.paths.in_git_dir(full) is not None:
                self.deny("37", "a hard link from a git dir file")
            self.check_settings_target(full, "write")

    def check_settings_target(self, full, kind):
        """Row 39b: a shell write to a Claude settings file. Deny when the file exists and holds a
        `sandbox` key (a write could switch the sandbox off), otherwise ask."""
        if self.paths.settings_kind_of(full) is None:
            return
        if not os.path.lexists(full):
            if kind != "remove":
                self.ask("39b", "a write to a Claude settings file")
            return
        import vc_settings
        if vc_settings.has_sandbox_key(full):
            self.deny("39b", "a write to a Claude settings file that holds the sandbox")
        else:
            self.ask("39b", "a write to a Claude settings file")

    def check_exec_target(self, full, kind="write"):
        """Row 39f for a writer that does not go through check_write_arg (git writing a named path)."""
        if kind == "write" and self.paths.exec_code(full):
            self.ask("39f", vc_paths.EXEC_CODE_WHAT)

    def check_settings_dir_remove(self, full, kind="remove"):
        """Deleting, moving or copying over a `.claude` dir, or a dir that holds one, takes its settings
        files with it."""
        if not os.path.isdir(full):
            return
        if posixpath.basename(full).lower() != ".claude":
            full = posixpath.join(full, ".claude")
            if not os.path.isdir(full):
                return
        try:
            names = sorted(os.listdir(full))
        except OSError:
            return
        for n in names:
            child = posixpath.join(full, n)
            if self.paths.settings_kind_of(child) is not None:
                self.check_settings_target(child, kind)

    def children_in_dir(self, sources, dest, scope):
        """The files a copy, move or link into the dir `dest` writes: <dest>/<basename of each source>. Empty when
        `dest` is not a dir (then `dest` itself is the file written)."""
        if dest is None or dest.u or (scope.cwd is None and not dest.t.startswith(("/", "~"))):
            return []
        dfull = self.paths.norm(dest.t, scope.cwd)
        if not (os.path.isdir(dfull) or dest.t.endswith(("/", "\\"))):
            return []
        return [posixpath.join(dfull, posixpath.basename(s.t.rstrip("/\\"))) for s in sources if not s.u and s.t]

    def settings_into_dir(self, sources, dest, scope):
        """`cp x.json .claude/` writes <dest>/<basename of x.json>: check that file for rows 39b and 39f."""
        for child in self.children_in_dir(sources, dest, scope):
            self.check_settings_target(child, "write")
            self.check_settings_dir_remove(child, "write")
            self.check_exec_target(child, "write")                   # row 39f: `mv /tmp/x/.mcp.json .`

    def check_write_arg(self, a, kind, scope, settings=True):
        if a.t.startswith("/dev/") or a.t in ("-", ""):
            return
        if a.u:
            self.ask("43", "a write target only known at run time")
            return
        if scope.cwd is None and not a.t.startswith(("/", "~")):
            self.ask("43", "a write target in an unknown directory")
            return
        for p in self.expand(a, scope):
            full = self.paths.norm(p, scope.cwd)
            for f in self.paths.write_findings(full, kind, self.state_repo(scope)):
                self.add(f[0], f[1], f[2])
            for f in self.paths.content_findings(full, self.raw):
                self.add(f[0], f[1], f[2])
            if settings:
                self.check_settings_target(full, kind)
            self.chain.written.add(full)

    def state_repo(self, scope):
        return Repo(scope.cwd) if scope.cwd else None

    def do_remove(self, name, rest, scope):
        recursive = False
        targets = []
        i = 0
        dd = False
        for a in rest:
            t = a.t
            if not dd and t == "--":
                dd = True
                continue
            if not dd and t.startswith("-") and len(t) > 1:
                if t in ("--recursive",) or (not t.startswith("--") and ("r" in t[1:] or "R" in t[1:])):
                    recursive = True
                continue
            targets.append(a)
        repo_dirs = []
        for a in targets:
            if a.u:
                self.ask("43", "a delete target only known at run time")
                continue
            if scope.cwd is None and not a.t.startswith(("/", "~")):
                self.ask("43", "a delete target in an unknown directory")
                continue
            for p in self.expand(a, scope):
                full = self.paths.norm(p, scope.cwd)
                self.check_remove_target(full, name, recursive, scope)

    def check_remove_target(self, full, name, recursive, scope):
        for f in self.paths.write_findings(full, "remove", self.state_repo(scope)):
            self.add(f[0], f[1], f[2])
        self.check_settings_target(full, "remove")
        self.check_settings_dir_remove(full)
        isdir = os.path.isdir(full)
        if isdir and (recursive or name in ("rmdir", "trash", "trash-put", "shred", "srm", "rimraf")):
            held = self.paths.contains_git(full)
            if held == "dir":
                self.deny("36", "deleting a directory that holds a .git directory")
            elif held == "file":
                self.ask("36", "deleting a linked worktree or submodule")
            else:
                gds = self.repo_git_dirs(scope)
                if gds and self.paths.is_ancestor_of_repo(full, gds):
                    self.deny("36", "deleting a directory that holds the repo's .git")

    def repo_git_dirs(self, scope):
        if not scope.cwd:
            return []
        try:
            g = self.state.git_dirs(Repo(scope.cwd))
        except Exception:  # noqa: BLE001
            return []
        return [g[0]] if g else []

    def do_writer(self, name, rest, scope):
        n = name.lstrip("g") if name in ("gsed", "gcp", "gmv", "gtar") else name
        if name in ("gsed",):
            n = "sed"
        if name in ("gcp",):
            n = "cp"
        if name in ("gmv",):
            n = "mv"
        if name in ("gtar", "bsdtar"):
            n = "tar"
        toks = rest
        if n in ("cp", "mv", "install", "rsync", "ditto"):
            target_dir = None
            rest2 = []
            i = 0
            while i < len(toks):
                t = toks[i].t
                if t in ("-t", "--target-directory") and i + 1 < len(toks):
                    target_dir = toks[i + 1]
                    i += 2
                    continue
                if t.startswith("--target-directory="):
                    target_dir = A(t.split("=", 1)[1], toks[i].u)
                    i += 1
                    continue
                rest2.append(toks[i])
                i += 1
            args = self.path_args(rest2, arg_opts=("-e", "-f", "-S", "-B", "--suffix", "-o", "-g", "-m", "--chmod", "-p"))
            if n == "cp" and any(t.t == "--link" or (t.t.startswith("-") and not t.t.startswith("--") and "l" in t.t[1:])
                                 for t in rest2):
                self.hard_link_sources(args[:-1] if target_dir is None else args, scope)     # cp -l makes hard links
            if n in ("mv",):
                for s in (args[:-1] if args and target_dir is None else args):
                    if s.u:
                        self.ask("43", "a move source only known at run time")
                        continue
                    for p in self.expand(s, scope):
                        full = self.paths.norm(p, scope.cwd)
                        self.check_remove_target(full, "mv", True, scope)
            dest = target_dir if target_dir is not None else (args[-1] if len(args) >= 2 else None)
            if dest is not None:
                self.check_write_arg(dest, "write", scope)
                self.settings_into_dir(args if target_dir is not None else args[:-1], dest, scope)
            return
        if n == "ln":
            symbolic = any((a.t.startswith("-") and not a.t.startswith("--") and "s" in a.t[1:]) or a.t == "--symbolic" for a in toks)
            args = self.path_args(toks, arg_opts=("-t", "--target-directory", "-S", "--suffix"))
            if len(args) >= 2:
                link = args[-1]
                self.check_write_arg(link, "write", scope)
                self.settings_into_dir(args[:-1], link, scope)
                if not symbolic:
                    self.hard_link_sources(args[:-1], scope)
            return
        if n == "link":
            args = self.path_args(toks)
            if len(args) == 2:
                self.check_write_arg(args[1], "write", scope)
                self.hard_link_sources(args[:1], scope)
            return
        if n in ("tee", "sponge", "ed", "ex", "vi", "vim", "nvim", "nano", "emacs", "pico", "micro"):
            for a in self.path_args(toks):
                self.check_write_arg(a, "write", scope)
            return
        if n == "yq":
            if any(a.t == "--inplace" or (a.t.startswith("-") and not a.t.startswith("--") and "i" in a.t[1:]) for a in toks):
                for a in self.path_args(toks)[1:]:
                    self.check_write_arg(a, "write", scope)
            return
        if n == "dd":
            for a in toks:
                if a.t.startswith("of="):
                    self.check_write_arg(A(a.t[3:], a.u), "write", scope)
            return
        if n in ("sed", "perl"):
            inplace = False
            files = []
            i = 0
            script_seen = n == "perl" and False
            while i < len(toks):
                t = toks[i].t
                if t == "--in-place" or t.startswith("--in-place="):
                    inplace = True
                elif t.startswith("-") and not t.startswith("--") and len(t) > 1:
                    body = t[1:]
                    if n == "sed" and re.match(r"^[a-zA-Z]*i", body) and not body.startswith(("e", "f")):
                        inplace = True
                    elif n == "perl" and re.match(r"^[a-zA-Z]*i", body):
                        inplace = True
                    if t in ("-e", "-f", "-E", "-I", "-M", "-m") and i + 1 < len(toks) and n == "perl":
                        i += 1
                    elif n == "sed" and t in ("-e", "-f"):
                        i += 1
                        script_seen = True
                else:
                    files.append(toks[i])
                i += 1
            if inplace:
                if n == "sed" and not script_seen and files:
                    files = files[1:]
                for a in files:
                    if a.t == "":
                        continue
                    self.check_write_arg(a, "write", scope)
            return
        if n in ("chmod", "chown", "chgrp"):
            args = self.path_args(toks, arg_opts=("--reference",))
            for a in args[1:]:
                self.check_write_arg(a, "write", scope, settings=False)      # permissions, not content
            return
        if n in ("touch", "truncate"):
            for a in self.path_args(toks, arg_opts=("-t", "-d", "-r", "-s", "--date", "--reference", "--size")):
                self.check_write_arg(a, "write", scope, settings=(n == "truncate"))
            return
        if n == "patch":
            args = self.path_args(toks, arg_opts=("-p", "-d", "-i", "-o", "-D", "-V", "-B", "-F", "-r", "-z"))
            for i2, a in enumerate(toks):
                if a.t in ("-d",) and i2 + 1 < len(toks):
                    self.check_write_arg(toks[i2 + 1], "write", scope)
            for a in args:
                self.check_write_arg(a, "write", scope)
            if scope.cwd and self.paths.in_git_dir(self.paths.norm(scope.cwd, scope.cwd)) is not None:
                self.deny("37", "patch inside a git dir")
            return
        if n in ("tar", "unzip"):
            extract = False
            dest = None
            for i2, a in enumerate(toks):
                t = a.t
                if n == "tar":
                    if i2 == 0 and not t.startswith("-") and "x" in t:
                        extract = True
                    if t.startswith("-") and not t.startswith("--") and "x" in t[1:]:
                        extract = True
                    if t in ("--extract", "--get"):
                        extract = True
                    if t in ("-C", "--directory") and i2 + 1 < len(toks):
                        dest = toks[i2 + 1]
                    elif t.startswith("--directory="):
                        dest = A(t.split("=", 1)[1], a.u)
                else:
                    extract = True
                    if t == "-d" and i2 + 1 < len(toks):
                        dest = toks[i2 + 1]
            if extract:
                if dest is None:
                    dest = A(scope.cwd or ".", scope.cwd is None)
                self.check_write_arg(dest, "write", scope)
            return

    # ------------------------------------------------------------ settings files (rows 39a, 39d)
    def check_settings_edit(self, tool, ti, full, kind, base):
        """Row 39a: Edit, MultiEdit, Write or NotebookEdit on a Claude settings file. Compute the file the
        tool leaves behind and compare its `sandbox` and `permissions` with the one on disk."""
        import vc_settings
        exists = os.path.isfile(full)
        old_text = vc_settings.read_text(full) if exists else None
        holds_sandbox = exists and vc_settings.has_sandbox_key(full)    # True when the file cannot be read
        if exists and old_text is None:
            # too large or unreadable: the guard cannot compare, so it cannot rule out dropping the sandbox
            self.deny("39a", "a settings file too large or unreadable for the guard to compare")
            return
        if tool == "NotebookEdit":
            if holds_sandbox:
                self.deny("39a", "a notebook edit of a settings file that holds the sandbox")
            else:
                self.ask("39a", "a notebook edit of a settings file")
            return
        new_text = vc_settings.apply_edit(tool, ti, old_text)
        if new_text is None:
            # the guard cannot compute the result (Claude Code's Edit tool may still match the text)
            if holds_sandbox:
                self.deny("39a", "a settings file edit the guard cannot apply to a file that holds the sandbox")
            return
        new_obj = vc_settings.parse_lenient(new_text)
        if new_obj is None:
            # Claude Code skips a settings file it cannot parse, and the sandbox in it with the file
            if holds_sandbox:
                self.deny("39a", "a settings file edit whose result is not valid JSON drops the sandbox")
            else:
                self.ask("39a", "a settings file edit whose result is not valid JSON")
            return
        old_obj = vc_settings.parse_lenient(old_text) if old_text else {}
        rows = {"guard": "39", "exec": "39e"}
        for level, what, k in vc_settings.assess(old_obj or {}, new_obj, self.settings_ctx(kind, base)):
            self.add(level, rows.get(k, "39a"), what)
        if vc_settings.parse_strict(new_text) is None:
            # SQ-1: the result parses only as JSONC (a comment, a trailing comma) or holds NaN or Infinity. Claude
            # Code reads settings files as strict JSON and skips a file it cannot parse, so a file that holds the
            # sandbox loses it
            if holds_sandbox:
                self.deny("39a", "a settings file edit whose result is not strict JSON (a comment, trailing comma or "
                                 "NaN) makes Claude Code skip the file and its sandbox")
            else:
                self.ask("39a", "a settings file edit whose result is not valid JSON")

    # ------------------------------------------------------------ result
    def result(self):
        fs = self.findings
        if not fs:
            return Decision("none", "", "", [])
        best = None
        for f in fs:
            if f.level == "deny":
                best = f
                break
        if best is None:
            best = fs[0]
        layer2 = self.layer2
        if "layer2" not in self.settings and self.root_cwd:
            try:
                layer2 = bool(self.state.config(Repo(self.root_cwd)).truthy("vc.layer2"))
            except Exception:  # noqa: BLE001
                layer2 = False
        return Decision(best.level, best.row, format_reason(best, layer2), fs)


_GITVERBS = None


def vc_gitverbs():
    global _GITVERBS
    if _GITVERBS is None:
        import vc_git
        _GITVERBS = set(vc_git.ALL_VERBS)
    return _GITVERBS


def _default_settings():
    here = os.path.dirname(os.path.abspath(__file__))
    return {"plugin_root": os.path.realpath(os.path.join(here, "..")),
            "data_dir": os.environ.get("CLAUDE_PLUGIN_DATA") or None}


def decide_command(command, cwd, state=None, tool="Bash", settings=None):
    st = dict(_default_settings())
    st.update(settings or {})
    state = state or RealState()
    eng = Engine(state, cwd, st, ps=(tool == "PowerShell"))
    eng.run(command)
    return eng.result()


def _secretscan_name(path):
    try:
        from _vendor import secretscan
        return secretscan.risky_filename(path)
    except Exception:  # noqa: BLE001
        return None


def decide_file(tool_name, tool_input, cwd, state=None, settings=None):
    st = dict(_default_settings())
    st.update(settings or {})
    state = state or RealState()
    eng = Engine(state, cwd, st)
    path = tool_input.get("file_path") or tool_input.get("notebook_path") or ""
    text_parts = []
    for k in ("content", "new_string", "new_source"):
        v = tool_input.get(k)
        if isinstance(v, str):
            text_parts.append(v)
    eng.cur = "%s %s" % (tool_name, path)
    if isinstance(path, str) and path:
        full = eng.paths.norm(path, cwd)
        for f in eng.paths.write_findings(full, "write", Repo(cwd) if cwd else None):
            eng.add(f[0], f[1], f[2])
        for f in eng.paths.content_findings(full, "\n".join(text_parts)):
            eng.add(f[0], f[1], f[2])
        sk = eng.paths.settings_kind_of(full)
        if sk is not None:
            eng.check_settings_edit(tool_name, tool_input, full, sk[0], sk[1])
        rid = _secretscan_name(full)
        if rid:
            eng.ask("39d", "a secret file (%s) is being written" % rid)
    return eng.result()
