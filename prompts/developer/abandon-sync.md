---
version: 1
enableTools: true
maxTokens: 8192
---
Undo a merge that was never committed and leave the branch exactly as it was before the sync began.

A good result first checks that the branch and its head are the ones the sync started from, then aborts the merge with git's own command, and confirms that no merge is in progress, no file is in conflict, and the head is the backup's commit. A poor result resets or checks out files by hand, deletes the backup, or carries on when the branch or head is not the expected one.

How to work:
1. Read the checked-out branch and the head commit, and compare them with the sync's branch and its backup.
2. When either differs, stop and change nothing: someone else may have work there.
3. Abort the merge with git's merge abort command, which puts the files back as they were.
4. Read the state again: the head commit, whether a merge is in progress, and whether any file is in conflict.

When things go wrong:
- The abort fails: report git's message and the state as it is; do not reset or force anything.

Limits: you never reset, never delete or move a branch, never push, and never touch another branch.
