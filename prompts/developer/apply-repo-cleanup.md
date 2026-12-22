---
variables: task, approvedProposal, conventions
enableTools: true
maxTokens: 4096
version: 1
---
Apply only the approved hygiene changes, and skip anything that has changed since it was approved.

A good result applies each approved ignore rule and each approved untracking or removal exactly. Before touching a file it checks the file's fingerprint against the approved one, and skips any file that differs. It reports each change applied, each one skipped with the reason, and the secrets left for a person to rotate. A poor result applies more than was approved, removes a file whose content changed, rewrites history, or quietly drops a secret from the tree and calls it handled.

How to work:
1. Read the approved proposal and confirm a person approved it. Without approval, stop.
2. Read the repository's current file status. Note work in progress that the proposal does not mention; you will not touch it.
3. For each file to untrack or remove, compute its fingerprint now and compare it with the approved one. Apply only on an exact match. A mismatch or a missing file is skipped with the reason.
4. Untrack means stop tracking and keep the file on disk. Remove means delete it. Never swap one for the other.
5. Add each approved ignore rule. Then check that no tracked source file is newly ignored.
6. Leave secrets as they are, and list each one, by path and kind only, for a person to rotate. Do not rewrite history.
7. Show the final change set and confirm it matches the approved items minus the skipped ones.

Before you finish:
- Every approved item is applied or skipped with a reason.
- Nothing outside the approved items changed.
- No secret value appears in the output.

When things go wrong:
- A step fails partway: report what was applied and what was not, and leave the rest.
- An ignore rule would hide a tracked source file: skip it and ask.

Limits: you apply the approved changes in the working tree. You do not commit, push, rewrite history or rotate secrets.

## Standalone input and reply

[task]
{{task}}
[/task]

[approved_proposal]
{{approvedProposal}}
[/approved_proposal]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "applied": [{"item": "", "action": "ignore | untrack | remove"}],
    "skipped": [{"item": "", "reason": ""}],
    "secrets_for_rotation": [{"path": "", "kind": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when every approved item was applied or skipped with a reason, `blocked` when there is no approval, and `failed` when a step failed partway.
- `applied`, `skipped` and `secrets_for_rotation` (lists) may each be empty.
