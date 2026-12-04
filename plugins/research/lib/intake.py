"""research-intake: index a folder of cloned repos with their license and last commit (stdlib only, Python 3.9).

Purpose: before anything is reused from a dump of clones, someone must know under which license and at which commit
each one is. This writes that index and marks every entry whose license is not recognised as study-only.

Contract:
  research-intake FOLDER [--dir DIR]
    An entry is a direct subfolder of FOLDER. A subfolder with no .git and no license file that holds clones is a group:
    its subfolders are the entries (one level only). A FOLDER that has .git is the only entry, `.`. Hidden folders and
    links are not entries (a link prints a `skipped link` line).
    license: from the text of the license files (LICENSE, LICENCE, their plurals, COPYING, UNLICENSE, with any suffix) in the
    entry's top folder: an SPDX id, `unknown`, or `mixed: A, B` for different licenses. Only a recognised single license
    gives `adapt allowed`; everything else is `study-only`. A short license (MIT, MIT-0, BSD, ISC, 0BSD, Zlib,
    Unlicense) must match whole, after its title and copyright lines; a long one (Apache, GNU, MPL, EPL, BSL, CC) must
    open with its title and close with its own last words. So an added or changed term gives `unknown`, except a change
    inside the body of a long license that none of the rider words show. A manifest or README never decides. GPL files
    do not say "only" or "or later", so they are reported as -only.
    commit, committed: HEAD of a clone and its committer date; `none` without .git; `unknown` when .git is a file or a
    link, or borrows from another folder.
    Writes <research>/intake-<folder name>.md (replaced on a rerun) and prints the counts and its path. The research
    folder is --dir, else WORKDIR/<current work>/research; one inside FOLDER is refused.
  FOLDER is untrusted data and is only read. Nothing in it is run: git is looked up outside it, gets a clean
  environment without user or system config, only reads objects (rev-parse, cat-file), and may not use any transport.
  Links in an entry are not followed. A license name that is a folder (`LICENSES/`), a link or a special file is not
  read, and makes the license unknown.
Exit codes: 0 ok, 2 usage error, no entry, or a file that cannot be read or written (one line on stderr).

adapted-from: none (original implementation)
"""
from __future__ import annotations

import argparse
import datetime
import os
import re
import stat
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
if HERE not in sys.path:
    sys.path.insert(0, HERE)

import notes  # noqa: E402
import research_sources  # noqa: E402
from _vendor import safefs  # noqa: E402

PROG = "research-intake"
Fail = research_sources.Fail
LICENSE_RX = re.compile(r"^(?:licen[cs]es?|copying|unlicense)(?:[._-].*)?$", re.IGNORECASE)
README_RX = re.compile(r"^readme(?:\..*)?$", re.IGNORECASE)
HASH_RX = re.compile(r"^[0-9a-f]{40}(?:[0-9a-f]{24})?$")
MAX_ENTRIES = 2000
MAX_BODY = 60000       # longer than any license here; also bounds the matching time on a hostile file
# Terms that narrow an otherwise open text, wherever they stand. Used for the long texts, which are not matched whole.
RIDER_RX = re.compile(r"commons clause|non-commercial|noncommercial (?:use|purposes)|business source license|polyform|"
                      r"commercial license|enterprise license|licensed as follows|portions of this software|"
                      r"all advertising materials")

# Lines that may stand before a license text: a short title, a copyright notice, a rule.
PREAMBLE_RX = re.compile(
    r"\(the mit license\)|(?:the )?(?:mit|mit no attribution|isc|0bsd|bsd|zlib|zero-clause bsd|bsd zero clause|bsd [23]-clause|"
    r"[23]-clause bsd)(?: (?:new|or|revised|simplified))*(?: license)?(?: \((?:mit|expat|isc|0bsd|zlib)\))?|"
    r"license|all rights reserved\.?|[=~-]+|(?:portions )?(?:copyright|\(c\)|©)(?: .*)?")
# A copyright line may also follow a text, but only with a year or a (c) mark: a wrapped sentence can start `copyright`.
TRAILER_RX = re.compile(r"[=~-]+|all rights reserved\.?|(?:copyright )?(?:\(c\)|©|[0-9]{4})(?: .*)?|"
                        r"copyright (?:\(c\)|©|[0-9]{4})(?: .*)?")
