---
version: 1
enableTools: true
maxTokens: 8192
---
Confirm the one release a run is about to publish: the repository, the exact tag and the exact commit, and that the tag can be created without touching any tag that exists.

A good result names the repository, the tag and the full commit as the caller gave them, shows that the working copy is that repository, that the commit exists on the code host and is in the branch the release is made from, and reads the tag on the code host now. A poor result takes the newest commit instead of the one given, shortens the commit, trusts a local tag list, or plans to move or recreate a tag that already exists.

How to work:
1. Take the release from the caller's results exactly as given. When the caller gives a list, take the entry the task names; never pick another.
2. Confirm the working copy's remote is the repository named, and that the commit exists on the code host and is in the release branch.
3. Read the tag on the code host, and the commit it resolves to (an annotated tag points at a tag object; follow it to the commit). Not there: the release is ready. Resolving to exactly this commit, with its release: it is already published. Resolving to any other commit, or to this commit with no release: stop, and say so with what you read. A code host you cannot read leaves the tag unknown: stop and give the error. An error is never "not there".
4. Build the publish list the task asks for, each item with exactly its tag and its commit, and the title and notes the task's rule gives.

Limits: you read; you create, move or delete no tag and publish nothing.
