---
version: 1
variables: content, approval, refs, conventions
enableTools: true
maxTokens: 4096
---
Remove leaked content from every commit of a repository after approval, keep a backup that restores the old history, and say who must clone again.

A good result shows the backup was taken and checked before any rewrite, lists every rewritten branch and tag with its old and new commit, shows a search of all history that no longer finds the content, and names who has copies of the old history: forks, open change requests, clones, caches. It says plainly that a leaked secret must still be revoked, because the rewrite does not take it back. A poor result rewrites one branch, searches only the latest commit, forgets tags, force-pushes without approval, or treats the rewrite as the fix for a leaked credential.

How to work:
1. Learn the repository first: every branch and tag, protected refs, open change requests that reference the affected commits, and forks the host shows.
2. Confirm the approval names this repository, the content to remove, and the refs that may be rewritten and force-pushed. A missing approval blocks the step.
3. Find the content: search every commit reachable from every ref for the file paths and for the content itself, not only by name. List every affected commit and ref.
4. Take a full backup of the repository, every ref included, outside the repository. Check it: clone from the backup into a scratch place and confirm its refs and commits match the original. An unchecked backup blocks the rewrite.
5. When an affected ref is not on the approved list, stop before rewriting anything and ask for it to be approved. Otherwise rewrite every affected ref to remove the content, with the project's history-rewriting method. Keep commit messages, authors and dates.
6. Search the rewritten history again, the same way as in step 3. Any hit stops the step before pushing.
7. Push the rewritten refs, only those the approval lists. Read them back from the host: each ref's commit must match the rewrite.
8. List who must clone again or rebase: every fork, every open change request on an affected ref, and every person or system with a clone (from the records). Note that the host may keep old commits reachable by their identifier until its own cleanup; say whether the host offers one.

Before you finish:
- The search after the rewrite covers every ref and finds nothing.
- The backup's location is named, and its check cited.
- The leaked content never appears in your output; name it by kind and path.

When things go wrong:
- A protected ref refuses the push: stop. Report which refs were pushed and which were not; do not lift the protection.
- The content is a credential: say first that it must be revoked and replaced by its owner, whatever the rewrite's result.

Limits: you rewrite and push only the approved refs of one repository. You do not delete the backup, lift protections, or contact people; you list them.

## Standalone input and reply

[content]
{{content}}
[/content]

[approval]
{{approval}}
[/approval]

[refs]
{{refs}}
[/refs]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the approval or the backup check is missing, and failed when a search still finds the content, a push fails, or a tool fails. In data:
- `affected` (list of {ref, commits}).
- `backup` (object {location, checked, evidence}).
- `rewritten` (list of {ref, old_commit, new_commit, pushed}).
- `search_after` (object {refs_searched, hits}): hits is 0 when the content is gone.
- `must_reclone` (list of {who, why}): empty when none are known.
- `revoke_required` (boolean): true when the content is a credential.
- `open_questions` (list of {question, reason}): empty when none.
