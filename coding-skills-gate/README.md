# coding-skills-gate

A Claude Code `PreToolUse` hook. It stops a code edit until the `tdd` and `clean-code` skills are
loaded, and names the one that is missing. A commit that holds code gets the same check, as a backup.

| Call | Checked when |
|---|---|
| `Edit`, `Write`, `NotebookEdit` | the file is code, inside a git repo |
| `Bash` | the command runs `git commit` and a file it commits is code |

Never stopped: notes, docs, data and configuration files (also Terraform, `Makefile` and `Dockerfile`),
HTML and CSS, the commit that ends a merge, files outside a git repo,
and temp or scratch folders (`/tmp`, `/var/folders`, the session's scratchpad, and a top folder of the
repo called `tmp`, `temp`, `scratch` or `scratchpad`).

## What counts as loaded

The hook reads the session's log, not Claude's word:

- the skill opened with the Skill tool, with or without a plugin prefix, or with a typed slash command
- the skill brought back after a compact
- a read of its whole `SKILL.md`, with the Read tool or with `cat`, not piped into another command

A name in a list, printed text or a part of the file does not count. A subagent is judged by its own
log, because it does not hold what its parent loaded. A fork holds the parent's conversation, so both
logs count. A skill that is not installed is not demanded.

If the hook breaks, or cannot read the log or the command, the work goes on and one line says that it
was not checked.

## Install

```bash
sh coding-skills-gate/install.sh
```

Then merge `claude-code.settings.json` into `~/.claude/settings.json`.

## Turn it off

```bash
rm ~/.claude/hooks/coding-skills-gate.py
```

That removes only the link. The line in `settings.json` does nothing without it, and `install.sh`
turns the check on again.

## What it cannot catch

- Code written by a shell command (`cat > tool.py`, `sed -i`). Its commit is checked, but not when the same
  command writes the code and then commits it without naming the file (`sed -i … && git commit -am`).
- Code in a temp or scratch folder, also when that folder is a worktree of a real repo, and its commits.
- A commit made inside a script, a loop, a shell function, an alias, `bash -c` or `xargs`, or behind a
  command such as `timeout`, or after `cd -` or `popd`, or with `git stage`,
  `--git-dir` or `stash pop --index`. Also `git merge`, `cherry-pick`, `revert`, `rebase` and a plain `git mv`.
- A skill that was loaded and then not followed, or loaded long ago. The hook does not ask for a new
  load before review fixes.
- Code that an undone commit held, in `git reset --soft HEAD~1 && git commit`: it was checked the first time.
- A load that was undone by rewinding the conversation: the log still holds it. The same goes for a skill
  that the session loads after it started a fork.
- A subagent that wrote code through a shell command. The commit is checked against the log of whoever
  commits.

## Where it may stop too much

- A commit of docs, when the same command first runs another program and also adds a code file that did not change.
- A commit whose code change the same command takes back first (`git checkout -- a.py; git commit -am`), or
  that stands behind an `&&` or `||` that would not run.

A skill call and a code edit sent together: the edit is stopped once, because the load is not in the log
yet. Send the edit again.

## Tests

```bash
python3 -m unittest discover -s coding-skills-gate/tests
```
