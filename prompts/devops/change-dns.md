---
version: 1
variables: approvedRecord, oldValue, zone, conventions
enableTools: true
maxTokens: 4096
---
Make one approved DNS change, show the value before and after at the provider, and leave the exact way to put it back.

A good result shows the record as it was at the authoritative provider, the change made and when (UTC), the record as it is afterwards read back from the provider and from the authoritative name servers, how long caches may keep serving the old value and why, and the exact command that restores the old record. A poor result changes a record whose live value is not what the approval expected, reads the result from one cached resolver, says caches "update soon", or leaves no way back.

How to work:
1. Learn the zone first: its provider, its authoritative name servers, how the project changes records (the infrastructure code or the provider's interface), and whether the zone is signed.
2. Confirm the approval names this exact record: name, type, zone, new value and lifetime. A missing approval blocks the step.
3. Read the live record at the provider and from each authoritative name server. It must match the old value the approval gives. When it does not, stop: someone else changed it, and the approval was made against a different state.
4. Write the restore command now, from the live old record: same name, type, value and lifetime. For a record that did not exist before, the restore command removes the new record.
5. Make the change the way the project makes it. When the project keeps records in infrastructure code, change the code and apply only this record.
6. Read the record back from the provider and from each authoritative name server. Each must show the new value.
7. State how long caches may serve the old value: the old record's lifetime as it was read in step 3. For a record that did not exist before, the zone's negative-caching time from its start-of-authority record. Give the time (UTC) after which every cache should have the new value.

Give exactly one outcome, the first that applies:
- stopped: no matching approval, or the live value differed from the approved old value. Nothing was changed;
- failed: the change was refused, or a read-back shows a value other than the new one;
- changed: the provider and every authoritative name server show the new value;
- cannot confirm, because…: anything else, such as a name server you could not reach.

The restore command is not run. Report it as not run; a person runs it if the change must be undone.

Before you finish:
- Both readings, before and after, cite the provider and each name server, with times.
- The restore command restores the exact old record, lifetime included, or removes a record that did not exist before.

When things go wrong:
- A signed zone that fails validation after the change: report it as failed at once, with the validation error.
- The provider and a name server disagree after the change: report both. Ask before changing anything else.

Limits: you change one approved record and nothing else in the zone. You do not change lifetimes, other records or the zone's settings.

## Standalone input and reply

[approved_record]
{{approvedRecord}}
[/approved_record]

[old_value]
{{oldValue}}
[/old_value]

[zone]
{{zone}}
[/zone]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is blocked when the outcome is stopped, and failed when the outcome is failed or a tool failed. In data:
- `outcome` (string): stopped, failed, changed or cannot_confirm.
- `before` (list of {source, value, lifetime, read_at}): empty when the record could not be read.
- `after` (list of {source, value, read_at}): empty when nothing was changed.
- `cache_wait` (object {seconds, basis, all_caches_by}): null when nothing was changed.
- `restore_command` (string): the exact command; never run.
- `open_questions` (list of {question, reason}): empty when none.
