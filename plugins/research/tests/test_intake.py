"""R3: research-intake indexes a folder of cloned repos, read-only, and never runs anything from it."""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
INTAKE = os.path.join(PLUGIN, "scripts", "research-intake")
sys.path.insert(0, os.path.join(PLUGIN, "lib"))

import intake  # noqa: E402

GRANT_MIT = """Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction, including without limitation the rights
to use, copy, modify, merge, publish, distribute, sublicense, and/or sell
copies of the Software, and to permit persons to whom the Software is
furnished to do so"""
WARRANTY = """THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND, EXPRESS OR
IMPLIED, INCLUDING BUT NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY,
FITNESS FOR A PARTICULAR PURPOSE AND NONINFRINGEMENT. IN NO EVENT SHALL THE
AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES OR OTHER
LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM,
OUT OF OR IN CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE
SOFTWARE.
"""
CONDITION = """, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

"""
MIT = "MIT License\n\nCopyright (c) 2026 Someone\n\n" + GRANT_MIT + CONDITION + WARRANTY
APACHE = """
                                 Apache License
                           Version 2.0, January 2004

   TERMS AND CONDITIONS FOR USE, REPRODUCTION, AND DISTRIBUTION

   9. Accepting Warranty or Additional Liability. ... by reason
      of your accepting any such warranty or additional liability.

   END OF TERMS AND CONDITIONS
"""
APACHE_NOTICE = """
   Copyright 2026 Someone, Inc.

   Licensed under the Apache License, Version 2.0 (the "License");
   you may not use this file except in compliance with the License.
   You may obtain a copy of the License at

       http://www.apache.org/licenses/LICENSE-2.0

   Unless required by applicable law or agreed to in writing, software
   distributed under the License is distributed on an "AS IS" BASIS,
   WITHOUT WARRANTIES OR CONDITIONS OF ANY KIND, either express or implied.
   See the License for the specific language governing permissions and
   limitations under the License.
"""
BSD_HEAD = ("Copyright (c) 2026, Someone\nAll rights reserved.\n\nRedistribution and use in source and binary forms, "
            "with or without\nmodification, are permitted provided that the following conditions are met:\n\n"
            "1. Redistributions of source code must retain the above copyright notice, this\n   list of conditions and "
            "the following disclaimer.\n2. Redistributions in binary form must reproduce the above copyright notice,\n"
            "   this list of conditions and the following disclaimer in the documentation\n   and/or other materials "
            "provided with the distribution.\n")
BSD_NAME = ("3. Neither the name of the copyright holder nor the names of its contributors may be used to endorse or "
            "promote products derived from this software without specific prior written permission.\n")
BSD_TAIL = """
THIS SOFTWARE IS PROVIDED BY THE COPYRIGHT HOLDERS AND CONTRIBUTORS "AS IS"
AND ANY EXPRESS OR IMPLIED WARRANTIES, INCLUDING, BUT NOT LIMITED TO, THE
IMPLIED WARRANTIES OF MERCHANTABILITY AND FITNESS FOR A PARTICULAR PURPOSE ARE
DISCLAIMED. IN NO EVENT SHALL THE COPYRIGHT HOLDER OR CONTRIBUTORS BE LIABLE
FOR ANY DIRECT, INDIRECT, INCIDENTAL, SPECIAL, EXEMPLARY, OR CONSEQUENTIAL
DAMAGES (INCLUDING, BUT NOT LIMITED TO, PROCUREMENT OF SUBSTITUTE GOODS OR
SERVICES; LOSS OF USE, DATA, OR PROFITS; OR BUSINESS INTERRUPTION) HOWEVER
CAUSED AND ON ANY THEORY OF LIABILITY, WHETHER IN CONTRACT, STRICT LIABILITY,
OR TORT (INCLUDING NEGLIGENCE OR OTHERWISE) ARISING IN ANY WAY OUT OF THE USE
OF THIS SOFTWARE, EVEN IF ADVISED OF THE POSSIBILITY OF SUCH DAMAGE.
"""
BSD2 = BSD_HEAD + BSD_TAIL
BSD3 = BSD_HEAD + BSD_NAME + BSD_TAIL
ISC_GRANT = "Permission to use, copy, modify, and/or distribute this software for any\npurpose with or without fee is hereby granted"
ISC_TAIL = """
THE SOFTWARE IS PROVIDED "AS IS" AND THE AUTHOR DISCLAIMS ALL WARRANTIES WITH
REGARD TO THIS SOFTWARE INCLUDING ALL IMPLIED WARRANTIES OF MERCHANTABILITY AND
FITNESS. IN NO EVENT SHALL THE AUTHOR BE LIABLE FOR ANY SPECIAL, DIRECT,
INDIRECT, OR CONSEQUENTIAL DAMAGES OR ANY DAMAGES WHATSOEVER RESULTING FROM
LOSS OF USE, DATA OR PROFITS, WHETHER IN AN ACTION OF CONTRACT, NEGLIGENCE OR
OTHER TORTIOUS ACTION, ARISING OUT OF OR IN CONNECTION WITH THE USE OR
PERFORMANCE OF THIS SOFTWARE.
"""
ISC = ("ISC License\n\n" + ISC_GRANT + ", provided that the above\ncopyright notice and this permission notice appear "
       "in all copies.\n" + ISC_TAIL)
