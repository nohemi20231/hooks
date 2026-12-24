"""Which files a shell command is about to commit."""
import os
import sys
import tempfile
import time
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [HERE, os.path.dirname(HERE)]

from codegate.commits import committed_files  # noqa: E402
from repos import git, make_repo, write  # noqa: E402

HEREDOC_MESSAGE = """git commit -m "$(cat <<'EOF'
Don't touch other.py; run git add other.py later
EOF
)\""""


class FilesInACommit(unittest.TestCase):

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.root = os.path.realpath(folder.name)
        self.repo = make_repo(os.path.join(self.root, "app"), "old.py", "other.py")

    def names(self, command, cwd=None):
        return {os.path.relpath(path, self.repo) for path in committed_files(command, cwd or self.repo)}

    def test_staged_files(self):
        write(self.repo, "old.py")
        git(self.repo, "add", "old.py")
        write(self.repo, "other.py")
        self.assertEqual(self.names("git commit -m 'one'"), {"old.py"})

    def test_a_file_that_the_same_command_adds(self):
        write(self.repo, "old.py")
        write(self.repo, "src/new.py")
        self.assertEqual(self.names("git add src && git commit -m one"), {"src/new.py"})

    def test_add_everything(self):
        write(self.repo, "old.py")
        write(self.repo, "src/new.py")
        for add in ("git add -A", "git add .", "git add --all"):
            with self.subTest(add):
                self.assertEqual(self.names(add + "; git commit -qm one"), {"old.py", "src/new.py"})

    def test_commit_all_takes_tracked_files_only(self):
        write(self.repo, "old.py")
        write(self.repo, "new.py")
        for commit in ("git commit -am one", "git commit --all -m one", "git commit -qam one"):
            with self.subTest(commit):
                self.assertEqual(self.names(commit), {"old.py"})

    def test_a_commit_that_names_its_files(self):
        write(self.repo, "old.py")
        write(self.repo, "other.py")
        self.assertEqual(self.names("git commit -m 'fix other.py' -- old.py"), {"old.py"})
        self.assertEqual(self.names("git commit -m 'fix other.py' old.py"), {"old.py"})

    def test_the_folder_comes_from_cd_and_from_git_c(self):
        write(self.repo, "old.py")
        for command in ("cd app && git add old.py && git commit -m one",
                        "pushd app && git commit -am one",
                        "git -C app add old.py; git -C app commit -m one",
                        "R=%s; cd $R && git add old.py && git commit -m one" % self.repo,
                        "cd \"%s\"\ngit add old.py\ngit -c user.name=x commit -m one" % self.repo,
                        "(cd app && git add old.py && git commit -m one) | tail -1"):
            with self.subTest(command):
                self.assertEqual(self.names(command, cwd=self.root), {"old.py"})

    def test_a_cd_inside_brackets_ends_with_them(self):
        write(self.repo, "old.py")
        self.assertEqual(self.names("(cd nowhere); git commit -am one"), {"old.py"})

    def test_a_commit_after_a_shell_word_or_a_setting(self):
        write(self.repo, "old.py")
        for command in ("if true; then git commit -am one; fi", "GIT_EDITOR=true git commit -am one",
                        "# don't stop\ngit commit -am one", "git commit -am 'fix #12' 2>&1 | tail -1"):
            with self.subTest(command):
                self.assertEqual(self.names(command), {"old.py"})

    def test_a_file_that_the_same_command_writes(self):
        self.assertEqual(self.names("cat > made.py <<'EOF'\nx = 1\nEOF\ngit add made.py && git commit -m one"), {"made.py"})

    def test_text_in_a_message_or_a_heredoc_is_not_a_command(self):
        write(self.repo, "other.py")
        self.assertEqual(self.names(HEREDOC_MESSAGE), set())
        self.assertEqual(self.names("cat > note.md <<EOF\ngit commit -am x\nEOF"), set())
        self.assertEqual(self.names("echo 'git commit -am x'"), set())

    def test_a_deleted_file_is_not_written(self):
        os.remove(os.path.join(self.repo, "old.py"))
        self.assertEqual(self.names("git add old.py && git commit -m gone"), set())
        self.assertEqual(self.names("git rm -q old.py && git commit -m gone"), set())

    def test_only_the_named_files_go_into_a_commit_that_names_them(self):
        write(self.repo, "old.py")
        git(self.repo, "add", "old.py")
        write(self.repo, "README.md")
        self.assertEqual(self.names("git commit -m x -- README.md"), {"README.md"})

    def test_what_the_command_takes_out_of_the_index_is_not_committed(self):
        write(self.repo, "old.py")
        git(self.repo, "add", "old.py")
        write(self.repo, "README.md")
        for command in ("git reset -q", "git reset HEAD old.py", "git restore --staged old.py", "git stash"):
            with self.subTest(command):
                self.assertEqual(self.names(command + " && git add README.md && git commit -m x"), {"README.md"})
        self.assertEqual(self.names("git reset --soft HEAD && git commit -m x"), {"old.py"})

    def test_add_tracked_and_add_with_a_pattern(self):
        write(self.repo, "new.py")
        write(self.repo, "README.md")
        for add in ("git add -u", "git add -A -- . ':!*.py'", "git add *.md '*.nothing'"):
            with self.subTest(add):
                self.assertEqual(self.names(add + " && git commit -m x"), {"README.md"})

    def test_ignored_files_count_only_when_forced(self):
        write(self.repo, ".git/info/exclude", "made.py\n")
        write(self.repo, "made.py")
        self.assertEqual(self.names("git add -A && git commit -m x"), set())
        self.assertEqual(self.names("git add -f made.py && git commit -m x"), {"made.py"})

    def test_a_named_file_that_an_earlier_step_changes(self):
        self.assertEqual(self.names("sed -i '' s/f/g/ old.py && git add old.py && git commit -m x"), {"old.py"})

    def test_a_dry_run_and_the_end_of_a_merge_write_nothing_new(self):
        write(self.repo, "old.py")
        self.assertEqual(self.names("git commit --dry-run -am x"), set())
        git(self.repo, "add", "old.py")
        write(self.repo, ".git/MERGE_HEAD", git(self.repo, "rev-parse", "HEAD"))
        self.assertEqual(self.names("git commit --no-edit"), set())

    def test_other_ways_to_reach_the_folder_and_git(self):
        write(self.repo, "old.py")
        for command in ('cd "$(git rev-parse --show-toplevel)" && git commit -am x', "/usr/bin/git commit -am x",
                        "cd -- . && git commit -am x"):
            with self.subTest(command):
                self.assertEqual(self.names(command), {"old.py"})

    def test_a_file_added_in_another_repo_is_not_in_this_commit(self):
        make_repo(os.path.join(self.root, "lib"))
        write(self.root, "lib/other.py")
        self.assertEqual(self.names("git -C ../lib add other.py && git commit -m x"), set())

    def test_a_named_file_without_a_change_is_not_committed(self):
        write(self.repo, "README.md")
        for command in ("git add README.md old.py && git commit -m x", "git commit -m x -- README.md old.py"):
            with self.subTest(command):
                self.assertEqual(self.names(command), {"README.md"})
        self.assertEqual(self.names("sed -i '' s/f/g/ old.py; git commit -m x old.py"), {"old.py"})
        self.assertEqual(self.names("echo 1 > n.py; git add n.py README.md; git commit -m x"), {"n.py", "README.md"})

    def test_an_index_that_is_emptied_and_filled_again(self):
        write(self.repo, "old.py")
        git(self.repo, "add", "old.py")
        for add in ("git add -A", "git add .", "git add -u"):
            with self.subTest(add):
                self.assertEqual(self.names("git reset -q && %s && git commit -m x" % add), {"old.py"})

    def test_what_is_taken_out_by_name_leaves_the_rest(self):
        for name in ("old.py", "README.md"):
            write(self.repo, name)
        git(self.repo, "add", "-A")
        for command in ("git reset README.md", "git reset -- '*.md'", "git reset HEAD -- README.md", "git rm -q --cached README.md"):
            with self.subTest(command):
                self.assertEqual(self.names(command + "; git commit -m x"), {"old.py"})
        self.assertEqual(self.names("git add old.py && git reset old.py && git commit -m x"), {"README.md"})

    def test_named_files_together_with_the_index(self):
        write(self.repo, "old.py")
        git(self.repo, "add", "old.py")
        write(self.repo, "README.md")
        self.assertEqual(self.names("git commit -m x -i README.md"), {"old.py", "README.md"})

    def test_steps_that_only_show_what_they_would_do(self):
        write(self.repo, "old.py")
        write(self.repo, "new.py")
        for command in ("git add -n old.py; git commit -m x", "git add --dry-run -A; git commit -m x", "git add -N new.py; git commit -m x",
                        "git commit --short -a", "git commit --porcelain -a", "git commit --long -a"):
            with self.subTest(command):
                self.assertEqual(self.names(command), set())

    def test_options_whose_value_may_be_left_out(self):
        write(self.repo, "old.py")
        write(self.repo, "new.py")
        for command in ("git commit -uno -am x", "git commit -SKEY -am x", "git commit --gpg-sign=K -am x", "git add -uv && git commit -m x"):
            with self.subTest(command):
                self.assertEqual(self.names(command), {"old.py"})

    def test_a_file_that_was_only_touched_is_not_changed_and_the_index_stays_as_it_is(self):
        index = os.path.join(self.repo, ".git", "index")
        os.utime(os.path.join(self.repo, "old.py"), (1, 1))
        with open(index, "rb") as f:
            before = f.read()
        for command in ("git commit -am x", "git add -A && git commit -m x", "git commit -m x old.py"):
            with self.subTest(command):
                self.assertEqual(self.names(command), set())
        with open(index, "rb") as f:
            self.assertEqual(f.read(), before)

    def test_a_repo_that_git_cannot_read_is_an_error_for_the_caller(self):
        write(self.repo, ".git/index", "broken")
        with self.assertRaises(OSError):
            committed_files("git commit -am x", self.repo)

    def test_the_first_commit_of_a_repo(self):
        new = os.path.join(self.root, "new")
        os.makedirs(new)
        git(new, "init", "-q")
        write(new, "a.py")
        self.assertEqual({os.path.basename(path) for path in committed_files("git add -A && git commit -m x", new)}, {"a.py"})

    def test_a_long_command_without_a_commit_is_answered_at_once(self):
        started = time.monotonic()
        self.assertEqual(self.names("git status; " * 20000), set())
        self.assertLess(time.monotonic() - started, 1)

    def test_an_added_file_without_a_commit_is_left_alone(self):
        write(self.repo, "old.py")
        self.assertEqual(self.names("git add old.py && git status"), set())
        self.assertEqual(self.names("git log --grep commit"), set())

    def test_a_folder_that_is_no_repo_has_no_files(self):
        self.assertEqual(self.names("git commit -m one", cwd=self.root), set())
        self.assertEqual(self.names("cd nowhere && git commit -m one"), set())

    def test_a_heredoc_whose_end_word_has_a_dash(self):
        self.assertEqual(self.names("cat > n.md <<'END-MSG'\ndon't\nEND-MSG\ngit status"), set())
        write(self.repo, "old.py")
        self.assertEqual(self.names("cat > n.md <<'END-MSG'\ndon't\nEND-MSG\ngit commit -am x"), {"old.py"})

    def test_an_unknown_option_is_an_error_for_the_caller(self):
        with self.assertRaises(ValueError):
            committed_files("git commit --no-such-option", self.repo)

    def test_a_command_with_open_quotes_is_an_error_for_the_caller(self):
        with self.assertRaises(ValueError):
            committed_files("git commit -m 'open", self.repo)


if __name__ == "__main__":
    unittest.main()
