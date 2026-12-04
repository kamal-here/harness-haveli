"""R3: research-intake indexes a folder of cloned repos, read-only, and never runs anything from it."""
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
PLUGIN = os.path.dirname(HERE)
INTAKE = os.path.join(PLUGIN, "bin", "research-intake")

MIT = """MIT License

Copyright (c) 2026 Someone

Permission is hereby granted, free of charge, to any person obtaining a copy
of this software and associated documentation files (the "Software"), to deal
in the Software without restriction.

The above copyright notice and this permission notice shall be included in all
copies or substantial portions of the Software.

THE SOFTWARE IS PROVIDED "AS IS", WITHOUT WARRANTY OF ANY KIND.
"""
APACHE = "\n                                 Apache License\n                           Version 2.0, January 2004\n"
BSD2 = ("Copyright (c) 2026, Someone\nAll rights reserved.\n\nRedistribution and use in source and binary forms, with "
        "or without\nmodification, are permitted provided that the following conditions are met:\n")
BSD3 = BSD2 + "3. Neither the name of the copyright holder nor the names of its contributors may be used.\n"
GRANT = "Permission to use, copy, modify, and/or distribute this software for any\npurpose with or without fee is hereby granted"
ISC = "ISC License\n\n" + GRANT + ", provided that the above\ncopyright notice appears in all copies.\n"
ZERO_BSD = "Zero-Clause BSD\n\n" + GRANT + ".\n"

RECOGNISED = {
    "MIT": MIT,
    "MIT-0": "MIT No Attribution\n\nPermission is hereby granted, free of charge, to any person obtaining a copy.\n",
    "Apache-2.0": APACHE,
    "BSD-2-Clause": BSD2,
    "BSD-3-Clause": BSD3,
    "ISC": ISC,
    "0BSD": ZERO_BSD,
    "Unlicense": "This is free and unencumbered software released into the public domain.\n",
    "CC0-1.0": "Creative Commons Legal Code\n\nCC0 1.0 Universal\n",
    "CC-BY-4.0": "Attribution 4.0 International\n\n====\n",
    "CC-BY-SA-4.0": "Attribution-ShareAlike 4.0 International\n\n====\n",
    "MPL-2.0": "Mozilla Public License Version 2.0\n====\n",
    "EPL-2.0": "Eclipse Public License - v 2.0\n",
    "BSL-1.0": "Boost Software License - Version 1.0 - August 17th, 2003\n",
    "Zlib": ("This software is provided 'as-is', without any express or implied warranty.\n"
             "Altered source versions must be plainly marked as such.\n"),
    "GPL-2.0-only": "GNU GENERAL PUBLIC LICENSE\n Version 2, June 1991\n",
    "GPL-3.0-only": "GNU GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007\n",
    "LGPL-2.1-only": "GNU LESSER GENERAL PUBLIC LICENSE\n Version 2.1, February 1999\n",
    "LGPL-3.0-only": "GNU LESSER GENERAL PUBLIC LICENSE\n Version 3, 29 June 2007\n",
    "AGPL-3.0-only": "GNU AFFERO GENERAL PUBLIC LICENSE\n Version 3, 19 November 2007\n",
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
    "bsd4": BSD3 + "4. All advertising materials mentioning features of this software must display this.\n",
    "cc-nc": "Attribution-NonCommercial 4.0 International\n",
    "busl": "Business Source License 1.1\n\nChange License: Apache License, Version 2.0, January 2004\n",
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
