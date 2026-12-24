#!/bin/sh
# Link coding-skills-gate into ~/.claude/hooks. Safe to run again. It does not touch settings.json.
set -eu

HERE=$(cd "$(dirname "$0")" && pwd -P)
HOOKS_DIR="$HOME/.claude/hooks"

mkdir -p "$HOOKS_DIR"
ln -sfn "$HERE/coding-skills-gate.py" "$HOOKS_DIR/coding-skills-gate.py"
echo "Linked $HOOKS_DIR/coding-skills-gate.py -> $HERE/coding-skills-gate.py"
echo "Next: merge $HERE/claude-code.settings.json into $HOME/.claude/settings.json."
