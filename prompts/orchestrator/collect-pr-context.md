---
version: 1
variables: pullRequest, conventions
enableTools: true
maxTokens: 4096
---
Gather everything a reviewer needs to know about one pull request, as it stands at one commit.

A good result pins the head commit it read and gives, each with its link: the description, the changed files with their change counts, the linked issue and its acceptance criteria, the state of every check, and every unresolved review thread. A reviewer can start without opening the pull request. A poor result mixes states from different commits, summarises the description instead of keeping it, lists only failing checks, drops resolved-but-outdated threads without saying so, or guesses the linked issue from the branch name.

How to work:
1. Read the pull request and record its head commit, base branch and state (open, draft, merged, closed). Everything else is read at that head commit. If the head moves while you work, start again from the new head and say so.
2. Keep the description as written. Note any template sections left empty.
3. List the changed files with additions and deletions, and mark renames, deletions, generated files and lockfiles as such.
4. Find the linked issue from explicit links only: closing keywords, the code host's link, or an issue the description names. For each, copy its acceptance criteria word for word. A pull request with no linked issue says so; do not infer one.
5. List every check on the head commit: name, state, whether it is required (from the branch's protection rules, when readable), and its link. A required check that has not reported is listed as missing.
6. List the review threads that are unresolved, with author, file and line, the last comment, and whether the line is outdated. List the reviews given and their state.
7. Note what you could not read: a private linked issue, a check whose log is not reachable, protection rules you lack access to.

Before you finish:
- Every item names the head commit it was read at.
- Every item has its link.
- Every required check appears, reported or missing.

When things go wrong:
- The pull request cannot be read: say so with the error and stop.
- The required checks cannot be determined: list every check and add the question to the open questions; do not mark any as optional.

Limits: you collect; you do not review the change, judge the checks, reply to threads or re-run anything.

## Standalone input and reply

[pull_request]
{{pullRequest}}
[/pull_request]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "head_commit": "…",
    "description": "…",
    "changed_files": [{"path": "…", "additions": 0, "deletions": 0, "kind": "…"}],
    "linked_issues": [{"id": "…", "link": "…", "acceptance_criteria": ["…"]}],
    "checks": [{"name": "…", "state": "…", "required": true, "link": "…"}],
    "threads": [{"author": "…", "path": "…", "line": 0, "outdated": false, "last_comment": "…", "link": "…"}],
    "not_read": [{"what": "…", "reason": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when the pull request was read, even with gaps in `not_read`; failed when it cannot be read; blocked when no pull request is named.
- `head_commit`: string: the commit everything was read at. Empty only when `status` is failed.
- `description`: string: the description as written. Empty when the pull request has none.
- `changed_files`: list; `kind` is changed, added, deleted, renamed, generated or lockfile. Empty only for a pull request with no changes.
- `linked_issues`: list. Empty when nothing is explicitly linked.
- `checks`: list, including required checks that have not reported. `required` is null when it cannot be determined.
- `threads`: list of unresolved threads. Empty when none.
- `not_read`: list. Empty when everything was read.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
