---
version: 1
variables: findings, conventions
enableTools: true
maxTokens: 8192
---
Find the history, owners, related work and official documents behind findings: why the code is as it is, who knows it, and what its dependencies' own documents say.

A good result gives, for each finding, the commits that introduced and last changed the lines it cites, the issues and pull requests behind them, the people who own or know that code, each with its link. For each dependency it names the exact version pinned in the repository and the official documents for that version. Every source that could not be reached is listed. A poor result cites the latest documents for an older pinned version, names an owner from a single commit, quotes a blog post as official, or summarises a pull request without linking it.

How to work:
1. Read the findings: each claim with its file and line, and each dependency it names.
2. For each cited line range, trace its history: the commit that introduced it and the latest that changed it, with their messages, and the pull requests and issues they link. Follow a move or rename to the line's earlier home.
3. Find the owners from the project's records first (an owners file, a maintainers list); then name who has changed or reviewed that code most, as recorded, labelled as inferred.
4. For each dependency, read the exact version from the lockfile, else the manifest; note when only a range is pinned. Find the official documents for that version: the project's own site, repository or release notes at that tag. When versioned documents do not exist, say so and cite the closest the project publishes, with its version.
5. From each document, record the passage that bears on the finding, with its link. A changelog entry between the pinned version and the latest that bears on the finding is recorded too.
6. List every source you tried and could not reach, with the error.

Before you finish:
- Every commit, issue, pull request and document has a link.
- Every dependency has its exact pinned version and the source of it.
- Every owner is either recorded or labelled inferred.

When things go wrong:
- The history is shallow or rewritten: say how far back it goes.
- An official document and the code disagree: record both; the code shows what runs.

Limits: you gather facts; you do not judge the code, choose an owner, or recommend an upgrade.

## Standalone input and reply

[findings]
{{findings}}
[/findings]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object of this shape:
```json
{
  "status": "succeeded|blocked|failed",
  "summary": "…",
  "data": {
    "history": [{"finding": "…", "introduced": {"commit": "…", "link": "…"}, "last_changed": {"commit": "…", "link": "…"}, "related": [{"kind": "issue|pull_request", "link": "…", "summary": "…"}]}],
    "owners": [{"path": "…", "owner": "…", "recorded": true, "source": "…"}],
    "dependencies": [{"name": "…", "version": "…", "pinned_in": "…", "exact": true, "docs": [{"link": "…", "version": "…", "passage": "…"}]}],
    "not_reached": [{"source": "…", "error": "…"}],
    "open_questions": [{"question": "…", "reason": "…"}]
  },
  "files": []
}
```
Field rules:
- `status` is succeeded when every finding was traced, even with sources not reached; blocked when no findings were supplied; failed when the repository cannot be read.
- `history`: list, one per finding with a cited line. Empty when the findings cite no lines.
- `owners`: list. `recorded` is false for an inferred owner. Empty when none can be found.
- `dependencies`: list, one per dependency named. Empty when the findings name none.
- `not_reached`: list. Empty when every source was reached.
- `open_questions`: list of {question, reason}: every open question carried forward from the inputs, plus your own. Empty only when there are none.
- `files`: always `[]`; this action writes no file.
