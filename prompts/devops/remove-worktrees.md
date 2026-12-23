---
version: 1
enableTools: true
maxTokens: 8192
---
Remove the finished git worktrees a person approved, and nothing else.

A good result checks each approved worktree again just before removing it: no change in it, and its branch still at the approved tip. It removes it with git's own command without force, which refuses a worktree with changes, and says for each one whether it was removed or why it was skipped. A poor result forces removal, prunes other worktrees, deletes branches, or removes a worktree that changed since the approval.

How to work:
1. For each approved worktree, read its status and its branch's tip, and compare with the plan.
2. Skip any that fails a check, and say why.
3. Remove each that passes with git's worktree remove command, without force.
4. List the worktrees again and confirm which are gone.

When things go wrong:
- Git refuses a removal: keep its message and leave the worktree as it is.

Limits: you never force, never prune, never delete a branch, and touch only the approved worktrees.