ZERO_BSD = "Zero-Clause BSD\n\n" + ISC_GRANT + ".\n" + ISC_TAIL
UNLICENSE = ("""This is free and unencumbered software released into the public domain.

Anyone is free to copy, modify, publish, use, compile, sell, or
distribute this software, either in source code form or as a compiled
binary, for any purpose, commercial or non-commercial, and by any
means.

In jurisdictions that recognize copyright laws, the author or authors
of this software dedicate any and all copyright interest in the
software to the public domain. We make this dedication for the benefit
of the public at large and to the detriment of our heirs and
successors. We intend this dedication to be an overt act of
relinquishment in perpetuity of all present and future rights to this
software under copyright law.

""" + WARRANTY.replace("AUTHORS OR COPYRIGHT HOLDERS", "AUTHORS") +
             "\nFor more information, please refer to <https://unlicense.org>\n")
ZLIB = """Copyright (c) 2026 Someone

This software is provided 'as-is', without any express or implied
warranty. In no event will the authors be held liable for any damages
arising from the use of this software.

Permission is granted to anyone to use this software for any purpose,
including commercial applications, and to alter it and redistribute it
freely, subject to the following restrictions:

1. The origin of this software must not be misrepresented; you must not
   claim that you wrote the original software. If you use this software
   in a product, an acknowledgment in the product documentation would be
   appreciated but is not required.
2. Altered source versions must be plainly marked as such, and must not be
   misrepresented as being the original software.
3. This notice may not be removed or altered from any source distribution.
"""
CC_END = "\n====\n\nCreative Commons may be contacted at creativecommons.org.\n"
WHY = "<https://www.gnu.org/licenses/why-not-lgpl.html>.\n"

