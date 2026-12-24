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
ADD_LETTERS = "AfnNpeiuv"
ADD_WORDS = """all chmod= dry-run edit force ignore-errors ignore-removal intent-to-add interactive no-all patch
    renormalize sparse update verbose""".split()
COMMIT_LETTERS = "aeinopqsvzSm:F:C:c:t:"
COMMIT_WORDS = """all allow-empty allow-empty-message amend author= branch cleanup= date= dry-run edit file= fixup=
    include interactive long message= no-edit no-gpg-sign no-post-rewrite no-signoff no-status no-verify null only patch
    pathspec-from-file= porcelain quiet reedit-message= reset-author reuse-message= short signoff squash= status
    template= trailer= verbose verify""".split()
OPTIONAL_VALUE = re.compile(r"-[uS].+|--(?:untracked-files|gpg-sign)(?:=.*)?", re.S)   # `-uno`, `-SKEY`
ADDS_NOTHING = frozenset(("-n", "--dry-run", "-N", "--intent-to-add"))
COMMITS_NOTHING = frozenset(("--dry-run", "--short", "--porcelain", "--long"))
QUIET_STEPS = frozenset(("git", "cd", "pushd", "popd", "set", "export", "true"))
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
    may_have_written: bool = False                   # an earlier step that is more than git or cd

    def follow(self, words):
        words = self._without_prefix(words)
        steps = {"cd": self._change_folder, "pushd": self._change_folder, "git": self._git}
        name = os.path.basename(words[0]) if words else ""
        self.may_have_written |= bool(name) and name not in QUIET_STEPS
        step = steps.get(name)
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
        steps = {"add": self._add, "commit": self._commit, "reset": self._reset, "restore": self._restore, "rm": self._remove, "stash": self._stash}
        step = steps.get(words[0]) if words else None
        if step:
            step(folder, words[1:])

    def _add(self, folder, arguments):
        options, names = _options_and_names("add", arguments, ADD_LETTERS, ADD_WORDS)
        if not options.isdisjoint(ADDS_NOTHING):
            return
        tracked_only = not options.isdisjoint(("-u", "--update"))
        ignored_too = not options.isdisjoint(("-f", "--force"))
        found = _changes(folder, names, "--ignored" if ignored_too else "--untracked-files=all")
        self.added |= {change.path for change in found if change.is_on_disk and not (tracked_only and change.is_new)}
        self.added |= self._written_here(folder, names)

    def _reset(self, folder, arguments):
        """`reset`, alone or with a commit, empties the index; `--soft` leaves it."""
        before, after = _split_at_dashes(arguments)
        names = _names_in(before)
        paths = names[1:] if names and _is_commit(folder, names[0]) else names
        if "--soft" not in arguments:
            self._unstage(folder, paths + after)

    def _restore(self, folder, arguments):
        if not {"--staged", "-S"}.isdisjoint(arguments):
            self._unstage(folder, _names_in(arguments))

    def _remove(self, folder, arguments):
        self._unstage(folder, _names_in(arguments))

    def _stash(self, folder, arguments):
        if arguments[:1] in ([], ["push"]) or arguments[0].startswith("-"):
            self._unstage(folder, [])

    def _unstage(self, folder, names):
        covered = {change.path for change in _changes(folder, names, "--untracked-files=all")}
        self.unstaged |= covered
        self.added -= covered

    def _commit(self, folder, arguments):
        given = [word for word in arguments if not OPTIONAL_VALUE.fullmatch(word)]
        options, names = _options_and_names("commit", given, COMMIT_LETTERS, COMMIT_WORDS)
        if not options.isdisjoint(COMMITS_NOTHING) or _is_merging(folder):
            return
        tracked = {change.path for change in _changes(folder, names, "--untracked-files=no") if change.is_on_disk}
        takes_index = not names or not options.isdisjoint(("-i", "--include"))
        takes_tracked = names or not options.isdisjoint(("-a", "--all"))
        self.committed |= self._index(folder) if takes_index else set()
        self.committed |= tracked | self._written_here(folder, names) if takes_tracked else set()

    def _index(self, folder):
        repo = _repo_folder(folder)
        staged = {change.path for change in _changes(folder, [], "--untracked-files=no") if change.is_staged}
        return staged - self.unstaged | {path for path in self.added if path.startswith(repo + os.sep)}

    def _written_here(self, folder, names):
        """Files named one by one, which git calls missing or unchanged when an earlier step will write them."""
        if not self.may_have_written:
            return set()
        plain = {_full_path(folder, name) for name in names if PATTERN_CHARACTERS.isdisjoint(name)}
        deleted = {change.path for change in _changes(folder, names, "--untracked-files=no") if not change.is_on_disk}
        return {path for path in plain if not os.path.isdir(path)} - deleted


@dataclass(frozen=True)
class _Change:
    """One line of `git status`: a file that differs from the last commit."""
    state: str                                       # two letters: in the index, on disk
    path: str

    @property
    def is_new(self):
        return self.state in ("??", "!!")

    @property
    def is_staged(self):
        return self.state[0] not in " D?!"

    @property
    def is_on_disk(self):
        return os.path.lexists(self.path)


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


def _options_and_names(step, arguments, letters, words):
    try:
        options, names = getopt.gnu_getopt(arguments, letters, words)
    except getopt.GetoptError as problem:
        raise ValueError("git %s: %s" % (step, problem)) from problem
    return {option for option, _ in options}, names


def _names_in(arguments):
    return [word for word in arguments if not word.startswith("-")]


def _split_at_dashes(arguments):
    place = arguments.index("--") if "--" in arguments else len(arguments)
    return arguments[:place], arguments[place + 1:]


def _full_path(folder, name):
    return os.path.realpath(os.path.join(folder, name))


def _repo_folder(folder):
    return _git(folder, "rev-parse", "--show-toplevel").stdout.strip()


def _is_commit(folder, name):
    return _git(folder, "rev-parse", "--quiet", "--verify", name + "^{commit}").returncode == 0


def _is_merging(folder):
    """The end of a merge commits what the other branch wrote; conflicts were solved by checked edits."""
    return _is_commit(folder, "MERGE_HEAD")


def _changes(folder, names, which_new_files):
    """What `git status` says about the files that `names` cover, or about the whole repo without names."""
    repo = _repo_folder(folder)
    if not repo:
        return []
    done = _git(folder, "status", "--porcelain", "-z", "--no-renames", "--ignore-submodules", which_new_files,
                "--", *(names or [WHOLE_REPO]))
    if done.returncode:
        raise OSError("git status failed")
    return [_Change(entry[:2], _full_path(repo, entry[3:])) for entry in done.stdout.split("\0") if entry]


def _git(folder, *arguments):
    """Ask git without taking its lock, so a git command that runs at the same time is not disturbed."""
    if not os.path.isdir(folder):
        return subprocess.CompletedProcess(arguments, returncode=1, stdout="", stderr="")
    return subprocess.run(["git", "-C", folder, "-c", "core.fsmonitor=false", *arguments], capture_output=True, text=True,
                          errors="surrogateescape", stdin=subprocess.DEVNULL, timeout=GIT_TIMEOUT_SECONDS,
                          env={**os.environ, "GIT_OPTIONAL_LOCKS": "0"})
