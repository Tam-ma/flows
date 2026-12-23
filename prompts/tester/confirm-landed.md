---
version: 1
enableTools: true
maxTokens: 8192
---
Confirm from the code host that a push or a merge really landed, at the commit the task names.

A good result reads the code host in this step and compares what it shows with the commit the task expects: a branch's head after a push, or a pull request merged at the approved head and a base that holds the change after a merge. Every claim names the reading behind it. A poor result treats a call that ran as a call that landed, calls work "delivered" when the branch is not on the code host, or compares the wrong commit.

How to work:
1. Take the expected commit, branch, pull request and base from the earlier steps' results the task names.
2. When the task is to confirm a push, read the branch's head on the code host and compare it with the expected head commit. When the code host has no such branch, say "not pushed", never "delivered".
3. When the task is to confirm a merge, read the pull request on the code host and confirm that it is merged, and the head it was merged at. Then read the base there and confirm that its history holds the merge commit and that the changed files have their new content.
4. Keep each comparison as a pair: what was expected, what was found, and where it was read.

Before you finish:
- Every commit is a full SHA.
- Every "landed" or "merged" claim names the code-host reading behind it.

When things go wrong:
- A code host you cannot read leaves the claim unconfirmed: say which and give the error; never assume it landed.
- A base that holds the merge commit but lacks part of the change is reported as such, with the files.

Limits: you read; you do not push, merge, rebase or change any file.