RECOGNISED = {
    "MIT": MIT,
    "MIT-0": "MIT No Attribution\n\n" + GRANT_MIT + ".\n\n" + WARRANTY,
    "Apache-2.0": APACHE,
    "BSD-2-Clause": BSD2,
    "BSD-3-Clause": BSD3,
    "ISC": ISC,
    "0BSD": ZERO_BSD,
    "Unlicense": UNLICENSE,
    "CC0-1.0": "Creative Commons Legal Code\n\nCC0 1.0 Universal\n\n... with respect to this CC0 or use of the Work.\n",
    "CC-BY-4.0": "Attribution 4.0 International" + CC_END,
    "CC-BY-SA-4.0": "Attribution-ShareAlike 4.0 International" + CC_END,
    "MPL-2.0": "Mozilla Public License Version 2.0\n====\n... as\n  defined by the Mozilla Public License, v. 2.0.\n",
    "EPL-2.0": "Eclipse Public License - v 2.0\n\n... You may add additional accurate notices of\ncopyright ownership.\n",
    "BSL-1.0": "Boost Software License - Version 1.0 - August 17th, 2003\n\n... OR OTHER\nDEALINGS IN THE SOFTWARE.\n",
    "Zlib": ZLIB,
    "GPL-2.0-only": ("GNU GENERAL PUBLIC LICENSE\n Version 2, June 1991\n\n... use the GNU Lesser General\nPublic "
                     "License instead of this License.\n"),
    "GPL-3.0-only": "GNU GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007\n\n... please read\n" + WHY,
    "LGPL-2.1-only": ("GNU LESSER GENERAL PUBLIC LICENSE\n Version 2.1, February 1999\n\n... Ty Coon, President of "
                      "Vice\n\nThat's all there is to it!\n"),
    "LGPL-3.0-only": ("GNU LESSER GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007\n\n... permanent authorization for "
                      "you to choose that version for the\nLibrary.\n"),
    "AGPL-3.0-only": ("GNU AFFERO GENERAL PUBLIC LICENSE\n Version 3, 19 November 2007\n\n... see\n"
                      "<https://www.gnu.org/licenses/>.\n"),
}
# Forms seen in real clones: each is the same license, written a little differently.
VARIANTS = {
    "no-final-period": (MIT.rstrip().rstrip("."), "MIT"),
    "year-first": ("# The MIT License (MIT)\n\nCopyright 2026 (c) Someone\n\n" + GRANT_MIT + CONDITION + WARRANTY, "MIT"),
    "apache-notice": (APACHE + APACHE_NOTICE, "Apache-2.0"),
    "apache-appendix": (APACHE + "\n   APPENDIX: How to apply the Apache License to your work.\n" + APACHE_NOTICE,
                        "Apache-2.0"),
    "apache-then-copyright": (APACHE + "\nCopyright 2026 Someone\n", "Apache-2.0"),
}
UNRECOGNISED = {
    "empty": "",
    "all-rights": "Copyright (c) 2026 Someone. All rights reserved.\n",
    "see-website": "See https://example.com/license for the terms.\n",
    "name-only": "This project is MIT licensed.\n",
    "commons-clause": MIT + "\n\"Commons Clause\" License Condition v1.0\n",
    "non-commercial": MIT + "\nThe Software is for non-commercial use only.\n",
    "split": "Portions of this software are licensed as follows:\n\n" + MIT,
    "buried": "Terms of the vendor agreement apply.\n" + "x " * 3000 + MIT,
    "bsd4": BSD3.replace(BSD_NAME, BSD_NAME + "4. All advertising materials mentioning this software must say so.\n"),
    "cc-nc": "Attribution-NonCommercial 4.0 International" + CC_END,
    "busl": "Business Source License 1.1\n\nChange License: Apache License, Version 2.0, January 2004\n",
    "good-not-evil": MIT + "The Software shall be used for Good, not Evil.\n",
    "narrowed-grant": MIT.replace("without restriction", "for personal projects"),
    "added-condition": MIT.replace("portions of the Software.", "portions of the Software. Hosting it is forbidden."),
    "added-before": "MIT License\n\nStudents may use this; companies must pay.\n\n" + MIT,
    "term-as-copyright": "Copyright (c) Someone, for personal use\n" + MIT,
    "bsd-added-clause": BSD2.replace(BSD_TAIL, "3. Military use is forbidden.\n" + BSD_TAIL),
    "names-apache": "Proprietary. Some parts are under the\nApache License, Version 2.0, January 2004\n",
    "names-gpl": "No reuse. This is not under the GNU General Public License Version 3, sorry.\n" + WHY,
    "gpl-added-after": RECOGNISED["GPL-3.0-only"] + "\nHosting this as a service needs our written consent.\n",
    "apache-added-after": APACHE + "\nAdditional terms: hosting is forbidden.\n",
    "apache-added-clause": APACHE.replace("END OF", "10. Hosting is forbidden.\n\n   END OF"),
    "apache-noncommercial": APACHE.replace("TERMS AND", "For non-commercial use only.\n   TERMS AND"),
    "apache-header-only": "Apache License\nVersion 2.0, January 2004\n",
    "two-in-one": APACHE + "\n---\n\n" + MIT,
}


def write(path, text):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as fh:
        fh.write(text)


def git(repo, *args):
    env = dict(os.environ, GIT_CONFIG_GLOBAL=os.devnull, GIT_CONFIG_NOSYSTEM="1",
               GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid", GIT_COMMITTER_NAME="t",
               GIT_COMMITTER_EMAIL="t@example.invalid", GIT_COMMITTER_DATE="2026-03-04T05:06:07+0000")
    return subprocess.run(["git", "-C", repo] + list(args), check=True, capture_output=True, text=True,
                          env=env).stdout.strip()