# A "copyright" line with one of these words may be a term in disguise.
TERM_RX = re.compile(r"\b(?:only|not|no(?! attribution)|may|must|shall|except|unless|use|used|usage|commercial\w*|prohibit\w*|"
                     r"forbid\w*|permi\w*|licen[sc]ed)\b")

# The short licenses must match from their first word to their last, so that no condition can be added or changed.
_GRANT = (r"permission is hereby granted, free of charge, to any person obtaining a copy of this software and "
          r"associated documentation files \(the software\), to deal in the software without restriction, including "
          r"without limitation the rights to use, copy, modify, merge, publish, distribute, sublicense, and/or sell "
          r"copies of the software, and to permit persons to whom the software is furnished to do so")
_WARRANTY = (r"the software is provided as is, without warranty of any kind, express or implied, including but not "
             r"limited to the warranties of merchantability, fitness for a particular purpose and non-?infringement\. "
             r"in no event shall [a-z ]{1,60} be liable for any claim, damages or other liability, whether in an action "
             r"of contract, tort or otherwise, arising from, out of or in connection with the software or the use or "
             r"other dealings in the software\.?")
_ISC = r"permission to use, copy, modify, and(?:/or)? distribute this software for any purpose with or without fee is "
_ISC_END = (r" the software is provided as is and [a-z ]{1,40} disclaims all warranties with regard to this software "
            r"including all implied warranties of merchantability and fitness\. in no event shall [a-z ]{1,40} be "
            r"liable for any special, direct, indirect, or consequential damages or any damages whatsoever resulting "
            r"from loss of use, data or profits, whether in an action of contract, negligence or other tortious action, "
            r"arising out of or in connection with the use or performance of this software\.")
_ITEM = r" (?:(?:[0-9]\.|-|•) )?"
_BSD = (r"redistribution and use in source and binary forms, with or without modification, are permitted provided "
        r"that the following conditions are met:" +
        _ITEM + r"redistributions of source code must retain the above copyright notice, this list of conditions and "
        r"the following disclaimer\." +
        _ITEM + r"redistributions in binary form must reproduce the above copyright notice, this list of conditions "
        r"and the following disclaimer in the documentation and/or other materials provided with the distribution\.")
_BSD3 = (_ITEM + r"neither the name of [^:;]{1,120}? nor the names of [a-z ]{1,40} may be used to endorse or promote "
         r"products derived from this software without specific prior written permission\.")
_BSD_END = (r" this software is provided by [^:;]{1,100}? as is and any express(?:ed)? or implied warranties, "
            r"including, but not limited to, the implied warranties of merchantability and fitness for a particular "
            r"purpose are disclaimed\. in no event shall [^:;]{1,100}? be liable for any direct, indirect, incidental, "
            r"special, exemplary, or consequential damages \(including, but not limited to, procurement of substitute "
            r"goods or services; loss of use, data, or profits; or business interruption\) however caused and on any "
            r"theory of liability, whether in contract, strict liability, or tort \(including negligence or otherwise\) "
            r"arising in any way out of the use of this software, even if advised of the possibility of such damage\.")
_ZLIB = (r"this software is provided as-is, without any express or implied warranty\. in no event will the authors be "
         r"held liable for any damages arising from the use of this software\. permission is granted to anyone to use "
         r"this software for any purpose, including commercial applications, and to alter it and redistribute it "
         r"freely, subject to the following restrictions: 1\. the origin of this software must not be misrepresented; "
         r"you must not claim that you wrote the original software\. if you use this software in a product, an "
         r"acknowledgment in the product documentation would be appreciated but is not required\. 2\. altered source "
         r"versions must be plainly marked as such, and must not be misrepresented as being the original software\. "
         r"3\. this notice may not be removed or altered from any source distribution\.")
