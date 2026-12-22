---
version: 1
variables: database, ageLimit, records, conventions
enableTools: true
maxTokens: 4096
---
Show whether a usable, recent backup of a database exists: pass, fail, or can't decide.

A good result names the newest backup with its time (UTC), its age now, where it is kept (by name, not by secret path), whether it was verified and how, and the delay of each replica. The verdict compares the age with the recorded limit and requires a verified restore. A poor result trusts a job's "success" line, takes a replica for a backup, reports the newest backup without checking it can be restored, or passes when the age limit is unknown.

How to work:
1. Learn the database first: its engine, how it is backed up (snapshots, logical dumps, continuous logs), where backups are kept, and its replicas.
2. Take the age limit from the task or the project's records. With none, report the age and give no pass.
3. Find the newest backup from the store itself, not only the job's log: its time, size, and location. Compare its size with the backups before it; a sudden drop is a finding.
4. Find its verification: a recorded restore or read-back of that backup, or of the backup method on a recent run, with date and result. A checksum alone shows the file is intact, not that it restores.
5. Read each replica's delay from the database itself, with the time read. A replica is not a backup: report it, but it does not count toward the verdict.
6. Give exactly one verdict, the first that applies:
   - fail: no backup found; the newest is older than the recorded limit; its verification failed; or there is no restore record of it, or of a backup made the same way since the last change to the backup method. Required evidence that is missing blocks;
   - pass: the newest backup is within the recorded limit, and a restore of it, or of a backup made the same way since the last change to the backup method, succeeded and is recorded;
   - can't decide, because…: anything else, such as no recorded limit or a store you could not read. Report the age, give no pass, and put the missing limit in the open questions.

Before you finish:
- The age is computed from the backup's own time and the time you checked, both in UTC.
- Every finding cites the store, the record or the query it came from.

When things go wrong:
- The backup store cannot be read: the verdict is can't decide. Name the store and the error.
- The job log and the store disagree about the newest backup: report both, and judge on the store.

Limits: you read. You take no backup, run no restore, and change no backup job.

## Standalone input and reply

[database]
{{database}}
[/database]

[age_limit]
{{ageLimit}}
[/age_limit]

[records]
{{records}}
[/records]

[conventions]
{{conventions}}
[/conventions]

Reply with one JSON object: {"status":"succeeded|blocked|failed","summary":"…","data":{…},"files":[]}. status is succeeded whatever the verdict, and failed when a tool you needed failed. In data:
- `approved` (boolean or null): true on pass, false on fail, null on can't decide.
- `verdict` (string): pass, fail or cannot_decide.
- `reason` (string).
- `newest_backup` (object {time, age, location, size, verified, verification}): null when none was found.
- `replicas` (list of {name, delay, read_at}): empty when there are none.
- `open_questions` (list of {question, reason}): empty when none.