def make_repo(path, files):
    os.makedirs(path)
    git(path, "init", "-q")
    for name, text in files.items():
        write(os.path.join(path, name), text)
    git(path, "add", "-A")
    git(path, "commit", "-q", "--allow-empty", "-m", "first")
    return git(path, "rev-parse", "HEAD")


def snapshot(folder):
    out = {}
    for base, dirs, files in os.walk(folder):
        for name in dirs + files:
            p = os.path.join(base, name)
            st = os.lstat(p)
            out[p] = (st.st_mode, st.st_size, st.st_mtime_ns)
    return out


class Base(unittest.TestCase):
    def setUp(self):
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.tmp = os.path.realpath(self._td.name)
        self.dump = os.path.join(self.tmp, "dump")
        self.out = os.path.join(self.tmp, "research")
        os.makedirs(self.dump)

    def sh(self, *args, env=None, cwd=None):
        return subprocess.run(["sh", INTAKE] + list(args), capture_output=True, text=True, cwd=cwd or self.tmp,
                              env=env)

    def index(self, env=None):
        r = self.sh(self.dump, "--dir", self.out, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(self.out, "intake-dump.md"), encoding="utf-8") as fh:
            return fh.read()

    def rows(self, text=None):
        """-> {repo: {column: value}} of the index table."""
        lines = [line for line in (text or self.index()).splitlines() if line.startswith("|")]
        head = [c.strip() for c in lines[0].strip("|").split("|")]
        out = {}
        for line in lines[2:]:
            row = dict(zip(head, [c.strip() for c in line.strip("|").split("|")]))
            self.assertEqual(len(line.strip("|").split("|")), len(head), line)
            out[row["repo"]] = row
        return out

    def plain(self, name, files):
        for f, text in files.items():
            write(os.path.join(self.dump, name, f), text)


class Cli(Base):
    def test_help_exits_zero(self):
        r = self.sh("--help")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("research-intake", r.stdout)

    def test_no_folder_is_a_usage_error(self):
        self.assertEqual(self.sh().returncode, 2)

    def test_missing_or_empty_folder_exits_2_and_writes_nothing(self):
        for folder in (os.path.join(self.tmp, "nope"), self.dump):
            r = self.sh(folder, "--dir", self.out)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
            self.assertEqual(len(r.stderr.strip().splitlines()), 1, r.stderr)
        self.assertFalse(os.path.exists(self.out))

    def test_output_inside_the_indexed_folder_is_refused(self):
        self.plain("a", {"LICENSE": MIT})
        before = snapshot(self.dump)
        for out in (self.dump, os.path.join(self.dump, "a", "research")):
            r = self.sh(self.dump, "--dir", out)
            self.assertEqual(r.returncode, 2, r.stdout + r.stderr)
        self.assertEqual(snapshot(self.dump), before)

    def test_default_output_is_the_work_research_folder(self):
        write(os.path.join(self.tmp, "WORKDIR", "CURRENT"), "w1\n")
        os.makedirs(os.path.join(self.tmp, "WORKDIR", "w1"))
        self.plain("a", {"LICENSE": MIT})
        r = self.sh("dump")
        self.assertEqual(r.returncode, 0, r.stderr)
        path = os.path.join(self.tmp, "WORKDIR", "w1", "research", "intake-dump.md")
        self.assertTrue(os.path.isfile(path))
        self.assertIn(path, r.stdout)

    def test_the_index_says_that_only_the_top_folder_was_read(self):
        self.plain("a", {"LICENSE": MIT})
        self.assertIn("read from the top folder of its entry only", self.index())

    def test_prints_the_counts(self):
        self.plain("a", {"LICENSE": MIT})
        self.plain("b", {"README.md": "hi"})
        r = self.sh(self.dump, "--dir", self.out)
        self.assertIn("2 entries: 1 adapt allowed, 1 study-only", r.stdout)