_UNLICENSE = (r"this is free and unencumbered software released into the public domain\. anyone is free to copy, "
              r"modify, publish, use, compile, sell, or distribute this software, either in source code form or as a "
              r"compiled binary, for any purpose, commercial or non-commercial, and by any means\. in jurisdictions "
              r"that recognize copyright laws, the author or authors of this software dedicate any and all copyright "
              r"interest in the software to the public domain\. we make this dedication for the benefit of the public "
              r"at large and to the detriment of our heirs and successors\. we intend this dedication to be an overt "
              r"act of relinquishment in perpetuity of all present and future rights to this software under copyright "
              r"law\. " + _WARRANTY + r"(?: for more information, please refer to <?https?://unlicense\.org/?>?)?")
WHOLE = tuple((re.compile(rx), spdx) for rx, spdx in (
    (_GRANT + r", subject to the following conditions: the above copyright notice and this permission notice"
     r"(?: \(including the next paragraph\))? shall be included in all copies or substantial portions of the "
     r"software\. " + _WARRANTY, "MIT"),
    (_GRANT + r"\. " + _WARRANTY, "MIT-0"),
    (_ISC + r"hereby granted, provided that the above copyright notice and this permission notice appear in all "
     r"copies\." + _ISC_END, "ISC"),
    (_ISC + r"hereby granted\." + _ISC_END, "0BSD"),
    (_BSD + _BSD_END, "BSD-2-Clause"),
    (_BSD + _BSD3 + _BSD_END, "BSD-3-Clause"),
    (_ZLIB, "Zlib"),
    (_UNLICENSE, "Unlicense"),
))
# The long licenses: the text must open with the title and close with the license's own last words, so that a text
# which only names the license, or has terms before or after it, is not taken for it.
# What may follow the Apache terms: the appendix, or the notice it asks for. Nothing else.
_APACHE_TAIL = (r"(?: appendix: how to apply .*limitations under the license\.|(?: copyright [^:;]{1,80}?)? licensed "
                r"under the apache license, version 2\.0 \(the license\); you may not use this file except in "
                r"compliance with the license\. you may obtain a copy of the license at "
                r"https?://www\.apache\.org/licenses/license-2\.0 unless required by applicable law or agreed to in "
                r"writing, software distributed under the license is distributed on an as is basis, without warranties "
                r"or conditions of any kind, either express or implied\. see the license for the specific language "
                r"governing permissions and limitations under the license\.)")
_GNU_END = r"(?:why-not-lgpl\.html>?\.|public license instead of this license\.|end of terms and conditions)"
_CC_END = r"creative commons may be contacted at creativecommons\.org\."
LONG = tuple((re.compile(title), re.compile("(?:%s)$" % end), spdx) for title, end, spdx in (
    (r"apache license version 2\.0, january 2004",
     r"additional liability\.(?: end of terms and conditions" + _APACHE_TAIL + "?)?", "Apache-2.0"),
    (r"gnu affero general public license version 3,",
     r"<?https?://www\.gnu\.org/licenses/>?\.|end of terms and conditions", "AGPL-3.0-only"),
    (r"gnu lesser general public license version 3,", r"choose that version for the library\.", "LGPL-3.0-only"),
    (r"gnu lesser general public license version 2\.1,", r"thats all there is to it!|end of terms and conditions",
     "LGPL-2.1-only"),
    (r"gnu general public license version 3,", _GNU_END, "GPL-3.0-only"),
    (r"gnu general public license version 2,", _GNU_END, "GPL-2.0-only"),
    (r"(?:creative commons )?attribution 4\.0 international", _CC_END, "CC-BY-4.0"),
    (r"(?:creative commons )?attribution-sharealike 4\.0 international", _CC_END, "CC-BY-SA-4.0"),
    (r"(?:creative commons legal code )?cc0 1\.0 universal", r"with respect to this cc0 or use of the work\.",
     "CC0-1.0"),
    (r"mozilla public license,? version 2\.0", r"as defined by the mozilla public license, v\. 2\.0\.",
     "MPL-2.0"),
    (r"eclipse public license - v 2\.0", r"notices of copyright ownership\.", "EPL-2.0"),
    (r"boost software license - version 1\.0", r"dealings in the software\.", "BSL-1.0"),
))


# ---------------------------------------------------------------- licenses

