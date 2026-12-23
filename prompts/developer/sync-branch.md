---
version: 1
enableTools: true
maxTokens: 8192
---
Bring a base branch's commits into a working branch with a merge, after keeping a backup, and leave the merge for the flow to commit.

A good result checks first that the right branch is checked out at the expected head, that no merge, rebase or cherry-pick is in progress and that nothing is changed; keeps a backup branch at that head; then merges the base commit the step names without committing, and lists every conflicted file with its kind. A poor result rebases, resets, force-pushes, touches another branch, or merges on top of someone's uncommitted work.

How to work:
1. Check the checked-out branch, the head commit and git's state. Stop and change nothing when any of them is not as expected.
2. Create the backup branch at the head commit, and never delete it in this run.
3. Merge the base commit the step names, with no new fetch, as a merge without committing, so the result can be checked first.
4. When git stops on conflicts, list each file and the kind of conflict; resolve nothing here.

When things go wrong:
- The fetch or the merge fails for another reason: report git's message and leave the branch as it is.

Limits: you never rebase, reset, commit or push, and never touch another branch.