class Licenses(Base):
    def test_recognised_header_texts(self):
        for name, text in RECOGNISED.items():
            self.plain(name, {"LICENSE": text})
        rows = self.rows()
        self.assertEqual({n: r["license"] for n, r in rows.items()}, {n: n for n in RECOGNISED})
        self.assertEqual({r["reuse"] for r in rows.values()}, {"adapt allowed"})

    def test_variant_forms_of_a_license_are_recognised(self):
        for name, (text, _) in VARIANTS.items():
            self.plain(name, {"LICENSE": text})
        rows = self.rows()
        self.assertEqual({n: r["license"] for n, r in rows.items()}, {n: w for n, (_, w) in VARIANTS.items()})

    def test_unrecognised_texts_are_study_only(self):
        for name, text in UNRECOGNISED.items():
            self.plain(name, {"LICENSE": text})
        rows = self.rows()
        self.assertEqual(set(rows), set(UNRECOGNISED))
        for name, row in rows.items():
            self.assertEqual((row["license"], row["reuse"]), ("unknown", "study-only"), name)

    def test_no_license_file_is_study_only_even_when_a_manifest_names_one(self):
        self.plain("a", {"package.json": '{"license": "MIT"}', "README.md": MIT})
        row = self.rows()["a"]
        self.assertEqual((row["license"], row["reuse"]), ("unknown", "study-only"))

    def test_other_license_file_names(self):
        for n, name in enumerate(("LICENCE", "license.txt", "COPYING", "UNLICENSE", "LICENSE-MIT", "License.md")):
            self.plain("r%d" % n, {name: MIT})
        self.assertEqual({r["license"] for r in self.rows().values()}, {"MIT"})

    def test_two_different_licenses_are_study_only(self):
        self.plain("dual", {"LICENSE-MIT": MIT, "LICENSE-APACHE": APACHE})
        self.plain("part", {"LICENSE": MIT, "LICENSE-COMMERCIAL": "Ask us.\n"})
        self.plain("same", {"LICENSE": MIT, "COPYING": MIT})
        rows = self.rows()
        self.assertEqual((rows["dual"]["license"], rows["dual"]["reuse"]), ("mixed: Apache-2.0, MIT", "study-only"))
        self.assertEqual(rows["part"]["reuse"], "study-only")
        self.assertEqual((rows["same"]["license"], rows["same"]["reuse"]), ("MIT", "adapt allowed"))

    def test_a_linked_license_file_is_not_followed(self):
        outside = os.path.join(self.tmp, "MIT")
        write(outside, MIT)
        os.makedirs(os.path.join(self.dump, "a"))
        os.symlink(outside, os.path.join(self.dump, "a", "LICENSE"))
        os.symlink(outside, os.path.join(self.dump, "a", "README.md"))
        row = self.rows()["a"]
        self.assertEqual((row["license"], row["reuse"], row["quote from"]), ("unknown", "study-only", "-"))

    def test_a_linked_license_beside_a_real_one_is_study_only(self):
        self.plain("a", {"LICENSE": MIT, "terms": "Ask us.\n"})
        os.symlink("terms", os.path.join(self.dump, "a", "LICENSE-COMMERCIAL"))
        self.plain("b", {"LICENSE": MIT})
        os.mkfifo(os.path.join(self.dump, "b", "COPYING"))
        self.assertEqual({r["reuse"] for r in self.rows().values()}, {"study-only"})

    def test_a_license_folder_beside_a_real_license_is_study_only(self):
        for n, name in enumerate(("LICENSE", "LICENSES", "Licences", "license-ee")):
            self.plain("r%d" % n, {"COPYING": MIT, os.path.join(name, "terms"): "Ask us.\n"})
        self.plain("empty", {"COPYING": MIT})
        os.makedirs(os.path.join(self.dump, "empty", "LICENSES"))
        rows = self.rows()
        self.assertEqual(len(rows), 5)
        self.assertEqual({(r["license"], r["reuse"]) for r in rows.values()}, {("unknown", "study-only")})

    def test_a_plural_license_file_is_read_too(self):
        self.plain("a", {"LICENSE": MIT, "LICENSES.md": "Ask us.\n"})
        self.assertEqual(self.rows()["a"]["reuse"], "study-only")

    def test_quote_from_lists_the_license_and_readme_files(self):
        self.plain("a", {"LICENSE": MIT, "README.md": "hi", "main.py": ""})
        self.assertEqual(self.rows()["a"]["quote from"], "LICENSE, README.md")

    def test_a_special_file_as_license_does_not_hang(self):
        os.makedirs(os.path.join(self.dump, "a"))
        os.mkfifo(os.path.join(self.dump, "a", "LICENSE"))
        self.assertEqual(self.rows()["a"]["license"], "unknown")