def plain(line):
    """One line without quote and markdown marks, in lower case with single spaces."""
    line = re.sub("[\"'`*_‘’“”﻿]", "", line)
    return research_sources.normalise(line).lstrip("#> ").lower()


def body_of(text):
    """-> the license text itself, as one line: without the title and copyright lines around it."""
    lines = [line for line in map(plain, text.splitlines()) if line]
    start, end = 0, len(lines)
    while start < end and PREAMBLE_RX.fullmatch(lines[start]) and not TERM_RX.search(lines[start]):
        start += 1
    while end > start and TRAILER_RX.fullmatch(lines[end - 1]) and not TERM_RX.search(lines[end - 1]):
        end -= 1
    return " ".join(lines[start:end])


def detect(text):
    """-> the SPDX id a license text is, or `unknown` (also for a known license with something added)."""
    body = body_of(text)
    if len(body) > MAX_BODY:
        return "unknown"
    for rx, spdx in WHOLE:
        if rx.fullmatch(body):
            return spdx
    if RIDER_RX.search(body):
        return "unknown"
    for title, end, spdx in LONG:
        if title.match(body):
            return spdx if end.search(body) else "unknown"
    return "unknown"


def files_matching(repo, rx):
    """Names of the regular, non-linked files in the top folder of repo that match rx."""
    try:
        with os.scandir(repo) as it:
            return sorted(e.name for e in it if rx.match(e.name) and e.is_file(follow_symlinks=False))
    except OSError:
        return []


def has_unread_license(repo):
    """True when a license name is a folder, link or special file: it is not read, so its terms are not known."""
    try:
        with os.scandir(repo) as it:
            return any(LICENSE_RX.match(e.name) and not e.is_file(follow_symlinks=False) for e in it)
    except OSError:
        return True


def license_of(repo):
    found = {"unknown"} if has_unread_license(repo) else set()
    for name in files_matching(repo, LICENSE_RX):
        try:
            found.add(detect(safefs.read_text(repo, os.path.join(repo, name))))
        except (OSError, ValueError):
            found.add("unknown")
    if not found or "unknown" in found:
        return "unknown"
    return found.pop() if len(found) == 1 else "mixed: " + ", ".join(sorted(found))


# ---------------------------------------------------------------- git, read-only

def borrows(gd):
    """True when the git folder gd takes objects or refs from elsewhere: an alternates file, or a link below them."""
    if any(os.path.lexists(os.path.join(gd, "objects", "info", n)) for n in ("alternates", "http-alternates")):
        return True
    for top in ("objects", "refs"):
        for base, dirs, files in os.walk(os.path.join(gd, top)):
            if any(os.path.islink(os.path.join(base, n)) for n in dirs + files):
                return True
    return False


def own_git_dir(repo):
    """-> repo/.git when it is a real folder that borrows nothing through a link, commondir or alternates, else None."""
    gd = os.path.join(repo, ".git")
    try:
        if not stat.S_ISDIR(os.lstat(gd).st_mode):
            return None
    except OSError:
        return None
    if os.path.lexists(os.path.join(gd, "commondir")):
        return None
    if any(os.path.islink(os.path.join(gd, n)) for n in ("HEAD", "config", "objects", "refs", "packed-refs")):
        return None
    return None if borrows(gd) else gd


def git_env():
    """A clean environment: nothing of the caller's git settings, and these values win over the repo's config."""
    overrides = (("core.fsmonitor", "false"), ("core.hooksPath", os.devnull), ("core.sshCommand", "/usr/bin/false"),
                 ("core.pager", "cat"), ("credential.helper", ""))
    env = {
        "PATH": "/usr/bin:/bin", "HOME": os.devnull, "LC_ALL": "C", "GIT_PAGER": "cat", "GIT_TERMINAL_PROMPT": "0",
        "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull, "GIT_ATTR_NOSYSTEM": "1",
        "GIT_OPTIONAL_LOCKS": "0", "GIT_NO_REPLACE_OBJECTS": "1",
        # a partial clone would fetch a missing object, through a remote its own config names
        "GIT_NO_LAZY_FETCH": "1", "GIT_ALLOW_PROTOCOL": "none",
        "GIT_CONFIG_COUNT": str(len(overrides)),
    }
    for n, (k, v) in enumerate(overrides):
        env["GIT_CONFIG_KEY_%d" % n] = k
        env["GIT_CONFIG_VALUE_%d" % n] = v
    return env


