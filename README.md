# Hooks

Agent hooks: shell commands an AI coding agent runs automatically on events.
One folder per hook. Each hook works with Claude Code and GitHub Copilot where possible.

| Hook | Event | What it does |
|---|---|---|
| `coding-skills-gate/` | PreToolUse (Edit, Write, NotebookEdit, Bash) in Claude Code | Stops a code edit, and a commit that holds code, until the `tdd` and `clean-code` skills are loaded in the session. Python 3, no dependencies. |
| `scan-push-pii/` | PreToolUse (Bash) in Claude Code; git `pre-push` in a terminal | Scans what a push would send. Secrets and protected files block with no bypass; personal data is confidence-scored (≥ 0.80 Claude redacts, below it asks you). Python 3, no dependencies. |

## `scan-push-pii`

Before a push reaches GitHub, the whole pushed tree and every outgoing commit are scanned for
secrets (API keys, private keys, credential URLs, bearer tokens, secret assignments) and for
protected files (transcripts, journals, memory, personal notes); any hit blocks the push, no
threshold, no allowlist. Lines the push adds are scanned for personal data (emails, phones, SSNs,
cards, your own names from a private file): at or above 0.80 confidence
Claude redacts, below it Claude asks you per item. Nothing raw is printed or logged.

```bash
sh scan-push-pii/install.sh
```

Details, the detector table and the private files it reads: [`scan-push-pii/README.md`](scan-push-pii/README.md).

## `coding-skills-gate`

No code before the coding skills are open. The hook reads the session's log to see what was really
loaded, never stops notes or docs, and lets the work through when it cannot check.

```bash
sh coding-skills-gate/install.sh
```

What it checks and what it cannot catch: [`coding-skills-gate/README.md`](coding-skills-gate/README.md).

## License

Copyright 2026 Nohemi Gonzalez Lopez. Licensed under the [Apache License, Version 2.0](LICENSE). Keep the [`NOTICE`](NOTICE) file when redistributing.
