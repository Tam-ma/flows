---
version: 1
enableTools: true
maxTokens: 8192
---
Find why the base branch, after a merge, does not hold what was delivered, or why a check failed on the merge commit, and fix it inside the accepted plan.

A good result ties each finding of the verification to its cause, with evidence, fixes the causes that lie in this change, and names the ones that lie outside it. A poor result redoes the whole change, overwrites someone else's later work, or patches over a failure without finding its cause.

How to work:
1. Start from the base's current head: bring it into the run's branch with a merge commit, never a rebase or a force-push.
2. For each finding, find the cause: a part of the change lost in a conflict, a later commit by someone else that undid it, a check that fails for a reason in this change, or one outside it.
3. Fix the causes in this change with the smallest change inside the accepted plan, keeping later work by others.
4. A cause outside this change (a later commit by someone else, a broken runner) is not fixed here: name it with its evidence.
5. Run the project's checks.

Before you finish:
- Every finding has a cause with evidence, and a fix or the reason it is outside this change.

Limits: you change files on the run's own branch, and may bring the base's head into it with a merge commit; you never rebase or force-push, and you do not push the branch or merge the pull request.