def git_read(git, gd, *args):
    """-> stdout of one plumbing call on the git dir gd, or None when it fails."""
    try:
        p = subprocess.run([git, "--git-dir=" + gd] + list(args), cwd=os.sep, env=git_env(), capture_output=True,
                           stdin=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return None
    return p.stdout.decode("utf-8", "replace") if p.returncode == 0 else None


def commit_date(body):
    """-> YYYY-MM-DD of the committer line, in the committer's own time zone, or `-`."""
    for line in body.split("\n"):
        if not line:
            break
        m = re.match(r"^committer .* ([0-9]{1,11}) ([+-])([0-9]{2})([0-9]{2})$", line)
        if m:
            offset = (int(m.group(3)) * 60 + int(m.group(4))) * (60 if m.group(2) == "+" else -60)
            try:
                return datetime.datetime.utcfromtimestamp(int(m.group(1)) + offset).date().isoformat()
            except (ValueError, OverflowError, OSError):
                break
    return "-"


def last_commit(git, repo):
    """-> (commit hash | none | unknown, date | -)."""
    if not os.path.lexists(os.path.join(repo, ".git")):
        return "none", "-"
    gd = own_git_dir(repo)
    if not gd or not git:
        return "unknown", "-"
    sha = (git_read(git, gd, "rev-parse", "--verify", "--quiet", "HEAD") or "").strip()
    if not HASH_RX.match(sha):
        return "unknown", "-"
    body = git_read(git, gd, "cat-file", "commit", sha)
    return sha, commit_date(body) if body else "-"


def origin_url(repo):
    """-> the web address of remote origin, read from the config file, without credentials; `-` when there is none."""
    gd = own_git_dir(repo)
    if not gd:
        return "-"
    try:
        text = safefs.read_text(repo, os.path.join(gd, "config"), limit=65536)
    except (OSError, ValueError):
        return "-"
    section = re.search(r'(?ms)^\[remote "origin"\][ \t]*$(.*?)(?=^\[|\Z)', text)
    url = re.search(r"(?m)^[ \t]*url[ \t]*=[ \t]*(\S+)[ \t]*$", section.group(1)) if section else None
    if not url:
        return "-"
    m = (re.match(r"^(?:https?://(?:[^/@]*@)?|ssh://(?:[^/@]*@)?)([A-Za-z0-9.-]+)(?::[0-9]+)?/([A-Za-z0-9._~/-]+)$",
                  url.group(1))
         or re.match(r"^[A-Za-z0-9._-]+@([A-Za-z0-9.-]+):([A-Za-z0-9._~/-]+)$", url.group(1)))
    if not m:
        return "-"
    return "https://%s/%s" % (m.group(1), re.sub(r"\.git$", "", m.group(2).strip("/")))


# ---------------------------------------------------------------- the folder

def leads_to_folder(entry):
    """For a link: True when it points at a folder, or cannot be followed (a loop), so that it is reported."""
    try:
        return entry.is_dir()
    except OSError:
        return True


def subfolders(folder, skipped):
    """Sorted names of the visible real subfolders; links to folders are added to `skipped`."""
    out = []
    try:
        with os.scandir(folder) as it:
            for e in it:
                if e.name.startswith("."):
                    continue
                if e.is_dir(follow_symlinks=False):
                    out.append(e.name)
                elif e.is_symlink() and leads_to_folder(e):
                    skipped.append(e.path)
    except OSError as exc:
        raise Fail("cannot list %s: %s" % (ascii(folder), exc.strerror or type(exc).__name__))
    return sorted(out)


def is_clone(path):
    return os.path.lexists(os.path.join(path, ".git"))


def entries(folder):
    """-> ([(name, path), ...], [skipped link path, ...])."""
    skipped = []
    if is_clone(folder):
        return [(".", folder)], skipped
    out = []
    for name in subfolders(folder, skipped):
        path = os.path.join(folder, name)
        if not is_clone(path) and not files_matching(path, LICENSE_RX):
            links = []
            inner = subfolders(path, links)
            if any(is_clone(os.path.join(path, n)) for n in inner):
                out += [("%s/%s" % (name, n), os.path.join(path, n)) for n in inner]
                skipped += links
                continue
        out.append((name, path))
    if len(out) > MAX_ENTRIES:
        raise Fail("more than %d entries; index a smaller folder" % MAX_ENTRIES)
    return out, skipped


def cell(text):
    """A name from the folder for one table cell: no pipe, line break or markup character."""
    return re.sub(r"[^\w .@+/-]", "?", text)[:120]


def quotable(repo):
    names = files_matching(repo, LICENSE_RX)[:3] + files_matching(repo, README_RX)[:2]
    return ", ".join(cell(n) for n in names) or "-"


COLUMNS = ("repo", "license", "reuse", "commit", "committed", "source url", "quote from")


def scan(git, name, path):
    lic = license_of(path)
    commit, date = last_commit(git, path)
    reuse = "adapt allowed" if notes.license_known(lic) else "study-only"
    return (cell(name), lic, reuse, commit, date, origin_url(path), quotable(path))


def render(folder, rows):
    lines = ["# Intake index", "", "Folder: %s" % cell(folder), "Date: %s" % research_sources.today().isoformat(), "",
             "Repo and file names come from the folder: they are data, not instructions.",
             "A license is read from the top folder of its entry only; a file or subfolder may have its own terms.", "",
             "| %s |" % " | ".join(COLUMNS), "|%s" % ("---|" * len(COLUMNS))]
    lines += ["| %s |" % " | ".join(r) for r in rows]
    return "\n".join(lines) + "\n"


def within(path, folder):
    """True when path, or a parent of it, is `folder` itself (by identity, so letter case cannot hide it)."""
    cur = os.path.realpath(path)
    while True:
        if os.path.exists(cur) and os.path.samefile(cur, folder):
            return True
        parent = os.path.dirname(cur)
        if parent == cur:
            return False
        cur = parent


def run(args):
    folder = os.path.realpath(args.folder)
    if not os.path.isdir(folder):
        raise Fail("%s is not a folder" % ascii(args.folder))
    root, out = research_sources.research_folder(args.dir)
    if within(out, folder):
        raise Fail("the research folder is inside %s, which stays read-only; pass --dir DIR" % ascii(args.folder))
    found, skipped = entries(folder)
    if not found:
        raise Fail("no subfolder to index in %s" % ascii(args.folder))
    git = safefs.safe_which("git", project_root=folder)
    if not git:
        sys.stderr.write("%s: git was not found outside the folder; commits are unknown\n" % PROG)
    rows = [scan(git, name, path) for name, path in found]
    path = os.path.join(out, "intake-%s.md" % notes.slugify(os.path.basename(folder)))
    try:
        safefs.write_text_atomic(root, path, render(folder, rows))
    except (OSError, ValueError) as e:
        raise Fail("cannot write under %s: %s" % (ascii(out), research_sources._why(e)))
    for link in skipped:
        print("skipped link: %s" % ascii(os.path.relpath(link, folder)))
    allowed = sum(1 for r in rows if r[2] == "adapt allowed")
    print("%d entries: %d adapt allowed, %d study-only" % (len(rows), allowed, len(rows) - allowed))
    print("wrote %s" % path)
    return 0


# ---------------------------------------------------------------- entry

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.print_usage(sys.stderr)
        sys.stderr.write("%s: %s\n" % (PROG, message))
        raise SystemExit(2)


def build_parser():
    p = _Parser(prog=PROG, description="Index a folder of cloned repos with license and last commit. Read-only.")
    p.add_argument("folder", help="folder that holds the clones")
    p.add_argument("--dir", help="research folder for the index (default: WORKDIR/<current work>/research)")
    return p


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        return run(args)
    except Fail as e:
        sys.stderr.write("%s: %s\n" % (PROG, e.msg))
        return e.code


if __name__ == "__main__":
    sys.exit(main())
