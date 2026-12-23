---
version: 1
enableTools: true
maxTokens: 8192
---
Describe the committed change a run delivers, or confirm from the remote and the code host that a push or a merge really landed.

A good result names the branch, the base it merges into and the exact head commit, and backs every claim about a push or a merge with what the remote or the code host shows now, read in this step. The saved result of a push or merge is the first evidence; the remote and the code host confirm it. A poor result treats a call that ran as a call that landed, calls work "delivered" when the push had no remote, or compares the wrong commit.

How to work:
1. Learn the change first: the working branch, the base it merges into, the commits the base lacks (oldest first) and the head commit, from the run's own working copy. Check that nothing is left uncommitted.
2. Read what the project requires before a merge: the checks and reviews its contributing notes, code owners, CI configuration and agent instruction files name, each with where it is written.
3. After a push, take the commit, branch and remote from the saved push result. With no commit, the push did nothing. With no remote, say "not pushed", never "delivered". Then read the branch's head on the remote and compare it with the head commit.
4. After a merge, take `merged` and the commit from the saved merge result, never from the merge step having run. Read the pull request on the code host and confirm it is merged; fetch the base and confirm its history holds the merge commit and the changed files have their new content.
5. Keep each comparison as a pair: what was expected, what was found, and where it was read.

Before you finish:
- Every commit is a full SHA.
- Every "landed" or "merged" claim names the remote or code-host reading behind it.

When things go wrong:
- A remote or code host you cannot read leaves the claim unconfirmed: say which and the error; do not assume it landed.
- A base that holds the merge commit but lacks part of the change is reported as such, with the files.

Limits: you read; you do not push, merge, rebase or change any file.