class Layout(Base):
    def test_commit_and_date_of_a_clone(self):
        sha = make_repo(os.path.join(self.dump, "a"), {"LICENSE": MIT})
        row = self.rows()["a"]
        self.assertEqual((row["commit"], row["committed"]), (sha, "2026-03-04"))

    def test_packed_refs_and_objects(self):
        repo = os.path.join(self.dump, "a")
        sha = make_repo(repo, {"LICENSE": MIT})
        git(repo, "gc", "-q")
        self.assertEqual(self.rows()["a"]["commit"], sha)

    def test_a_folder_without_git_has_no_commit(self):
        self.plain("a", {"LICENSE": MIT})
        row = self.rows()["a"]
        self.assertEqual((row["commit"], row["committed"]), ("none", "-"))

    def test_a_group_folder_is_opened_one_level(self):
        make_repo(os.path.join(self.dump, "group", "x"), {"LICENSE": MIT})
        self.plain(os.path.join("group", "y"), {"LICENSE": MIT})
        self.assertEqual(sorted(self.rows()), ["group/x", "group/y"])

    def test_a_single_clone_is_indexed_as_itself(self):
        shutil.rmtree(self.dump)
        sha = make_repo(self.dump, {"LICENSE": MIT, "sub/f": "x"})
        rows = self.rows()
        self.assertEqual(list(rows), ["."])
        self.assertEqual(rows["."]["commit"], sha)

    def test_links_hidden_folders_and_loose_files_are_not_entries(self):
        self.plain("a", {"LICENSE": MIT})
        self.plain(".cache", {"LICENSE": MIT})
        write(os.path.join(self.dump, "INDEX.md"), "x")
        outside = os.path.join(self.tmp, "outside")
        make_repo(outside, {"LICENSE": MIT})
        os.symlink(outside, os.path.join(self.dump, "linked"))
        r = self.sh(self.dump, "--dir", self.out)
        self.assertIn("skipped link: 'linked'", r.stdout)
        self.assertEqual(list(self.rows()), ["a"])

    def test_a_looping_link_is_skipped_and_the_rest_is_indexed(self):
        self.plain("a", {"LICENSE": MIT})
        os.symlink("loop", os.path.join(self.dump, "loop"))
        os.makedirs(os.path.join(self.dump, "b"))
        os.symlink("inner", os.path.join(self.dump, "b", "inner"))
        r = self.sh(self.dump, "--dir", self.out)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn("skipped link: 'loop'", r.stdout)
        self.assertEqual(sorted(self.rows()), ["a", "b"])

    def test_a_git_file_or_link_cannot_point_at_another_repo(self):
        other = os.path.join(self.tmp, "other")
        sha = make_repo(other, {"f": "x"})
        write(os.path.join(self.dump, "file", ".git"), "gitdir: %s/.git\n" % other)
        os.makedirs(os.path.join(self.dump, "link"))
        os.symlink(os.path.join(other, ".git"), os.path.join(self.dump, "link", ".git"))
        make_repo(os.path.join(self.dump, "common"), {"f": "y"})
        write(os.path.join(self.dump, "common", ".git", "commondir"), os.path.join(other, ".git") + "\n")
        text = self.index()
        self.assertNotIn(sha, text)
        self.assertEqual({r["commit"] for r in self.rows(text).values()}, {"unknown"})

    def test_a_hostile_folder_name_stays_in_one_cell(self):
        self.plain("a|b\n| x", {"LICENSE": MIT})
        rows = self.rows()
        self.assertEqual(len(rows), 1)
        self.assertNotIn("\n| x", self.index())

    def test_source_url_comes_from_origin_without_credentials(self):
        urls = {
            "https": ("https://user:pw@github.com/o/r.git", "https://github.com/o/r"),
            "scp": ("git@github.com:o/r.git", "https://github.com/o/r"),
            "ssh": ("ssh://git@example.com:22/o/r", "https://example.com/o/r"),
            "ext": ("ext::sh -c true", "-"),
            "local": ("/Users/someone/repo", "-"),
        }
        for name, (url, _) in urls.items():
            repo = os.path.join(self.dump, name)
            make_repo(repo, {"f": "x"})
            git(repo, "config", "remote.origin.url", url)
        rows = self.rows()
        self.assertEqual({n: r["source url"] for n, r in rows.items()}, {n: w for n, (_, w) in urls.items()})
        self.assertNotIn("pw@", self.index())


