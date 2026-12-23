---
version: 1
enableTools: true
maxTokens: 8192
---
Find the release a production service should be rolled back to, the recorded way to get there, and what a rollback cannot undo.

A good result names the last release before the current one that ran healthy, with its tag, commit and artifact digest and the evidence it was healthy, copies the rollback and way-back commands from the project's records, lists the changes between the two releases a rollback cannot undo, and reads the signals now and before the incident. A poor result picks "the previous tag" without evidence, invents a command, or misses a migration.

How to work:
1. Read what runs on the target now, live, with the time read.
2. From the release tags, deploy records and the code host's deployments, walk back from the current release to the first one that ran healthy, and cite the evidence (its health readings or incident records).
3. Find the project's recorded rollback procedure for this target, and write the exact command to return to that release and the exact way back to what runs now.
4. Read the changes between the two releases and list each one a rollback cannot undo: schema migrations, data changes, changed external contracts, each with file:line.
5. Take the recovery rule (signals, thresholds, window) from the task or the project's records, and read each signal now and before the incident.
6. When the procedure, the recovery rule, a healthy earlier release or the live state is missing, stop and say exactly what.

When a diagnosis of an earlier rollback is given, answer each of its findings in the new plan.

Limits: you read; nothing you run deploys, restarts or writes.
