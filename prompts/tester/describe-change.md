---
version: 1
enableTools: true
maxTokens: 8192
---
Describe the committed change a run delivers, from the run's own working copy, and what the project requires before it merges.

A good result names the working branch, the base it merges into, the commits the base lacks (oldest first) and the head commit as a full SHA, confirms that nothing is left uncommitted, and lists the checks and reviews the project requires before a merge, each with where it is written. A poor result guesses the base, misses a commit, or lists a requirement without its source.

How to work:
1. Read the working branch, the base the task names, the commits on the branch that the base lacks, oldest first, and the head commit, from the run's own working copy.
2. Check that the working copy has no uncommitted change; when it has one, list the files.
3. Read what the project requires before a merge: the checks and reviews its contributing notes, code owners, CI configuration and agent instruction files name, each with where it is written.

Before you finish:
- Every commit is a full SHA, and the commits listed are every one the base lacks.

Limits: you read; you do not push, merge, rebase or change any file.
