"""Which files the check guards: code inside a git repo, outside temp and scratch folders."""
import os

# HTML, CSS and configuration are left out: most of them here are pages, notes and data.
CODE_ENDINGS = frozenset("""
    .astro .awk .bash .bat .bats .c .cc .cjs .clj .cmd .cpp .cs .cshtml .cts .cxx .dart .ex .exs .fs .go .gradle
    .groovy .h .hh .hpp .hs .hxx .ipynb .java .jl .js .jsx .kt .kts .lua .m .mjs .mm .mts .php .pl .ps1 .psm1 .py
    .pyi .r .razor .rb .rs .scala .sh .sql .svelte .swift .ts .tsx .vb .vue .zig .zsh
""".split())
SCRATCH_NAMES = frozenset(("tmp", "temp", "scratch", "scratchpad"))
SCRIPT_START = "#!"


def is_guarded(path, temp_folders, new_text=""):
    """`new_text` is what is about to be written; a script without an ending is known by its first line."""
    path = os.path.realpath(path)
    repo = repo_of(path)
    return bool(repo) and not _is_scratch(path, repo, temp_folders) and _is_code(path, new_text)


def repo_of(path):
    """The nearest folder above `path` that holds `.git`: a folder in a clone, a file in a worktree."""
    folder = os.path.dirname(path)
    while not os.path.exists(os.path.join(folder, ".git")):
        parent = os.path.dirname(folder)
        if parent == folder:
            return None
        folder = parent
    return folder


def _is_scratch(path, repo, temp_folders):
    top_folder = os.path.relpath(path, repo).split(os.sep)[0]
    in_temp = any(path.startswith(os.path.realpath(folder) + os.sep) for folder in temp_folders)
    return in_temp or top_folder in SCRATCH_NAMES


def _is_code(path, new_text):
    ending = os.path.splitext(path)[1].lower()
    if ending:
        return ending in CODE_ENDINGS
    return (new_text or _first_characters(path)).startswith(SCRIPT_START)


def _first_characters(path):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(len(SCRIPT_START))
    except OSError:                                  # a new file, or a folder
        return ""
