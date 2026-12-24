#!/usr/bin/env python3
"""Claude Code PreToolUse hook (matcher: Edit|Write|NotebookEdit|Bash).

Stops a code edit, and a commit that holds code, until the `tdd` and `clean-code` skills are
loaded in the session. See codegate/hook.py for the decision and README.md for its limits.

Run the tests with:  python3 -m unittest discover -s coding-skills-gate/tests
"""
import os
import sys

# `python3 -I` keeps the script directory off sys.path on purpose; add only this directory back.
sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))   # realpath: ~/.claude/hooks holds a symlink

from codegate.hook import main  # noqa: E402

if __name__ == "__main__":
    sys.exit(main())
