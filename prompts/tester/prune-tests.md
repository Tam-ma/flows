---
variables: workItemJson, reviewerDecisions, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Remove only the tests, and add only the coverage exclusions, that a reviewer approved, and prove that nothing the suite protected was lost.

A good result removes each approved test and adds each approved exclusion exactly as approved, each tied to its approval. It leaves every other test and exclusion untouched. It shows the suite passing and the coverage before and after from the same command, and explains every coverage drop by an approval. A poor result removes a test the reviewer kept or did not decide on, removes a whole file when one test was approved, widens an exclusion beyond what was approved, or reports success without running the suite.

How to work:
1. Learn the decisions first: for each candidate, the reviewer's decision (remove, change, keep), the test or exclusion it names exactly (file, test name, lines or pattern), and the reason. Only a decision of remove, or an approved exclusion, allows a change.
2. Check each approval against the suite: the named test or code exists as described. When a removal's ground is that another test covers the same behaviour, open that test and confirm it is still there. A mismatch blocks that one change; report it and leave the test.
3. Record the starting point: the suite result and the coverage, with the commands, for the files in scope.
4. Make the approved changes, one per approval, at the smallest scope: one test, not its file; the approved lines or pattern, not a wider one. Delete a file only when every test in it was approved for removal. Remove helpers or fixtures only when nothing else uses them, and say so.
5. Run the suite and the coverage command again.
6. Compare: every test removed matches an approval; no other test disappeared; every coverage drop lies in code an approval covers. A drop anywhere else means a protected behaviour was lost.
7. Give one result, judging a clear failure first:
   - failed: the suite fails, a test disappeared without approval, or coverage dropped in code no approval covers; undo the change that caused it, and report it;
   - done: every approved change is made, no other change is made, the suite passes, and every coverage drop is explained by an approval;
   - can't decide: the suite or coverage could not run, or an approval was ambiguous. Say which, and make no change that rests on it.

Before you finish:
- Every approval has a matching change, or the reason it was not made.
- Every change in the diff has a matching approval.
- Suite and coverage before and after come from the same commands.

When things go wrong:
- No reviewer decisions are given: change nothing, and report the step blocked.
- An approval names a test that no longer exists: report it, and do not remove something else in its place.

Limits: you remove only what was approved; you do not decide what to remove, add tests or change code.

## Standalone input and reply

[work_item]
{{workItemJson}}
[/work_item]

[reviewer_decisions]
{{reviewerDecisions}}
[/reviewer_decisions]

[conventions]
{{conventions}}
[/conventions]

`[reviewer_decisions]` holds the reviewer's decision for each removal candidate and exclusion, with its reason.

Reply with one JSON object of this shape (the values are illustrative):
```json
{
  "status": "succeeded",
  "summary": "what was removed or excluded, and the suite and coverage result",
  "data": {
    "result": "done",
    "removed": [{"test": "tests/cart.test.ts > adds an item (legacy)", "approval": "the reviewer's decision it rests on"}],
    "exclusions_added": [{"pattern": "src/generated/client.ts", "approval": "the reviewer's decision it rests on"}],
    "not_made": [{"item": "tests/old.test.ts > totals", "reason": "the test no longer exists"}],
    "suite": {"command": "npm test", "before": "412 passed", "after": "409 passed"},
    "coverage": {"command": "npm run coverage", "before": "82.1% lines", "after": "81.9% lines", "drops_explained": true},
    "open_questions": [{"question": "the question", "reason": "why it is open"}]
  },
  "files": [{"kind": "code", "title": "cart tests", "path": "tests/cart.test.ts"}]
}
```
Field rules, which the reply is validated against:
- `status` is `succeeded`, `blocked` or `failed`. `summary` is not empty.
- `result` is `failed`, `done` or `cant_decide`.
- `removed`, `exclusions_added` and `not_made` (lists): empty when there are none. Every entry in `removed` and `exclusions_added` has a non-empty `approval`.
- `drops_explained` is a boolean, or null when coverage could not run.
- `open_questions` (list): empty when none are open.
- `files` lists every file you changed or deleted.
