"""Which files a shell command is about to commit.

The check runs before the command does, so a file that the command adds first is not staged
yet. The command is therefore read, not run: its `cd`, `git -C`, `git add` and `git commit`
are followed in order, and git is asked what those would pick up. This is a reading of
common commands, not a shell: loops over names, functions, scripts and aliases are not followed.
"""
import getopt
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field

GIT_TIMEOUT_SECONDS = 5
MENTIONS_COMMIT = re.compile(r"\bcommit\b")
HEREDOC = re.compile(r"(?P<start>(?<!<)<<-?\s*\\?(['\"]?)(?P<end>[\w-]+)\2[^\n]*\n).*?^\s*(?P=end)[ \t]*$", re.S | re.M)
JOINED_OUTPUTS = re.compile(r"\d*>&\d+")                # `2>&1`: its `&` separates nothing
REDIRECT = re.compile(r"(?:\d*|&)[<>]+(?P<target>.*)", re.S)
COMMENT_LINE = re.compile(r"(?m)^\s*#.*$")
VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
ASSIGNMENT = re.compile(r"(\w+)=(.*)", re.S)
SEPARATOR_CHARACTERS = "();|&\n"
LEADING_WORDS = frozenset(("{", "!", "do", "then", "else", "if", "while", "until", "time", "command", "env", "exec", "nohup", "sudo"))
GIT_OPTIONS_WITH_VALUE = frozenset(("-C", "-c", "--git-dir", "--work-tree", "--namespace"))
COMMIT_LETTERS = "aeinopqsvzSm:F:C:c:t:"
COMMIT_WORDS = """all allow-empty allow-empty-message amend author= branch cleanup= date= dry-run edit file= fixup= gpg-sign
    include interactive long message= no-edit no-gpg-sign no-post-rewrite no-signoff no-status no-verify null only patch
    pathspec-from-file= porcelain quiet reedit-message= reset-author reuse-message= short signoff squash= status
    template= trailer= verbose verify""".split()
REPO_FOLDER = re.compile(r"\$\(git rev-parse --show-toplevel\)")
WHOLE_REPO = ":/"
PATTERN_CHARACTERS = frozenset(":*?[$`")


def committed_files(command, cwd):
    """Full paths of the files that the commits in `command` would write.

    Raises ValueError when the command cannot be read.
    """
    if not MENTIONS_COMMIT.search(command):
        return set()
    shell = _Shell(cwd)
    for words in _simple_commands(command, shell):
        shell.follow(words)
    return shell.committed


@dataclass
class _Shell:
    """What is known at one point of the command: the folder, the variables, what was added so far."""
    folder: str
    variables: dict = field(default_factory=dict)
    added: set = field(default_factory=set)
    unstaged: set = field(default_factory=set)
    committed: set = field(default_factory=set)
    outer_folders: list = field(default_factory=list)

    def follow(self, words):
        words = self._without_prefix(words)
        steps = {"cd": self._change_folder, "pushd": self._change_folder, "git": self._git}
        step = steps.get(os.path.basename(words[0])) if words else None
        if step:
            step([self._expanded(word) for word in words[1:]])

    def brackets(self, separator):
        steps = {"(": lambda: self.outer_folders.append(self.folder), ")": self._leave_brackets}
        for character in filter(steps.get, separator):
            steps[character]()

    def _leave_brackets(self):
        if self.outer_folders:
            self.folder = self.outer_folders.pop()

    def _without_prefix(self, words):
        """Drop `then`, `sudo`, `NAME=value`; a NAME=value is remembered for the words after it."""
        rest = list(words)
        while rest and (rest[0] in LEADING_WORDS or ASSIGNMENT.fullmatch(rest[0])):
            setting = ASSIGNMENT.fullmatch(rest.pop(0))
            if setting:
                self.variables[setting.group(1)] = self._expanded(setting.group(2))
        return rest

    def _expanded(self, word):
        def value_of(match):
            name = match.group(1) or match.group(2)
            return self.variables.get(name, os.environ.get(name, match.group(0)))
        with_folder = REPO_FOLDER.sub(lambda _: _repo_folder(self.folder), word)
        return os.path.expanduser(VARIABLE.sub(value_of, with_folder))

    def _change_folder(self, arguments):
        folders = [word for word in arguments if word != "--"]
        self.folder = os.path.join(self.folder, folders[0] if folders else os.path.expanduser("~"))

    def _git(self, arguments):
        folder, words = self.folder, list(arguments)
        while words and words[0].startswith("-"):
            option = words.pop(0)
            value = words.pop(0) if option in GIT_OPTIONS_WITH_VALUE and words else None
            folder = os.path.join(folder, value) if option == "-C" and value else folder
        steps = {"add": self._add, "commit": self._commit, "reset": self._reset, "restore": self._restore}
        step = steps.get(words[0]) if words else None
        if step:
            step(folder, words[1:])

    def _add(self, folder, arguments):
        names, options = _names_in(arguments), set(arguments)
        new_files = [] if options & {"-u", "--update"} else ["--others", "--exclude-standard"]
        kinds = ["--others"] if options & {"-f", "--force"} else new_files
        self.added |= _changed(folder, names or [WHOLE_REPO], "--modified", *kinds) | _named_files(folder, names)

    def _reset(self, folder, arguments):
        """`reset` alone, or with only a commit, empties the index; `--soft` leaves it."""
        paths = [name for name in _names_in(arguments) if os.path.lexists(os.path.join(folder, name))]
        if "--soft" not in arguments:
            self._unstage(folder, paths or [WHOLE_REPO])

    def _restore(self, folder, arguments):
        if not {"--staged", "-S"}.isdisjoint(arguments):
            self._unstage(folder, _names_in(arguments))

    def _unstage(self, folder, names):
        self.unstaged |= _differs(folder, "--cached", names)
        self.added -= _paths(folder, _git_output(folder, "ls-files", "-z", "--cached", "--others", "--", *names))

    def _commit(self, folder, arguments):
        options, names = _commit_arguments(arguments)
        repo = _repo_folder(folder)
        if not repo or "--dry-run" in options or _is_merging(folder):
            return
        self.committed |= _differs(folder, "HEAD", names) | _named_files(folder, names) if names else self._index(repo)
        if not options.isdisjoint(("-a", "--all")):
            self.committed |= _differs(repo, "HEAD", [WHOLE_REPO])

    def _index(self, repo):
        added_here = {path for path in self.added if path.startswith(repo + os.sep)}
        return _differs(repo, "--cached", [WHOLE_REPO]) - self.unstaged | added_here


