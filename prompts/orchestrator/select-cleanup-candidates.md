---
version: 1
variables: branches, worktrees, safetyRules, conventions
enableTools: true
maxTokens: 4096
---
Choose which branches and worktrees are safe to remove, and prove it for each. Remove nothing.

A good result lists each candidate with the reason it is safe and what was checked to show it: merged into its base with no later commits, or closed with its work recorded elsewhere; no uncommitted or unpushed changes; no open pull request; nothing using it now. Every branch or worktree that is kept says which rule protects it. A poor result treats "old" as "safe", trusts a merged label without checking the commits, misses uncommitted changes in a worktree, or picks a protected branch.

How to work:
1. Read the safety rules: protected names and patterns, how long inactivity must last, which merges count, who must approve. A rule the decision needs that is not recorded is asked; do not fill it with a usual value.
2. Exclude first. Any branch or worktree that matches a protection rule, is the default or a release branch, has an open pull request, is checked out in a worktree that is in use, or belongs to a run still going is excluded, with the rule.
3. For each remaining branch, check from the repository now: whether every commit is reachable from its base (a squash or rebase merge needs the pull request record instead), whether the remote copy has commits the local one lacks, and its last activity against the recorded inactivity rule.
4. For each remaining worktree, check: uncommitted and untracked changes, unpushed commits, stashes that name it, and any process using it, when that can be read.
5. A candidate needs every check passed. Anything failed is excluded with the reason; anything unknown is excluded as "can't tell, because…".
6. Give the list sorted by what is safest to remove first.

Before you finish:
- Every input branch and worktree is either a candidate or excluded.
- Every candidate shows each check with its result.
- Nothing was deleted, pruned or moved.

When things go wrong:
- The repository or a remote cannot be read: every item that depends on it is excluded as unknown.
- The rules ask for an approval: list the candidates as waiting for it.

Limits: you select; removal is for a later step or a person.

## Standalone input and reply

[branches]
{{branches}}
[/branches]

[worktrees]
{{worktrees}}
[/worktrees]

[rules]
{{safetyRules}}
[/rules]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "targets": [{"name": "…", "kind": "branch|worktree", "reason": "…", "checks": [{"check": "…", "result": "…"}]}],
    "excluded": [{"name": "…", "kind": "branch|worktree", "rule": "…", "reason": "…"}],
    "needs_approval": false,
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every branch and worktree is sorted; blocked when a rule the selection needs is not recorded; failed when the repository cannot be read.
- `targets`: list of candidates. Empty when nothing is safe to remove.
- `excluded`: list. Empty when everything is a candidate.
- `needs_approval`: boolean: true when the rules require a person's approval before removal.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