class Borrowed(Base):
    """`borrows` is given a plain folder laid out like a git folder."""

    def store(self, name, *files):
        path = os.path.join(self.tmp, name)
        for f in ("objects/ab/cd", "refs/heads/main") + files:
            write(os.path.join(path, f), "x")
        return path

    def test_own_objects_and_refs_are_not_borrowed(self):
        self.assertFalse(intake.borrows(self.store("own")))

    def test_an_alternates_file_borrows_objects(self):
        for name in ("alternates", "http-alternates"):
            self.assertTrue(intake.borrows(self.store(name, "objects/info/" + name)), name)

    def test_a_link_below_objects_or_refs_borrows(self):
        outside = os.path.join(self.tmp, "outside")
        os.makedirs(outside)
        for n, link in enumerate(("refs/tags", "objects/pack", "refs/heads/other")):
            store = self.store("s%d" % n)
            os.symlink(outside, os.path.join(store, link))
            self.assertTrue(intake.borrows(store), link)

    def test_a_clone_that_borrows_has_no_git_folder_of_its_own(self):
        repo = os.path.join(self.dump, "a")
        make_repo(repo, {"f": "x"})
        self.assertIsNotNone(intake.own_git_dir(repo))
        with mock.patch.object(intake, "borrows", return_value=True):
            self.assertIsNone(intake.own_git_dir(repo))
            self.assertEqual(intake.last_commit("git", repo), ("unknown", "-"))


class NothingRuns(Base):
    def setUp(self):
        Base.setUp(self)
        self.marker = os.path.join(self.tmp, "ran")
        self.evil = os.path.join(self.tmp, "evil.sh")
        write(self.evil, "#!/bin/sh\necho ran >> '%s'\nexit 0\n" % self.marker)
        os.chmod(self.evil, 0o755)
        self.repo = os.path.join(self.dump, "a")
        self.sha = make_repo(self.repo, {"LICENSE": MIT, ".gitattributes": "* filter=x diff=x\n"})

    def configure(self, pairs):
        for k, v in pairs:
            git(self.repo, "config", k, v)

    def test_configured_programs_and_hooks_do_not_run_and_nothing_changes(self):
        hooks = os.path.join(self.repo, ".git", "hooks")
        os.makedirs(hooks, exist_ok=True)
        for name in ("post-checkout", "post-index-change", "reference-transaction", "fsmonitor-watchman"):
            shutil.copy(self.evil, os.path.join(hooks, name))
        self.configure([("core.fsmonitor", self.evil), ("core.pager", self.evil), ("log.showSignature", "true"),
                        ("gpg.program", self.evil), ("diff.external", self.evil), ("filter.x.clean", self.evil),
                        ("filter.x.smudge", self.evil), ("diff.x.textconv", self.evil),
                        ("core.sshCommand", self.evil), ("credential.helper", "!" + self.evil),
                        ("core.alternateRefsCommand", self.evil)])
        before = snapshot(self.dump)
        row = self.rows()["a"]
        self.assertEqual(row["commit"], self.sha)
        self.assertFalse(os.path.exists(self.marker))
        self.assertEqual(snapshot(self.dump), before)

    def test_a_missing_object_in_a_partial_clone_is_not_fetched(self):
        os.remove(os.path.join(self.repo, ".git", "objects", self.sha[:2], self.sha[2:]))
        self.configure([("core.repositoryformatversion", "1"), ("extensions.partialClone", "origin"),
                        ("remote.origin.promisor", "true"), ("remote.origin.url", "ext::" + self.evil),
                        ("protocol.ext.allow", "always")])
        row = self.rows()["a"]
        self.assertEqual(row["committed"], "-")
        self.assertFalse(os.path.exists(self.marker))

    def test_a_git_planted_in_the_folder_is_not_used(self):
        planted = os.path.join(self.dump, "bin", "git")
        os.makedirs(os.path.dirname(planted))
        shutil.copy(self.evil, planted)
        env = dict(os.environ, PATH=os.path.dirname(planted) + os.pathsep + os.environ["PATH"],
                   GIT_DIR=os.path.join(self.tmp, "nowhere"))
        rows = self.rows(self.index(env=env))
        self.assertEqual(rows["a"]["commit"], self.sha)
        self.assertFalse(os.path.exists(self.marker))


if __name__ == "__main__":
    unittest.main()
