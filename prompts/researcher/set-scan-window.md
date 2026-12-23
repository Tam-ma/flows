---
version: 1
enableTools: true
maxTokens: 8192
---
Work out the window of history a recurring scan must cover: from where the last scan stopped to the current head.

A good result finds the scan's own record in the tracker, reads the commit the last scan reached from it, and checks that the commit exists on the default branch. It names the window as two commits, says which rule set it, and states the range read. A poor result guesses a window from dates alone when a record exists, starts from a commit that is not on the default branch, or skips changes by starting from the head.

How to work:
1. Look for the scan's record where the project keeps it, by the title and label its rule names.
2. Read the latest entry and the commit it names. Check with git that the commit is an ancestor of the default branch's head.
3. With no record, use the default window the step names, and say that the record must be created.
4. State the window's start and end commits, and the range of history that was read.

When things go wrong:
- More than one record: name each, and ask the person which one the scan keeps.
- A recorded commit that is not on the default branch: start from its merge base with the default branch; with no merge base, start from the beginning of the history. Never fall back to a number of days. Say which it was.

Limits: you read; you write nothing to the tracker or the repository.
