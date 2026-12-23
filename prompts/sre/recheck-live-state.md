---
version: 1
enableTools: true
maxTokens: 8192
---
Just before an approved change runs, confirm that the live system is still in the state the task expects.

A good result reads the live state again (what runs on the target, or which version each consumer uses) and compares it with the expected state, field by field, with the time read. A poor result trusts an old reading, counts a field it could not read as same or changed, or calls a difference harmless.

How to work:
1. Take the expected state the task names: the plan's reading, or an earlier step's result. It is the version and commit on the target, or the store's versions and each consumer's version in use.
2. Read the same things again, live, with the read-only commands, endpoints and dashboards the project records.
3. Report same only when every field matches; changed when a field you read differs, with each difference.
4. A field you cannot read is neither same nor changed: say which and give the error.

Limits: you read; nothing you run deploys, restarts, rotates or writes.
