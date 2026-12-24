"""Which files the check guards."""
import os
import sys
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from codegate.files import is_guarded  # noqa: E402
from repos import make_repo, write  # noqa: E402


class GuardedFiles(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = make_repo(os.path.join(self.root, "app"))
        self.temp = os.path.join(self.root, "temp-area")

    def guarded(self, name, repo=None, text=""):
        return is_guarded(os.path.join(repo or self.repo, name), [self.temp], text)

    def test_code_in_any_language_is_guarded(self):
        for name in ("src/App.java", "Program.cs", "tool.py", "deploy.sh", "web/page.tsx", "V2__add.sql", "n.ipynb", "A.JAVA", "a.mts", "a.cts", "a.pyi", "a.hh", "a.cxx", "a.bat"):
            with self.subTest(name):
                self.assertTrue(self.guarded(name))

    def test_notes_docs_and_data_are_not_guarded(self):
        for name in ("README.md", "docs/plan.md", "data.json", "rows.csv", "log.jsonl", "config.yml", "notes.txt", "page.html", "LICENSE"):
            with self.subTest(name):
                self.assertFalse(self.guarded(name))

    def test_a_file_in_a_new_folder_of_the_repo_is_guarded(self):
        self.assertTrue(self.guarded("not/there/yet/App.java"))

    def test_a_script_without_an_ending_is_guarded_by_its_first_line(self):
        self.assertTrue(self.guarded("bin/tool", text="#!/bin/sh\necho hi\n"))
        write(self.repo, "hooks/pre-push", "#!/usr/bin/env python3\n")
        self.assertTrue(self.guarded("hooks/pre-push"))
        self.assertFalse(self.guarded("bin/other", text="plain words"))

    def test_code_outside_a_repo_is_not_guarded(self):
        self.assertFalse(self.guarded("tool.py", repo=self.root))

    def test_temp_and_scratch_folders_are_not_guarded(self):
        make_repo(self.temp)
        self.assertFalse(self.guarded("tool.py", repo=self.temp))
        for name in ("tmp/tool.py", "scratch/tool.py", "scratchpad/deep/tool.py"):
            with self.subTest(name):
                self.assertFalse(self.guarded(name))

    def test_a_temp_folder_reached_through_a_link_is_still_temp(self):
        make_repo(self.temp)
        os.symlink(self.temp, os.path.join(self.root, "link"))
        self.assertFalse(self.guarded("tool.py", repo=os.path.join(self.root, "link")))

    def test_a_source_folder_that_happens_to_be_called_temp_is_guarded(self):
        self.assertTrue(self.guarded("src/temp/Sensor.java"))

    def test_a_worktree_is_a_repo_too(self):
        write(self.root, "tree/.git", "gitdir: elsewhere\n")
        self.assertTrue(self.guarded("tool.py", repo=os.path.join(self.root, "tree")))


if __name__ == "__main__":
    unittest.main()
