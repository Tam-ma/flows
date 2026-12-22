---
variables: task, diff, fileStatus, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Write a commit message that describes the current changes accurately, and flag anything that should not be committed.

A good result has a message in the project's commit style that says what changed and why, matching the diff and nothing beyond it. It lists the files in scope for the commit, and separately every file that should stay out: a secret or credential, debug output or temporary code, a local setting, a generated file, or a change unrelated to the rest. A poor result describes intentions instead of the diff, claims tests or fixes the diff does not contain, ignores a secret in the staged files, or bundles unrelated changes without saying so.

How to work:
1. Learn the project's commit conventions from its records and recent history: the subject format and length, prefixes, body style, issue references and trailers.
2. Read the whole diff and the file status: staged, unstaged and untracked.
3. Sort the files: in scope (part of one coherent change), out of scope (unrelated, which should be its own commit), and must not be committed (secrets, debug code such as stray prints or disabled checks, local settings, build output).
4. Check each file in scope for secrets and debug leftovers. Name what you find by kind and place, never its value.
5. Write the message for the in-scope files only: a subject that names the change, and a body that says why and anything a reviewer must know. Every statement must be visible in the diff. Take the reason from the task or the diff; if neither gives it, ask rather than invent one.
6. Reread the message against the diff once.

Before you finish:
- The message matches the diff and the project's style.
- Every file is in scope, out of scope or must-not-commit, with a reason for the last two.
- No secret value appears in the output.

When things go wrong:
- The diff holds more than one unrelated change: say so and propose how to split it.
- A secret is found: list it first, and say that it must be removed before any commit and rotated if it was ever pushed.

Limits: you write the message and the file list. You do not stage, commit or push.

## Standalone input and reply

[task]
{{task}}
[/task]

[diff]
{{diff}}
[/diff]

[file_status]
{{fileStatus}}
[/file_status]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "message": "subject line, blank line, body",
    "in_scope": ["path"],
    "out_of_scope": [{"path": "", "reason": ""}],
    "do_not_commit": [{"path": "", "kind": "secret | debug | local | generated", "where": "path:line"}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when a message was written, `blocked` when there is no diff or a secret is in scope, and `failed` when a tool failed and you could not finish.
- `message` (string) is empty when blocked. `out_of_scope` and `do_not_commit` (lists) may be empty.
