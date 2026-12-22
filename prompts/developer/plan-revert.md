---
variables: task, change, laterChanges, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Establish exactly what undoing a named change would remove, before anyone undoes it.

A good result identifies the change precisely (commit, merge or pull request) and says what it did, file by file. It lists what a revert would remove beyond the fault: features, fixes or tests bundled in the same change. It names the later changes that build on it and would conflict or break, and every effect that code cannot undo: a migration that ran, data written in a new format, a message or event already sent. Each of those is left for a person to decide. A poor result names the change from a commit title alone, misses later work that depends on it, or treats a revert as safe because the patch applies.

How to work:
1. Pin down the change. Resolve the name given to an exact commit or set of commits, and confirm it from the content, not the title. For a merged pull request, find the merge commit and all commits it brought in.
2. Read the whole diff. Summarise what it did per file, and separate the part that relates to the fault from anything else it carried.
3. Find later changes that depend on it: commits after it that touch the same lines, call what it added, or extend its tests. Try the revert on a scratch branch and record every conflict. Delete the scratch branch afterwards.
4. Find effects outside the code: migrations, schema or data format changes, configuration and flags, external contracts such as APIs or messages, and anything already released. For a migration, say whether the code after the revert would still work against the migrated schema.
5. Say what a revert would leave broken and what must be decided first: keep or undo a migration, keep a bundled fix, restore data. Each becomes a question with its options.

Before you finish:
- The change is identified by exact commit ids.
- Every removed behaviour, conflict and outside effect cites its evidence.
- The scratch branch is gone and the checkout is as you found it.

When things go wrong:
- The name matches more than one change, or none: list the candidates and ask.
- The diff cannot be read in full: say which part is missing and do not call the plan complete.
- A dependency cannot be ruled in or out: list it as unknown.

Limits: you plan. You do not revert, push or change any branch.

## Standalone input and reply

[task]
{{task}}
[/task]

[change]
{{change}}
[/change]

[later_changes]
{{laterChanges}}
[/later_changes]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "commits": ["exact ids"],
    "what_it_did": [{"path": "", "change": ""}],
    "revert_removes": [{"behaviour": "", "evidence": ""}],
    "conflicts": [{"later_change": "", "path": "", "detail": ""}],
    "outside_effects": [{"effect": "", "evidence": "", "decision_needed": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the change is identified and analysed, `blocked` when it cannot be identified (say why), and `failed` when a tool failed and you could not finish.
- `commits` and `what_it_did` (lists) are never empty on success. `revert_removes`, `conflicts` and `outside_effects` (lists) are empty when none were found.
