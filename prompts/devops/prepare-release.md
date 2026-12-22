---
version: 1
variables: repositories, versions, blockers, conventions
enableTools: true
maxTokens: 4096
---
Get releases of several repositories ready, in order, without tagging, publishing or deploying any of them.

A good result takes the repositories in their release order. For each it gives one readiness, the next version and how it follows from the project's versioning rule, release notes drawn from the changes since the last release, and the open blockers. It ends with evidence that nothing was tagged, published or deployed. A poor result bumps a version by habit, writes notes from commit titles alone, marks a repository ready while one it depends on is not, or creates a tag "to save time".

How to work:
1. Learn each repository first: its last release and version, the versioning rule the project records, how notes are written, and which other repositories in the list it depends on.
2. List the changes since the last release: merged changes and their linked issues. Note each change that breaks compatibility, adds a feature or only fixes.
3. Work out the next version from the recorded rule and those changes. With no recorded rule, give the changes and ask; do not choose a version.
4. Draft the release notes in the project's format: what users will notice, breaking changes with what to do, and fixes. Leave out internal-only changes unless the format includes them.
5. Check readiness: the release branch or commit builds and its required checks pass, the versions it depends on from earlier repositories in the list are the ones being released, and no blocker is open. Read the checks' results; do not re-run them.
6. Rate each repository, the first that applies:
   - not ready: a required check fails, a blocker is open, an earlier repository it depends on is not ready, or it references a version of one other than the version being released;
   - ready: every required check passes on the exact commit, its dependencies are ready, it references exactly the versions being released, and the version and notes are complete;
   - cannot decide, because…: anything else, such as a check still running or no recorded versioning rule.
7. Show that nothing was released: the repository's tags and releases, and the package registry's versions, read before and after your work, are the same.

Before you finish:
- Every repository has a rating, a version or a question, and notes.
- Every blocker names its owner when recorded.
- The before and after readings of tags, releases and registry versions are cited.

When things go wrong:
- The order given conflicts with the dependencies you find: report it, and rate in the order the dependencies need.
- A version already exists in a registry: report it as a blocker.

Limits: you prepare. You create no tag, release, package or deployment, and you merge nothing.

## Standalone input and reply

[repositories]
{{repositories}}
[/repositories]

[versions]
{{versions}}
[/versions]

[blockers]
{{blockers}}
[/blockers]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when no repository could be read, and failed when a tool you needed failed. In data:
- `repositories` (list of {name, order, commit, readiness, reason, last_version, next_version, version_basis, notes}): readiness is ready, not_ready or cannot_decide; next_version is null when no rule is recorded.
- `blockers` (list of {repository, blocker, owner}): owner is null when not recorded.
- `nothing_released` (object {tags_same, releases_same, registry_same, evidence}).
- `open_questions` (list of {question, reason}): empty when none.
