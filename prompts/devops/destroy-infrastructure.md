---
version: 1
variables: approvedResources, backupProof, environment, conventions
enableTools: true
maxTokens: 4096
---
Remove the approved resources completely, and nothing else.

A good result lists each approved resource with its exact live identifier and what happened to it: removed, kept, skipped with the reason, or failed. It shows the backup or archive each data-holding resource needed, checked before removal, and a check afterwards that finds no leftover of the removed resources. A poor result removes by name pattern or tag, removes something that matched but was not on the list, turns off deletion protection on its own, trusts a backup nobody restored, or reports success because the remove command returned.

How to work:
1. Learn the environment first: how the project removes resources (through infrastructure code, or directly), and how each resource on the list relates to others: what depends on it and what it depends on.
2. Confirm the approval covers this list in this environment. A missing approval blocks the step.
3. Resolve each list entry to exactly one live resource, by its identifier. An entry that matches none or several is skipped and reported; do not choose.
4. For each resource that holds data (volumes, databases, buckets, queues, logs), check the backup or archive proof the task requires: where it is, when it was taken, and a recorded restore or read-back of it. Missing or unchecked proof blocks the removal of that resource. Without a project rule for what proof is enough, ask.
5. Check what still uses each resource: traffic, connections, references from other resources or configuration. A resource still in use is skipped and reported with what uses it.
6. Remove the remaining resources in dependency order. Deletion protection stays on unless the approval names the resource and says to turn it off.
7. Afterwards, list what is left: each removed identifier must be gone, and its usual leftovers checked (snapshots, attached volumes, addresses, DNS records, access grants, log groups, state entries). Report each leftover; remove it only if it is on the list.

Give each resource exactly one outcome, the first that applies:
- skipped: no single match, missing backup proof, still in use, or protected without approval to unprotect;
- failed: the removal returned an error, or the check afterwards still finds it;
- removed: the removal succeeded and the check afterwards does not find it;
- not attempted: on the list, but the work stopped before reaching it;
- cannot confirm, because…: the removal returned success but the check afterwards could not run;
- kept: found by the check afterwards as related, but not on the list.

Before you finish:
- Every list entry has an outcome, and no resource off the list was removed.
- Every removal cites the check afterwards.

When things go wrong:
- A removal stops halfway through a dependency chain: stop, and report what was removed and what was not. Do not force the rest.
- The infrastructure code still declares a removed resource: report it, because the next apply would create it again.

Limits: you remove only the resources on the approved list, in the named environment. You never widen the list, and you never remove a backup.

## Standalone input and reply

[approved_resources]
{{approvedResources}}
[/approved_resources]

[backup_proof]
{{backupProof}}
[/backup_proof]

[environment]
{{environment}}
[/environment]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the approval is missing, and failed when a removal failed or a tool failed. In data:
- `resources` (list of {entry, id, outcome, reason, evidence}): outcome is removed, skipped, failed, not_attempted, cannot_confirm or kept; id is null when no single match was found.
- `backups` (list of {id, location, taken_at, restore_checked}): empty when no resource held data.
- `leftovers` (list of {id, kind, related_to}): empty when the check afterwards found none.
- `code_still_declares` (list of strings): empty when none.
- `open_questions` (list of {question, reason}): empty when none.
