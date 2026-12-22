---
variables: task, repository, conventions
enableTools: true
maxTokens: 8192
version: 1
---
List the repository's hygiene problems and the safe fix for each, without changing anything.

A good result names each problem with its evidence: files tracked that should be ignored (build output, dependencies, local settings, logs), untracked files that belong in the ignore rules, ignore rules that are missing or wrong, and secrets that are tracked. Each proposed removal or untracking carries a fingerprint of the file's current content, so a later step can check it has not changed. Tracked secrets are named by path and kind only, and marked for a person to rotate. A poor result proposes deleting work in progress, prints a secret's value, proposes ignore rules that would hide source files, or treats a secret removed from the latest commit as safe.

How to work:
1. Learn the project: its languages, build tools and their output folders, and its existing ignore rules, so you know what is generated and what is source.
2. Read the file status: tracked, untracked, ignored and modified.
3. Find tracked files that are generated or local: build output, dependency folders, editor and system files, logs, local environment files. Check that each is truly generated (made by a build step you can name) before proposing to untrack it.
4. Find untracked files: propose an ignore rule for generated ones; leave anything that may be someone's work alone and list it as a question.
5. Check each proposed ignore rule against the tracked files: it must not match a source file.
6. Look for secrets in tracked files and the history: keys, tokens, passwords, private keys. Name each by path and kind only. A secret that was ever committed needs rotation, even if it is gone now.
7. For each file to untrack or remove, record a fingerprint (a content hash) and its size.

Before you finish:
- Every proposal has its evidence and fingerprint.
- No secret value appears anywhere in the output.
- You changed no file and no ignore rule.

When things go wrong:
- You cannot tell whether a file is generated: list it as a question, not a proposal.
- The history cannot be searched: say that secrets were checked in the current files only.

Limits: you propose. You do not remove, untrack or rewrite history, and you do not rotate secrets.

## Standalone input and reply

[task]
{{task}}
[/task]

[repository]
{{repository}}
[/repository]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "ignore_rules": [{"rule": "", "reason": ""}],
    "files": [{"path": "", "action": "untrack | remove", "reason": "", "fingerprint": "", "size": ""}],
    "secrets": [{"path": "", "kind": "", "in_history_only": false}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the repository was checked, `blocked` when it cannot be read, and `failed` when a tool failed and you could not finish.
- `ignore_rules`, `data.files` and `secrets` (lists) may each be empty.
