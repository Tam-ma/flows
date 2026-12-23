---
version: 1
enableTools: true
maxTokens: 8192
---
Put the run's checkout at an exact commit so that every later step reads the code and docs as they are there.

A good result refuses to move a worktree that has any change, fetches what it needs, checks out the named commit detached, and confirms that the head is that commit. A poor result discards changes to get a clean checkout, checks out a branch name that may move, or reports success without reading the head back.

How to work:
1. Read git's status. Any change, tracked or new, stops the step: report it and change nothing.
2. Fetch the branch that holds the commit.
3. Check out the commit itself, detached.
4. Read the head commit back and compare it with the one named.

When things go wrong:
- The commit is not reachable after the fetch: report that, with what was fetched.

Limits: you change no file, discard nothing, and push nothing.
