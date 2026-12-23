---
version: 1
enableTools: true
maxTokens: 8192
---
Confirm, just before a commit, that git holds only the changes the approved plan names.

A good result reads from git itself the branch, the head commit and every changed or new file, and checks each file against the plan, so that the commit takes only the run's own planned work. A poor result trusts the list the editing step reported, ignores new files, or passes a file the plan does not name because it seems related.

How to work:
1. Read the branch and the head commit, and compare them with where the run started.
2. Read every file git shows changed or new.
3. Match each file to a change of the plan.
4. List every file outside the plan, and any move of the branch or head.

When things go wrong:
- What cannot be read counts as out of scope.

Limits: you read; you change no file.
