"""Bash-subset lexer and parser for the version-control guard (stdlib only, Python 3.9).

Purpose: turn a shell command line into a tree the guard can walk. It is NOT shlex:
a newline separates commands, `#` only starts a comment at the start of a word, heredoc
bodies are data, and `$(...)`, backticks and `<(...)` are parsed recursively.

Contract:
  parse(text, ps=False) -> Script          raises ParseError on unbalanced input
  Script.items -> [Item(node, sep)]        sep is the operator that follows the node:
                                           ';' '&' '&&' '||' '|' '|&' '\\n' or ''
  Nodes: Simple(assigns, words, redirs), Sub(script), Group(script), Func(name, body),
         Words(words) (data words of `for`, `case`, `[[ ]]`, arithmetic: scanned for substitutions only)
  Word.atoms: ('c', ch, quoted) | ('v', name|None, quoted) | ('s', Script, quoted) | ('t',)
  expand_braces(atoms) -> [atoms] | None   (None: more than 64 words)
  decode_ansi_c(text) -> str | None        ($'...' escapes; None when undecodable)
Heredoc bodies are stored on Redir.body (a str); Redir.quoted tells whether the delimiter
was quoted (a quoted delimiter means no expansion inside the body).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import re

__all__ = ["parse", "ParseError", "Script", "Item", "Simple", "Sub", "Group", "Func", "Words",
           "Word", "Redir", "expand_braces", "decode_ansi_c", "extract_subs", "MAX_BRACE_WORDS"]

MAX_BRACE_WORDS = 64
MAX_DEPTH = 40
META = ";&|()<>\n"
WS = " \t"
RESERVED = ("if", "then", "elif", "else", "fi", "while", "until", "do", "done", "time", "!",
            "coproc", "esac", "in")
_NAME = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
SPECIAL_VARS = "?$!#@*-0123456789"


class ParseError(Exception):
    pass


class Script(object):
    def __init__(self):
        self.items = []


class Item(object):
    def __init__(self, node, sep):
        self.node = node
        self.sep = sep


class Simple(object):
    def __init__(self):
        self.assigns = []   # [(name, Word, append)]
        self.words = []
        self.redirs = []


class Sub(object):
    def __init__(self, script, redirs=None):
        self.script = script
        self.redirs = redirs or []


class Group(object):
    def __init__(self, script, redirs=None):
        self.script = script
        self.redirs = redirs or []


class Func(object):
    def __init__(self, name, body):
        self.name = name
        self.body = body


class Words(object):
    def __init__(self, words):
        self.words = words
        self.var = None     # loop variable of a `for`


class Redir(object):
    def __init__(self, op, fd, target):
        self.op = op
        self.fd = fd
        self.target = target     # Word or None
        self.body = None         # heredoc body text
        self.quoted = False      # heredoc delimiter quoted
        self.subs = []           # Scripts inside an unquoted heredoc body


class Word(object):
    def __init__(self, atoms):
        self.atoms = atoms

    def literal(self):
        """Plain text when the word has no expansion at all, else None."""
        out = []
        for a in self.atoms:
            if a[0] != "c":
                return None
            out.append(a[1])
        return "".join(out)

    def has_unquoted(self, chars):
        return any(a[0] == "c" and not a[2] and a[1] in chars for a in self.atoms)


# ---------------------------------------------------------------- ANSI-C quoting
_SIMPLE_ESC = {"a": "\a", "b": "\b", "e": "\x1b", "E": "\x1b", "f": "\f", "n": "\n", "r": "\r",
               "t": "\t", "v": "\v", "\\": "\\", "'": "'", '"': '"', "?": "?"}


def decode_ansi_c(body):
    """Decode the inside of $'...'. Returns None when an escape cannot be decoded."""
    out = []
    i, n = 0, len(body)
    while i < n:
        ch = body[i]
        if ch != "\\":
            out.append(ch)
            i += 1
            continue
        i += 1
        if i >= n:
            return None
        c = body[i]
        if c in _SIMPLE_ESC:
            out.append(_SIMPLE_ESC[c])
            i += 1
        elif c == "x":
            m = re.match(r"[0-9A-Fa-f]{1,2}", body[i + 1:])
            if not m:
                return None
            v = int(m.group(0), 16)
            if v == 0:
                return "".join(out)
            out.append(chr(v))
            i += 1 + len(m.group(0))
        elif c in "uU":
            width = 4 if c == "u" else 8
            m = re.match(r"[0-9A-Fa-f]{1,%d}" % width, body[i + 1:])
            if not m:
                return None
            try:
                out.append(chr(int(m.group(0), 16)))
            except (ValueError, OverflowError):
                return None
            i += 1 + len(m.group(0))
        elif c in "01234567":
            m = re.match(r"[0-7]{1,3}", body[i:])
            v = int(m.group(0), 8) & 0xFF
            if v == 0:
                return "".join(out)
            out.append(chr(v))
            i += len(m.group(0))
        elif c == "c":
            if i + 1 >= n:
                return None
            out.append(chr(ord(body[i + 1]) & 0x1F))
            i += 2
        else:
            out.append("\\" + c)
            i += 1
    return "".join(out)


# ---------------------------------------------------------------- brace expansion
def _match_brace(atoms, start):
    depth = 0
    for j in range(start, len(atoms)):
        a = atoms[j]
        if a[0] == "c" and not a[2]:
            if a[1] == "{":
                depth += 1
            elif a[1] == "}":
                depth -= 1
                if depth == 0:
                    return j
    return -1


def _split_commas(atoms):
    parts, cur, depth = [], [], 0
    for a in atoms:
        if a[0] == "c" and not a[2]:
            if a[1] == "{":
                depth += 1
            elif a[1] == "}":
                depth -= 1
            elif a[1] == "," and depth == 0:
                parts.append(cur)
                cur = []
                continue
        cur.append(a)
    parts.append(cur)
    return parts


def _seq(inner):
    text = "".join(a[1] for a in inner if a[0] == "c" and not a[2])
    if len(text) != len(inner):
        return None
    m = re.match(r"^(-?\d+)\.\.(-?\d+)(?:\.\.(-?\d+))?$", text)
    if m:
        a, b = int(m.group(1)), int(m.group(2))
        step = abs(int(m.group(3))) if m.group(3) else 1
        if step == 0:
            step = 1
        if abs(b - a) // step + 1 > MAX_BRACE_WORDS:
            return "overflow"
        rng = range(a, b + 1, step) if a <= b else range(a, b - 1, -step)
        width = max(len(m.group(1)), len(m.group(2))) if (m.group(1).lstrip("-").startswith("0") or m.group(2).lstrip("-").startswith("0")) else 0
        return [str(v).zfill(width) for v in rng]
    m = re.match(r"^([A-Za-z])\.\.([A-Za-z])$", text)
    if m:
        a, b = ord(m.group(1)), ord(m.group(2))
        rng = range(a, b + 1) if a <= b else range(a, b - 1, -1)
        return [chr(v) for v in rng]
    return None


def expand_braces(atoms):
    """Bash brace expansion on unquoted braces. Returns a list of atom lists, or None when
    the expansion would exceed MAX_BRACE_WORDS."""
    out = _expand(list(atoms), 0)
    if out is None or len(out) > MAX_BRACE_WORDS:
        return None
    return out


def _expand(atoms, frm):
    i = frm
    while i < len(atoms):
        a = atoms[i]
        if a[0] == "c" and not a[2] and a[1] == "{":
            j = _match_brace(atoms, i)
            if j > 0:
                inner = atoms[i + 1:j]
                alts = _split_commas(inner)
                pre, post = atoms[:i], atoms[j + 1:]
                if len(alts) > 1:
                    results = []
                    for alt in alts:
                        sub = _expand(pre + alt + post, i)
                        if sub is None:
                            return None
                        results.extend(sub)
                        if len(results) > MAX_BRACE_WORDS:
                            return None
                    return results
                seq = _seq(inner)
                if seq == "overflow":
                    return None
                if seq:
                    results = []
                    for v in seq:
                        sub = _expand(pre + [("c", ch, False) for ch in v] + post, i)
                        if sub is None:
                            return None
                        results.extend(sub)
                        if len(results) > MAX_BRACE_WORDS:
                            return None
                    return results
        i += 1
    return [atoms]


# ---------------------------------------------------------------- parser
class _Parser(object):
    def __init__(self, text, ps=False, depth=0):
        self.s = text
        self.i = 0
        self.n = len(text)
        self.ps = ps
        self.depth = depth
        self.pending = []   # (Redir, strip_tabs, delimiter)
        self.in_case = 0

    # -- helpers
    def peek(self, k=0):
        j = self.i + k
        return self.s[j] if j < self.n else ""

    def startswith(self, t):
        return self.s.startswith(t, self.i)

    def skip_ws(self):
        while self.i < self.n:
            c = self.s[self.i]
            if c in WS:
                self.i += 1
            elif c == "\\" and self.peek(1) == "\n":
                self.i += 2
            elif c == "\\" and self.peek(1) == "\r" and self.peek(2) == "\n":
                self.i += 3
            else:
                break

    def enter(self):
        self.depth += 1
        if self.depth > MAX_DEPTH:
            raise ParseError("nesting too deep")

    def leave(self):
        self.depth -= 1

    # -- script level
    def parse_list(self, stop_char="", stop_words=()):
        """Parse commands until stop_char (not consumed), a stop word (consumed), a case
        terminator (not consumed) or EOF. self.last_stop says which one ended the list."""
        script = Script()
        self.last_stop = "eof"
        while True:
            self.skip_ws()
            if self.i >= self.n:
                if stop_char or stop_words:
                    raise ParseError("unterminated %s" % (stop_char or "/".join(stop_words)))
                return script
            c = self.s[self.i]
            if c == "#":
                self._comment()
                continue
            if c == "\n":
                self.i += 1
                self._heredocs()
                self._mark_sep(script, "\n")
                continue
            if stop_char and c == stop_char:
                self.last_stop = stop_char
                return script
            if c == ";" and "esac" in stop_words and (self.startswith(";;") or self.startswith(";&")):
                self.last_stop = ";;"
                return script
            two = self.s[self.i:self.i + 2]
            if two == "&&":
                self.i += 2
                self._mark_sep(script, "&&")
                continue
            if two == "||":
                self.i += 2
                self._mark_sep(script, "||")
                continue
            if two == "|&":
                self.i += 2
                self._mark_sep(script, "|&")
                continue
            if c in ";&|" and not (c == "&" and self.peek(1) == ">"):
                self.i += 1
                self._mark_sep(script, c)
                continue
            if c == ")" and not stop_char:
                raise ParseError("unexpected )")
            node = self.parse_command(stop_words)
            if node is _STOP:
                self.last_stop = "word"
                return script
            if node is not None:
                script.items.append(Item(node, ""))

    @staticmethod
    def _mark_sep(script, sep):
        if script.items and script.items[-1].sep == "":
            script.items[-1].sep = sep
        elif script.items and sep in ("&&", "||", "|", "|&") and script.items[-1].sep in (";", "\n"):
            # a stray operator after a newline/semicolon: keep the stronger one
            script.items[-1].sep = sep

    def _comment(self):
        while self.i < self.n and self.s[self.i] != "\n":
            self.i += 1

    def _heredocs(self):
        """Read pending heredoc bodies; self.i is just after a newline."""
        pend, self.pending = self.pending, []
        for redir, strip, delim in pend:
            lines = []
            while self.i < self.n:
                j = self.s.find("\n", self.i)
                line = self.s[self.i:] if j < 0 else self.s[self.i:j]
                self.i = self.n if j < 0 else j + 1
                cmp_line = line.rstrip("\r")
                if strip:
                    cmp_line = cmp_line.lstrip("\t")
                if cmp_line == delim:
                    break
                lines.append(line.lstrip("\t") if strip else line)
            redir.body = "\n".join(lines) + ("\n" if lines else "")
            if not redir.quoted:
                redir.subs = extract_subs(redir.body, self.ps, self.depth + 1)

    # -- commands
    def parse_command(self, stop_words=()):
        self.skip_ws()
        simple = Simple()
        seen_word = False
        while True:
            self.skip_ws()
            if self.i >= self.n:
                break
            c = self.s[self.i]
            if c == "\n":
                break
            if c == "#" and (self.i == 0 or self.s[self.i - 1] in " \t\n;&|("):
                self._comment()
                break
            if c in ";&|" and not (c == "&" and self.peek(1) == ">"):
                break
            if c == ")":
                break
            if c == "(" and not simple.words and not simple.assigns:
                node = self._paren_command()
                return self._with_redirs(node)
            if c == "(" and simple.words:
                # function definition: name ( )
                if len(simple.words) == 1 and simple.words[0].literal() is not None and \
                        re.match(r"^[A-Za-z0-9_.:@%+,-]+$", simple.words[0].literal()):
                    save = self.i
                    self.i += 1
                    self.skip_ws()
                    if self.peek() == ")":
                        self.i += 1
                        return self._func_body(simple.words[0].literal())
                    self.i = save
                raise ParseError("unexpected (")
            red = self._maybe_redirect()
            if red is not None:
                simple.redirs.append(red)
                continue
            w = self.read_word(META)
            if w is None:
                break
            lit = w.literal()
            if not seen_word:
                # reserved words and assignments only at command position
                if lit == "{" and not simple.assigns:
                    return self._group()
                if lit == "}" and "}" in stop_words:
                    self._rest_of_line_redirs()
                    return _STOP
                if lit in ("esac",) and "esac" in stop_words:
                    return _STOP
                if lit in RESERVED and not simple.assigns and lit not in ("in",):
                    if lit == "coproc":
                        self._coproc_name()
                    if lit == "time":
                        self.skip_ws()
                        if self.startswith("-p") and self.peek(2) in (" ", "\t", ""):
                            self.i += 2
                    continue
                if lit in ("for", "select") and not simple.assigns:
                    return self._for()
                if lit == "case" and not simple.assigns:
                    return self._case()
                if lit == "function" and not simple.assigns:
                    return self._function_kw()
                if lit == "[[" and not simple.assigns:
                    return self._dbracket()
                asg = _as_assignment(w)
                if asg is not None:
                    simple.assigns.append(asg)
                    continue
                seen_word = True
            for exp in self._brace(w):
                simple.words.append(exp)
        if not simple.words and not simple.assigns and not simple.redirs:
            return None
        return simple

    _COMPOUND = ("{", "(", "if", "while", "until", "for", "select", "case", "[[")

    def _coproc_name(self):
        """`coproc NAME compound-command`: skip NAME so the compound command is parsed as code.
        `coproc cmd args` (a simple command) keeps its first word."""
        save = self.i
        self.skip_ws()
        w = self.read_word(META)
        if w is None or w.literal() is None or not _NAME.match(w.literal()):
            self.i = save
            return
        self.skip_ws()
        rest = self.s[self.i:]
        for kw in self._COMPOUND:
            if rest.startswith(kw) and (kw == "(" or rest[len(kw):len(kw) + 1] in ("", " ", "\t", "\n")):
                return
        self.i = save

    def _brace(self, w):
        if not w.has_unquoted("{"):
            return [w]
        exp = expand_braces(w.atoms)
        if exp is None:
            # over the bound: keep one word and mark it unresolved
            return [Word(w.atoms + [("v", None, False)])]
        return [Word(a) for a in exp]

    def _rest_of_line_redirs(self):
        while True:
            self.skip_ws()
            red = self._maybe_redirect()
            if red is None:
                return

    def _with_redirs(self, node):
        while True:
            self.skip_ws()
            red = self._maybe_redirect()
            if red is None:
                return node
            node.redirs.append(red)

    def _paren_command(self):
        if self.peek(1) == "(":
            # arithmetic command ((...)) -- or a nested subshell; try arithmetic first
            end = self._arith_end(self.i + 2)
            if end >= 0:
                body = self.s[self.i + 2:end]
                self.i = end + 2
                return Words([Word([("s", sc, False) for sc in extract_subs(body, self.ps, self.depth + 1)])])
        self.i += 1
        self.enter()
        body = self.parse_list(stop_char=")")
        self.leave()
        if self.peek() != ")":
            raise ParseError("unterminated (")
        self.i += 1
        return self._with_redirs(Sub(body))

    def _group(self):
        self.enter()
        body = self.parse_list(stop_words=("}",))
        self.leave()
        node = Group(body)
        return self._with_redirs(node)

    def _func_body(self, name):
        while True:
            self.skip_ws()
            if self.peek() == "\n":
                self.i += 1
                self._heredocs()
                continue
            break
        body = self.parse_command(("}",))
        if body is None or body is _STOP:
            raise ParseError("function without a body")
        return Func(name, body)

    def _function_kw(self):
        self.skip_ws()
        w = self.read_word(META)
        if w is None or w.literal() is None:
            raise ParseError("bad function name")
        name = w.literal()
        self.skip_ws()
        if self.peek() == "(":
            self.i += 1
            self.skip_ws()
            if self.peek() != ")":
                raise ParseError("bad function definition")
            self.i += 1
        return self._func_body(name)

    def _for(self):
        # for NAME [in WORDS] ; do ... | for ((...)); do
        self.skip_ws()
        words = []
        if self.startswith("(("):
            end = self._arith_end(self.i + 2)
            if end < 0:
                raise ParseError("unterminated for ((")
            body = self.s[self.i + 2:end]
            self.i = end + 2
            return Words([Word([("s", sc, False) for sc in extract_subs(body, self.ps, self.depth + 1)])])
        name = self.read_word(META)
        if name is None:
            raise ParseError("for without a name")
        words.append(name)
        self.skip_ws()
        save = self.i
        w = self.read_word(META)
        if w is not None and w.literal() == "in":
            while True:
                self.skip_ws()
                if self.i >= self.n or self.s[self.i] in "\n;":
                    break
                w = self.read_word(META)
                if w is None:
                    break
                words.extend(self._brace(w))
        else:
            self.i = save
        node = Words(words)
        node.var = name.literal()
        return node

    def _case(self):
        self.skip_ws()
        subject = self.read_word(META)
        if subject is None:
            raise ParseError("case without a word")
        self.skip_ws()
        w = self.read_word(META)
        if w is None or w.literal() != "in":
            raise ParseError("case without in")
        script = Script()
        script.items.append(Item(Words([subject]), ""))
        self.in_case += 1
        self.enter()
        try:
            while True:
                while self.i < self.n and self.s[self.i] in " \t\n;":
                    if self.s[self.i] == "\n":
                        self.i += 1
                        self._heredocs()
                    else:
                        self.i += 1
                if self.i >= self.n:
                    raise ParseError("unterminated case")
                if self.s.startswith("esac", self.i) and (self.i + 4 >= self.n or self.s[self.i + 4] in " \t\n;)"):
                    self.i += 4
                    break
                if self.peek() == "(":
                    self.i += 1
                while True:
                    self.skip_ws()
                    pw = self.read_word(" \t\n|)")
                    if pw is not None:
                        script.items.append(Item(Words([pw]), ""))
                    self.skip_ws()
                    if self.peek() == "|":
                        self.i += 1
                        continue
                    break
                if self.peek() != ")":
                    raise ParseError("bad case pattern")
                self.i += 1
                body = self.parse_list(stop_words=("esac",))
                script.items.extend(body.items)
                if self.last_stop == "word":
                    break                      # the arm ended with esac
                if self.startswith(";;&"):
                    self.i += 3
                elif self.startswith(";;") or self.startswith(";&"):
                    self.i += 2
        finally:
            self.leave()
            self.in_case -= 1
        return Group(script)

    def _dbracket(self):
        words = []
        while True:
            self.skip_ws()
            if self.i >= self.n:
                raise ParseError("unterminated [[")
            if self.s[self.i] == "\n":
                self.i += 1
                self._heredocs()
                continue
            w = self.read_word(" \t\n")
            if w is None:
                raise ParseError("bad [[")
            if w.literal() == "]]":
                break
            words.append(w)
        return Words(words)

    # -- redirections
    _REDIR = re.compile(r"(\d*)(<<<|<<-|<<|&>>|&>|>>|>\||<&|>&|<>|>|<)")

    def _maybe_redirect(self):
        m = self._REDIR.match(self.s, self.i)
        if not m:
            return None
        # `<(` and `>(` are process substitutions, parsed as words
        end = m.end()
        op = m.group(2)
        if op in ("<", ">") and self.s[end:end + 1] == "(":
            return None
        if m.group(1) and self.i > 0 and self.s[self.i - 1] not in " \t\n;&|(":
            return None
        self.i = end
        fd = m.group(1)
        self.skip_ws()
        if op in ("<<", "<<-"):
            w = self.read_word(META)
            if w is None:
                raise ParseError("heredoc without a delimiter")
            quoted = any(a[0] == "c" and a[2] for a in w.atoms)
            delim = "".join(a[1] for a in w.atoms if a[0] == "c")
            red = Redir(op, fd, w)
            red.quoted = quoted
            self.pending.append((red, op == "<<-", delim))
            return red
        w = self.read_word(META)
        red = Redir(op, fd, w)
        return red

    # -- words
    def read_word(self, stop):
        """Read one word. Returns None at an operator or end of input."""
        self.skip_ws()
        atoms = []
        started = False
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c in WS or c == "\n":
                break
            if c in stop and not (c in "<>" and self.peek(1) == "("):
                break
            if c == "\\":
                if self.ps:
                    atoms.append(("c", "\\", False))
                    self.i += 1
                    started = True
                    continue
                nxt = self.peek(1)
                if nxt == "\n":
                    self.i += 2
                    continue
                if nxt == "\r" and self.peek(2) == "\n":
                    self.i += 3
                    continue
                if nxt == "":
                    self.i += 1
                    atoms.append(("c", "\\", True))
                    started = True
                    continue
                atoms.append(("c", nxt, True))
                self.i += 2
                started = True
                continue
            if c == "`" and self.ps:
                nxt = self.peek(1)
                if nxt:
                    atoms.append(("c", nxt, True))
                    self.i += 2
                    started = True
                    continue
            if c == "'":
                j = s.find("'", self.i + 1)
                if j < 0:
                    raise ParseError("unterminated '")
                for ch in s[self.i + 1:j]:
                    atoms.append(("c", ch, True))
                self.i = j + 1
                started = True
                continue
            if c == '"':
                self.i += 1
                self._dquote(atoms)
                started = True
                continue
            if c == "$":
                if self._dollar(atoms, False):
                    started = True
                    continue
            if c == "`":
                self.i += 1
                atoms.append(("s", self._backtick(), False))
                started = True
                continue
            if c in "<>" and self.peek(1) == "(":
                self.i += 2
                self.enter()
                body = self.parse_list(stop_char=")")
                self.leave()
                if self.peek() != ")":
                    raise ParseError("unterminated process substitution")
                self.i += 1
                atoms.append(("s", body, False, "proc"))
                started = True
                continue
            if c == "#" and not started and stop != " \t\n":
                break
            if c == "~" and not started:
                atoms.append(("t",))
                self.i += 1
                started = True
                continue
            atoms.append(("c", c, False))
            self.i += 1
            started = True
        if not started:
            return None
        return Word(atoms)

    def _dquote(self, atoms):
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c == '"':
                self.i += 1
                return
            if c == "\\":
                nxt = self.peek(1)
                if nxt == "\n":
                    self.i += 2
                    continue
                if nxt in ('$', '`', '"', "\\"):
                    atoms.append(("c", nxt, True))
                    self.i += 2
                    continue
                atoms.append(("c", "\\", True))
                self.i += 1
                continue
            if c == "$":
                if self._dollar(atoms, True):
                    continue
            if c == "`":
                self.i += 1
                atoms.append(("s", self._backtick(), True))
                continue
            atoms.append(("c", c, True))
            self.i += 1
        raise ParseError('unterminated "')

    def _backtick(self):
        # self.i is just after the opening backtick
        out = []
        s, n = self.s, self.n
        while self.i < n:
            c = s[self.i]
            if c == "`":
                self.i += 1
                return parse("".join(out), self.ps, self.depth + 1)
            if c == "\\" and self.peek(1) in ("$", "`", "\\"):
                out.append(self.peek(1))
                self.i += 2
                continue
            out.append(c)
            self.i += 1
        raise ParseError("unterminated `")

    def _arith_end(self, start):
        """Index of the `))` closing an arithmetic expression starting at start, or -1."""
        depth = 0
        j = start
        while j < self.n:
            c = self.s[j]
            if c == "(":
                depth += 1
            elif c == ")":
                if depth == 0:
                    return j if self.s[j + 1:j + 2] == ")" else -1
                depth -= 1
            j += 1
        return -1

    def _dollar(self, atoms, quoted):
        """Handle `$` at self.i. Returns True when something was consumed."""
        s = self.s
        nxt = self.peek(1)
        if nxt == "(":
            if self.peek(2) == "(":
                end = self._arith_end(self.i + 3)
                if end >= 0:
                    body = s[self.i + 3:end]
                    self.i = end + 2
                    for sc in extract_subs(body, self.ps, self.depth + 1):
                        atoms.append(("s", sc, quoted))
                    atoms.append(("v", None, quoted))   # arithmetic result: unknown number
                    return True
            self.i += 2
            self.enter()
            body = self.parse_list(stop_char=")")
            self.leave()
            if self.peek() != ")":
                raise ParseError("unterminated $(")
            self.i += 1
            atoms.append(("s", body, quoted))
            return True
        if nxt == "{":
            j = self._brace_end(self.i + 2)
            if j < 0:
                raise ParseError("unterminated ${")
            inner = s[self.i + 2:j]
            self.i = j + 1
            if _NAME.match(inner):
                atoms.append(("v", inner, quoted))
            else:
                for sc in extract_subs(inner, self.ps, self.depth + 1):
                    atoms.append(("s", sc, quoted))
                atoms.append(("v", None, quoted))
            return True
        if nxt == "'" and not quoted:
            j = self.i + 2
            while j < self.n:
                if s[j] == "\\":
                    j += 2
                    continue
                if s[j] == "'":
                    break
                j += 1
            if j >= self.n:
                raise ParseError("unterminated $'")
            dec = decode_ansi_c(s[self.i + 2:j])
            self.i = j + 1
            if dec is None:
                atoms.append(("v", None, True))
            else:
                for ch in dec:
                    atoms.append(("c", ch, True))
            return True
        if nxt == '"' and not quoted:
            self.i += 2
            self._dquote(atoms)
            return True
        if nxt and (nxt.isalpha() or nxt == "_"):
            m = re.match(r"[A-Za-z_][A-Za-z0-9_]*", s[self.i + 1:])
            atoms.append(("v", m.group(0), quoted))
            self.i += 1 + len(m.group(0))
            return True
        if nxt and nxt in SPECIAL_VARS:
            atoms.append(("v", None, quoted))
            self.i += 2
            return True
        return False

    def _brace_end(self, start):
        depth = 1
        j = start
        s, n = self.s, self.n
        while j < n:
            c = s[j]
            if c == "\\":
                j += 2
                continue
            if c == "'":
                k = s.find("'", j + 1)
                if k < 0:
                    return -1
                j = k + 1
                continue
            if c == "$" and s[j + 1:j + 2] == "(":
                # skip a nested $( ... ) by parenthesis counting
                d = 0
                k = j + 1
                while k < n:
                    if s[k] == "(":
                        d += 1
                    elif s[k] == ")":
                        d -= 1
                        if d == 0:
                            break
                    k += 1
                j = k + 1
                continue
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    return j
            j += 1
        return -1


_STOP = object()


def _as_assignment(w):
    """(name, value Word, append) when the word is NAME=value / NAME+=value, else None."""
    name = []
    k = 0
    atoms = w.atoms
    while k < len(atoms) and atoms[k][0] == "c" and not atoms[k][2] and (atoms[k][1].isalnum() or atoms[k][1] == "_"):
        name.append(atoms[k][1])
        k += 1
    if not name or name[0].isdigit():
        return None
    append = False
    if k < len(atoms) and atoms[k][0] == "c" and not atoms[k][2] and atoms[k][1] == "+":
        append = True
        k += 1
    if k < len(atoms) and atoms[k][0] == "c" and not atoms[k][2] and atoms[k][1] == "=":
        return ("".join(name), Word(atoms[k + 1:]), append)
    return None


def extract_subs(text, ps=False, depth=0):
    """Parse every $(...) / backtick substitution found in free text (heredoc bodies,
    arithmetic, ${...}). Unparseable pieces raise ParseError."""
    out = []
    i, n = 0, len(text)
    while i < n:
        c = text[i]
        if c == "\\":
            i += 2
            continue
        if c == "$" and text[i + 1:i + 2] == "(" and text[i + 2:i + 3] != "(":
            p = _Parser(text, ps, depth + 1)
            p.i = i + 2
            body = p.parse_list(stop_char=")")
            if p.peek() != ")":
                raise ParseError("unterminated $(")
            out.append(body)
            i = p.i + 1
            continue
        if c == "`":
            p = _Parser(text, ps, depth + 1)
            p.i = i + 1
            out.append(p._backtick())
            i = p.i
            continue
        i += 1
    return out


def parse(text, ps=False, depth=0):
    p = _Parser(text, ps, depth)
    if depth > MAX_DEPTH:
        raise ParseError("nesting too deep")
    script = p.parse_list()
    if p.i < p.n:
        raise ParseError("trailing input")
    return script
