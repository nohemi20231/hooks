"""Which files a shell command is about to commit.

The check runs before the command does, so a file that the command adds first is not staged
yet. The command is therefore read, not run: its `cd`, `git -C`, `git add` and `git commit`
are followed in order, and git is asked what those would pick up. This is a reading of
common commands, not a shell: loops over names, functions, scripts and aliases are not followed.
"""
import os
import re
import shlex
import subprocess
from dataclasses import dataclass, field

GIT_TIMEOUT_SECONDS = 5
MENTIONS_COMMIT = re.compile(r"\bgit\b.*\bcommit\b", re.S)
HEREDOC = re.compile(r"(?P<start>(?<!<)<<-?\s*\\?(['\"]?)(?P<end>\w+)\2[^\n]*\n).*?^\s*(?P=end)[ \t]*$", re.S | re.M)
JOINED_OUTPUTS = re.compile(r"\d*>&\d+")                # `2>&1`: its `&` separates nothing
REDIRECT = re.compile(r"(?:\d*|&)[<>]+(?P<target>.*)", re.S)
COMMENT_LINE = re.compile(r"(?m)^\s*#.*$")
VARIABLE = re.compile(r"\$(?:\{(\w+)\}|(\w+))")
ASSIGNMENT = re.compile(r"(\w+)=(.*)", re.S)
SEPARATOR_CHARACTERS = "();|&\n"
LEADING_WORDS = frozenset(("{", "!", "do", "then", "else", "if", "while", "until", "time", "command", "env", "exec", "nohup", "sudo"))
GIT_OPTIONS_WITH_VALUE = frozenset(("-C", "-c", "--git-dir", "--work-tree", "--namespace"))
COMMIT_OPTIONS_WITH_VALUE = frozenset(("--message", "--file", "--author", "--date", "--template", "--reuse-message",
                                       "--reedit-message", "--fixup", "--squash", "--cleanup", "--trailer"))
# `-qam text`: letters without a value, then one that takes the rest of the word or the next word
SHORT_OPTIONS = re.compile(r"-(?P<flags>[a-zA-Z]*?)(?:[mFCct](?P<value>.*))?", re.S)
WHOLE_REPO = ":/"


def committed_files(command, cwd):
    """Full paths of the files that the commits in `command` would write.

    Raises ValueError when the command cannot be split into words.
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
    committed: set = field(default_factory=set)
    outer_folders: list = field(default_factory=list)

    def follow(self, words):
        words = self._without_prefix(words)
        step = {"cd": self._change_folder, "git": self._git}.get(words[0]) if words else None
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
        return os.path.expanduser(VARIABLE.sub(value_of, word))

    def _change_folder(self, arguments):
        self.folder = os.path.join(self.folder, *arguments[:1] or ["~"])

    def _git(self, arguments):
        folder, words = self.folder, list(arguments)
        while words and words[0].startswith("-"):
            option = words.pop(0)
            value = words.pop(0) if option in GIT_OPTIONS_WITH_VALUE and words else None
            folder = os.path.join(folder, value) if option == "-C" and value else folder
        step = {"add": self._add, "commit": self._commit}.get(words[0]) if words else None
        if step:
            step(folder, words[1:])

    def _add(self, folder, arguments):
        names = [word for word in arguments if not word.startswith("-")]
        self.added |= _changed(folder, names or [WHOLE_REPO], "--modified", "--others", "--exclude-standard")
        self.added |= _not_written_yet(folder, names)

    def _commit(self, folder, arguments):
        takes_all, names = _commit_arguments(arguments)
        repo = _git_output(folder, "rev-parse", "--show-toplevel").strip()
        if not repo:
            return
        self.committed |= _staged(repo) | {path for path in self.added if path.startswith(repo + os.sep)}
        if takes_all or names:
            self.committed |= _changed(folder, names or [WHOLE_REPO], "--modified")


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
    """Whether the commit takes every tracked change (`-a`), and the files it names."""
    takes_all, names, words = False, [], list(arguments)
    while words:
        word = words.pop(0)
        if word == "--":
            return takes_all, names + words
        if not word.startswith("-"):
            names.append(word)
            continue
        short = SHORT_OPTIONS.fullmatch(word)
        takes_all |= word == "--all" or bool(short) and "a" in short.group("flags")
        if word in COMMIT_OPTIONS_WITH_VALUE or short and short.group("value") == "":
            del words[:1]
    return takes_all, names


def _staged(repo):
    return _paths(repo, _git_output(repo, "diff", "--cached", "--name-only", "--diff-filter=d", "-z"))


def _changed(folder, names, *kinds):
    """Files on disk that differ from the index and that `names` cover, as git itself reads the names."""
    listed = _paths(folder, _git_output(folder, "ls-files", "-z", *kinds, "--", *names))
    return set(filter(os.path.exists, listed))


def _not_written_yet(folder, names):
    """Named files that are not there, because an earlier part of the command writes them."""
    deleted = _paths(folder, _git_output(folder, "ls-files", "-z", "--deleted", "--", *names)) if names else set()
    missing = {path for path in _paths(folder, "\0".join(names)) if not os.path.exists(path)}
    return missing - deleted


def _paths(folder, zero_separated):
    return {os.path.realpath(os.path.join(folder, name)) for name in zero_separated.split("\0") if name}


def _git_output(folder, *arguments):
    """What git prints, or nothing when it fails, such as in a folder that is not a repo."""
    if not os.path.isdir(folder):
        return ""
    done = subprocess.run(["git", "-C", folder, *arguments], capture_output=True, text=True, errors="replace",
                          stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS)
    return done.stdout if done.returncode == 0 else ""
