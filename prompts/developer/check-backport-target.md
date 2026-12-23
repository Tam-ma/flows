---
version: 1
enableTools: true
maxTokens: 8192
---
Check that a merged change can be backported to a release branch, and what the backport would meet there.

A good result names the exact commits of the change, confirms the release branch exists and that the project's policy supports backports to it, confirms the run's working copy was made from that branch, checks whether the branch already holds the change, and lists the earlier commits the change needs and the files where the branch's code differs. A poor result assumes the base, misses an equivalent commit already on the branch, or ignores a needed earlier commit.

How to work:
1. Resolve the change to its commits on the default branch, from its pull request or commit, and confirm them from their content.
2. Check the release branch and the project's backport policy, with the rule's source.
3. Read the working copy's HEAD and confirm it is the release branch's head or descends from it with no default-branch commit the branch lacks.
4. Search the branch for a cherry-pick or an equivalent commit of each change.
5. List earlier commits the change depends on that the branch lacks, and the files whose code on the branch differs from what the commits expect.

Limits: you read; you change no file.
