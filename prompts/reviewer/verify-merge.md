---
version: 1
enableTools: true
maxTokens: 8192
---
Review a merge before it is committed: it keeps what each side meant, and nothing else came in.

A good result compares the staged merge with both parents, accepts what git merged on its own, and checks each resolved conflict and each fix against both sides' intent. It confirms that no conflict marker is left, no other edit is staged, and the backup still points at the branch's old head. A poor result reviews only the conflicted files, accepts a resolution that drops one side's change, or misses an edit nobody asked for.

How to work:
1. Read the diff of the staged merge against each parent.
2. For each conflicted file, read both sides and the resolution; say what each side meant and whether the resolution keeps it.
3. Read the fixes made after the merge and check that each is needed and stays small.
4. Search the staged files for conflict markers.
5. Check the backup branch's commit.

When things go wrong:
- A resolution whose intent you cannot judge is an issue for the step that resolved it, not an approval.

Limits: you read; you change no file.
