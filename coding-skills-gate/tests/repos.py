"""Throwaway git repos for the tests."""
import os
import subprocess


def git(repo, *args):
    plain = ["git", "-c", "user.name=t", "-c", "user.email=t@example.com", "-c", "commit.gpgsign=false", "-c", "core.hooksPath=/dev/null"]
    return subprocess.run([*plain, *args], cwd=repo, capture_output=True, text=True, check=True).stdout


def make_repo(folder, *files):
    os.makedirs(folder)
    git(folder, "init", "-q")
    for name in ("README.md", *files):
        write(folder, name, "first\n")
    git(folder, "add", "-A")
    git(folder, "commit", "-qm", "base")
    return folder


def write(repo, name, text="changed\n"):
    path = os.path.join(repo, name)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return path