def _simple_commands(command, shell):
    """The words of each simple command, in order. Brackets are told to the shell on the way."""
    text = JOINED_OUTPUTS.sub("", COMMENT_LINE.sub("", HEREDOC.sub(r"\g<start>", command)))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=SEPARATOR_CHARACTERS)
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    words = []
    for token in lexer:
        if token.strip(SEPARATOR_CHARACTERS):
            words.append(token)
            continue
        yield _without_redirects(words)
        words = []
        shell.brackets(token)
    yield _without_redirects(words)


def _without_redirects(words):
    kept, rest = [], list(words)
    while rest:
        word = rest.pop(0)
        redirect = REDIRECT.fullmatch(word)
        if not redirect:
            kept.append(word)
        elif not redirect.group("target"):           # `> file`: the file is the next word
            del rest[:1]
    return kept


def _commit_arguments(arguments):
    """The options of a commit and the files it names."""
    try:
        options, names = getopt.gnu_getopt(arguments, COMMIT_LETTERS, COMMIT_WORDS)
    except getopt.GetoptError as problem:
        raise ValueError("git commit: %s" % problem) from problem
    return {option for option, _ in options}, names


def _names_in(arguments):
    return [word for word in arguments if not word.startswith("-")]


def _repo_folder(folder):
    return _git_output(folder, "rev-parse", "--show-toplevel").strip()


def _is_merging(folder):
    """The end of a merge commits what the other branch wrote; conflicts were solved by checked edits."""
    return bool(_git_output(folder, "rev-parse", "--quiet", "--verify", "MERGE_HEAD"))


def _differs(folder, compared_with, names):
    """Files that differ from HEAD on disk ("HEAD") or in the index ("--cached"), without the deleted ones."""
    listed = _git_output(folder, "diff", compared_with, "--name-only", "--diff-filter=d", "-z", "--", *names)
    return _paths(_repo_folder(folder), listed)


def _changed(folder, names, *kinds):
    """Files on disk that differ from the index and that `names` cover, as git itself reads the names."""
    listed = _paths(folder, _git_output(folder, "ls-files", "-z", *kinds, "--", *names))
    return set(filter(os.path.exists, listed))


def _named_files(folder, names):
    """Files named one by one count even when they are new or unchanged: an earlier step may write them."""
    plain = [name for name in names if PATTERN_CHARACTERS.isdisjoint(name)]
    deleted = _paths(folder, _git_output(folder, "ls-files", "-z", "--deleted", "--", *plain)) if plain else set()
    return {path for path in _paths(folder, "\0".join(plain)) if not os.path.isdir(path)} - deleted


def _paths(folder, zero_separated):
    return {os.path.realpath(os.path.join(folder, name)) for name in zero_separated.split("\0") if name}


def _git_output(folder, *arguments):
    """What git prints, or nothing when it fails, such as in a folder that is not a repo."""
    if not os.path.isdir(folder):
        return ""
    done = subprocess.run(["git", "-C", folder, *arguments], capture_output=True, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS)
    return done.stdout if done.returncode == 0 else ""
