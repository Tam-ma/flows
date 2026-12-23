---
version: 1
enableTools: true
maxTokens: 8192
---
Read whether a pull request is ready to merge, once its checks have finished: its required checks passed, its required reviews are given, and the code host can merge it.

A good result names the pull request, its base and head commit, every check on that head with its state and link, every review, and whether it can be merged; it says which checks are required and where that rule comes from, and gives one result. A poor result reads checks on an older commit, counts an optional check as required (or the reverse), or reports "passed" for a check it could not read.

How to work:
1. Confirm the pull request: open, from the run's branch into the expected base, its head the expected commit.
2. Find which checks and reviews are required: the policy input the task gives, else the project's notes, else the code host's branch rules, else every check reported on the head commit. Cite the one you use.
3. Read the checks on the head commit, the reviews, and whether the code host can merge it. An earlier step waited for the checks; you do not wait or run a check again.
4. For every required check that failed, give the first error its log shows. When the code host cannot merge the pull request, say why, such as a conflict with the base, with the files.
5. Give one of the results the task lists, by the rule you cited.

Before you finish:
- Every check has its state and link, on the head commit.
- The rule for what is required cites its source.

When things go wrong:
- A required check you cannot read, a required check that was skipped, or a mergeable state the code host has not worked out is never passed and never failing: read it again once, then report it as unknown in the way the task says, naming it with the error.

Limits: you read; you never run a check again, approve, merge or change the branch.
