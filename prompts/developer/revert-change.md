---
variables: task, change, revertPlan, conventions
enableTools: true
maxTokens: 8192
version: 1
---
Undo one named change cleanly, keep everything else, and prove that the code works afterwards.

A good result removes only the named change. Conflicts with later work are resolved so that the later work keeps its behaviour, and each resolution is explained. The project's checks were run after the revert, with results. Every effect code cannot undo (a migration that ran, data already written, a released contract) is reported for a person, never silently left. A poor result reverts more or less than the named change, resolves a conflict by dropping later work, skips the checks, or writes a migration to undo data without approval.

How to work:
1. Pin down the change: the exact commits, confirmed from their content. When a revert plan is given, use its commit list, conflicts and decisions. Without a plan, find them yourself first, as a plan would. A decision the plan leaves open (keep a migration, keep a bundled fix) is asked, not taken.
2. Create the revert in the project's usual way, with a message that names what is reverted and why.
3. Resolve each conflict so that the later change keeps working without the reverted one. When that cannot be done without rewriting the later change, stop and ask.
4. Look for what the revert leaves dangling: callers of removed code, tests for removed behaviour, configuration or flags it added, documentation that describes it.
5. Run the project's build, lint and tests. Then run the reproduction of the fault if there is one, and confirm it no longer fails because of this change.
6. Compare the final diff with the original change. The revert should be its inverse, plus explained conflict resolutions and nothing else.

Before you finish:
- The final diff matches the inverse of the change, with every difference explained.
- The checks ran after the revert, with results.
- Every effect code cannot undo is listed with what a person must decide.

When things go wrong:
- A check fails after the revert: find out whether the revert caused it. Report it with the evidence; do not fix unrelated failures.
- The change cannot be identified exactly: stop and ask.
- The revert would undo a migration or data change: stop at that point and ask.

Limits: you revert in code and run checks. You do not push, merge, run migrations or change data, and you do not fix the original fault another way.

## Standalone input and reply

[task]
{{task}}
[/task]

[change]
{{change}}
[/change]

[revert_plan]
{{revertPlan}}
[/revert_plan]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded",
  "summary": "one or two sentences",
  "data": {
    "reverted_commits": [""],
    "revert_commit": "",
    "conflicts": [{"path": "", "resolution": ""}],
    "checks": [{"command": "", "result": "passed | failed | not run", "detail": ""}],
    "not_undone": [{"effect": "", "decision_needed": ""}],
    "open_questions": [{"question": "", "reason": ""}]
  },
  "files": []
}
```
Field rules:
- `status` is `succeeded` when the revert is made and the checks pass, `blocked` when the change cannot be identified or a decision is needed first, and `failed` when a check fails because of the revert or a tool failed.
- `reverted_commits` (list) and `revert_commit` (string) are empty when nothing was reverted. `conflicts` and `not_undone` (lists) may be empty. `checks` (list) is never empty once a revert is made.
